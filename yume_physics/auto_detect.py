import re
from typing import Dict, List, Set, Tuple

# Token-based keyword rules for optional Auto-Detect Rig.
# Matching uses word/CamelCase tokens so "ear" never matches "forearm" and "bow" never matches "elbow".
CATEGORY_TOKEN_RULES: List[Tuple[str, Set[str]]] = [
    ("Hair", {"hair", "hairs", "bang", "bangs", "ahoge", "ponytail", "twintail", "braid", "strand", "lock", "fringe", "mane"}),
    ("Skirt", {"skirt", "dress", "hem", "apron", "pleat"}),
    ("Tail", {"tail", "tails"}),
    ("Clothes", {"cape", "cloak", "coat", "sleeve", "ribbon", "bow", "bowknot", "scarf", "shawl", "sash", "tie", "cloth", "belt", "flap", "tassel", "frill", "collar", "cuff", "drape", "string", "cord", "lace", "tailcoat", "coattail"}),
    ("Chest", {"breast", "breasts", "boob", "boobs", "bust", "oppai"}),
    ("Ears", {"ear", "ears"}),
    ("Accessories", {"earring", "pendant", "charm", "bell", "wing", "wings", "feather", "antenna", "chain", "brooch", "accessory", "ornament"}),
]

# Tokens that indicate control/mechanical/helper bones to skip during auto-detect
SKIP_TOKENS: Set[str] = {
    "ik", "fk", "tweak", "pole", "ctrl", "control", "target", "root",
    "mch", "org", "collider", "helper", "invis", "vis", "calc", "parent",
}

_TOKEN_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z]|\b|[0-9_.\-])|[A-Z]?[a-z]+")


def tokenize_bone_name(name: str) -> List[str]:
    return [t.lower() for t in _TOKEN_RE.findall(name)]


def classify_bone_name(name: str) -> str:
    tokens = set(tokenize_bone_name(name))
    if not tokens:
        return ""
    if tokens & SKIP_TOKENS:
        return ""
    for category, keywords in CATEGORY_TOKEN_RULES:
        if tokens & keywords:
            return category
    return ""


_BLOCKING_CONSTRAINT_TYPES: Set[str] = {
    'STRETCH_TO', 'COPY_TRANSFORMS', 'COPY_ROTATION',
    'DAMPED_TRACK', 'TRACK_TO', 'LOCKED_TRACK',
}


def _resolve_drivable_bone(arm_obj, pb):
    """If pb is locked by a rig constraint (e.g. ZZZ/Rigify STRETCH_TO -> CTRL-Ctr_F_Skirt_01),
    redirect to the drivable parent control bone instead of simulating the locked deform bone."""
    has_blocking = any((not c.mute) and c.type in _BLOCKING_CONSTRAINT_TYPES for c in pb.constraints)
    if not has_blocking:
        return pb

    # Prefer direct parent if it is the driving control bone (e.g. parent=CTRL-Ctr_F_Skirt_01)
    par = pb.parent
    if par is not None and not par.name.lower().endswith("_tip"):
        p_tokens = set(tokenize_bone_name(par.name))
        if not (p_tokens & {"mch", "org", "ik", "pole"}):
            par_blocked = any((not c.mute) and c.type in _BLOCKING_CONSTRAINT_TYPES for c in par.constraints)
            if not par_blocked:
                return par
    return None


def detect_physics_candidates(arm_obj) -> Dict[str, List[str]]:
    """Scan an armature and group matching pose bone names by category."""
    result: Dict[str, List[str]] = {}
    seen_per_cat: Dict[str, Set[str]] = {}
    if not arm_obj or arm_obj.type != 'ARMATURE':
        return result

    all_names = {pb.name for pb in arm_obj.pose.bones}

    for pb in arm_obj.pose.bones:
        cat = classify_bone_name(pb.name)
        if not cat:
            continue
        # Skip hub/container bones (e.g. "Skirt_JNT" with 8 skirt chains attached,
        # or rigid shoulder/collar hubs like "+ShawlFC01.L" with 3 leaf flaps)
        if len(pb.children) >= 4:
            continue
        if cat == "Clothes" and len(pb.children) >= 3 and pb.bone.length < 0.08:
            continue
        if cat == "Clothes" and len(pb.children) == 0 and pb.parent is not None:
            if len(pb.parent.children) >= 3 and pb.parent.bone.length < 0.08:
                continue
        # Skip skin corrective bones parented to arm/leg Twist bones (e.g. Alice Skn_L_Sleeve_01..03)
        if pb.parent is not None and "twist" in pb.parent.name.lower():
            continue
        # In Rigify rigs, skip DEF-* bones that are driven by constraints or sit under ORG-*/MCH-*
        # when a corresponding control bone exists (prevents duplicating DEF-breast.L + breast.L!)
        if pb.name.startswith("DEF-"):
            if len(pb.constraints) > 0:
                continue
            base_name = pb.name[4:]
            if base_name in all_names:
                continue
            if pb.parent is not None and (pb.parent.name.startswith("ORG-") or pb.parent.name.startswith("MCH-")):
                continue
            if pb.parent is not None and pb.parent.name.startswith("DEF-"):
                p_base = pb.parent.name[4:]
                if p_base in all_names:
                    continue
        # Skip shape/squish sub-bones parented under DEF-breast.* when main breast.L/R controls exist (e.g. Alice)
        if cat == "Chest" and pb.parent is not None and pb.parent.name.startswith("DEF-"):
            p_base = pb.parent.name[4:]
            if p_base in all_names:
                continue

        target_pb = _resolve_drivable_bone(arm_obj, pb)
        if target_pb is None:
            continue

        bucket = seen_per_cat.setdefault(cat, set())
        if target_pb.name not in bucket:
            bucket.add(target_pb.name)
            result.setdefault(cat, []).append(target_pb.name)

    return result


def ensure_layer(arm_obj, layer_name: str, preset_key: str = ""):
    """Find or create a layer on arm_obj.data.yume_layers."""
    arm_data = arm_obj.data
    for layer in arm_data.yume_layers:
        if layer.name == layer_name:
            return layer

    layer = arm_data.yume_layers.add()
    layer.name = layer_name
    layer.prev_name = layer_name
    layer.use_physics = True  # Physics ON by default

    if preset_key:
        from . import presets
        presets.apply_builtin_preset_to_layer(layer, preset_key)

    arm_data.yume_layer_index = len(arm_data.yume_layers) - 1
    return layer


def get_layer_icon(layer_name: str) -> str:
    nl = layer_name.lower()
    if "hair" in nl:
        return 'STRANDS'
    if "tail" in nl:
        return 'OUTLINER_OB_ARMATURE'
    if any(k in nl for k in ("cloth", "skirt", "dress", "cape", "ribbon", "sleeve")):
        return 'MOD_CLOTH'
    if any(k in nl for k in ("chest", "breast", "bust")):
        return 'META_BALL'
    if "ear" in nl:
        return 'SOUND'
    return 'GROUP_BONE'
