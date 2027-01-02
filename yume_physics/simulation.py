import ctypes
import math
import time
import zlib
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import bpy
from mathutils import Matrix, Quaternion, Vector

from . import bridge, colliders


@dataclass
class ArmatureSimState:
    arm_name: str
    world_ptr: Optional[int] = None
    dirty: bool = True
    bone_names: List[str] = field(default_factory=list)
    bone_parent_ids: List[int] = field(default_factory=list)
    bone_motion_modes: List[int] = field(default_factory=list)
    bone_use_anim: List[bool] = field(default_factory=list)
    bone_rest_local_pos: List[Vector] = field(default_factory=list)
    bone_rest_local_rot: List[Quaternion] = field(default_factory=list)
    collider_indices: List[int] = field(default_factory=list)
    kinematic_scene_handles: List[Tuple[int, str]] = field(default_factory=list)
    scene_collider_sig: Tuple = ()
    # Cached ctypes buffers to avoid per-frame allocations
    kparent_buf: object = None
    target_local_buf: object = None
    collider_buf: object = None
    out_buf: object = None
    # Saved base local rotations & locations for clean reset in Real-time mode
    saved_base_rotations: Dict[str, Tuple[str, Tuple[float, ...]]] = field(default_factory=dict)
    saved_base_locations: Dict[str, Tuple[float, float, float]] = field(default_factory=dict)
    # Cached per-bone animation FCurves for non-destructive Follow Animation
    anim_cache_key: Optional[Tuple] = None
    anim_fcurves: Dict[str, Dict[str, Dict[int, object]]] = field(default_factory=dict)
    # World-inertia virtual frame tracking & teleport guard
    last_arm_pos: Optional[Vector] = None
    sim_origin_offset: Vector = field(default_factory=lambda: Vector((0.0, 0.0, 0.0)))


def sample_blender_wind_fields(scene, depsgraph, target_pos: Vector) -> Tuple[Vector, float, int]:
    """Sum all visible Blender Force Fields (WIND, TURBULENCE, VORTEX, FORCE) at target_pos.

    Returns (total_force_vector, total_turbulence, active_field_count).
    """
    s = scene.yume_settings
    if not s.use_blender_wind or s.blender_wind_scale <= 1e-5:
        return Vector((0.0, 0.0, 0.0)), 0.0, 0

    total_vec = Vector((0.0, 0.0, 0.0))
    total_turb = 0.0
    count = 0
    scale = float(s.blender_wind_scale)
    supported_types = ('WIND', 'TURBULENCE', 'VORTEX', 'FORCE')

    for obj in scene.objects:
        field = getattr(obj, "field", None)
        if field is None or field.type not in supported_types:
            continue
        if obj.hide_viewport:
            continue

        eval_obj = obj.evaluated_get(depsgraph) if depsgraph is not None else obj
        ef = getattr(eval_obj, "field", field)
        strength = float(ef.strength) * scale
        if abs(strength) < 1e-5:
            continue

        mw = eval_obj.matrix_world
        delta = target_pos - mw.translation
        dist = delta.length

        # Respect optional max distance / power falloff
        attenuation = 1.0
        if getattr(ef, "use_max_distance", False) and dist > float(ef.distance_max):
            continue
        falloff_pow = float(getattr(ef, "falloff_power", 0.0))
        if falloff_pow > 1e-4:
            d_min = float(ef.distance_min) if getattr(ef, "use_min_distance", False) else 0.0
            eff_d = max(0.0, dist - d_min)
            attenuation = 1.0 / (1.0 + (eff_d ** falloff_pow))

        ftype = ef.type
        if ftype == 'WIND':
            # Blender Wind Force Field blows along local +Z
            wdir = (mw.to_3x3() @ Vector((0.0, 0.0, 1.0)))
            if wdir.length_squared < 1e-8:
                continue
            wdir.normalize()
            total_vec += wdir * (strength * attenuation)
            noise = float(getattr(ef, "noise", 0.0))
            if noise > 1e-4:
                total_turb += abs(strength) * noise * 0.35 * attenuation

        elif ftype == 'TURBULENCE':
            total_turb += abs(strength) * attenuation

        elif ftype == 'VORTEX':
            axis = (mw.to_3x3() @ Vector((0.0, 0.0, 1.0)))
            if axis.length_squared < 1e-8:
                continue
            axis.normalize()
            tangent = axis.cross(delta)
            if tangent.length_squared < 1e-6:
                # Character stands right on vortex center: swirl sideways + add turbulence
                tangent = axis.cross(Vector((1.0, 0.0, 0.0)))
                if tangent.length_squared < 1e-6:
                    tangent = axis.cross(Vector((0.0, 1.0, 0.0)))
            tangent.normalize()
            total_vec += tangent * (strength * attenuation)
            total_turb += abs(strength) * 0.35 * attenuation

        elif ftype == 'FORCE':
            # Radial push (>0 explosion) or pull (<0 magnet)
            rdir = delta.normalized() if dist > 1e-5 else Vector((0.0, 0.0, 1.0))
            total_vec += rdir * (strength * attenuation)

        count += 1

    return total_vec, total_turb, count


def get_effective_wind_direction(scene) -> Vector:
    """Return normalized world wind direction from Wind Arrow Object (if set) or Yaw/Pitch sliders."""
    s = scene.yume_settings
    try:
        wobj = s.wind_object
        if wobj is not None and wobj.name in bpy.data.objects:
            # SINGLE_ARROW empty points along local +Z
            d = (wobj.matrix_world.to_3x3() @ Vector((0.0, 0.0, 1.0)))
            if d.length_squared > 1e-8:
                return d.normalized()
    except ReferenceError:
        pass
    yaw = math.radians(float(s.wind_yaw))
    pitch = math.radians(float(s.wind_pitch))
    cp = math.cos(pitch)
    d = Vector((cp * math.cos(yaw), cp * math.sin(yaw), math.sin(pitch)))
    return d.normalized() if d.length_squared > 1e-8 else Vector((1.0, 0.0, 0.0))


def get_effective_sway_direction(scene) -> Vector:
    """Map Blender's DIRECTION sphere (X=right, Y=up, Z=toward-screen) to intuitive 3D world space:
    white spot facing screen (0,0,+1) -> Front/Back (0,-1,0), Left/Right -> +-X, Up/Down -> +-Z."""
    s = scene.yume_settings
    ax = Vector(s.wave_axis)
    w = Vector((ax.x, -ax.z, ax.y))
    if w.length_squared < 1e-6:
        return Vector((1.0, 0.0, 0.0))
    return w.normalized()


class SimulationManager:
    def __init__(self):
        self.states: Dict[str, ArmatureSimState] = {}
        self.realtime_active: bool = False
        self.realtime_paused: bool = False
        self.realtime_start_time: float = 0.0
        self.realtime_elapsed: float = 0.0
        self.last_realtime_tick: float = 0.0
        self.last_frame: Optional[int] = None
        self._is_stepping: bool = False
        self.is_rendering: bool = False

    def mark_all_dirty(self) -> None:
        for st in self.states.values():
            st.dirty = True

    def clear_all(self) -> None:
        lib = bridge.load_library()
        for st in self.states.values():
            if lib is not None and st.world_ptr:
                lib.yume_world_destroy(st.world_ptr)
            st.world_ptr = None
        self.states.clear()
        self.last_frame = None
        self.realtime_active = False
        self.realtime_paused = False
        self.realtime_elapsed = 0.0

    def _get_or_create_state(self, arm_obj) -> ArmatureSimState:
        st = self.states.get(arm_obj.name)
        if st is None:
            st = ArmatureSimState(arm_name=arm_obj.name)
            self.states[arm_obj.name] = st
        return st

    def _find_layer(self, arm_obj, layer_name: str):
        for layer in arm_obj.data.yume_layers:
            if layer.name == layer_name:
                return layer
        return None

    def _collect_ordered_bones(self, arm_obj) -> List[Tuple[object, object, int, int]]:
        """Return topological list of (pose_bone, layer, parent_index_in_list, chain_depth)."""
        active_map = {}
        for pb in arm_obj.pose.bones:
            if not pb.yume_enabled:
                continue
            layer = self._find_layer(arm_obj, pb.yume_layer)
            if layer is None or not layer.enabled:
                continue
            if not (layer.use_physics or layer.use_flow):
                continue
            active_map[pb.name] = (pb, layer)

        if not active_map:
            return []

        # Topological sort: parents before children
        ordered_names: List[str] = []
        visited = set()

        def visit(name: str):
            if name in visited:
                return
            pb, _ = active_map[name]
            if pb.parent and pb.parent.name in active_map:
                visit(pb.parent.name)
            visited.add(name)
            ordered_names.append(name)

        for name in active_map:
            visit(name)

        name_to_idx = {n: i for i, n in enumerate(ordered_names)}
        result = []
        depths: Dict[int, int] = {}

        for i, name in enumerate(ordered_names):
            pb, layer = active_map[name]
            if pb.parent and pb.parent.name in name_to_idx:
                p_idx = name_to_idx[pb.parent.name]
                depth = depths[p_idx] + 1
            else:
                p_idx = -1
                depth = 0
            depths[i] = depth
            result.append((pb, layer, p_idx, depth))

        return result

    def _fill_transform(self, tf: bridge.YumeTransform, pos: Vector, rot: Quaternion) -> None:
        tf.pos[0], tf.pos[1], tf.pos[2] = float(pos.x), float(pos.y), float(pos.z)
        tf.rot[0], tf.rot[1], tf.rot[2], tf.rot[3] = float(rot.x), float(rot.y), float(rot.z), float(rot.w)

    def _bone_rest_world_pose(self, arm_obj, pb) -> Tuple[Vector, Quaternion]:
        m = arm_obj.matrix_world @ pb.bone.matrix_local
        pos, rot, _ = m.decompose()
        return pos, rot.normalized()

    def _parent_rest_world_pose(self, arm_obj, pb) -> Tuple[Vector, Quaternion]:
        if pb.parent is not None:
            m = arm_obj.matrix_world @ pb.parent.bone.matrix_local
        else:
            m = arm_obj.matrix_world
        pos, rot, _ = m.decompose()
        return pos, rot.normalized()

    def _bone_world_pose(self, arm_obj, pb, depsgraph=None) -> Tuple[Vector, Quaternion]:
        src_arm = arm_obj.evaluated_get(depsgraph) if depsgraph is not None else arm_obj
        eval_pb = src_arm.pose.bones.get(pb.name) if src_arm is not arm_obj else pb
        m = src_arm.matrix_world @ (eval_pb.matrix if eval_pb is not None else pb.matrix)
        pos, rot, _ = m.decompose()
        return pos, rot.normalized()

    def _parent_world_pose(self, arm_obj, pb, depsgraph=None) -> Tuple[Vector, Quaternion]:
        src_arm = arm_obj.evaluated_get(depsgraph) if depsgraph is not None else arm_obj
        if pb.parent is not None:
            eval_parent = src_arm.pose.bones.get(pb.parent.name)
            m = src_arm.matrix_world @ (eval_parent.matrix if eval_parent else pb.parent.matrix)
        else:
            m = src_arm.matrix_world
        pos, rot, _ = m.decompose()
        return pos, rot.normalized()

    def _sync_environment(self, lib, world_ptr, scene, depsgraph=None, arm_obj=None) -> None:
        s = scene.yume_settings
        lib.yume_world_set_gravity(world_ptr, float(s.gravity[0]), float(s.gravity[1]), float(s.gravity[2]))

        total_vec = Vector((0.0, 0.0, 0.0))
        total_turb = 0.0
        any_wind = False

        any_layer_wind = (
            arm_obj is not None
            and arm_obj.type == 'ARMATURE'
            and any(l.enabled and getattr(l, "use_wind", False) for l in arm_obj.data.yume_layers)
        )
        wind_active = bool(s.wind_enabled or any_layer_wind)

        if wind_active and s.wind_mode in ('DIRECTIONAL', 'BOTH'):
            wdir = get_effective_wind_direction(scene)
            total_vec += wdir * float(s.wind_strength)
            total_turb += float(s.wind_turbulence)
            any_wind = True

        if wind_active and s.use_blender_wind:
            target_pos = arm_obj.matrix_world.translation if arm_obj is not None else Vector((0.0, 0.0, 0.0))
            bf_vec, bf_turb, bf_count = sample_blender_wind_fields(scene, depsgraph, target_pos)
            if bf_count > 0:
                total_vec += bf_vec
                total_turb += bf_turb
                any_wind = True

        wind = bridge.YumeWindParams()
        wind.enabled = 1 if any_wind else 0
        mag = total_vec.length
        if mag > 1e-5:
            ndir = total_vec / mag
            wind.direction[0], wind.direction[1], wind.direction[2] = float(ndir.x), float(ndir.y), float(ndir.z)
            wind.strength = float(mag)
        else:
            wind.direction[0], wind.direction[1], wind.direction[2] = 1.0, 0.0, 0.0
            wind.strength = 0.0
        wind.turbulence = float(total_turb)
        wind.noise_scale = float(s.wind_noise_scale)
        wind.noise_speed = float(s.wind_noise_speed)
        wind.seed = int(s.wind_seed)
        lib.yume_world_set_wind(world_ptr, ctypes.byref(wind))

        floor_p = bridge.YumeFloorParams()
        floor_p.enabled = 1 if s.floor_enabled else 0
        floor_p.z_height = float(s.floor_z)
        floor_p.friction = float(s.floor_friction)
        floor_p.restitution = float(s.floor_restitution)
        floor_p.collision_layer = 0xFFFF
        lib.yume_world_set_floor(world_ptr, ctypes.byref(floor_p))

    def _rebuild_armature(self, lib, scene, depsgraph, arm_obj, st: ArmatureSimState) -> bool:
        ordered = self._collect_ordered_bones(arm_obj)
        if not ordered:
            st.bone_names.clear()
            st.dirty = False
            return False

        if not st.world_ptr:
            st.world_ptr = lib.yume_world_create()
            if not st.world_ptr:
                return False

        # Non-destructively mute conflicting rig auto-skirt TRANSFORM constraints on active physics bones
        # (restored automatically on Remove Selected / Clear Rig / Remove Layer!)
        sync_conflicting_constraints(arm_obj)

        self._sync_environment(lib, st.world_ptr, scene, depsgraph, arm_obj)
        st.kinematic_scene_handles = colliders.upload_scene_colliders_to_world(
            lib, st.world_ptr, scene, depsgraph
        )
        st.scene_collider_sig = self._compute_scene_collider_sig(scene, depsgraph)

        bone_count = len(ordered)
        bone_descs = (bridge.YumeBoneDesc * bone_count)()
        rest_tfs = (bridge.YumeTransform * bone_count)()
        kparent_rest = (bridge.YumeTransform * bone_count)()

        st.bone_names = []
        st.bone_parent_ids = []
        st.bone_motion_modes = []
        st.bone_use_anim = []
        st.bone_rest_local_pos = []
        st.bone_rest_local_rot = []
        st.anim_cache_key = None

        # Precompute rest world poses and outward vectors for cloth/skirt rings
        rest_world_poses: List[Tuple[Vector, Quaternion]] = []
        kparent_world_poses: List[Tuple[Vector, Quaternion]] = []
        root_indices: List[int] = []
        # Group cloth ring tails strictly by (layer.name, root_kinematic_parent_name, depth)
        # so chest ribbons NEVER contaminate the skirt ring centroid!
        ring_tail_buckets: Dict[Tuple[str, str, int], List[Tuple[int, Vector]]] = {}

        for i, (pb, layer, p_idx, depth) in enumerate(ordered):
            # Always use true rest pose (bone.matrix_local) so editing sliders mid-sim never bakes deformed poses as rest!
            b_pos, b_rot = self._bone_rest_world_pose(arm_obj, pb)
            p_pos, p_rot = self._parent_rest_world_pose(arm_obj, pb)
            rest_world_poses.append((b_pos, b_rot))
            kparent_world_poses.append((p_pos, p_rot))
            r_idx = root_indices[p_idx] if p_idx >= 0 else i
            root_indices.append(r_idx)

            if layer.bone_shape == 'PANEL_BOX' or layer.use_cloth_links:
                root_pb = ordered[r_idx][0]
                kparent_name = root_pb.parent.name if root_pb.parent else "__ROOT__"
                tail = b_pos + (b_rot @ Vector((0.0, max(0.01, float(pb.length)), 0.0)))
                ring_tail_buckets.setdefault((layer.name, kparent_name, depth), []).append((i, tail))

        # Compute centroid of each cloth ring level to obtain exact horizontal outward vector per panel
        ring_centroids: Dict[Tuple[str, str, int], Vector] = {}
        for key, items in ring_tail_buckets.items():
            if len(items) >= 3:
                c = Vector((0.0, 0.0, 0.0))
                for _, tp in items:
                    c += tp
                ring_centroids[key] = c / float(len(items))

        # Precompute chain max depth per root bone so Sway Delay & Falloff stay consistent
        # regardless of whether a hair strand has 2 bones or 8 bones!
        chain_max_depth: Dict[int, int] = {}
        for i, (_, _, _, depth) in enumerate(ordered):
            r_idx = root_indices[i]
            if depth > chain_max_depth.get(r_idx, 0):
                chain_max_depth[r_idx] = depth

        for i, (pb, layer, p_idx, depth) in enumerate(ordered):
            st.bone_names.append(pb.name)
            st.bone_parent_ids.append(p_idx)

            desc = bone_descs[i]
            desc.id = i
            desc.parent_id = p_idx
            desc.chain_depth = depth
            desc.length = max(0.01, float(pb.length))

            if pb.yume_radius_override > 1e-4:
                desc.radius = float(pb.yume_radius_override)
            else:
                desc.radius = max(0.006, float(pb.length) * float(layer.radius_factor))

            falloff_mul = float(layer.chain_falloff) ** depth
            desc.mass = float(layer.mass)
            desc.stiffness = max(0.0, min(1.0, float(layer.stiffness) * falloff_mul))
            desc.damping = float(layer.damping)
            desc.air_drag = float(layer.air_drag)
            desc.gravity_scale = float(layer.gravity_scale)
            desc.swing_limit_rad = math.radians(float(layer.swing_limit))
            desc.twist_limit_rad = math.radians(float(layer.twist_limit))
            desc.friction = float(layer.friction)
            desc.restitution = float(layer.restitution)

            group_bit = 1 << max(0, min(15, int(layer.collision_group) - 1))
            if layer.collision_mask_all:
                mask_bits = 0
                if getattr(layer, "collide_torso", True):
                    mask_bits |= (1 << 0)
                if getattr(layer, "collide_legs", True):
                    mask_bits |= (1 << 1)
                if getattr(layer, "collide_arms", True):
                    mask_bits |= (1 << 2)
                if getattr(layer, "collide_head", True):
                    mask_bits |= (1 << 3)
                if getattr(layer, "collide_scene", True):
                    mask_bits |= 0xFFF0  # Groups 5..16, Floor & Scene objects
            else:
                mask_bits = 1 << max(0, min(15, int(layer.collision_mask_group) - 1))
            desc.collision_layer = group_bit
            desc.collision_mask = mask_bits

            b_pos, b_rot = rest_world_poses[i]
            p_pos, p_rot = kparent_world_poses[i]

            s_env = scene.yume_settings
            layer_wind_on = bool(getattr(layer, "use_wind", False) or s_env.wind_enabled) and float(layer.wind_influence) > 1e-4
            scene_wave_on = bool(layer_wind_on and s_env.wind_mode in ('WAVE', 'BOTH'))

            desc.use_physics = 1 if layer.use_physics else 0
            desc.use_flow = 1 if (scene_wave_on or layer.use_flow) else 0
            desc.use_collisions = 1 if layer.use_collisions else 0
            desc.self_collision = 1 if layer.self_collision else 0

            if scene_wave_on:
                w_mul = min(2.0, float(layer.wind_influence))
                r_idx = root_indices[i]
                chain_spans = max(1, chain_max_depth.get(r_idx, 0))
                root_name = ordered[r_idx][0].name
                strand_frac = (zlib.crc32(root_name.encode("utf-8")) & 0xFFFFFFFF) / 4294967295.0
                strand_phase_deg = strand_frac * float(s_env.wave_spread)

                # Normalize delay & tip falloff across total chain length so 2-bone and 8-bone chains
                # produce the exact same crisp S-curve wave without canceling out or exploding!
                tip_ratio = max(0.2, float(s_env.wave_falloff))
                per_bone_falloff = tip_ratio ** (1.0 / float(chain_spans))
                root_amp_scale = 1.0 / max(1.0, math.sqrt(tip_ratio))

                desc.flow_amplitude = math.radians(float(s_env.wave_amplitude) * w_mul * root_amp_scale)
                desc.flow_frequency = float(s_env.wave_frequency)
                desc.flow_delay = math.radians(float(s_env.wave_delay)) / float(chain_spans)
                desc.flow_offset = math.radians(float(s_env.wave_offset) + float(layer.wind_phase) + strand_phase_deg)
                desc.flow_falloff = float(per_bone_falloff)
                desc.flow_speed = float(s_env.wave_speed)
                desc.flow_roll = math.radians(float(s_env.wave_roll) * w_mul)
                desc.flow_sub_amplitude = math.radians(float(s_env.wave_sub_amplitude) * w_mul)
                desc.flow_sub_frequency = float(s_env.wave_sub_frequency)
                desc.flow_sub_delay = math.radians(float(s_env.wave_sub_delay)) / float(chain_spans)
                # Convert world sway direction (matching the 3D double-headed arrow) into each bone's
                # exact local bend axis so all chains swing cleanly along the arrow regardless of bone roll!
                sway_w = get_effective_sway_direction(scene)
                sway_local = b_rot.inverted() @ sway_w
                bend_axis = Vector((0.0, 1.0, 0.0)).cross(sway_local)
                if bend_axis.length_squared < 1e-6:
                    bend_axis = Vector((1.0, 0.0, 0.0))
                else:
                    bend_axis.normalize()
                desc.flow_axis[0] = float(bend_axis.x)
                desc.flow_axis[1] = float(bend_axis.y)
                desc.flow_axis[2] = float(bend_axis.z)
            else:
                desc.flow_amplitude = math.radians(float(layer.flow_amplitude))
                desc.flow_frequency = float(layer.flow_frequency)
                desc.flow_delay = math.radians(float(layer.flow_delay))
                desc.flow_offset = math.radians(float(layer.flow_offset))
                desc.flow_falloff = float(layer.flow_falloff)
                desc.flow_speed = float(layer.flow_speed)
                desc.flow_roll = math.radians(float(layer.flow_roll))
                desc.flow_sub_amplitude = math.radians(float(layer.flow_sub_amplitude))
                desc.flow_sub_frequency = float(layer.flow_sub_frequency)
                desc.flow_sub_delay = math.radians(float(layer.flow_sub_delay))
                desc.flow_axis[0] = float(layer.flow_axis[0])
                desc.flow_axis[1] = float(layer.flow_axis[1])
                desc.flow_axis[2] = float(layer.flow_axis[2])

            desc.wind_influence = float(layer.wind_influence) if layer_wind_on else 0.0
            desc.wind_phase = math.radians(float(layer.wind_phase))

            desc.bone_shape_type = 1 if layer.bone_shape == 'PANEL_BOX' else 0
            mm_str = getattr(layer, "motion_mode", 'ROTATION')
            if mm_str == 'LOCATION':
                mm_id = bridge.YUME_MOTION_LOCATION
            elif mm_str == 'BOTH':
                mm_id = bridge.YUME_MOTION_BOTH
            else:
                mm_id = bridge.YUME_MOTION_ROTATION
            # Connected bones cannot translate independently — fall back cleanly to Rotation
            if pb.bone.use_connect and mm_id != bridge.YUME_MOTION_ROTATION:
                mm_id = bridge.YUME_MOTION_ROTATION
            desc.motion_mode = mm_id
            desc.translation_limit = float(getattr(layer, "translation_limit", 0.15))
            desc.panel_width = float(layer.panel_width)
            desc.panel_thickness = float(layer.panel_thickness)

            st.bone_motion_modes.append(mm_id)
            st.bone_use_anim.append(bool(getattr(layer, "use_animation", True)))
            # Precompute exact rest transform relative to parent in world units (matches C++ rest_local_pos/rot)
            if p_idx >= 0:
                ref_p_pos, ref_p_rot = rest_world_poses[p_idx]
            else:
                ref_p_pos, ref_p_rot = p_pos, p_rot
            inv_pr = ref_p_rot.inverted()
            st.bone_rest_local_pos.append(inv_pr @ (b_pos - ref_p_pos))
            st.bone_rest_local_rot.append((inv_pr @ b_rot).normalized())

            root_pb = ordered[root_indices[i]][0]
            kparent_name = root_pb.parent.name if root_pb.parent else "__ROOT__"
            centroid = ring_centroids.get((layer.name, kparent_name, depth))
            if centroid is not None:
                tail = b_pos + (b_rot @ Vector((0.0, max(0.01, float(pb.length)), 0.0)))
                out_w = tail - centroid
                out_w.z = 0.0  # Strictly horizontal outward radial direction!
                if out_w.length_squared > 1e-8:
                    out_w.normalize()
                    root_rot = kparent_world_poses[root_indices[i]][1]
                    out_local = (root_rot.inverted() @ out_w).normalized()
                    desc.has_outward = 1
                    desc.outward_local[0] = float(out_local.x)
                    desc.outward_local[1] = float(out_local.y)
                    desc.outward_local[2] = float(out_local.z)
                else:
                    desc.has_outward = 0
            else:
                desc.has_outward = 0

            self._fill_transform(rest_tfs[i], b_pos, b_rot)
            self._fill_transform(kparent_rest[i], p_pos, p_rot)

        # Build bone colliders
        col_items = [
            (idx, c) for idx, c in enumerate(arm_obj.data.yume_colliders)
            if c.enabled and c.bone_name in arm_obj.pose.bones
        ]
        col_count = len(col_items)
        st.collider_indices = [idx for idx, _ in col_items]

        col_descs = (bridge.YumeColliderDesc * max(1, col_count))()
        col_rest = (bridge.YumeTransform * max(1, col_count))()

        for ci, (_, c) in enumerate(col_items):
            cd = col_descs[ci]
            cd.id = ci
            if c.shape_type == 'SPHERE':
                cd.shape_type = bridge.YUME_SHAPE_SPHERE
            elif c.shape_type == 'BOX':
                cd.shape_type = bridge.YUME_SHAPE_BOX
            else:
                cd.shape_type = bridge.YUME_SHAPE_CAPSULE
            cd.radius = float(c.radius)
            cd.half_height = max(0.001, float(c.length) * 0.5)
            cd.half_extents[0] = float(c.box_extents[0])
            cd.half_extents[1] = float(c.box_extents[1])
            cd.half_extents[2] = float(c.box_extents[2])
            cd.friction = float(c.friction)
            cd.restitution = float(c.restitution)
            cd.collision_layer = 1 << max(0, min(15, int(c.collision_group) - 1))
            cd.enabled = 1

            c_pos, c_rot = colliders.compute_bone_collider_world_transform(arm_obj, c, depsgraph)
            self._fill_transform(col_rest[ci], c_pos, c_rot)

        rc = lib.yume_world_rebuild_rig(
            st.world_ptr,
            bone_descs, bone_count,
            rest_tfs, kparent_rest,
            col_descs if col_count > 0 else None, col_count,
            col_rest if col_count > 0 else None,
        )

        # Build automatic lateral cloth ring edges (collide against thighs!) + diagonal shear links
        lateral_links = []
        seen_pairs = set()
        # Map parent -> direct child in ordered list for diagonal shear links
        child_of: Dict[int, int] = {}
        for i, (_, _, p_idx, _) in enumerate(ordered):
            if p_idx >= 0 and p_idx not in child_of:
                child_of[p_idx] = i

        # Group bone indices by (layer.name, root_kinematic_parent_name, chain_depth) using tail positions
        # so sleeves/ribbons on different body parts NEVER link across to each other!
        buckets: Dict[Tuple[str, str, int], List[Tuple[int, Vector, object]]] = {}
        tail_positions: List[Vector] = []
        for i, (pb, layer, p_idx, depth) in enumerate(ordered):
            b_pos, b_rot = rest_world_poses[i]
            tail = b_pos + (b_rot @ Vector((0.0, max(0.01, float(pb.length)), 0.0)))
            tail_positions.append(tail)
            if not (layer.use_physics and (layer.use_cloth_links or layer.bone_shape == 'PANEL_BOX')):
                continue
            root_pb = ordered[root_indices[i]][0]
            kparent_name = root_pb.parent.name if root_pb.parent else "__ROOT__"
            buckets.setdefault((layer.name, kparent_name, depth), []).append((i, tail, layer))

        for _, items in buckets.items():
            if len(items) < 2:
                continue
            for idx_a, tail_a, layer in items:
                max_d = float(layer.cloth_link_max_dist)
                # Find 2 closest neighbors at the same chain depth (left & right in skirt ring)
                dists = []
                for idx_b, tail_b, _ in items:
                    if idx_a == idx_b:
                        continue
                    d = (tail_b - tail_a).length
                    if 0.005 < d <= max_d:
                        dists.append((d, idx_b))
                dists.sort(key=lambda x: x[0])
                for d, idx_b in dists[:2]:
                    pair = (min(idx_a, idx_b), max(idx_a, idx_b))
                    if pair in seen_pairs:
                        continue
                    seen_pairs.add(pair)

                    # Ring edge link: collides as a virtual cloth surface against body colliders!
                    ln = bridge.YumeLateralLink()
                    ln.bone_a = pair[0]
                    ln.bone_b = pair[1]
                    ln.rest_distance = float(d)
                    ln.min_factor = 0.60
                    ln.max_factor = 1.65
                    ln.stiffness = float(layer.cloth_link_stiffness)
                    ln.damping = 0.55
                    ln.is_cloth_edge = 1
                    lateral_links.append(ln)

                    # Diagonal shear links to children (prevents folding/zigzagging without stiffening fabric)
                    ca = child_of.get(pair[0])
                    cb = child_of.get(pair[1])
                    if ca is not None and cb is not None:
                        for da, db in ((pair[0], cb), (pair[1], ca)):
                            dpair = (min(da, db), max(da, db))
                            if dpair in seen_pairs:
                                continue
                            seen_pairs.add(dpair)
                            dd = (tail_positions[db] - tail_positions[da]).length
                            if dd > 0.005:
                                sl = bridge.YumeLateralLink()
                                sl.bone_a = dpair[0]
                                sl.bone_b = dpair[1]
                                sl.rest_distance = float(dd)
                                sl.min_factor = 0.58
                                sl.max_factor = 1.75
                                sl.stiffness = float(layer.cloth_link_stiffness) * 0.22
                                sl.damping = 0.55
                                sl.is_cloth_edge = 0
                                lateral_links.append(sl)

        if lateral_links:
            link_arr = (bridge.YumeLateralLink * len(lateral_links))(*lateral_links)
            lib.yume_world_set_lateral_links(st.world_ptr, link_arr, len(lateral_links))
        else:
            lib.yume_world_set_lateral_links(st.world_ptr, None, 0)

        st.kparent_buf = (bridge.YumeTransform * bone_count)()
        st.target_local_buf = (bridge.YumeTransform * bone_count)()
        st.collider_buf = (bridge.YumeTransform * max(1, col_count))()
        st.out_buf = (bridge.YumeTransform * bone_count)()
        st.dirty = False

        # Snap initial dynamic state cleanly to current evaluated pose (so raised legs start synced)
        self.reset_armature(scene, depsgraph, arm_obj, restore_pose=False)
        return rc == 0

    def save_base_pose(self, arm_obj, overwrite: bool = True) -> None:
        st = self._get_or_create_state(arm_obj)
        if overwrite:
            st.saved_base_rotations.clear()
            st.saved_base_locations.clear()
        for pb in arm_obj.pose.bones:
            if not pb.yume_enabled:
                continue
            if overwrite or pb.name not in st.saved_base_rotations:
                mode = pb.rotation_mode
                if mode == 'QUATERNION':
                    st.saved_base_rotations[pb.name] = (mode, tuple(pb.rotation_quaternion))
                elif mode == 'AXIS_ANGLE':
                    st.saved_base_rotations[pb.name] = (mode, tuple(pb.rotation_axis_angle))
                else:
                    st.saved_base_rotations[pb.name] = (mode, tuple(pb.rotation_euler))
            if overwrite or pb.name not in st.saved_base_locations:
                st.saved_base_locations[pb.name] = tuple(pb.location)

    def restore_base_pose(self, arm_obj, fallback_identity: bool = True) -> None:
        st = self.states.get(arm_obj.name)
        saved_rot = st.saved_base_rotations if st else {}
        saved_loc = st.saved_base_locations if st else {}
        for pb in arm_obj.pose.bones:
            if not pb.yume_enabled and pb.name not in saved_rot and pb.name not in saved_loc:
                continue
            if pb.name in saved_rot:
                mode, vals = saved_rot[pb.name]
                if mode == 'QUATERNION':
                    pb.rotation_quaternion = vals
                elif mode == 'AXIS_ANGLE':
                    pb.rotation_axis_angle = vals
                else:
                    pb.rotation_euler = vals
            elif fallback_identity:
                mode = pb.rotation_mode
                if mode == 'QUATERNION':
                    pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
                elif mode == 'AXIS_ANGLE':
                    pb.rotation_axis_angle = (0.0, 0.0, 1.0, 0.0)
                else:
                    pb.rotation_euler = (0.0, 0.0, 0.0)
            if pb.name in saved_loc:
                pb.location = saved_loc[pb.name]
            elif fallback_identity and not pb.bone.use_connect:
                layer = self._find_layer(arm_obj, pb.yume_layer)
                if layer is not None and getattr(layer, "motion_mode", 'ROTATION') != 'ROTATION':
                    pb.location = (0.0, 0.0, 0.0)
        arm_obj.update_tag(refresh={'DATA'})

    def reset_armature(self, scene, depsgraph, arm_obj, restore_pose: bool = True) -> None:
        if restore_pose:
            self.restore_base_pose(arm_obj, fallback_identity=True)
            # Flush Blender pose matrices BEFORE reading bone world poses into Jolt!
            if bpy.context.view_layer is not None:
                bpy.context.view_layer.update()
            depsgraph = bpy.context.evaluated_depsgraph_get()

        lib = bridge.load_library()
        st = self.states.get(arm_obj.name)
        if st is not None:
            st.sim_origin_offset = Vector((0.0, 0.0, 0.0))
            st.last_arm_pos = arm_obj.matrix_world.translation.copy()

        if lib is None or st is None or not st.world_ptr or not st.bone_names:
            return

        bone_count = len(st.bone_names)
        bone_tfs = (bridge.YumeTransform * bone_count)()
        for i, bname in enumerate(st.bone_names):
            pb = arm_obj.pose.bones.get(bname)
            if pb is None:
                continue
            b_pos, b_rot = self._bone_world_pose(arm_obj, pb, depsgraph)
            self._fill_transform(bone_tfs[i], b_pos, b_rot)
            p_pos, p_rot = self._parent_world_pose(arm_obj, pb, depsgraph)
            self._fill_transform(st.kparent_buf[i], p_pos, p_rot)

        col_count = len(st.collider_indices)
        for ci, idx in enumerate(st.collider_indices):
            c = arm_obj.data.yume_colliders[idx]
            c_pos, c_rot = colliders.compute_bone_collider_world_transform(arm_obj, c, depsgraph)
            self._fill_transform(st.collider_buf[ci], c_pos, c_rot)

        lib.yume_world_reset(
            st.world_ptr,
            bone_tfs,
            st.kparent_buf,
            st.collider_buf if col_count > 0 else None,
        )

    def _compute_scene_collider_sig(self, scene, depsgraph) -> Tuple:
        """Compact signature of scene colliders to detect live scale/static-move/delete changes."""
        sig = []
        s = getattr(scene, "yume_settings", None)
        if s is None:
            return ()
        for item in s.scene_colliders:
            try:
                obj = item.obj
                if not item.enabled or obj is None or obj.type != 'MESH' or obj.name not in scene.objects:
                    continue
                eval_obj = obj.evaluated_get(depsgraph) if depsgraph is not None else obj
                pos, rot, scl = eval_obj.matrix_world.decompose()
                scl_t = (round(scl.x, 4), round(scl.y, 4), round(scl.z, 4))
                if item.mode == 'STATIC_MESH':
                    pos_t = (round(pos.x, 4), round(pos.y, 4), round(pos.z, 4))
                    rot_t = (round(rot.w, 4), round(rot.x, 4), round(rot.y, 4), round(rot.z, 4))
                    sig.append((obj.name, item.mode, pos_t, rot_t, scl_t, round(item.friction, 3), int(item.collision_group)))
                else:
                    sig.append((obj.name, item.mode, scl_t, round(item.friction, 3), int(item.collision_group)))
            except ReferenceError:
                continue
        return tuple(sig)

    def _refresh_anim_cache(self, arm_obj, st: ArmatureSimState) -> None:
        ad = getattr(arm_obj, "animation_data", None)
        action = ad.action if ad is not None else None
        slot = getattr(ad, "action_slot", None) if ad is not None else None
        fcs = self._iter_action_fcurves(arm_obj, action) if action is not None else []
        cache_key = (
            action.name if action is not None else None,
            getattr(slot, "handle", None) if slot is not None else None,
            len(fcs),
        )
        if st.anim_cache_key == cache_key:
            return
        st.anim_cache_key = cache_key
        st.anim_fcurves.clear()
        if not fcs:
            return
        bone_set = set(st.bone_names)
        for fc in fcs:
            dp = fc.data_path
            if not dp.startswith('pose.bones["'):
                continue
            end_q = dp.find('"].')
            if end_q < 0:
                continue
            raw_name = dp[12:end_q].replace('\\"', '"').replace('\\\\', '\\')
            if raw_name not in bone_set:
                continue
            prop = dp[end_q + 3:]
            if prop in ("location", "rotation_quaternion", "rotation_euler", "rotation_axis_angle"):
                st.anim_fcurves.setdefault(raw_name, {}).setdefault(prop, {})[int(fc.array_index)] = fc

    def _sample_animated_base_pose(
        self, pb, st: ArmatureSimState, frame: float, use_anim: bool
    ) -> Tuple[Vector, Quaternion]:
        """Return (base_local_loc, base_local_quat) for pb without ever feeding back simulated pose."""
        saved_loc = st.saved_base_locations.get(pb.name)
        base_loc = Vector(saved_loc) if saved_loc is not None else Vector((0.0, 0.0, 0.0))

        saved_rot = st.saved_base_rotations.get(pb.name)
        if saved_rot is not None:
            smode, svals = saved_rot
            if smode == 'QUATERNION':
                base_q = Quaternion(svals).normalized()
            elif smode == 'AXIS_ANGLE':
                base_q = Quaternion(Vector((svals[1], svals[2], svals[3])), svals[0]).normalized()
            else:
                from mathutils import Euler
                base_q = Euler(svals, smode).to_quaternion().normalized()
        else:
            base_q = Quaternion((1.0, 0.0, 0.0, 0.0))

        if not use_anim:
            return base_loc, base_q

        curves = st.anim_fcurves.get(pb.name)
        if not curves:
            return base_loc, base_q

        loc_c = curves.get("location")
        if loc_c:
            lx = loc_c[0].evaluate(frame) if 0 in loc_c else base_loc.x
            ly = loc_c[1].evaluate(frame) if 1 in loc_c else base_loc.y
            lz = loc_c[2].evaluate(frame) if 2 in loc_c else base_loc.z
            base_loc = Vector((lx, ly, lz))

        mode = pb.rotation_mode
        if mode == 'QUATERNION':
            qc = curves.get("rotation_quaternion")
            if qc:
                qw = qc[0].evaluate(frame) if 0 in qc else base_q.w
                qx = qc[1].evaluate(frame) if 1 in qc else base_q.x
                qy = qc[2].evaluate(frame) if 2 in qc else base_q.y
                qz = qc[3].evaluate(frame) if 3 in qc else base_q.z
                q = Quaternion((qw, qx, qy, qz))
                if q.length_squared > 1e-8:
                    base_q = q.normalized()
        elif mode == 'AXIS_ANGLE':
            ac = curves.get("rotation_axis_angle")
            if ac:
                ang = ac[0].evaluate(frame) if 0 in ac else 0.0
                ax = ac[1].evaluate(frame) if 1 in ac else 0.0
                ay = ac[2].evaluate(frame) if 2 in ac else 1.0
                az = ac[3].evaluate(frame) if 3 in ac else 0.0
                axis = Vector((ax, ay, az))
                if axis.length_squared > 1e-8:
                    base_q = Quaternion(axis.normalized(), ang).normalized()
        else:
            ec = curves.get("rotation_euler")
            if ec:
                from mathutils import Euler
                cur_e = base_q.to_euler(mode)
                ex = ec[0].evaluate(frame) if 0 in ec else cur_e.x
                ey = ec[1].evaluate(frame) if 1 in ec else cur_e.y
                ez = ec[2].evaluate(frame) if 2 in ec else cur_e.z
                base_q = Euler((ex, ey, ez), mode).to_quaternion().normalized()

        return base_loc, base_q

    def _apply_world_rotation_to_pose_bone(
        self,
        arm_obj,
        pb,
        world_rot: Quaternion,
        parent_world_rot: Optional[Quaternion] = None,
        influence: float = 1.0,
        base_local_q: Optional[Quaternion] = None,
    ) -> None:
        """Apply simulated world rotation to PoseBone local rotation cleanly, blended from base_local_q."""
        arm_mat = arm_obj.matrix_world
        arm_inv_3 = arm_mat.inverted_safe().to_3x3()

        # Desired armature-space rotation of the pose bone
        arm_rot_mat = (arm_inv_3 @ world_rot.to_matrix()).normalized()

        # Compute local pose rotation matrix relative to bone rest + parent pose
        if pb.parent is not None:
            if parent_world_rot is not None:
                parent_pose_rot = (arm_inv_3 @ parent_world_rot.to_matrix()).normalized()
            else:
                parent_pose_rot = pb.parent.matrix.to_3x3().normalized()
            parent_rest_rot = pb.parent.bone.matrix_local.to_3x3()
            rest_rel = parent_rest_rot.inverted_safe() @ pb.bone.matrix_local.to_3x3()
            base_rot = parent_pose_rot @ rest_rel
        else:
            base_rot = pb.bone.matrix_local.to_3x3()

        local_rot_mat = base_rot.inverted_safe() @ arm_rot_mat
        local_q = local_rot_mat.to_quaternion().normalized()

        if influence < 0.9999:
            ref_q = base_local_q if base_local_q is not None else Quaternion((1.0, 0.0, 0.0, 0.0))
            local_q = ref_q.slerp(local_q, max(0.0, min(1.0, influence)))

        mode = pb.rotation_mode
        if mode == 'QUATERNION':
            pb.rotation_quaternion = local_q
        elif mode == 'AXIS_ANGLE':
            axis, angle = local_q.to_axis_angle()
            pb.rotation_axis_angle = (angle, axis.x, axis.y, axis.z)
        else:
            pb.rotation_euler = local_q.to_euler(mode)

    def _apply_world_location_to_pose_bone(
        self,
        arm_obj,
        pb,
        world_pos: Vector,
        parent_world_pos: Optional[Vector] = None,
        parent_world_rot: Optional[Quaternion] = None,
        influence: float = 1.0,
        base_local_loc: Optional[Vector] = None,
        depsgraph=None,
    ) -> None:
        """Apply simulated world head position to PoseBone local location, blended from base_local_loc."""
        if pb.bone.use_connect:
            return
        arm_inv = arm_obj.matrix_world.inverted_safe()
        arm_head = arm_inv @ world_pos

        if pb.parent is not None:
            if parent_world_pos is not None and parent_world_rot is not None:
                p_arm_pos = arm_inv @ parent_world_pos
                p_arm_rot = (arm_inv.to_3x3() @ parent_world_rot.to_matrix()).normalized().to_quaternion()
                p_arm_mat = Matrix.LocRotScale(p_arm_pos, p_arm_rot, Vector((1.0, 1.0, 1.0)))
            else:
                src_arm = arm_obj.evaluated_get(depsgraph) if depsgraph is not None else arm_obj
                ep = src_arm.pose.bones.get(pb.parent.name)
                p_arm_mat = ep.matrix if ep is not None else pb.parent.matrix
            base_mat = p_arm_mat @ pb.parent.bone.matrix_local.inverted_safe() @ pb.bone.matrix_local
        else:
            base_mat = pb.bone.matrix_local

        sim_local_loc = base_mat.inverted_safe() @ arm_head
        if influence < 0.9999:
            ref_loc = base_local_loc if base_local_loc is not None else Vector((0.0, 0.0, 0.0))
            sim_local_loc = ref_loc.lerp(sim_local_loc, max(0.0, min(1.0, influence)))
        pb.location = sim_local_loc

    def step_scene(self, scene, depsgraph, dt: float, sim_time: float, is_reset: bool = False) -> None:
        if self._is_stepping:
            return
        lib = bridge.load_library()
        if lib is None:
            return

        self._is_stepping = True
        try:
            substeps = int(scene.yume_settings.substeps)

            for obj in scene.objects:
                if obj.type != 'ARMATURE':
                    continue
                if not any(pb.yume_enabled for pb in obj.pose.bones):
                    continue

                st = self._get_or_create_state(obj)
                if st.dirty or not st.world_ptr:
                    if not self._rebuild_armature(lib, scene, depsgraph, obj, st):
                        continue
                else:
                    self._sync_environment(lib, st.world_ptr, scene, depsgraph, obj)

                if not st.bone_names:
                    continue

                if is_reset:
                    st.last_arm_pos = obj.matrix_world.translation.copy()
                    st.sim_origin_offset = Vector((0.0, 0.0, 0.0))
                    self.reset_armature(scene, depsgraph, obj)
                    continue

                # World Inertia scaling + automatic Teleport / Camera-Cut Guard
                arm_pos = obj.matrix_world.translation.copy()
                if st.last_arm_pos is None:
                    st.last_arm_pos = arm_pos.copy()
                arm_delta = arm_pos - st.last_arm_pos
                st.last_arm_pos = arm_pos.copy()

                # Teleport guard: if armature jumps > 0.8m in a single tick, reset cleanly without exploding
                if arm_delta.length > 0.8:
                    st.sim_origin_offset = Vector((0.0, 0.0, 0.0))
                    self.reset_armature(scene, depsgraph, obj, restore_pose=False)
                    continue

                w_inertia = float(scene.yume_settings.world_inertia)
                if w_inertia < 0.999:
                    st.sim_origin_offset += arm_delta * (1.0 - w_inertia)
                pos_shift = -st.sim_origin_offset

                # Live re-upload scene colliders if any object was scaled, deleted, or a Static Mesh moved
                cur_sc_sig = self._compute_scene_collider_sig(scene, depsgraph)
                if cur_sc_sig != st.scene_collider_sig:
                    st.kinematic_scene_handles = colliders.upload_scene_colliders_to_world(
                        lib, st.world_ptr, scene, depsgraph
                    )
                    st.scene_collider_sig = cur_sc_sig

                # Update kinematic scene convex colliders (lookup by name to survive delete/undo safely)
                for handle, sobj_name in st.kinematic_scene_handles:
                    sobj = bpy.data.objects.get(sobj_name) if isinstance(sobj_name, str) else None
                    if sobj is None or sobj.name not in scene.objects:
                        continue
                    try:
                        pos, rot, _ = sobj.evaluated_get(depsgraph).matrix_world.decompose()
                    except ReferenceError:
                        continue
                    tf = bridge.YumeTransform()
                    self._fill_transform(tf, pos + pos_shift, rot.normalized())
                    lib.yume_world_update_kinematic_convex(st.world_ptr, handle, ctypes.byref(tf), float(dt))

                # Fill kinematic parent transforms for roots & animated local targets for Follow Animation
                self._refresh_anim_cache(obj, st)
                cur_frame = float(getattr(scene, "frame_current_final", scene.frame_current))
                arm_scale = obj.matrix_world.to_scale()
                avg_scale = (abs(arm_scale.x) + abs(arm_scale.y) + abs(arm_scale.z)) / 3.0
                base_locs: List[Vector] = []
                base_quats: List[Quaternion] = []
                has_any_anim_target = False

                for i, bname in enumerate(st.bone_names):
                    pb = obj.pose.bones.get(bname)
                    if pb is None:
                        base_locs.append(Vector((0.0, 0.0, 0.0)))
                        base_quats.append(Quaternion((1.0, 0.0, 0.0, 0.0)))
                        self._fill_transform(st.target_local_buf[i], st.bone_rest_local_pos[i], st.bone_rest_local_rot[i])
                        continue
                    if st.bone_parent_ids[i] < 0:
                        p_pos, p_rot = self._parent_world_pose(obj, pb, depsgraph)
                        self._fill_transform(st.kparent_buf[i], p_pos + pos_shift, p_rot)

                    b_loc, b_q = self._sample_animated_base_pose(pb, st, cur_frame, st.bone_use_anim[i])
                    base_locs.append(b_loc)
                    base_quats.append(b_q)
                    rest_lp = st.bone_rest_local_pos[i]
                    rest_lr = st.bone_rest_local_rot[i]
                    if b_loc.length_squared > 1e-10 or abs(b_q.angle) > 1e-6:
                        has_any_anim_target = True
                        anim_lp = rest_lp + (rest_lr @ (b_loc * avg_scale))
                        anim_lr = (rest_lr @ b_q).normalized()
                        self._fill_transform(st.target_local_buf[i], anim_lp, anim_lr)
                    else:
                        self._fill_transform(st.target_local_buf[i], rest_lp, rest_lr)

                # Fill bone collider transforms (using evaluated depsgraph so IK legs push skirts accurately)
                col_count = len(st.collider_indices)
                for ci, idx in enumerate(st.collider_indices):
                    c = obj.data.yume_colliders[idx]
                    c_pos, c_rot = colliders.compute_bone_collider_world_transform(obj, c, depsgraph)
                    self._fill_transform(st.collider_buf[ci], c_pos + pos_shift, c_rot)

                # Single batch C++ call
                lib.yume_world_step(
                    st.world_ptr,
                    float(dt),
                    float(sim_time),
                    substeps,
                    st.kparent_buf,
                    st.target_local_buf if has_any_anim_target else None,
                    st.collider_buf if col_count > 0 else None,
                    st.out_buf,
                )

                # Read driver-evaluated Layer & Bone influences from evaluated depsgraph!
                eval_arm = obj.evaluated_get(depsgraph) if depsgraph is not None else obj
                eval_layers = getattr(eval_arm.data, "yume_layers", obj.data.yume_layers)
                layer_inf = {l.name: float(l.influence) for l in eval_layers}

                # Apply simulated locations & rotations in topological order (parents before children)
                world_positions: List[Vector] = []
                world_quats: List[Quaternion] = []
                for i in range(len(st.bone_names)):
                    p = st.out_buf[i].pos
                    r = st.out_buf[i].rot
                    world_positions.append(Vector((p[0], p[1], p[2])) - pos_shift)
                    world_quats.append(Quaternion((r[3], r[0], r[1], r[2])).normalized())

                for i, bname in enumerate(st.bone_names):
                    pb = obj.pose.bones.get(bname)
                    if pb is None:
                        continue
                    eval_pb = eval_arm.pose.bones.get(bname) if eval_arm is not obj else pb
                    pb_inf = float(getattr(eval_pb, "yume_influence", getattr(pb, "yume_influence", 1.0)))
                    eff_inf = max(0.0, min(1.0, layer_inf.get(pb.yume_layer, 1.0) * pb_inf))

                    p_idx = st.bone_parent_ids[i]
                    p_wp = world_positions[p_idx] if p_idx >= 0 else None
                    p_wq = world_quats[p_idx] if p_idx >= 0 else None
                    mm = st.bone_motion_modes[i]

                    if mm in (bridge.YUME_MOTION_LOCATION, bridge.YUME_MOTION_BOTH):
                        self._apply_world_location_to_pose_bone(
                            obj, pb, world_positions[i], p_wp, p_wq,
                            influence=eff_inf, base_local_loc=base_locs[i], depsgraph=depsgraph,
                        )
                    if mm in (bridge.YUME_MOTION_ROTATION, bridge.YUME_MOTION_BOTH):
                        self._apply_world_rotation_to_pose_bone(
                            obj, pb, world_quats[i], p_wq,
                            influence=eff_inf, base_local_q=base_quats[i],
                        )

                # Ensure Blender updates pose matrices cleanly for viewport (skip during background render)
                if not self.is_rendering:
                    obj.update_tag(refresh={'DATA'})
        finally:
            self._is_stepping = False

    @staticmethod
    def _iter_action_fcurves(arm_obj, action):
        if action is None:
            return []
        fcurves = getattr(action, "fcurves", None)
        if fcurves is not None:
            return list(fcurves)
        slot = getattr(getattr(arm_obj, "animation_data", None), "action_slot", None)
        out = []
        for layer in getattr(action, "layers", ()):
            for strip in getattr(layer, "strips", ()):
                cbag = strip.channelbag(slot) if (slot is not None and hasattr(strip, "channelbag")) else None
                if cbag is not None:
                    out.extend(cbag.fcurves)
                else:
                    for cb in getattr(strip, "channelbags", ()):
                        out.extend(cb.fcurves)
        return out

    def bake_armature(
        self,
        context,
        arm_obj,
        layer_names: Optional[List[str]] = None,
        bone_names: Optional[List[str]] = None,
        frame_start: Optional[int] = None,
        frame_end: Optional[int] = None,
        frame_step: int = 1,
        preroll: Optional[int] = None,
        use_loop: Optional[bool] = None,
        overwrite_range: bool = True,
        mute_layers: bool = True,
    ) -> int:
        """Safe frame-sampling bake with custom range, step, target scope, and optional pre-roll/loop."""
        scene = context.scene
        depsgraph = context.evaluated_depsgraph_get()
        fps = scene.render.fps / max(1e-5, scene.render.fps_base)
        dt = 1.0 / fps

        if frame_start is None:
            f_start = scene.frame_preview_start if scene.use_preview_range else scene.frame_start
        else:
            f_start = int(frame_start)
        if frame_end is None:
            f_end = scene.frame_preview_end if scene.use_preview_range else scene.frame_end
        else:
            f_end = int(frame_end)
        if f_end < f_start:
            f_start, f_end = f_end, f_start

        step = max(1, int(frame_step))
        eff_preroll = max(0, int(scene.yume_settings.bake_preroll if preroll is None else preroll))
        eff_loop = bool(scene.yume_settings.bake_loop if use_loop is None else use_loop)
        orig_frame = scene.frame_current

        # Collect target pose bones
        layer_set = set(layer_names) if layer_names is not None else None
        bone_set = set(bone_names) if bone_names is not None else None
        target_bones = []
        for pb in arm_obj.pose.bones:
            if not pb.yume_enabled:
                continue
            if bone_set is not None and pb.name not in bone_set:
                continue
            if layer_set is not None and pb.yume_layer not in layer_set:
                continue
            layer = self._find_layer(arm_obj, pb.yume_layer)
            if layer and layer.enabled and (layer.use_physics or layer.use_flow):
                target_bones.append(pb)

        if not target_bones:
            return 0

        # Ensure animation data / action exists
        if arm_obj.animation_data is None:
            arm_obj.animation_data_create()
        if arm_obj.animation_data.action is None:
            arm_obj.animation_data.action = bpy.data.actions.new(name=f"{arm_obj.name}_YumeBaked")
        action = arm_obj.animation_data.action

        # Map each target bone to whether we bake location / rotation
        bone_bake_modes: Dict[str, Tuple[bool, bool]] = {}
        for pb in target_bones:
            layer = self._find_layer(arm_obj, pb.yume_layer)
            mm = getattr(layer, "motion_mode", 'ROTATION') if layer else 'ROTATION'
            if pb.bone.use_connect:
                mm = 'ROTATION'
            bake_loc = mm in ('LOCATION', 'BOTH')
            bake_rot = mm in ('ROTATION', 'BOTH')
            bone_bake_modes[pb.name] = (bake_loc, bake_rot)

        # Temporarily disable playback handler during bake
        was_realtime = self.realtime_active
        self.realtime_active = True
        try:
            scene.frame_set(f_start)
            depsgraph = context.evaluated_depsgraph_get()
            self.mark_all_dirty()
            self.step_scene(scene, depsgraph, dt, f_start * dt, is_reset=True)

            if eff_loop and f_end > f_start:
                # Seamless Loop Bake: run 1 full warm-up cycle first so velocity & cloth state match at f_start!
                cycle_len = f_end - f_start
                for frame in range(f_start, f_end):
                    scene.frame_set(frame)
                    depsgraph = context.evaluated_depsgraph_get()
                    self.step_scene(scene, depsgraph, dt, (frame - cycle_len) * dt, is_reset=False)
            else:
                # Standard static warm-up pre-roll at f_start
                for p in range(eff_preroll):
                    t = (f_start - eff_preroll + p) * dt
                    self.step_scene(scene, depsgraph, dt, t, is_reset=False)

            # Simulate every frame across [f_start..f_end] BEFORE overwriting keys so Follow Animation reads original curves!
            frames_list = list(range(f_start, f_end + 1))
            recorded_rot: Dict[str, List[Quaternion]] = {pb.name: [] for pb in target_bones}
            recorded_loc: Dict[str, List[Vector]] = {pb.name: [] for pb in target_bones}

            for frame in frames_list:
                scene.frame_set(frame)
                depsgraph = context.evaluated_depsgraph_get()
                self.step_scene(scene, depsgraph, dt, frame * dt, is_reset=False)
                for pb in target_bones:
                    recorded_loc[pb.name].append(pb.location.copy())
                    if pb.rotation_mode == 'QUATERNION':
                        q = pb.rotation_quaternion.copy()
                    elif pb.rotation_mode == 'AXIS_ANGLE':
                        aa = pb.rotation_axis_angle
                        q = Quaternion(Vector((aa[1], aa[2], aa[3])), aa[0])
                    else:
                        q = pb.rotation_euler.to_quaternion()
                    recorded_rot[pb.name].append(q.normalized())

            # If Seamless Loop Bake is ON, cross-fade tail frames smoothly to match frame_start exactly
            if eff_loop and len(frames_list) > 4:
                blend_n = min(8, max(2, len(frames_list) // 5))
                n_tot = len(frames_list)
                for bname in recorded_rot:
                    q_start = recorded_rot[bname][0]
                    l_start = recorded_loc[bname][0]
                    for k in range(blend_n):
                        idx = n_tot - blend_n + k
                        u = float(k + 1) / float(blend_n)
                        w = u * u * (3.0 - 2.0 * u)
                        recorded_rot[bname][idx] = recorded_rot[bname][idx].slerp(q_start, w).normalized()
                        recorded_loc[bname][idx] = recorded_loc[bname][idx].lerp(l_start, w)

            # Clear existing keys inside [f_start..f_end] on target channels AFTER simulating
            if overwrite_range and action is not None:
                clear_paths = set()
                for pb in target_bones:
                    bake_loc, bake_rot = bone_bake_modes[pb.name]
                    esc = pb.name.replace("\\", "\\\\").replace('"', '\\"')
                    prefix = f'pose.bones["{esc}"].'
                    if bake_loc:
                        clear_paths.add(prefix + "location")
                    if bake_rot:
                        clear_paths.add(prefix + "rotation_quaternion")
                        clear_paths.add(prefix + "rotation_euler")
                        clear_paths.add(prefix + "rotation_axis_angle")
                for fc in self._iter_action_fcurves(arm_obj, action):
                    if fc.data_path not in clear_paths:
                        continue
                    kps = fc.keyframe_points
                    removed_any = False
                    for idx in range(len(kps) - 1, -1, -1):
                        x = kps[idx].co.x
                        if (f_start - 1e-4) <= x <= (f_end + 1e-4):
                            kps.remove(kps[idx], fast=True)
                            removed_any = True
                    if removed_any:
                        fc.update()

            # Write clean keyframes at the requested frame step (always including f_end)
            keyed_count = 0
            for f_idx, frame in enumerate(frames_list):
                if ((frame - f_start) % step != 0) and (frame != f_end):
                    continue
                keyed_count += 1
                for pb in target_bones:
                    bake_loc, bake_rot = bone_bake_modes[pb.name]
                    if bake_loc:
                        pb.location = recorded_loc[pb.name][f_idx]
                        pb.keyframe_insert(data_path="location", frame=frame)
                    if bake_rot:
                        q = recorded_rot[pb.name][f_idx]
                        if pb.rotation_mode == 'QUATERNION':
                            pb.rotation_quaternion = q
                            pb.keyframe_insert(data_path="rotation_quaternion", frame=frame)
                        elif pb.rotation_mode == 'AXIS_ANGLE':
                            axis, angle = q.to_axis_angle()
                            pb.rotation_axis_angle = (angle, axis.x, axis.y, axis.z)
                            pb.keyframe_insert(data_path="rotation_axis_angle", frame=frame)
                        else:
                            pb.rotation_euler = q.to_euler(pb.rotation_mode)
                            pb.keyframe_insert(data_path="rotation_euler", frame=frame)

            # Optionally mute baked layers so simulation doesn't double-apply over baked keyframes
            if mute_layers and bone_set is None:
                baked_layers = {pb.yume_layer for pb in target_bones}
                for layer in arm_obj.data.yume_layers:
                    if layer.name in baked_layers:
                        layer.enabled = False

            self.realtime_paused = False
            scene.frame_set(orig_frame)
            return keyed_count
        finally:
            self.realtime_active = was_realtime


_MANAGER = SimulationManager()


def get_manager() -> SimulationManager:
    return _MANAGER


def _get_muted_set(arm_obj) -> set:
    raw = arm_obj.get("_yume_muted_transforms", "")
    if not isinstance(raw, str) or not raw:
        return set()
    return {s for s in raw.split("||") if s}


def _set_muted_set(arm_obj, entries: set) -> None:
    if entries:
        arm_obj["_yume_muted_transforms"] = "||".join(sorted(entries))
    elif "_yume_muted_transforms" in arm_obj:
        del arm_obj["_yume_muted_transforms"]


def sync_conflicting_constraints(arm_obj) -> None:
    """Temporarily mute rig auto-skirt TRANSFORM constraints on active physics bones so they
    never double-rotate or invert skirts on top of Yume Physics. Never deletes any constraint."""
    if not arm_obj or arm_obj.type != 'ARMATURE':
        return
    enabled_layers = {l.name for l in arm_obj.data.yume_layers if l.enabled}
    muted = _get_muted_set(arm_obj)
    changed = False

    for pb in arm_obj.pose.bones:
        if pb.yume_enabled and pb.yume_layer in enabled_layers:
            for c in pb.constraints:
                if c.type == 'TRANSFORM' and not c.mute:
                    c.mute = True
                    muted.add(f"{pb.name}::{c.name}")
                    changed = True

    if changed:
        _set_muted_set(arm_obj, muted)


def restore_conflicting_constraints(arm_obj, bone_names: Optional[List[str]] = None) -> None:
    """Restore any TRANSFORM constraints that Yume Physics temporarily muted."""
    if not arm_obj or arm_obj.type != 'ARMATURE':
        return
    muted = _get_muted_set(arm_obj)
    if not muted:
        return
    target_set = set(bone_names) if bone_names is not None else None
    remaining = set()

    for key in muted:
        if "::" not in key:
            continue
        bname, cname = key.split("::", 1)
        if target_set is not None and bname not in target_set:
            remaining.add(key)
            continue
        pb = arm_obj.pose.bones.get(bname)
        if pb is not None:
            c = pb.constraints.get(cname)
            if c is not None and c.type == 'TRANSFORM':
                c.mute = False

    _set_muted_set(arm_obj, remaining)


def mark_all_dirty() -> None:
    _MANAGER.mark_all_dirty()


@bpy.app.handlers.persistent
def _on_frame_change_post(scene, depsgraph):
    if _MANAGER.realtime_active or _MANAGER.is_rendering:
        return
    if hasattr(bpy.app, "is_job_running") and bpy.app.is_job_running('RENDER'):
        return
    if not bridge.is_native_available():
        return

    frame = scene.frame_current
    fps = scene.render.fps / max(1e-5, scene.render.fps_base)
    dt = 1.0 / fps
    sim_time = frame * dt

    is_reset = (
        _MANAGER.last_frame is None
        or frame == scene.frame_start
        or frame < _MANAGER.last_frame
        or (frame - _MANAGER.last_frame) > 5
    )
    _MANAGER.last_frame = frame
    if is_reset:
        _MANAGER.realtime_paused = False
        _MANAGER.realtime_elapsed = 0.0
    try:
        _MANAGER.step_scene(scene, depsgraph, dt, sim_time, is_reset=is_reset)
    except ReferenceError:
        _MANAGER.mark_all_dirty()


def prune_deleted_scene_colliders(scene) -> bool:
    """Remove Scene Collider entries whose target object was deleted from the scene."""
    s = getattr(scene, "yume_settings", None)
    if s is None or len(s.scene_colliders) == 0:
        return False
    removed = False
    for idx in range(len(s.scene_colliders) - 1, -1, -1):
        item = s.scene_colliders[idx]
        try:
            obj = item.obj
            alive = (obj is not None) and (obj.name in scene.objects)
        except ReferenceError:
            alive = False
        if not alive:
            s.scene_colliders.remove(idx)
            removed = True
    if removed:
        s.scene_collider_index = max(0, min(s.scene_collider_index, len(s.scene_colliders) - 1))
        _MANAGER.mark_all_dirty()
    return removed


@bpy.app.handlers.persistent
def _on_depsgraph_update_post(scene, _depsgraph):
    if _MANAGER.is_rendering or _MANAGER._is_stepping:
        return
    prune_deleted_scene_colliders(scene)


@bpy.app.handlers.persistent
def _on_load_pre(_dummy):
    _MANAGER.clear_all()


@bpy.app.handlers.persistent
def _on_undo_redo_post(_dummy):
    _MANAGER.mark_all_dirty()


@bpy.app.handlers.persistent
def _on_render_init(_scene):
    _MANAGER.is_rendering = True
    if _MANAGER.realtime_active:
        _MANAGER.realtime_active = False


@bpy.app.handlers.persistent
def _on_render_end(_scene):
    _MANAGER.is_rendering = False


def register():
    if _on_frame_change_post not in bpy.app.handlers.frame_change_post:
        bpy.app.handlers.frame_change_post.append(_on_frame_change_post)
    if _on_depsgraph_update_post not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph_update_post)
    if _on_load_pre not in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.append(_on_load_pre)
    if _on_undo_redo_post not in bpy.app.handlers.undo_post:
        bpy.app.handlers.undo_post.append(_on_undo_redo_post)
    if _on_undo_redo_post not in bpy.app.handlers.redo_post:
        bpy.app.handlers.redo_post.append(_on_undo_redo_post)
    if _on_render_init not in bpy.app.handlers.render_init:
        bpy.app.handlers.render_init.append(_on_render_init)
    if _on_render_end not in bpy.app.handlers.render_complete:
        bpy.app.handlers.render_complete.append(_on_render_end)
    if _on_render_end not in bpy.app.handlers.render_cancel:
        bpy.app.handlers.render_cancel.append(_on_render_end)


def unregister():
    if _on_frame_change_post in bpy.app.handlers.frame_change_post:
        bpy.app.handlers.frame_change_post.remove(_on_frame_change_post)
    if _on_depsgraph_update_post in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph_update_post)
    if _on_load_pre in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(_on_load_pre)
    if _on_undo_redo_post in bpy.app.handlers.undo_post:
        bpy.app.handlers.undo_post.remove(_on_undo_redo_post)
    if _on_undo_redo_post in bpy.app.handlers.redo_post:
        bpy.app.handlers.redo_post.remove(_on_undo_redo_post)
    if _on_render_init in bpy.app.handlers.render_init:
        bpy.app.handlers.render_init.remove(_on_render_init)
    if _on_render_end in bpy.app.handlers.render_complete:
        bpy.app.handlers.render_complete.remove(_on_render_end)
    if _on_render_end in bpy.app.handlers.render_cancel:
        bpy.app.handlers.render_cancel.remove(_on_render_end)
    _MANAGER.clear_all()
