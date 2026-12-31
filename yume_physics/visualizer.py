import math
from typing import List, Tuple

import bpy
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Quaternion, Vector

from . import colliders, simulation

_DRAW_HANDLE = None


def _add_circle_lines(verts: List[Tuple[float, float, float]], center: Vector, rot, radius: float, axis: str, segs: int = 20):
    pts = []
    for i in range(segs):
        a = (2.0 * math.pi * i) / segs
        ca, sa = math.cos(a) * radius, math.sin(a) * radius
        if axis == 'X':
            local = Vector((0.0, ca, sa))
        elif axis == 'Y':
            local = Vector((ca, 0.0, sa))
        else:
            local = Vector((ca, sa, 0.0))
        pts.append(center + (rot @ local))
    for i in range(segs):
        p0 = pts[i]
        p1 = pts[(i + 1) % segs]
        verts.append((p0.x, p0.y, p0.z))
        verts.append((p1.x, p1.y, p1.z))


def _add_sphere_wire(verts, pos, rot, radius):
    _add_circle_lines(verts, pos, rot, radius, 'X')
    _add_circle_lines(verts, pos, rot, radius, 'Y')
    _add_circle_lines(verts, pos, rot, radius, 'Z')


def _add_capsule_wire(verts, pos, rot, radius, length):
    hh = max(0.001, length * 0.5)
    top = pos + (rot @ Vector((0.0, hh, 0.0)))
    bot = pos + (rot @ Vector((0.0, -hh, 0.0)))
    _add_circle_lines(verts, top, rot, radius, 'Y')
    _add_circle_lines(verts, bot, rot, radius, 'Y')

    for dx, dz in ((radius, 0.0), (-radius, 0.0), (0.0, radius), (0.0, -radius)):
        p0 = pos + (rot @ Vector((dx, -hh, dz)))
        p1 = pos + (rot @ Vector((dx, hh, dz)))
        verts.append((p0.x, p0.y, p0.z))
        verts.append((p1.x, p1.y, p1.z))

    # End caps (semicircles)
    segs = 10
    for plane in ('X', 'Z'):
        for sign, cap_c in ((1.0, top), (-1.0, bot)):
            pts = []
            for i in range(segs + 1):
                a = (math.pi * i) / segs
                c_val = math.cos(a) * radius
                s_val = math.sin(a) * radius * sign
                if plane == 'X':
                    local = Vector((c_val, s_val, 0.0))
                else:
                    local = Vector((0.0, s_val, c_val))
                pts.append(cap_c + (rot @ local))
            for i in range(segs):
                verts.append((pts[i].x, pts[i].y, pts[i].z))
                verts.append((pts[i + 1].x, pts[i + 1].y, pts[i + 1].z))


def _add_box_wire(verts, pos, rot, he):
    hx, hy, hz = he[0], he[1], he[2]
    corners = [
        pos + (rot @ Vector((sx * hx, sy * hy, sz * hz)))
        for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)
    ]
    edges = (
        (0, 1), (2, 3), (4, 5), (6, 7),
        (0, 2), (1, 3), (4, 6), (5, 7),
        (0, 4), (1, 5), (2, 6), (3, 7),
    )
    for a, b in edges:
        verts.append((corners[a].x, corners[a].y, corners[a].z))
        verts.append((corners[b].x, corners[b].y, corners[b].z))


def _draw_lines(shader, coords, color, line_width=1.5):
    if not coords:
        return
    gpu.state.line_width_set(line_width)
    batch = batch_for_shader(shader, 'LINES', {"pos": coords})
    shader.bind()
    shader.uniform_float("color", color)
    batch.draw(shader)


def _draw_callback():
    context = bpy.context
    scene = getattr(context, "scene", None)
    if scene is None or not hasattr(scene, "yume_settings"):
        return

    settings = scene.yume_settings
    if not (settings.show_colliders or settings.show_cloth_panels or settings.show_guides):
        return

    try:
        shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    except Exception:
        return

    gpu.state.blend_set('ALPHA')

    try:
        # 1. Bone colliders & Floor
        if settings.show_colliders:
            obj = context.active_object
            if obj and obj.type == 'ARMATURE' and len(obj.data.yume_colliders) > 0:
                normal_lines = []
                active_lines = []
                active_idx = obj.data.yume_collider_index

                for idx, c in enumerate(obj.data.yume_colliders):
                    if not c.enabled or c.bone_name not in obj.pose.bones:
                        continue
                    pos, rot = colliders.compute_bone_collider_world_transform(obj, c)
                    target = active_lines if idx == active_idx else normal_lines
                    if c.shape_type == 'SPHERE':
                        _add_sphere_wire(target, pos, rot, c.radius)
                    elif c.shape_type == 'BOX':
                        _add_box_wire(target, pos, rot, c.box_extents)
                    else:
                        _add_capsule_wire(target, pos, rot, c.radius, c.length)

                _draw_lines(shader, normal_lines, (0.20, 0.85, 0.95, 0.70), 1.4)
                _draw_lines(shader, active_lines, (1.00, 0.78, 0.18, 0.95), 2.2)

            if settings.floor_enabled:
                z = float(settings.floor_z)
                grid_lines = []
                extent = 3.0
                step = 0.5
                steps = int(extent / step)
                for i in range(-steps, steps + 1):
                    v = i * step
                    grid_lines.extend([(-extent, v, z), (extent, v, z)])
                    grid_lines.extend([(v, -extent, z), (v, extent, z)])
                _draw_lines(shader, grid_lines, (0.35, 0.90, 0.55, 0.35), 1.0)

        # 2. Virtual Cloth Mesh (skirts/dresses — chains + lateral collision edges)
        if settings.show_cloth_panels:
            obj = context.active_object
            if obj and obj.type == 'ARMATURE' and len(obj.data.yume_layers) > 0:
                layer_map = {l.name: l for l in obj.data.yume_layers}
                chain_lines = []
                ring_lines = []
                buckets = {}

                for pb in obj.pose.bones:
                    if not pb.yume_enabled:
                        continue
                    layer = layer_map.get(pb.yume_layer)
                    if not (layer and layer.enabled and (layer.bone_shape == 'PANEL_BOX' or layer.use_cloth_links)):
                        continue
                    bm = obj.matrix_world @ pb.matrix
                    head = bm.translation
                    tail = bm @ Vector((0.0, pb.length, 0.0))
                    chain_lines.append((head.x, head.y, head.z))
                    chain_lines.append((tail.x, tail.y, tail.z))

                    depth = 0
                    cur = pb
                    while cur.parent and cur.parent.yume_enabled and cur.parent.yume_layer == pb.yume_layer:
                        depth += 1
                        cur = cur.parent
                    kparent_name = cur.parent.name if cur.parent else "__ROOT__"
                    buckets.setdefault((layer.name, kparent_name, depth, float(layer.cloth_link_max_dist)), []).append(tail)

                for (_, _, _, max_d), tails in buckets.items():
                    n = len(tails)
                    if n < 2:
                        continue
                    seen = set()
                    for i in range(n):
                        dists = []
                        for j in range(n):
                            if i == j:
                                continue
                            d = (tails[j] - tails[i]).length
                            if 0.005 < d <= max_d:
                                dists.append((d, j))
                        dists.sort(key=lambda x: x[0])
                        for _, j in dists[:2]:
                            pair = (min(i, j), max(i, j))
                            if pair in seen:
                                continue
                            seen.add(pair)
                            a, b = tails[pair[0]], tails[pair[1]]
                            ring_lines.append((a.x, a.y, a.z))
                            ring_lines.append((b.x, b.y, b.z))

                _draw_lines(shader, chain_lines, (0.95, 0.35, 0.85, 0.85), 2.0)
                _draw_lines(shader, ring_lines, (1.00, 0.55, 0.20, 0.85), 1.8)

        # 3. Wind & Sway 3D viewport arrows (auto-shown whenever any layer has Wind ON or global wind_enabled)
        obj_act = context.active_object
        any_layer_wind = (
            obj_act is not None
            and obj_act.type == 'ARMATURE'
            and any(l.enabled and getattr(l, "use_wind", False) for l in obj_act.data.yume_layers)
        )
        wind_visible = bool(settings.show_guides and (settings.wind_enabled or any_layer_wind))

        if wind_visible:
            base_origin = (
                obj_act.location + Vector((0.0, 0.0, 1.85))
                if obj_act is not None
                else Vector((0.0, 0.0, 1.5))
            )

            # Single-headed cyan arrow (---> ) for Force mode
            if settings.wind_mode in ('DIRECTIONAL', 'BOTH'):
                d = simulation.get_effective_wind_direction(scene)
                if d.length > 1e-4:
                    d.normalize()
                    origin = base_origin.copy()
                    length = max(0.35, min(1.8, 0.35 + settings.wind_strength * 0.12))
                    tip = origin + d * length
                    side = d.cross(Vector((0.0, 0.0, 1.0)))
                    if side.length < 1e-4:
                        side = d.cross(Vector((0.0, 1.0, 0.0)))
                    side.normalize()
                    up_v = side.cross(d).normalized()
                    head_len = length * 0.24
                    w1 = tip - d * head_len + side * (head_len * 0.45)
                    w2 = tip - d * head_len - side * (head_len * 0.45)
                    w3 = tip - d * head_len + up_v * (head_len * 0.45)
                    w4 = tip - d * head_len - up_v * (head_len * 0.45)
                    wind_lines = [
                        (origin.x, origin.y, origin.z), (tip.x, tip.y, tip.z),
                        (tip.x, tip.y, tip.z), (w1.x, w1.y, w1.z),
                        (tip.x, tip.y, tip.z), (w2.x, w2.y, w2.z),
                        (tip.x, tip.y, tip.z), (w3.x, w3.y, w3.z),
                        (tip.x, tip.y, tip.z), (w4.x, w4.y, w4.z),
                    ]
                    _draw_lines(shader, wind_lines, (0.35, 0.85, 1.00, 0.95), 2.5)

            # Double-headed violet arrow (<--->) for Sway mode showing exact oscillation direction
            if settings.wind_mode in ('WAVE', 'BOTH'):
                sd = simulation.get_effective_sway_direction(scene)
                if sd.length > 1e-4:
                    sd.normalize()
                    sway_origin = base_origin + (Vector((0.0, 0.0, 0.18)) if settings.wind_mode == 'BOTH' else Vector((0.0, 0.0, 0.0)))
                    half_len = max(0.25, min(0.85, 0.22 + settings.wave_amplitude * 0.012))
                    p_pos = sway_origin + sd * half_len
                    p_neg = sway_origin - sd * half_len
                    side = sd.cross(Vector((0.0, 0.0, 1.0)))
                    if side.length < 1e-4:
                        side = sd.cross(Vector((0.0, 1.0, 0.0)))
                    side.normalize()
                    up_v = side.cross(sd).normalized()
                    hlen = half_len * 0.32
                    sway_lines = [(p_neg.x, p_neg.y, p_neg.z), (p_pos.x, p_pos.y, p_pos.z)]
                    for tip_pt, dir_v in ((p_pos, sd), (p_neg, -sd)):
                        for ortho in (side, -side, up_v, -up_v):
                            wing = tip_pt - dir_v * hlen + ortho * (hlen * 0.45)
                            sway_lines.extend([(tip_pt.x, tip_pt.y, tip_pt.z), (wing.x, wing.y, wing.z)])
                    _draw_lines(shader, sway_lines, (0.78, 0.50, 1.00, 0.95), 2.5)
    finally:
        gpu.state.line_width_set(1.0)
        gpu.state.blend_set('NONE')


def register():
    global _DRAW_HANDLE
    if _DRAW_HANDLE is None:
        _DRAW_HANDLE = bpy.types.SpaceView3D.draw_handler_add(_draw_callback, (), 'WINDOW', 'POST_VIEW')


def unregister():
    global _DRAW_HANDLE
    if _DRAW_HANDLE is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_DRAW_HANDLE, 'WINDOW')
        _DRAW_HANDLE = None
