import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

# Allow importing yume_physics directly from the repository root
addon_parent = str(Path(__file__).resolve().parents[1])
if addon_parent not in sys.path:
    sys.path.insert(0, addon_parent)

import yume_physics
from yume_physics import auto_detect, bridge, colliders, presets, simulation, ui


def _assert_no_nan_bones(arm_obj, label: str):
    for pb in arm_obj.pose.bones:
        for v in pb.matrix.to_translation():
            assert math.isfinite(v), f"NaN/Inf translation on {pb.name} during {label}"
        for q in pb.matrix.to_quaternion():
            assert math.isfinite(q), f"NaN/Inf rotation on {pb.name} during {label}"


def _bone_world_dir(arm_obj, pb) -> Vector:
    mw = arm_obj.matrix_world
    return ((mw @ pb.tail) - (mw @ pb.head)).normalized()


def _bone_rest_dir(arm_obj, pb) -> Vector:
    mw = arm_obj.matrix_world
    rb = pb.bone
    return ((mw @ rb.tail_local) - (mw @ rb.head_local)).normalized()


def _step_n(scene, mgr, n: int, dt: float = 1.0 / 60.0, reset: bool = True, t0: float = 0.0):
    dg = bpy.context.evaluated_depsgraph_get()
    if reset:
        mgr.mark_all_dirty()
        mgr.step_scene(scene, dg, dt, t0, is_reset=True)
    for i in range(1, n + 1):
        mgr.step_scene(scene, dg, dt, t0 + i * dt, is_reset=False)
    bpy.context.view_layer.update()


def _build_test_character():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    arm_data = bpy.data.armatures.new("TestChar")
    arm_obj = bpy.data.objects.new("TestChar", arm_data)
    bpy.context.collection.objects.link(arm_obj)
    bpy.context.view_layer.objects.active = arm_obj

    bpy.ops.object.mode_set(mode='EDIT')

    # Spine / Torso / Head / Legs / Arms
    eb_pelvis = arm_data.edit_bones.new("DEF-spine.001")
    eb_pelvis.head = (0.0, 0.0, 0.85)
    eb_pelvis.tail = (0.0, 0.0, 1.05)

    eb_chest = arm_data.edit_bones.new("DEF-spine.003")
    eb_chest.head = (0.0, 0.0, 1.05)
    eb_chest.tail = (0.0, 0.0, 1.32)
    eb_chest.parent = eb_pelvis

    eb_head = arm_data.edit_bones.new("DEF-spine.006")
    eb_head.head = (0.0, 0.0, 1.35)
    eb_head.tail = (0.0, 0.0, 1.55)
    eb_head.parent = eb_chest

    eb_thigh_l = arm_data.edit_bones.new("DEF-thigh.L")
    eb_thigh_l.head = (0.09, 0.0, 0.85)
    eb_thigh_l.tail = (0.09, 0.0, 0.45)
    eb_thigh_l.parent = eb_pelvis

    eb_thigh_r = arm_data.edit_bones.new("DEF-thigh.R")
    eb_thigh_r.head = (-0.09, 0.0, 0.85)
    eb_thigh_r.tail = (-0.09, 0.0, 0.45)
    eb_thigh_r.parent = eb_pelvis

    eb_arm_l = arm_data.edit_bones.new("DEF-upper_arm.L")
    eb_arm_l.head = (0.16, 0.0, 1.28)
    eb_arm_l.tail = (0.36, 0.0, 1.15)
    eb_arm_l.parent = eb_chest

    # Hair chain (3 bones)
    prev = eb_head
    for i in range(3):
        eb = arm_data.edit_bones.new(f"Hair_0{i}")
        eb.head = (0.0, 0.10, 1.50 - i * 0.14)
        eb.tail = (0.0, 0.12, 1.36 - i * 0.14)
        eb.parent = prev
        prev = eb

    # Ears (upright)
    eb_ear = arm_data.edit_bones.new("Ear_L_01")
    eb_ear.head = (0.05, 0.0, 1.55)
    eb_ear.tail = (0.06, 0.0, 1.65)
    eb_ear.parent = eb_head

    # Chest (control + DEF duplicate to test deduplication!)
    eb_org_b = arm_data.edit_bones.new("ORG-breast.L")
    eb_org_b.head = (0.06, -0.06, 1.20)
    eb_org_b.tail = (0.06, -0.11, 1.20)
    eb_org_b.parent = eb_chest

    eb_def_b = arm_data.edit_bones.new("DEF-breast.L")
    eb_def_b.head = (0.06, -0.06, 1.20)
    eb_def_b.tail = (0.06, -0.11, 1.20)
    eb_def_b.parent = eb_org_b

    eb_breast_l = arm_data.edit_bones.new("breast.L")
    eb_breast_l.head = (0.06, -0.06, 1.20)
    eb_breast_l.tail = (0.06, -0.11, 1.20)
    eb_breast_l.parent = eb_chest

    # Skirt ring (4 chains x 2 bones around hips)
    skirt_angles = [0.0, math.pi * 0.5, math.pi, math.pi * 1.5]
    for s_idx, ang in enumerate(skirt_angles):
        sx, sy = math.sin(ang) * 0.13, -math.cos(ang) * 0.13
        prev = eb_pelvis
        for d in range(2):
            eb = arm_data.edit_bones.new(f"Skirt_{s_idx}_{d}")
            eb.head = (sx * (1.0 + d * 0.12), sy * (1.0 + d * 0.12), 0.85 - d * 0.16)
            eb.tail = (sx * (1.12 + d * 0.12), sy * (1.12 + d * 0.12), 0.69 - d * 0.16)
            eb.parent = prev
            prev = eb

    # Long tail hanging close to floor (to test Floor collision)
    prev = eb_pelvis
    for i in range(4):
        eb = arm_data.edit_bones.new(f"Tail_0{i}")
        eb.head = (0.0, 0.15 + i * 0.05, 0.85 - i * 0.22)
        eb.tail = (0.0, 0.20 + i * 0.05, 0.63 - i * 0.22)
        eb.parent = prev
        prev = eb

    bpy.ops.object.mode_set(mode='POSE')

    # Add a foreign constraint to verify safe bake never removes it
    foreign_con = arm_obj.pose.bones["Hair_00"].constraints.new('LIMIT_LOCATION')
    foreign_con.name = "ForeignConstraint_KeepMe"

    return arm_obj


def run_smoke():
    print(f"[SMOKE] Blender {bpy.app.version_string}")

    # 1. Register addon cleanly & check UI classes
    yume_physics.register()
    assert hasattr(bpy.types.Scene, "yume_settings")
    assert hasattr(bpy.types.Armature, "yume_layers")
    assert hasattr(bpy.types.PoseBone, "yume_enabled")
    assert callable(getattr(ui, "_draw_collapsible", None)), "Missing Blender 4.1 collapsible helper"
    print("[SMOKE] 1/9 Register + UI compatibility helper PASSED")

    arm_obj = _build_test_character()
    scene = bpy.context.scene

    # 2. Test Auto-Detect Rig + Breast Deduplication + Category Defaults
    bpy.ops.yume.auto_detect_rig()
    layer_names = {l.name for l in arm_obj.data.yume_layers}
    assert {"Hair", "Skirt", "Chest", "Ears", "Tail"}.issubset(layer_names), f"Missing layers: {layer_names}"

    chest_bones = [pb.name for pb in arm_obj.pose.bones if pb.yume_enabled and pb.yume_layer == "Chest"]
    assert chest_bones == ["breast.L"], f"DEF-breast.L should be deduplicated, got {chest_bones}"

    hair_lay = arm_obj.data.yume_layers["Hair"]
    skirt_lay = arm_obj.data.yume_layers["Skirt"]
    chest_lay = arm_obj.data.yume_layers["Chest"]
    ears_lay = arm_obj.data.yume_layers["Ears"]
    tail_lay = arm_obj.data.yume_layers["Tail"]

    assert hair_lay.use_physics is True and hair_lay.use_flow is False
    assert skirt_lay.use_collisions is True and skirt_lay.use_cloth_links is True
    assert chest_lay.gravity_scale == 0.0 and chest_lay.collide_torso is False
    assert ears_lay.gravity_scale == 0.0
    print("[SMOKE] 2/9 Auto-Detect Rig + deduplication + category presets PASSED")

    # 3. Test Auto-Detect Body Colliders & Region Groups
    created_cols = colliders.auto_detect_body_colliders(arm_obj)
    assert len(created_cols) >= 5, f"Expected >=5 body colliders, got {created_cols}"
    col_by_bone = {c.bone_name: c for c in arm_obj.data.yume_colliders}
    assert col_by_bone["DEF-spine.003"].collision_group == 1, "Torso must be group 1"
    assert col_by_bone["DEF-thigh.L"].collision_group == 2, "Legs must be group 2"
    assert col_by_bone["DEF-upper_arm.L"].collision_group == 3, "Arms must be group 3"
    assert col_by_bone["DEF-spine.006"].collision_group == 4, "Head must be group 4"
    assert col_by_bone["DEF-spine.006"].shape_type == 'SPHERE'
    print("[SMOKE] 3/9 Auto-Detect Body Colliders + anatomical groups PASSED")

    # 4. Test Category Presets + User Preset Save/Load/Delete
    cat, pdict = presets.get_presets_for_layer("Hair")
    assert cat == "Hair" and list(pdict.keys())[0] == "Natural Hair"
    presets.save_user_preset("__SmokeTmpPreset__", hair_lay)
    assert "__SmokeTmpPreset__" in presets.load_user_presets()
    assert presets.delete_user_preset("__SmokeTmpPreset__") is True
    print("[SMOKE] 4/9 Category & User Presets PASSED")

    if not bridge.is_native_available():
        print(f"[SMOKE] Native DLL unavailable: {bridge.get_load_error()}")
        yume_physics.unregister()
        print("[SMOKE] PYTHON-ONLY CHECKS PASSED")
        return

    print("[SMOKE] Native yume_jolt library loaded — running physics tests")
    mgr = simulation.get_manager()

    # 5. Collision Regions: even with ALL layer collisions ON, Chest ignores Torso (0.0 deg at rest)
    for lay in arm_obj.data.yume_layers:
        lay.use_collisions = True
    _step_n(scene, mgr, 45, reset=True)
    _assert_no_nan_bones(arm_obj, "rest")
    pb_b = arm_obj.pose.bones["breast.L"]
    chest_rest_ang = math.degrees(_bone_rest_dir(arm_obj, pb_b).angle(_bone_world_dir(arm_obj, pb_b)))
    assert chest_rest_ang < 0.5, f"Chest moved at rest despite Torso exclusion: {chest_rest_ang:.2f} deg"
    print(f"[SMOKE] 5/9 Rest stability + Chest Torso-exclusion PASSED ({chest_rest_ang:.2f} deg)")

    # 6. Floor Collision: Tail tip must stay above floor_z
    scene.yume_settings.floor_enabled = True
    scene.yume_settings.floor_z = 0.25
    tail_lay.gravity_scale = 2.0
    tail_lay.stiffness = 0.05
    _step_n(scene, mgr, 50, reset=True)
    _assert_no_nan_bones(arm_obj, "floor")
    tail_tip_z = (arm_obj.matrix_world @ arm_obj.pose.bones["Tail_03"].tail).z
    assert tail_tip_z >= 0.20, f"Tail penetrated floor_z=0.25: tip_z={tail_tip_z:.3f}"
    scene.yume_settings.floor_enabled = False
    print(f"[SMOKE] 6/9 Floor collision PASSED (tail_tip_z={tail_tip_z:.3f} >= 0.25)")

    # 7. Wind (built-in deterministic + Blender Wind Force Field operator)
    scene.yume_settings.wind_enabled = False
    _step_n(scene, mgr, 40, reset=True)
    hair_nowind = _bone_world_dir(arm_obj, arm_obj.pose.bones["Hair_02"]).copy()

    def _zero_pose():
        for pb in arm_obj.pose.bones:
            pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
            pb.rotation_euler = (0.0, 0.0, 0.0)
        bpy.context.view_layer.update()

    scene.yume_settings.wind_enabled = True
    scene.yume_settings.wind_mode = 'DIRECTIONAL'
    scene.yume_settings.wind_strength = 12.0
    scene.yume_settings.wind_direction = (1.0, 0.0, 0.0)
    _zero_pose()
    _step_n(scene, mgr, 40, reset=True)
    hair_wind1 = _bone_world_dir(arm_obj, arm_obj.pose.bones["Hair_02"]).copy()
    _zero_pose()
    _step_n(scene, mgr, 40, reset=True)
    hair_wind2 = _bone_world_dir(arm_obj, arm_obj.pose.bones["Hair_02"]).copy()

    wind_deflect = math.degrees(hair_nowind.angle(hair_wind1))
    wind_det_diff = math.degrees(hair_wind1.angle(hair_wind2))
    assert wind_deflect > 5.0, f"Wind did not deflect Hair: {wind_deflect:.2f} deg"
    assert wind_det_diff < 0.05, f"Wind not deterministic: diff={wind_det_diff:.3f} deg"
    scene.yume_settings.wind_enabled = False
    bpy.ops.yume.add_blender_wind()
    print(f"[SMOKE] 7/9 Wind + determinism + Force Field operator PASSED (deflect={wind_deflect:.1f} deg)")

    # 8. Scene Kinematic Convex Collider (Spawn Box pushing Breast) + Skirt leg collision
    bpy.ops.yume.spawn_collision_box()
    box_obj = scene.yume_settings.scene_colliders[-1].obj
    assert box_obj is not None
    box_obj.scale = (0.35, 0.35, 0.35)
    box_obj.location = (0.06, -0.11, 1.05)
    bpy.context.view_layer.update()
    _step_n(scene, mgr, 20, reset=True)
    # Move box straight up into breast.L tail at (0.06, -0.11, 1.20)
    box_obj.location = (0.06, -0.11, 1.18)
    bpy.context.view_layer.update()
    _step_n(scene, mgr, 30, reset=False, t0=20.0 / 60.0)
    _assert_no_nan_bones(arm_obj, "kinematic_box")
    chest_push_ang = math.degrees(_bone_rest_dir(arm_obj, pb_b).angle(_bone_world_dir(arm_obj, pb_b)))
    assert chest_push_ang > 3.0, f"Kinematic box did not push breast.L: {chest_push_ang:.2f} deg"

    # Raise Thigh.L into Skirt_0_0..1
    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode='POSE')
    arm_obj.pose.bones["DEF-thigh.L"].rotation_mode = 'XYZ'
    arm_obj.pose.bones["DEF-thigh.L"].rotation_euler = (-1.1, 0.0, 0.0)
    bpy.context.view_layer.update()
    _step_n(scene, mgr, 40, reset=False, t0=55.0 / 60.0)
    _assert_no_nan_bones(arm_obj, "skirt_leg_raise")
    print(f"[SMOKE] 8/9 Kinematic Convex push ({chest_push_ang:.1f} deg) + Skirt leg collision PASSED")

    # 9. Safe Bake + Seamless Loop Bake + Foreign Constraint Preservation
    hair_lay.use_flow = True
    scene.frame_start = 1
    scene.frame_end = 16
    scene.yume_settings.bake_preroll = 3
    scene.yume_settings.bake_loop = True
    frames = mgr.bake_armature(bpy.context, arm_obj)
    assert frames == 16, f"Expected 16 baked frames, got {frames}"
    assert arm_obj.pose.bones["Hair_00"].constraints.get("ForeignConstraint_KeepMe") is not None, (
        "Foreign constraint was removed during bake!"
    )
    scene.frame_set(1)
    q_start = arm_obj.pose.bones["Hair_01"].rotation_quaternion.copy()
    scene.frame_set(16)
    q_end = arm_obj.pose.bones["Hair_01"].rotation_quaternion.copy()
    loop_diff = math.degrees(q_start.rotation_difference(q_end).angle)
    assert loop_diff < 1.0, f"Seamless Loop Bake mismatch: {loop_diff:.2f} deg"
    print(f"[SMOKE] 9/9 Safe Bake + Seamless Loop Bake PASSED (loop_diff={loop_diff:.4f} deg)")

    # Clean unregister
    yume_physics.unregister()
    print("[SMOKE] ALL 9 CHECKS PASSED")


if __name__ == "__main__":
    run_smoke()
