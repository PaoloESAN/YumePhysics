import ctypes
import math
from typing import List, Tuple

import bpy
from mathutils import Euler, Matrix, Quaternion, Vector

from . import bridge


def _is_head_bone(pb) -> bool:
    nl = pb.name.lower()
    if "head" in nl:
        return True
    # Rigify / Hoyoverse rigs name the head bone DEF-spine.006 (highest terminal spine bone)
    if nl == "def-spine.006":
        return True
    if "spine" in nl and pb.length >= 0.08:
        has_spine_child = any("spine" in ch.name.lower() for ch in pb.children)
        has_head_children = any(
            any(k in ch.name.lower() for k in ("hair", "eye", "jaw", "face", "ear"))
            for ch in pb.children
        )
        if not has_spine_child and has_head_children:
            return True
    return False


def infer_collider_group_for_bone(pb) -> int:
    """Assign body region collision group: 1=Torso, 2=Legs, 3=Arms, 4=Head."""
    if _is_head_bone(pb):
        return 4
    nl = pb.name.lower()
    if "neck" in nl or nl in ("def-spine.004", "def-spine.005"):
        return 4
    if any(k in nl for k in ("thigh", "upperleg", "upleg", "shin", "calf", "lowerleg", "knee", "foot", "leg")):
        return 2
    if any(k in nl for k in ("upper_arm", "upperarm", "forearm", "arm", "shoulder", "hand", "wrist")):
        return 3
    return 1


def infer_collider_params_for_bone(pb) -> Tuple[str, float, float]:
    """Return (shape_type, radius, length) heuristic from pose bone name and length."""
    length = max(0.02, float(pb.length))
    nl = pb.name.lower()

    if _is_head_bone(pb):
        return ('SPHERE', max(0.055, min(0.085, length * 0.45)), length)
    if any(k in nl for k in ("chest", "spine", "torso", "hips", "pelvis")):
        return ('CAPSULE', max(0.045, min(0.085, length * 0.34)), max(0.02, length * 0.65))
    if any(k in nl for k in ("thigh", "upperleg", "upleg")):
        return ('CAPSULE', max(0.045, min(0.062, length * 0.30)), max(0.02, length * 0.85))
    if any(k in nl for k in ("shin", "calf", "lowerleg")):
        return ('CAPSULE', max(0.036, min(0.052, length * 0.22)), max(0.02, length * 0.85))
    if any(k in nl for k in ("upper_arm", "upperarm", "arm", "forearm", "shoulder")):
        return ('CAPSULE', max(0.028, min(0.046, length * 0.20)), max(0.02, length * 0.80))
    if "neck" in nl:
        return ('CAPSULE', max(0.035, min(0.048, length * 0.36)), max(0.02, length * 0.60))

    return ('CAPSULE', max(0.03, length * 0.20), max(0.02, length * 0.70))


def compute_panel_alignment(
    arm_obj,
    bone_items: List[Tuple[object, object, int]],
    use_rest: bool = True,
) -> dict:
    """Compute (panel_yaw_rad, effective_width) for each bone in PANEL_BOX layers.

    bone_items: list of (pose_bone, layer, chain_depth).
    Aligns each panel's local X axis tangentially toward its 2 closest neighbors
    in the same (layer, depth) ring so panels form a smooth skirt without sticking out.
    """
    result = {}
    buckets = {}

    for pb, layer, depth in bone_items:
        if layer.bone_shape != 'PANEL_BOX':
            continue
        if use_rest:
            m = arm_obj.matrix_world @ pb.bone.matrix_local
        else:
            m = arm_obj.matrix_world @ pb.matrix
        pos, rot, _ = m.decompose()
        rot.normalize()
        mid = pos + (rot @ Vector((0.0, float(pb.length) * 0.5, 0.0)))
        buckets.setdefault((layer.name, depth), []).append((pb, layer, mid, rot))

    for _, items in buckets.items():
        for pb, layer, mid, rot in items:
            max_d = max(0.15, float(layer.cloth_link_max_dist) * 1.4)
            neighbors = []
            for pb_n, _, mid_n, _ in items:
                if pb_n == pb:
                    continue
                d = (mid_n - mid).length
                if 0.005 < d <= max_d:
                    neighbors.append((d, mid_n))
            neighbors.sort(key=lambda x: x[0])

            yaw = 0.0
            eff_width = float(layer.panel_width)

            if len(neighbors) >= 2:
                # Secant between left and right ring neighbors = exact skirt tangent
                tangent_w = neighbors[1][1] - neighbors[0][1]
                avg_d = 0.5 * (neighbors[0][0] + neighbors[1][0])
                eff_width = min(eff_width, max(0.015, avg_d * 0.88))
            elif len(neighbors) == 1:
                tangent_w = neighbors[0][1] - mid
                eff_width = min(eff_width, max(0.015, neighbors[0][0] * 0.88))
            else:
                tangent_w = Vector((0.0, 0.0, 0.0))

            if tangent_w.length_squared > 1e-8:
                local_t = rot.inverted() @ tangent_w
                # Right-handed rotation around +Y maps (1,0,0) -> (cos(yaw), 0, -sin(yaw))
                if (local_t.x * local_t.x + local_t.z * local_t.z) > 1e-8:
                    yaw = math.atan2(-local_t.z, local_t.x)

            result[pb.name] = (yaw, eff_width)

    return result


_BODY_COLLIDER_KEYWORDS = (
    "thigh", "upperleg", "upleg",
    "shin", "calf", "lowerleg",
    "pelvis", "hips",
    "spine", "torso",
    "upper_arm", "upperarm", "forearm",
    "head",
)
_BODY_SKIP_KEYWORDS = (
    "ik", "fk", "tweak", "pole", "ctrl", "control", "target",
    "mch", "org", "twist", "helper", "invis", "vis", "skirt", "hair", "breast",
)


def auto_detect_body_colliders(
    arm_obj,
    use_torso: bool = True,
    use_legs: bool = True,
    use_arms: bool = True,
    use_head: bool = True,
) -> List[str]:
    """Automatically find main body deform bones (preferring DEF-* for IK/FK rigs) and fit colliders to the real skin mesh.

    Returns list of collider bone names (safe against Blender CollectionProperty reallocation).
    """
    if not arm_obj or arm_obj.type != 'ARMATURE':
        return []

    allowed_groups = set()
    if use_torso:
        allowed_groups.add(1)
    if use_legs:
        allowed_groups.add(2)
    if use_arms:
        allowed_groups.add(3)
    if use_head:
        allowed_groups.add(4)
    if not allowed_groups:
        return []

    meshes = _get_skinned_meshes(arm_obj)
    has_def_bones = any(pb.name.startswith("DEF-") for pb in arm_obj.pose.bones)
    created_names: List[str] = []

    for pb in arm_obj.pose.bones:
        name = pb.name
        nl = name.lower()

        # In Rigify / Hoyoverse rigs, prefer DEF-* bones so colliders follow BOTH IK and FK!
        if has_def_bones and not name.startswith("DEF-"):
            continue
        if any(k in nl for k in _BODY_SKIP_KEYWORDS):
            continue
        if not any(k in nl for k in _BODY_COLLIDER_KEYWORDS):
            continue
        # Skip tiny bones (< 4cm) and lowest pelvis/root spine bone that sits inside skirt roots
        if pb.length < 0.04:
            continue
        if nl in ("def-spine", "spine", "hips", "pelvis"):
            continue
        if infer_collider_group_for_bone(pb) not in allowed_groups:
            continue

        add_bone_collider(arm_obj, pb, meshes=meshes, update_existing=True)
        created_names.append(pb.name)

    # Rest-Pose Non-Overlap Auto-Shrink:
    # Only check physics bones whose layer actually collides with this collider's region group!
    layer_map = {l.name: l for l in arm_obj.data.yume_layers}
    active_tail_pts = []
    for pb in arm_obj.pose.bones:
        if not pb.yume_enabled:
            continue
        layer = layer_map.get(pb.yume_layer)
        if not (layer and layer.enabled and layer.use_collisions):
            continue
        m = arm_obj.matrix_world @ pb.bone.matrix_local
        tail = m @ Vector((0.0, max(0.01, float(pb.length)), 0.0))
        r_bone = max(0.006, float(pb.length) * float(layer.radius_factor))
        lmask = 0
        if getattr(layer, "collide_torso", True):
            lmask |= (1 << 0)
        if getattr(layer, "collide_legs", True):
            lmask |= (1 << 1)
        if getattr(layer, "collide_arms", True):
            lmask |= (1 << 2)
        if getattr(layer, "collide_head", True):
            lmask |= (1 << 3)
        active_tail_pts.append((tail, r_bone, lmask))

    if active_tail_pts:
        for c in arm_obj.data.yume_colliders:
            if c.bone_name not in created_names or c.shape_type == 'BOX':
                continue
            c_bit = 1 << max(0, min(15, int(c.collision_group) - 1))
            nl = c.bone_name.lower()
            # Keep thighs firm so skirts never let knees/thighs poke through when legs raise
            if any(k in nl for k in ("thigh", "upperleg", "upleg")):
                min_r = 0.062 if c.bone_name.endswith(".001") else 0.068
            else:
                min_r = 0.022
            cpos, crot = compute_bone_collider_world_transform(arm_obj, c)
            axis_y = crot @ Vector((0.0, 1.0, 0.0))
            hh = max(0.001, float(c.length) * 0.5)
            p0 = cpos - axis_y * hh
            p1 = cpos + axis_y * hh
            seg = p1 - p0
            seg_sq = seg.length_squared

            max_allowed = float(c.radius)
            for pt, r_bone, lmask in active_tail_pts:
                if not (lmask & c_bit):
                    continue
                if c.shape_type == 'SPHERE':
                    d = (pt - cpos).length
                else:
                    t = max(0.0, min(1.0, (pt - p0).dot(seg) / seg_sq)) if seg_sq > 1e-8 else 0.5
                    d = (pt - (p0 + seg * t)).length
                if d < max_allowed + r_bone:
                    safe_r = d - r_bone - 0.002
                    if safe_r < max_allowed:
                        max_allowed = max(min_r, safe_r)
            c.radius = max(min_r, max_allowed)

    return created_names


_IGNORE_FIT_MESH_KEYWORDS = ("hair", "weapon", "shadow", "outline", "mask", "pingmu", "effect", "fx")


def _get_skinned_meshes(arm_obj) -> List[object]:
    meshes = []
    for obj in bpy.context.scene.objects:
        if obj.type != 'MESH':
            continue
        nl = obj.name.lower()
        if any(k in nl for k in _IGNORE_FIT_MESH_KEYWORDS):
            continue
        for mod in obj.modifiers:
            if mod.type == 'ARMATURE' and mod.object == arm_obj:
                meshes.append(obj)
                break
    return meshes


def _fit_collider_to_skinned_mesh(arm_obj, pb, meshes: List[object]) -> Tuple[float, float, Vector]:
    """Measure real skinned mesh vertices around bone `pb` to compute fitted (radius, length, local_offset).

    Returns (0.0, 0.0, zero) if not enough matching skin vertices exist.
    """
    if not meshes:
        return 0.0, 0.0, Vector((0.0, 0.0, 0.0))

    # First look for vertices weighted directly to this bone (or its twist/skn children).
    # Only fall back to pb.parent.name on .001 split bones when pb.name has no own vertices!
    own_vg_names = {pb.name}
    for ch in pb.children:
        if len(ch.children) == 0 or "twist" in ch.name.lower() or "skn" in ch.name.lower():
            own_vg_names.add(ch.name)

    bone_mat = arm_obj.matrix_world @ pb.bone.matrix_local
    b_pos, b_rot, _ = bone_mat.decompose()
    b_rot.normalize()
    inv_rot = b_rot.inverted()
    length = max(0.02, float(pb.length))

    def _collect_local_pts(vg_names, y_lo_fac, y_hi_fac):
        pts: List[Vector] = []
        for mo in meshes:
            vg_indices = {mo.vertex_groups[n].index for n in vg_names if n in mo.vertex_groups}
            if not vg_indices:
                continue
            mw = mo.matrix_world
            for v in mo.data.vertices:
                w_sum = 0.0
                for g in v.groups:
                    if g.group in vg_indices:
                        w_sum += g.weight
                if w_sum < 0.35:
                    continue
                wp = mw @ v.co
                lp = inv_rot @ (wp - b_pos)
                if y_lo_fac * length <= lp.y <= y_hi_fac * length:
                    r_xz = math.hypot(lp.x, lp.z)
                    if r_xz < max(0.18, length * 1.2):
                        pts.append(lp)
        return pts

    used_parent_fallback = False
    local_pts = _collect_local_pts(own_vg_names, -0.15, 1.15)
    if len(local_pts) < 12 and pb.name.endswith(".001") and pb.parent is not None:
        # Split deform bone (e.g. Firefly DEF-thigh.L.001) shares its parent's vertex group:
        # sample parent vertices across the limb to get accurate radius, without collapsing length!
        used_parent_fallback = True
        local_pts = _collect_local_pts({pb.parent.name}, -1.10, 1.15)

    if len(local_pts) < 12:
        return 0.0, 0.0, Vector((0.0, 0.0, 0.0))

    xs = sorted(p.x for p in local_pts)
    zs = sorted(p.z for p in local_pts)
    ys = sorted(p.y for p in local_pts)

    # Special snug sphere fit for Head (never protrudes past nose or below chin!)
    if _is_head_bone(pb):
        x_lo, x_hi = xs[int(len(xs) * 0.05)], xs[int(len(xs) * 0.95)]
        y_lo, y_hi = ys[int(len(ys) * 0.12)], ys[int(len(ys) * 0.92)]
        z_lo, z_hi = zs[int(len(zs) * 0.08)], zs[int(len(zs) * 0.88)]
        cx_h = 0.5 * (x_lo + x_hi)
        cy_h = 0.5 * (y_lo + y_hi) - (length * 0.5)
        cz_h = 0.5 * (z_lo + z_hi)
        half_x = 0.5 * (x_hi - x_lo)
        half_y = 0.5 * (y_hi - y_lo)
        half_z = 0.5 * (z_hi - z_lo)
        # Keep sphere snug inside cheek/forehead contour so bangs glide near face without floating past nose
        head_r = max(0.045, min(0.095, min(half_x, half_y, max(half_z, half_x * 0.85)) * 0.96))
        return head_r, length, Vector((cx_h, cy_h, cz_h))

    # Compute median X/Z center offset of the actual flesh around the bone
    cx = xs[len(xs) // 2]
    cz = zs[len(zs) // 2]
    # Keep anatomical centerline close to the deform bone (prevents loose coat/sleeve verts pulling collider off-axis)
    cx = max(-0.015, min(0.015, cx))
    cz = max(-0.015, min(0.015, cz))

    # Measure radial distances from shifted bone centerline (cx, *, cz)
    # Thighs use p82 so the capsule covers the real outer skin of the leg and prevents skirt poke-through;
    # arms/torso use p58 to ignore loose coats/sleeves.
    nl = pb.name.lower()
    is_thigh = any(k in nl for k in ("thigh", "upperleg", "upleg"))
    is_limb = is_thigh or any(k in nl for k in ("shin", "calf", "lowerleg", "arm", "forearm"))
    radii = sorted(math.hypot(p.x - cx, p.z - cz) for p in local_pts)
    pct = 0.82 if is_thigh else 0.58
    measured_r = radii[min(len(radii) - 1, int(len(radii) * pct))]

    if used_parent_fallback:
        # Keep full centered capsule along the .001 split segment (e.g. lower thigh to knee)
        eff_len = max(0.04, length * 0.85)
        cy = 0.0
    else:
        y_min = max(0.0, ys[int(len(ys) * 0.08)])
        y_max = min(length, ys[min(len(ys) - 1, int(len(ys) * 0.94))])

        # For upper thigh bones, trim the top 25% near the hip/groin so it never pushes waist skirt roots at rest
        if is_thigh and not pb.name.endswith(".001"):
            y_min = max(y_min, length * 0.28)

        eff_len = max(0.03, (y_max - y_min) * 0.90)
        cy = 0.5 * (y_min + y_max) - (length * 0.5)

        if is_limb:
            eff_len = max(eff_len, length * 0.62)
            cy = max(-length * 0.24, min(length * 0.24, cy))

    # Cap max radii per body region so loose garments never inflate body capsules
    if any(k in nl for k in ("arm", "forearm")):
        max_r = 0.042
    elif any(k in nl for k in ("shin", "calf")):
        max_r = 0.056
    elif is_thigh:
        max_r = 0.068 if pb.name.endswith(".001") else 0.078
    else:
        max_r = 0.082

    fitted_r = max(0.022, min(max_r, measured_r))
    return fitted_r, eff_len, Vector((cx, cy, cz))


def add_bone_collider(arm_obj, pb, meshes: List[object] = None, update_existing: bool = False) -> object:
    """Add or update bone collider for pose bone pb, auto-fitting to real skinned mesh vertices."""
    arm_data = arm_obj.data
    existing = None
    for item in arm_data.yume_colliders:
        if item.bone_name == pb.name:
            existing = item
            break

    if existing is not None and not update_existing:
        return existing

    if meshes is None:
        meshes = _get_skinned_meshes(arm_obj)

    shape_type, radius, length = infer_collider_params_for_bone(pb)
    offset = Vector((0.0, 0.0, 0.0))

    fit_r, fit_len, fit_off = _fit_collider_to_skinned_mesh(arm_obj, pb, meshes)
    if fit_r > 0.0:
        radius = fit_r
        if shape_type == 'CAPSULE':
            length = max(0.03, fit_len)
        offset = fit_off

    item = existing if existing is not None else arm_data.yume_colliders.add()
    item.name = pb.name
    item.bone_name = pb.name
    item.shape_type = shape_type
    item.radius = radius
    item.length = length
    item.offset = (offset.x, offset.y, offset.z)
    item.box_extents = (radius, max(0.02, length * 0.5), radius)
    item.collision_group = infer_collider_group_for_bone(pb)
    item.enabled = True
    arm_data.yume_collider_index = len(arm_data.yume_colliders) - 1
    return item


def compute_bone_collider_world_transform(arm_obj, item, depsgraph=None) -> Tuple[Vector, Quaternion]:
    """Compute world center position and rotation quaternion of a bone collider."""
    src_arm = arm_obj.evaluated_get(depsgraph) if depsgraph is not None else arm_obj
    pb = src_arm.pose.bones.get(item.bone_name)
    if pb is None:
        return Vector((0.0, 0.0, 0.0)), Quaternion((1.0, 0.0, 0.0, 0.0))

    bone_mat = src_arm.matrix_world @ pb.matrix
    bone_pos, bone_rot, _ = bone_mat.decompose()

    # Center collider at bone midpoint along local +Y, plus user local offset
    local_center = Vector((item.offset[0], pb.length * 0.5 + item.offset[1], item.offset[2]))
    world_pos = bone_pos + (bone_rot @ local_center)

    rot_off = Euler(item.rotation_offset, 'XYZ').to_quaternion()
    world_rot = (bone_rot @ rot_off).normalized()
    return world_pos, world_rot


def mirror_name(name: str) -> str:
    pairs = (
        (".L", ".R"), (".R", ".L"),
        ("_L", "_R"), ("_R", "_L"),
        (".l", ".r"), (".r", ".l"),
        ("_l", "_r"), ("_r", "_l"),
        ("Left", "Right"), ("Right", "Left"),
    )
    for a, b in pairs:
        if name.endswith(a):
            return name[:-len(a)] + b
        if a in name and a in ("Left", "Right"):
            return name.replace(a, b, 1)
    return ""


def mirror_bone_colliders(arm_obj) -> int:
    """Create mirrored copies of bone colliders for opposite side bones."""
    arm_data = arm_obj.data
    existing = {c.bone_name for c in arm_data.yume_colliders}
    created = 0
    snapshot = list(arm_data.yume_colliders)

    for src in snapshot:
        m_name = mirror_name(src.bone_name)
        if not m_name or m_name in existing:
            continue
        if m_name not in arm_obj.pose.bones:
            continue
        dst = arm_data.yume_colliders.add()
        dst.name = m_name
        dst.bone_name = m_name
        dst.enabled = src.enabled
        dst.shape_type = src.shape_type
        dst.radius = src.radius
        dst.length = src.length
        dst.box_extents = tuple(src.box_extents)
        dst.offset = (-src.offset[0], src.offset[1], src.offset[2])
        dst.rotation_offset = (src.rotation_offset[0], -src.rotation_offset[1], -src.rotation_offset[2])
        dst.friction = src.friction
        dst.restitution = src.restitution
        dst.collision_group = src.collision_group
        existing.add(m_name)
        created += 1

    return created


def extract_mesh_triangles_world(obj, depsgraph) -> Tuple[List[float], List[int]]:
    """Extract world-space flat vertex xyz list and triangle index list from a mesh object."""
    ob_eval = obj.evaluated_get(depsgraph)
    mesh = ob_eval.to_mesh()
    if mesh is None:
        return [], []
    try:
        mesh.calc_loop_triangles()
        mw = ob_eval.matrix_world
        verts: List[float] = []
        for v in mesh.vertices:
            co = mw @ v.co
            verts.extend((float(co.x), float(co.y), float(co.z)))

        indices: List[int] = []
        for tri in mesh.loop_triangles:
            indices.extend((int(tri.vertices[0]), int(tri.vertices[1]), int(tri.vertices[2])))
        return verts, indices
    finally:
        ob_eval.to_mesh_clear()


def extract_mesh_vertices_local(obj, depsgraph) -> List[float]:
    """Extract local-space vertices (with scale baked) for a kinematic convex hull."""
    ob_eval = obj.evaluated_get(depsgraph)
    mesh = ob_eval.to_mesh()
    if mesh is None:
        return []
    try:
        _, _, scale = ob_eval.matrix_world.decompose()
        verts: List[float] = []
        for v in mesh.vertices:
            verts.extend((float(v.co.x * scale.x), float(v.co.y * scale.y), float(v.co.z * scale.z)))
        return verts
    finally:
        ob_eval.to_mesh_clear()


def upload_scene_colliders_to_world(lib, world_ptr, scene, depsgraph) -> List[Tuple[int, str]]:
    """Upload static meshes and kinematic convex hulls to Jolt. Returns list of (handle, obj_name) for kinematic ones."""
    lib.yume_world_clear_scene_colliders(world_ptr)
    kinematic_handles: List[Tuple[int, str]] = []
    settings = scene.yume_settings

    for item in settings.scene_colliders:
        try:
            obj = item.obj
            if not item.enabled or obj is None or obj.type != 'MESH':
                continue
            obj_name = obj.name
        except ReferenceError:
            continue
        group_bit = 1 << max(0, min(15, item.collision_group - 1))

        if item.mode == 'STATIC_MESH':
            verts, indices = extract_mesh_triangles_world(obj, depsgraph)
            if len(verts) >= 9 and len(indices) >= 3:
                v_arr = (ctypes.c_float * len(verts))(*verts)
                i_arr = (ctypes.c_uint32 * len(indices))(*indices)
                lib.yume_world_add_static_mesh(
                    world_ptr, v_arr, len(verts) // 3, i_arr, len(indices),
                    float(item.friction), float(item.restitution), int(group_bit),
                )
        else:
            verts = extract_mesh_vertices_local(obj, depsgraph)
            if len(verts) >= 12:
                v_arr = (ctypes.c_float * len(verts))(*verts)
                pos, rot, _ = obj.evaluated_get(depsgraph).matrix_world.decompose()
                tf = bridge.YumeTransform()
                tf.pos[0], tf.pos[1], tf.pos[2] = pos.x, pos.y, pos.z
                tf.rot[0], tf.rot[1], tf.rot[2], tf.rot[3] = rot.x, rot.y, rot.z, rot.w
                handle = lib.yume_world_add_kinematic_convex(
                    world_ptr, v_arr, len(verts) // 3, ctypes.byref(tf),
                    float(item.friction), float(item.restitution), int(group_bit),
                )
                if handle >= 0:
                    kinematic_handles.append((handle, obj_name))

    return kinematic_handles
