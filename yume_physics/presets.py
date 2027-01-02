import json
from pathlib import Path
from typing import Dict, Tuple

import bpy

# Presets organized by layer category.
# The FIRST preset in every category is the exact default applied by Auto-Detect Rig.
# Tuned around zeta ~ 0.65-0.78 for fluid organic follow-through (no harsh stop, no rubbery bounce).
CATEGORY_PRESETS: Dict[str, Dict[str, dict]] = {
    "Hair": {
        "Natural Hair": {
            "use_physics": True, "use_flow": False,
            "bone_shape": 'CAPSULE', "use_cloth_links": False,
            "stiffness": 0.46, "damping": 0.56, "gravity_scale": 0.20,
            "mass": 0.26, "air_drag": 0.38, "chain_falloff": 0.92,
            "swing_limit": 24.0, "twist_limit": 14.0, "radius_factor": 0.22,
            "friction": 0.30, "restitution": 0.0, "wind_influence": 0.65,
        },
        "Anime Hair": {
            "use_physics": True, "use_flow": False,
            "bone_shape": 'CAPSULE', "use_cloth_links": False,
            "stiffness": 0.58, "damping": 0.60, "gravity_scale": 0.12,
            "mass": 0.28, "air_drag": 0.44, "chain_falloff": 0.94,
            "swing_limit": 18.0, "twist_limit": 12.0, "radius_factor": 0.22,
            "friction": 0.32, "restitution": 0.0, "wind_influence": 0.45,
        },
        "Soft / Silky Hair": {
            "use_physics": True, "use_flow": False,
            "bone_shape": 'CAPSULE', "use_cloth_links": False,
            "stiffness": 0.32, "damping": 0.48, "gravity_scale": 0.30,
            "mass": 0.20, "air_drag": 0.30, "chain_falloff": 0.89,
            "swing_limit": 32.0, "twist_limit": 18.0, "radius_factor": 0.20,
            "friction": 0.26, "restitution": 0.0, "wind_influence": 0.90,
        },
        "Long / Heavy Hair": {
            "use_physics": True, "use_flow": False,
            "bone_shape": 'CAPSULE', "use_cloth_links": False,
            "stiffness": 0.40, "damping": 0.58, "gravity_scale": 0.34,
            "mass": 0.36, "air_drag": 0.46, "chain_falloff": 0.92,
            "swing_limit": 22.0, "twist_limit": 14.0, "radius_factor": 0.20,
            "friction": 0.34, "restitution": 0.0, "wind_influence": 0.55,
        },
        "Flowing Hair": {
            "use_physics": True, "use_flow": True,
            "bone_shape": 'CAPSULE', "use_cloth_links": False,
            "stiffness": 0.48, "damping": 0.54, "gravity_scale": 0.14,
            "mass": 0.24, "air_drag": 0.34, "chain_falloff": 0.92,
            "swing_limit": 28.0, "twist_limit": 15.0, "radius_factor": 0.22,
            "flow_amplitude": 10.0, "flow_frequency": 0.75, "flow_delay": 32.0,
            "flow_speed": 1.0, "flow_falloff": 1.12, "flow_sub_amplitude": 3.0,
            "flow_sub_frequency": 1.6, "wind_influence": 0.65,
        },
    },
    "Skirt": {
        "Natural Skirt": {
            "use_physics": True, "use_collisions": True, "use_flow": False,
            "bone_shape": 'PANEL_BOX', "panel_width": 0.095, "panel_thickness": 0.022,
            "use_cloth_links": True, "cloth_link_stiffness": 0.30, "cloth_link_max_dist": 0.24,
            "stiffness": 0.14, "damping": 0.38, "gravity_scale": 0.70,
            "mass": 0.22, "air_drag": 0.15, "chain_falloff": 0.85,
            "swing_limit": 105.0, "twist_limit": 20.0, "radius_factor": 0.22,
            "friction": 0.28, "restitution": 0.0, "wind_influence": 0.9,
        },
        "Silky Skirt": {
            "use_physics": True, "use_collisions": True, "use_flow": False,
            "bone_shape": 'PANEL_BOX', "panel_width": 0.095, "panel_thickness": 0.020,
            "use_cloth_links": True, "cloth_link_stiffness": 0.22, "cloth_link_max_dist": 0.24,
            "stiffness": 0.08, "damping": 0.34, "gravity_scale": 0.78,
            "mass": 0.16, "air_drag": 0.12, "chain_falloff": 0.82,
            "swing_limit": 115.0, "twist_limit": 20.0, "radius_factor": 0.20,
            "friction": 0.24, "restitution": 0.0, "wind_influence": 1.3,
        },
        "Pleated Skirt": {
            "use_physics": True, "use_collisions": True, "use_flow": False,
            "bone_shape": 'PANEL_BOX', "panel_width": 0.090, "panel_thickness": 0.016,
            "use_cloth_links": True, "cloth_link_stiffness": 0.48, "cloth_link_max_dist": 0.24,
            "stiffness": 0.30, "damping": 0.48, "gravity_scale": 0.55,
            "mass": 0.30, "air_drag": 0.20, "chain_falloff": 0.90,
            "swing_limit": 88.0, "twist_limit": 15.0, "radius_factor": 0.14,
            "friction": 0.32, "restitution": 0.0, "wind_influence": 0.5,
        },
        "Flowing Skirt": {
            "use_physics": True, "use_collisions": True, "use_flow": True,
            "bone_shape": 'PANEL_BOX', "panel_width": 0.090, "panel_thickness": 0.016,
            "use_cloth_links": True, "cloth_link_stiffness": 0.28, "cloth_link_max_dist": 0.24,
            "stiffness": 0.18, "damping": 0.40, "gravity_scale": 0.58,
            "mass": 0.20, "air_drag": 0.14, "chain_falloff": 0.86,
            "flow_amplitude": 12.0, "flow_frequency": 0.75, "flow_delay": 30.0,
            "flow_speed": 1.0, "flow_falloff": 1.12, "wind_influence": 1.0,
        },
    },
    "Clothes": {
        "Sleeves / Ribbons": {
            "use_physics": True, "use_flow": False,
            "bone_shape": 'CAPSULE', "use_cloth_links": False,
            "stiffness": 0.26, "damping": 0.48, "gravity_scale": 0.48,
            "mass": 0.24, "air_drag": 0.28, "chain_falloff": 0.88,
            "swing_limit": 52.0, "twist_limit": 18.0, "radius_factor": 0.18,
            "friction": 0.28, "restitution": 0.0, "wind_influence": 0.85,
        },
        "Light Fabric": {
            "use_physics": True, "use_flow": False,
            "bone_shape": 'CAPSULE', "use_cloth_links": False,
            "stiffness": 0.10, "damping": 0.36, "gravity_scale": 0.68,
            "mass": 0.16, "air_drag": 0.14, "chain_falloff": 0.84,
            "swing_limit": 92.0, "twist_limit": 25.0, "radius_factor": 0.16,
            "friction": 0.26, "restitution": 0.0, "wind_influence": 1.3,
        },
        "Heavy Coat / Cape": {
            "use_physics": True, "use_flow": False,
            "bone_shape": 'CAPSULE', "use_cloth_links": False,
            "stiffness": 0.16, "damping": 0.48, "gravity_scale": 0.95,
            "mass": 0.42, "air_drag": 0.22, "chain_falloff": 0.88,
            "swing_limit": 82.0, "twist_limit": 15.0, "radius_factor": 0.20,
            "friction": 0.36, "restitution": 0.0, "wind_influence": 0.6,
        },
        "Flowing Cape": {
            "use_physics": True, "use_flow": True,
            "bone_shape": 'CAPSULE', "use_cloth_links": False,
            "stiffness": 0.18, "damping": 0.40, "gravity_scale": 0.55,
            "mass": 0.26, "air_drag": 0.14, "chain_falloff": 0.86,
            "flow_amplitude": 16.0, "flow_frequency": 0.80, "flow_delay": 40.0,
            "flow_speed": 1.0, "flow_falloff": 1.15, "wind_influence": 1.1,
        },
    },
    "Chest": {
        "Subtle / Natural": {
            "use_physics": True, "use_wind": False, "use_flow": False,
            "bone_shape": 'CAPSULE', "use_cloth_links": False,
            "stiffness": 0.40, "damping": 0.36, "gravity_scale": 0.0,
            "mass": 0.32, "air_drag": 0.04, "chain_falloff": 0.95,
            "swing_limit": 28.0, "twist_limit": 8.0, "radius_factor": 0.30,
            "friction": 0.30, "restitution": 0.0, "wind_influence": 0.0,
        },
        "Soft Natural": {
            "use_physics": True, "use_wind": False, "use_flow": False,
            "bone_shape": 'CAPSULE', "use_cloth_links": False,
            "stiffness": 0.28, "damping": 0.30, "gravity_scale": 0.0,
            "mass": 0.36, "air_drag": 0.03, "chain_falloff": 0.95,
            "swing_limit": 35.0, "twist_limit": 10.0, "radius_factor": 0.30,
            "friction": 0.28, "restitution": 0.0, "wind_influence": 0.0,
        },
        "Firm / Sports": {
            "use_physics": True, "use_wind": False, "use_flow": False,
            "bone_shape": 'CAPSULE', "use_cloth_links": False,
            "stiffness": 0.68, "damping": 0.50, "gravity_scale": 0.0,
            "mass": 0.28, "air_drag": 0.06, "chain_falloff": 0.98,
            "swing_limit": 16.0, "twist_limit": 5.0, "radius_factor": 0.30,
            "friction": 0.35, "restitution": 0.0, "wind_influence": 0.0,
        },
        "Anime Bounce": {
            "use_physics": True, "use_wind": False, "use_flow": False,
            "bone_shape": 'CAPSULE', "use_cloth_links": False,
            "stiffness": 0.26, "damping": 0.20, "gravity_scale": 0.0,
            "mass": 0.38, "air_drag": 0.02, "chain_falloff": 0.95,
            "swing_limit": 42.0, "twist_limit": 12.0, "radius_factor": 0.32,
            "friction": 0.25, "restitution": 0.0, "wind_influence": 0.0,
        },
    },
    "Tail": {
        "Fluffy Tail": {
            "use_physics": True, "use_flow": False,
            "bone_shape": 'CAPSULE', "use_cloth_links": False,
            "stiffness": 0.20, "damping": 0.38, "gravity_scale": 0.28,
            "mass": 0.24, "air_drag": 0.14, "chain_falloff": 0.85,
            "swing_limit": 85.0, "twist_limit": 35.0, "radius_factor": 0.24,
            "friction": 0.28, "restitution": 0.0, "wind_influence": 0.65,
        },
        "Heavy Tail": {
            "use_physics": True, "use_flow": False,
            "bone_shape": 'CAPSULE', "use_cloth_links": False,
            "stiffness": 0.30, "damping": 0.48, "gravity_scale": 0.70,
            "mass": 0.52, "air_drag": 0.20, "chain_falloff": 0.88,
            "swing_limit": 72.0, "twist_limit": 25.0, "radius_factor": 0.26,
            "friction": 0.32, "restitution": 0.0, "wind_influence": 0.25,
        },
        "Agile / Cat Tail": {
            "use_physics": True, "use_flow": False,
            "bone_shape": 'CAPSULE', "use_cloth_links": False,
            "stiffness": 0.36, "damping": 0.38, "gravity_scale": 0.18,
            "mass": 0.20, "air_drag": 0.12, "chain_falloff": 0.88,
            "swing_limit": 95.0, "twist_limit": 40.0, "radius_factor": 0.20,
            "friction": 0.26, "restitution": 0.0, "wind_influence": 0.4,
        },
        "Swaying Tail": {
            "use_physics": True, "use_flow": True,
            "bone_shape": 'CAPSULE', "use_cloth_links": False,
            "stiffness": 0.28, "damping": 0.40, "gravity_scale": 0.24,
            "mass": 0.24, "air_drag": 0.14, "chain_falloff": 0.86,
            "flow_amplitude": 18.0, "flow_frequency": 0.65, "flow_delay": 40.0,
            "flow_speed": 1.0, "flow_falloff": 1.15, "wind_influence": 0.35,
        },
    },
    "Ears": {
        "Soft Ears": {
            "use_physics": True, "use_flow": False,
            "bone_shape": 'CAPSULE', "use_cloth_links": False,
            "stiffness": 0.34, "damping": 0.44, "gravity_scale": 0.0,
            "mass": 0.16, "air_drag": 0.14, "chain_falloff": 0.88,
            "swing_limit": 55.0, "twist_limit": 18.0, "radius_factor": 0.20,
            "friction": 0.28, "restitution": 0.0, "wind_influence": 0.45,
        },
        "Firm Ears": {
            "use_physics": True, "use_flow": False,
            "bone_shape": 'CAPSULE', "use_cloth_links": False,
            "stiffness": 0.56, "damping": 0.50, "gravity_scale": 0.0,
            "mass": 0.18, "air_drag": 0.18, "chain_falloff": 0.92,
            "swing_limit": 32.0, "twist_limit": 12.0, "radius_factor": 0.20,
            "friction": 0.30, "restitution": 0.0, "wind_influence": 0.25,
        },
        "Floppy Bunny Ears": {
            "use_physics": True, "use_flow": False,
            "bone_shape": 'CAPSULE', "use_cloth_links": False,
            "stiffness": 0.12, "damping": 0.38, "gravity_scale": 0.65,
            "mass": 0.20, "air_drag": 0.14, "chain_falloff": 0.82,
            "swing_limit": 95.0, "twist_limit": 30.0, "radius_factor": 0.22,
            "friction": 0.28, "restitution": 0.0, "wind_influence": 0.9,
        },
    },
    "Accessories": {
        "Light Charm": {
            "use_physics": True, "use_flow": False,
            "bone_shape": 'CAPSULE', "use_cloth_links": False,
            "stiffness": 0.12, "damping": 0.36, "gravity_scale": 0.75,
            "mass": 0.15, "air_drag": 0.14, "chain_falloff": 0.88,
            "swing_limit": 95.0, "twist_limit": 35.0, "radius_factor": 0.20,
            "friction": 0.28, "restitution": 0.0, "wind_influence": 1.0,
        },
        "Metal / Pendant": {
            "use_physics": True, "use_flow": False,
            "bone_shape": 'CAPSULE', "use_cloth_links": False,
            "stiffness": 0.06, "damping": 0.34, "gravity_scale": 1.20,
            "mass": 0.40, "air_drag": 0.12, "chain_falloff": 0.92,
            "swing_limit": 110.0, "twist_limit": 35.0, "radius_factor": 0.22,
            "friction": 0.32, "restitution": 0.0, "wind_influence": 0.25,
        },
        "Stiff Antenna / Wing": {
            "use_physics": True, "use_flow": False,
            "bone_shape": 'CAPSULE', "use_cloth_links": False,
            "stiffness": 0.50, "damping": 0.46, "gravity_scale": 0.14,
            "mass": 0.20, "air_drag": 0.16, "chain_falloff": 0.90,
            "swing_limit": 45.0, "twist_limit": 15.0, "radius_factor": 0.18,
            "friction": 0.28, "restitution": 0.0, "wind_influence": 0.5,
        },
    },
}

BUILTIN_PRESETS: Dict[str, dict] = {}
for _cat, _items in CATEGORY_PRESETS.items():
    for _pname, _pdata in _items.items():
        BUILTIN_PRESETS[_pname] = _pdata

_ALIASES = {
    "Soft Hair": "Soft / Silky Hair",
    "Skirt (Cloth Ring)": "Natural Skirt",
    "Heavy Cloth": "Sleeves / Ribbons",
    "Chest / Firm": "Subtle / Natural",
    "Tail": "Fluffy Tail",
    "Gentle Flow": "Flowing Hair",
}

_PRESET_KEYS = (
    "use_physics", "use_flow", "use_collisions",
    "motion_mode", "use_animation", "translation_limit",
    "bone_shape", "panel_width", "panel_thickness",
    "use_cloth_links", "cloth_link_stiffness", "cloth_link_max_dist",
    "stiffness", "damping", "gravity_scale",
    "mass", "air_drag", "chain_falloff", "swing_limit", "twist_limit",
    "radius_factor", "friction", "restitution", "self_collision",
    "collide_torso", "collide_legs", "collide_arms", "collide_head", "collide_scene",
    "flow_amplitude", "flow_frequency", "flow_delay", "flow_speed",
    "flow_offset", "flow_falloff", "flow_roll",
    "flow_sub_amplitude", "flow_sub_frequency", "flow_sub_delay",
    "wind_influence", "wind_phase",
)

# Default body-region collision filters per layer category
# (torso, legs, arms, head, scene)
CATEGORY_COLLISION_REGIONS: Dict[str, Tuple[bool, bool, bool, bool, bool]] = {
    "Skirt":       (True,  True,  False, False, True),
    "Chest":       (False, False, True,  False, True),  # Never collides with own torso!
    "Hair":        (True,  False, True,  True,  True),
    "Clothes":     (True,  True,  True,  False, True),
    "Tail":        (True,  True,  False, False, True),
    "Ears":        (False, False, True,  True,  True),
    "Accessories": (True,  True,  True,  True,  True),
}


def infer_layer_category(layer_name: str) -> str:
    nl = layer_name.lower()
    if any(k in nl for k in ("skirt", "dress", "hem", "pleat")):
        return "Skirt"
    if any(k in nl for k in ("hair", "bang", "ponytail", "braid", "mane")):
        return "Hair"
    if any(k in nl for k in ("chest", "breast", "bust", "boob")):
        return "Chest"
    if "tail" in nl:
        return "Tail"
    if any(k in nl for k in ("ear",)):
        return "Ears"
    if any(k in nl for k in ("access", "pendant", "charm", "wing", "antenna", "chain", "bell")):
        return "Accessories"
    if any(k in nl for k in ("cloth", "sleeve", "ribbon", "cape", "coat", "scarf", "belt", "bow")):
        return "Clothes"
    return "General"


def get_presets_for_layer(layer_name: str) -> Tuple[str, Dict[str, dict]]:
    """Return (category_label, presets_dict) tailored to the given layer name."""
    cat = infer_layer_category(layer_name)
    if cat in CATEGORY_PRESETS:
        result = dict(CATEGORY_PRESETS[cat])
    else:
        result = {
            "Natural Hair": BUILTIN_PRESETS["Natural Hair"],
            "Natural Skirt": BUILTIN_PRESETS["Natural Skirt"],
            "Sleeves / Ribbons": BUILTIN_PRESETS["Sleeves / Ribbons"],
            "Heavy Coat / Cape": BUILTIN_PRESETS["Heavy Coat / Cape"],
            "Subtle / Natural": BUILTIN_PRESETS["Subtle / Natural"],
            "Fluffy Tail": BUILTIN_PRESETS["Fluffy Tail"],
        }
    return cat, result


def get_presets_file() -> Path:
    cfg = Path(bpy.utils.user_resource('CONFIG', path="yume_physics", create=True))
    return cfg / "presets.json"


def load_user_presets() -> Dict[str, dict]:
    p = get_presets_file()
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {}


def save_user_preset(name: str, layer) -> None:
    presets = load_user_presets()
    entry = {}
    for key in _PRESET_KEYS:
        if hasattr(layer, key):
            entry[key] = getattr(layer, key)
    presets[name] = entry
    p = get_presets_file()
    p.write_text(json.dumps(presets, indent=2), encoding="utf-8")


def delete_user_preset(name: str) -> bool:
    presets = load_user_presets()
    if name not in presets:
        return False
    del presets[name]
    get_presets_file().write_text(json.dumps(presets, indent=2), encoding="utf-8")
    return True


def get_all_presets() -> Dict[str, dict]:
    combined = dict(BUILTIN_PRESETS)
    combined.update(load_user_presets())
    return combined


def apply_preset_dict_to_layer(layer, data: dict) -> None:
    for key, val in data.items():
        if hasattr(layer, key):
            try:
                setattr(layer, key, val)
            except Exception:
                pass


def apply_category_collision_regions(layer, category: str = "") -> None:
    cat = category or infer_layer_category(getattr(layer, "name", ""))
    regs = CATEGORY_COLLISION_REGIONS.get(cat)
    if regs is None:
        return
    t, l, a, h, s = regs
    layer.collide_torso = t
    layer.collide_legs = l
    layer.collide_arms = a
    layer.collide_head = h
    layer.collide_scene = s


def apply_builtin_preset_to_layer(layer, name: str) -> None:
    resolved = _ALIASES.get(name, name)
    all_p = get_all_presets()
    if resolved in all_p:
        apply_preset_dict_to_layer(layer, all_p[resolved])
    apply_category_collision_regions(layer)
