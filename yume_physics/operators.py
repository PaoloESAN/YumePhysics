import math
import time
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from mathutils import Vector

from . import auto_detect, bridge, colliders, compat, presets, simulation


def _redraw_view3d(context) -> None:
    if getattr(context, "screen", None):
        for area in context.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def _get_selected_pose_bones(context):
    arm_obj = context.active_object
    if not arm_obj or arm_obj.type != 'ARMATURE':
        return []
    return [pb for pb in arm_obj.pose.bones if compat.is_pose_bone_selected(pb)]


def _collect_chain_from_root(root_pb):
    """Collect linear chain starting at root_pb (or branching descendants if single child)."""
    chain = [root_pb]
    curr = root_pb
    while len(curr.children) == 1:
        curr = curr.children[0]
        chain.append(curr)
    return chain


def _collect_subtree(root_pb):
    out = [root_pb]
    for ch in root_pb.children:
        out.extend(_collect_subtree(ch))
    return out


_LAYER_CATEGORY_ITEMS = [
    ('Hair', "Hair", "Natural hair physics preset", 'STRANDS', 0),
    ('Skirt', "Skirt", "Skirt physics with cloth links and collisions", 'MOD_CLOTH', 1),
    ('Clothes', "Clothes", "Sleeves, ribbons, capes, and coats", 'MOD_CLOTH', 2),
    ('Chest', "Chest", "Subtle, natural chest physics", 'META_BALL', 3),
    ('Tail', "Tail", "Fluffy tail physics preset", 'OUTLINER_OB_ARMATURE', 4),
    ('Ears', "Ears", "Soft upright ears preset", 'SOUND', 5),
    ('Accessories', "Accessories", "Charms, pendants, bells, and wings", 'GROUP_BONE', 6),
    ('CUSTOM', "Custom Name...", "Enter a custom layer name", 'GREASEPENCIL', 7),
]

_CATEGORY_DEFAULT_PRESETS = {
    "Hair": "Natural Hair",
    "Skirt": "Natural Skirt",
    "Clothes": "Sleeves / Ribbons",
    "Chest": "Subtle / Natural",
    "Tail": "Fluffy Tail",
    "Ears": "Soft Ears",
    "Accessories": "Light Charm",
}


class YUME_OT_apply_physics(bpy.types.Operator):
    bl_idname = "yume.apply_physics"
    bl_label = "Apply Physics"
    bl_description = "Add physics to the selected bones"
    bl_options = {'REGISTER', 'UNDO'}

    layer_category: EnumProperty(
        name="Category",
        items=_LAYER_CATEGORY_ITEMS,
        default='Hair',
        description="Pick a category (applies its default preset) or enter a custom name",
    )
    layer_name: StringProperty(
        name="Custom Name",
        default="Main",
        description="Custom name for the physics layer",
    )

    def invoke(self, context, event):
        arm = context.active_object
        if arm and arm.type == 'ARMATURE' and len(arm.data.yume_layers) > 0:
            idx = max(0, min(len(arm.data.yume_layers) - 1, arm.data.yume_layer_index))
            active_name = arm.data.yume_layers[idx].name
            if active_name in _CATEGORY_DEFAULT_PRESETS:
                self.layer_category = active_name
            else:
                self.layer_category = 'CUSTOM'
                self.layer_name = active_name
        return context.window_manager.invoke_props_dialog(self, width=280)

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "layer_category", text="Category")
        if self.layer_category == 'CUSTOM':
            layout.prop(self, "layer_name", text="Name")

    def execute(self, context):
        arm = context.active_object
        bones = _get_selected_pose_bones(context)
        if not arm or arm.type != 'ARMATURE' or not bones:
            self.report({'WARNING'}, "Select one or more pose bones first")
            return {'CANCELLED'}

        if self.layer_category == 'CUSTOM':
            lname = self.layer_name.strip() or "Main"
            preset_key = ""
        else:
            lname = self.layer_category
            preset_key = _CATEGORY_DEFAULT_PRESETS.get(lname, "")

        auto_detect.ensure_layer(arm, lname, preset_key=preset_key)
        for pb in bones:
            pb.yume_enabled = True
            pb.yume_layer = lname

        simulation.mark_all_dirty()
        _redraw_view3d(context)
        self.report({'INFO'}, f"Applied Yume Physics to {len(bones)} bone(s) in '{lname}'")
        return {'FINISHED'}


class YUME_OT_setup_chain(bpy.types.Operator):
    bl_idname = "yume.setup_chain"
    bl_label = "Setup Chain"
    bl_description = "Add physics to whole bone chains starting from the selected root bones"
    bl_options = {'REGISTER', 'UNDO'}

    layer_category: EnumProperty(
        name="Category",
        items=_LAYER_CATEGORY_ITEMS,
        default='Hair',
        description="Pick a category (applies its default preset) or enter a custom name",
    )
    layer_name: StringProperty(
        name="Custom Name",
        default="Main",
        description="Custom name for the physics layer",
    )
    include_branches: BoolProperty(
        name="Include Branches",
        default=True,
        description="Include side branches along the chain",
    )

    def invoke(self, context, event):
        arm = context.active_object
        if arm and arm.type == 'ARMATURE' and len(arm.data.yume_layers) > 0:
            idx = max(0, min(len(arm.data.yume_layers) - 1, arm.data.yume_layer_index))
            active_name = arm.data.yume_layers[idx].name
            if active_name in _CATEGORY_DEFAULT_PRESETS:
                self.layer_category = active_name
            else:
                self.layer_category = 'CUSTOM'
                self.layer_name = active_name
        return context.window_manager.invoke_props_dialog(self, width=280)

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "layer_category", text="Category")
        if self.layer_category == 'CUSTOM':
            layout.prop(self, "layer_name", text="Name")
        layout.prop(self, "include_branches")

    def execute(self, context):
        arm = context.active_object
        roots = _get_selected_pose_bones(context)
        if not arm or arm.type != 'ARMATURE' or not roots:
            self.report({'WARNING'}, "Select the root bone(s) of your chain")
            return {'CANCELLED'}

        if self.layer_category == 'CUSTOM':
            lname = self.layer_name.strip() or "Main"
            preset_key = ""
        else:
            lname = self.layer_category
            preset_key = _CATEGORY_DEFAULT_PRESETS.get(lname, "")

        auto_detect.ensure_layer(arm, lname, preset_key=preset_key)

        applied = set()
        for r in roots:
            chain = _collect_subtree(r) if self.include_branches else _collect_chain_from_root(r)
            for pb in chain:
                pb.yume_enabled = True
                pb.yume_layer = lname
                applied.add(pb.name)

        simulation.mark_all_dirty()
        _redraw_view3d(context)
        self.report({'INFO'}, f"Chain setup: {len(applied)} bone(s) added to '{lname}'")
        return {'FINISHED'}


class YUME_OT_auto_detect_rig(bpy.types.Operator):
    bl_idname = "yume.auto_detect_rig"
    bl_label = "Auto-Detect Rig"
    bl_description = "Automatically find hair, skirt, clothes, chest, tail, ear, and accessory bones"
    bl_options = {'REGISTER', 'UNDO'}

    use_hair: BoolProperty(name="Hair", default=True, description="Add physics to detected hair bones")
    use_skirt: BoolProperty(name="Skirt", default=True, description="Add physics and cloth panels to detected skirt bones")
    use_tail: BoolProperty(name="Tail", default=True, description="Add physics to detected tail bones")
    use_clothes: BoolProperty(name="Clothes", default=True, description="Add physics to detected sleeves, ribbons, and capes")
    use_chest: BoolProperty(name="Chest", default=True, description="Add physics to detected chest bones")
    use_ears: BoolProperty(name="Ears", default=True, description="Add physics to detected ear bones")
    use_accessories: BoolProperty(name="Accessories", default=True, description="Add physics to detected charms, bells, and accessories")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=280)

    def draw(self, context):
        layout = self.layout
        arm = context.active_object
        candidates = auto_detect.detect_physics_candidates(arm) if arm else {}

        if not candidates:
            layout.label(text="No matching bone names detected.", icon='INFO')
            return

        layout.label(text="Select categories to enable:", icon='AUTO')
        mapping = (
            ("Hair", "use_hair"),
            ("Skirt", "use_skirt"),
            ("Tail", "use_tail"),
            ("Clothes", "use_clothes"),
            ("Chest", "use_chest"),
            ("Ears", "use_ears"),
            ("Accessories", "use_accessories"),
        )
        for cat, prop in mapping:
            count = len(candidates.get(cat, []))
            if count > 0:
                layout.prop(self, prop, text=f"{cat} ({count} bones)")

    def execute(self, context):
        arm = context.active_object
        if not arm or arm.type != 'ARMATURE':
            return {'CANCELLED'}

        candidates = auto_detect.detect_physics_candidates(arm)
        enabled_cats = {
            "Hair": (self.use_hair, "Natural Hair"),
            "Skirt": (self.use_skirt, "Natural Skirt"),
            "Tail": (self.use_tail, "Fluffy Tail"),
            "Clothes": (self.use_clothes, "Sleeves / Ribbons"),
            "Chest": (self.use_chest, "Subtle / Natural"),
            "Ears": (self.use_ears, "Soft Ears"),
            "Accessories": (self.use_accessories, "Light Charm"),
        }

        total = 0
        for cat, bone_names in candidates.items():
            allow, preset_key = enabled_cats.get(cat, (False, ""))
            if not allow or not bone_names:
                continue
            auto_detect.ensure_layer(arm, cat, preset_key=preset_key)
            for bname in bone_names:
                pb = arm.pose.bones.get(bname)
                if pb is not None:
                    pb.yume_enabled = True
                    pb.yume_layer = cat
                    total += 1

        simulation.mark_all_dirty()
        _redraw_view3d(context)
        self.report({'INFO'}, f"Auto-detected and enabled {total} bone(s)")
        return {'FINISHED'}


class YUME_OT_remove_selected(bpy.types.Operator):
    bl_idname = "yume.remove_selected"
    bl_label = "Remove Physics"
    bl_description = "Remove physics from the selected bones"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        arm = context.active_object
        bones = _get_selected_pose_bones(context)
        for pb in bones:
            pb.yume_enabled = False
        if arm and arm.type == 'ARMATURE' and bones:
            simulation.restore_conflicting_constraints(arm, [pb.name for pb in bones])
        simulation.mark_all_dirty()
        _redraw_view3d(context)
        return {'FINISHED'}


class YUME_OT_remove_all(bpy.types.Operator):
    bl_idname = "yume.remove_all"
    bl_label = "Clear Rig"
    bl_description = "Remove all physics layers and restore the character's original pose"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        arm = context.active_object
        if not arm or arm.type != 'ARMATURE':
            return {'CANCELLED'}
        mgr = simulation.get_manager()
        mgr.restore_base_pose(arm)
        st = mgr.states.get(arm.name)
        if st is not None:
            st.saved_base_rotations.clear()
            st.saved_base_locations.clear()
        if not mgr.realtime_active:
            mgr.realtime_paused = False
            mgr.realtime_elapsed = 0.0
        for pb in arm.pose.bones:
            pb.yume_enabled = False
        simulation.restore_conflicting_constraints(arm)
        arm.data.yume_layers.clear()
        arm.data.yume_layer_index = 0
        simulation.mark_all_dirty()
        _redraw_view3d(context)
        return {'FINISHED'}


class YUME_OT_layer_add(bpy.types.Operator):
    bl_idname = "yume.layer_add"
    bl_label = "Add Layer"
    bl_description = "Add a new empty physics layer"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        arm = context.active_object
        if not arm or arm.type != 'ARMATURE':
            return {'CANCELLED'}
        idx = len(arm.data.yume_layers) + 1
        auto_detect.ensure_layer(arm, f"Layer {idx}")
        return {'FINISHED'}


class YUME_OT_layer_remove(bpy.types.Operator):
    bl_idname = "yume.layer_remove"
    bl_label = "Remove Layer"
    bl_description = "Delete this layer and remove physics from its bones"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        arm = context.active_object
        if not arm or arm.type != 'ARMATURE' or len(arm.data.yume_layers) == 0:
            return {'CANCELLED'}
        idx = arm.data.yume_layer_index
        lname = arm.data.yume_layers[idx].name
        removed_names = []
        for pb in arm.pose.bones:
            if pb.yume_enabled and pb.yume_layer == lname:
                pb.yume_enabled = False
                removed_names.append(pb.name)
        if removed_names:
            simulation.restore_conflicting_constraints(arm, removed_names)
        arm.data.yume_layers.remove(idx)
        arm.data.yume_layer_index = max(0, min(idx, len(arm.data.yume_layers) - 1))
        simulation.mark_all_dirty()
        _redraw_view3d(context)
        return {'FINISHED'}


class YUME_OT_layer_select_bones(bpy.types.Operator):
    bl_idname = "yume.layer_select_bones"
    bl_label = "Select Layer Bones"
    bl_description = "Select all bones in this layer"
    bl_options = {'REGISTER', 'UNDO'}

    layer_name: StringProperty(description="Layer whose bones will be selected")

    @classmethod
    def description(cls, context, properties):
        if getattr(properties, "layer_name", ""):
            return f"Select all bones in '{properties.layer_name}'"
        return cls.bl_description

    def execute(self, context):
        arm = context.active_object
        if not arm or arm.type != 'ARMATURE':
            return {'CANCELLED'}
        for pb in arm.pose.bones:
            compat.set_pose_bone_selected(pb, pb.yume_enabled and pb.yume_layer == self.layer_name)
        return {'FINISHED'}


class YUME_OT_collider_autogen(bpy.types.Operator):
    bl_idname = "yume.collider_autogen"
    bl_label = "Add Bone Collider"
    bl_description = "Add colliders to the selected bones, or select an existing collider"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        arm = context.active_object
        if not arm or arm.type != 'ARMATURE':
            self.report({'WARNING'}, "Select an Armature in Pose Mode first")
            return {'CANCELLED'}
        bones = _get_selected_pose_bones(context)
        if not bones and context.active_pose_bone is not None:
            bones = [context.active_pose_bone]
        if not bones:
            self.report({'WARNING'}, "Select one or more pose bones first")
            return {'CANCELLED'}

        added = 0
        last_idx = arm.data.yume_collider_index
        for pb in bones:
            found_idx = -1
            for idx, c in enumerate(arm.data.yume_colliders):
                if c.bone_name == pb.name:
                    found_idx = idx
                    break
            if found_idx >= 0:
                last_idx = found_idx
            else:
                colliders.add_bone_collider(arm, pb)
                last_idx = len(arm.data.yume_colliders) - 1
                added += 1

        arm.data.yume_collider_index = max(0, min(last_idx, len(arm.data.yume_colliders) - 1))
        if added > 0:
            for layer in arm.data.yume_layers:
                layer.use_collisions = True
            simulation.mark_all_dirty()
            self.report({'INFO'}, f"Added {added} bone collider(s)")
        else:
            self.report({'INFO'}, f"Selected existing collider for '{bones[-1].name}'")
        _redraw_view3d(context)
        return {'FINISHED'}


class YUME_OT_collider_autodetect_body(bpy.types.Operator):
    bl_idname = "yume.collider_autodetect_body"
    bl_label = "Auto-Detect Body Colliders"
    bl_description = "Automatically create body colliders (torso, legs, arms, head) for this character"
    bl_options = {'REGISTER', 'UNDO'}

    use_torso: BoolProperty(name="Torso / Spine", default=True, description="Create colliders for the torso and spine")
    use_legs: BoolProperty(name="Legs (Thighs & Shins)", default=True, description="Create colliders for the thighs and lower legs")
    use_arms: BoolProperty(name="Arms (Upper Arms & Forearms)", default=True, description="Create colliders for the upper arms and forearms")
    use_head: BoolProperty(name="Head / Neck", default=True, description="Create colliders for the head and neck")
    enable_on_layers: BoolProperty(
        name="Enable Collisions on All Layers",
        default=True,
        description="Turn on collisions for all existing physics layers",
    )

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=280)

    def draw(self, context):
        layout = self.layout
        layout.label(text="Select body regions to generate colliders:", icon='MOD_PHYSICS')
        col = layout.column(align=True)
        col.prop(self, "use_torso")
        col.prop(self, "use_legs")
        col.prop(self, "use_arms")
        col.prop(self, "use_head")
        layout.separator()
        layout.prop(self, "enable_on_layers")

    def execute(self, context):
        arm = context.active_object
        if not arm or arm.type != 'ARMATURE':
            self.report({'WARNING'}, "Select an Armature first")
            return {'CANCELLED'}
        created = colliders.auto_detect_body_colliders(
            arm,
            use_torso=self.use_torso,
            use_legs=self.use_legs,
            use_arms=self.use_arms,
            use_head=self.use_head,
        )
        if self.enable_on_layers:
            for layer in arm.data.yume_layers:
                layer.use_collisions = True
        simulation.mark_all_dirty()
        _redraw_view3d(context)
        if not created:
            self.report({'WARNING'}, "No matching body bones detected for selected regions")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Auto-detected {len(created)} body collider(s)")
        return {'FINISHED'}


class YUME_OT_enable_all_layer_collisions(bpy.types.Operator):
    bl_idname = "yume.enable_all_layer_collisions"
    bl_label = "Enable Collisions on All Layers"
    bl_description = "Turn on collisions for every layer"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        arm = context.active_object
        if not arm or arm.type != 'ARMATURE':
            return {'CANCELLED'}
        for layer in arm.data.yume_layers:
            layer.use_collisions = True
        simulation.mark_all_dirty()
        return {'FINISHED'}


class YUME_OT_collider_mirror(bpy.types.Operator):
    bl_idname = "yume.collider_mirror"
    bl_label = "Mirror Colliders (.L <-> .R)"
    bl_description = "Mirror bone colliders between left (.L) and right (.R) sides"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        arm = context.active_object
        if not arm or arm.type != 'ARMATURE':
            return {'CANCELLED'}
        n = colliders.mirror_bone_colliders(arm)
        simulation.mark_all_dirty()
        self.report({'INFO'}, f"Mirrored {n} collider(s)")
        return {'FINISHED'}


class YUME_OT_collider_remove(bpy.types.Operator):
    bl_idname = "yume.collider_remove"
    bl_label = "Remove Bone Collider"
    bl_description = "Remove the selected bone collider"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        arm = context.active_object
        if not arm or arm.type != 'ARMATURE' or len(arm.data.yume_colliders) == 0:
            return {'CANCELLED'}
        idx = arm.data.yume_collider_index
        arm.data.yume_colliders.remove(idx)
        arm.data.yume_collider_index = max(0, min(idx, len(arm.data.yume_colliders) - 1))
        simulation.mark_all_dirty()
        _redraw_view3d(context)
        return {'FINISHED'}


class YUME_OT_collider_clear_all(bpy.types.Operator):
    bl_idname = "yume.collider_clear_all"
    bl_label = "Clear Bone Colliders"
    bl_description = "Remove all body colliders from this rig"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        arm = context.active_object
        if not arm or arm.type != 'ARMATURE':
            return {'CANCELLED'}
        arm.data.yume_colliders.clear()
        arm.data.yume_collider_index = 0
        simulation.mark_all_dirty()
        _redraw_view3d(context)
        return {'FINISHED'}


class YUME_OT_collider_pick_active(bpy.types.Operator):
    bl_idname = "yume.collider_pick_active"
    bl_label = "Pick Active Bone"
    bl_description = "Select or create the collider for the active bone"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        arm = context.active_object
        pb = context.active_pose_bone
        if not arm or arm.type != 'ARMATURE' or pb is None:
            self.report({'WARNING'}, "Select a bone in Pose Mode first")
            return {'CANCELLED'}
        for idx, c in enumerate(arm.data.yume_colliders):
            if c.bone_name == pb.name:
                arm.data.yume_collider_index = idx
                self.report({'INFO'}, f"Selected collider for '{pb.name}' (highlighted yellow)")
                return {'FINISHED'}
        colliders.add_bone_collider(arm, pb)
        simulation.mark_all_dirty()
        self.report({'INFO'}, f"Created collider for '{pb.name}'")
        return {'FINISHED'}


class YUME_OT_spawn_collision_box(bpy.types.Operator):
    bl_idname = "yume.spawn_collision_box"
    bl_label = "Spawn Collision Box"
    bl_description = "Create a wireframe box collider you can move, scale, or parent to any bone"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        prev_active = context.active_object
        prev_mode = context.mode
        loc = Vector((0.0, 0.0, 0.8))
        if prev_active is not None:
            loc = prev_active.location + Vector((0.0, -0.35, 0.8))

        if prev_mode != 'OBJECT' and prev_active is not None:
            bpy.ops.object.mode_set(mode='OBJECT')

        bpy.ops.mesh.primitive_cube_add(size=0.35, location=loc)
        box_obj = context.active_object
        box_obj.name = "Yume_Collision_Box"
        box_obj.display_type = 'WIRE'
        box_obj.hide_render = True

        settings = context.scene.yume_settings
        item = settings.scene_colliders.add()
        item.obj = box_obj
        item.enabled = True
        item.mode = 'KINEMATIC_CONVEX'
        settings.scene_collider_index = len(settings.scene_colliders) - 1

        simulation.mark_all_dirty()
        self.report({'INFO'}, "Spawned 'Yume_Collision_Box' (move/scale with G/S/R or parent to a bone)")
        return {'FINISHED'}


class YUME_OT_scene_collider_add(bpy.types.Operator):
    bl_idname = "yume.scene_collider_add"
    bl_label = "Add Selected Mesh Collider"
    bl_description = "Add the selected mesh objects as colliders (walls, props, furniture)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = context.scene.yume_settings
        existing = {c.obj for c in settings.scene_colliders if c.obj is not None}
        added = 0
        for obj in context.selected_objects:
            if obj.type == 'MESH' and obj not in existing:
                item = settings.scene_colliders.add()
                item.obj = obj
                item.enabled = True
                settings.scene_collider_index = len(settings.scene_colliders) - 1
                added += 1
        simulation.mark_all_dirty()
        if added == 0:
            self.report({'WARNING'}, "Select one or more Mesh objects in Object Mode")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Added {added} scene collider(s)")
        return {'FINISHED'}


class YUME_OT_scene_collider_remove(bpy.types.Operator):
    bl_idname = "yume.scene_collider_remove"
    bl_label = "Remove Scene Collider"
    bl_description = "Remove the selected object from colliders (keeps the object in the scene)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = context.scene.yume_settings
        if len(settings.scene_colliders) == 0:
            return {'CANCELLED'}
        idx = settings.scene_collider_index
        settings.scene_colliders.remove(idx)
        settings.scene_collider_index = max(0, min(idx, len(settings.scene_colliders) - 1))
        simulation.mark_all_dirty()
        return {'FINISHED'}


class YUME_OT_apply_preset(bpy.types.Operator):
    bl_idname = "yume.apply_preset"
    bl_label = "Apply Preset"
    bl_description = "Apply a preset to the active layer"
    bl_options = {'REGISTER', 'UNDO'}

    preset_name: StringProperty(description="Preset to apply to the active layer")

    @classmethod
    def description(cls, context, properties):
        if getattr(properties, "preset_name", ""):
            return f"Apply the '{properties.preset_name}' preset to the active layer"
        return cls.bl_description

    def execute(self, context):
        arm = context.active_object
        if not arm or arm.type != 'ARMATURE' or len(arm.data.yume_layers) == 0:
            return {'CANCELLED'}
        layer = arm.data.yume_layers[arm.data.yume_layer_index]
        presets.apply_builtin_preset_to_layer(layer, self.preset_name)
        simulation.mark_all_dirty()
        self.report({'INFO'}, f"Applied preset '{self.preset_name}' to '{layer.name}'")
        return {'FINISHED'}


class YUME_OT_save_preset(bpy.types.Operator):
    bl_idname = "yume.save_preset"
    bl_label = "Save Preset"
    bl_description = "Save the active layer's settings as a custom preset"
    bl_options = {'REGISTER'}

    preset_name: StringProperty(
        name="Preset Name",
        default="My Preset",
        description="Name for your custom preset",
    )

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=260)

    def execute(self, context):
        arm = context.active_object
        if not arm or arm.type != 'ARMATURE' or len(arm.data.yume_layers) == 0:
            return {'CANCELLED'}
        name = self.preset_name.strip()
        if not name:
            return {'CANCELLED'}
        layer = arm.data.yume_layers[arm.data.yume_layer_index]
        presets.save_user_preset(name, layer)
        self.report({'INFO'}, f"Saved preset '{name}'")
        return {'FINISHED'}


class YUME_OT_reset(bpy.types.Operator):
    bl_idname = "yume.reset"
    bl_label = "Reset Simulation"
    bl_description = "Reset physics and return bones to their original pose"

    def execute(self, context):
        mgr = simulation.get_manager()
        depsgraph = context.evaluated_depsgraph_get()
        for obj in context.scene.objects:
            if obj.type == 'ARMATURE':
                mgr.reset_armature(context.scene, depsgraph, obj, restore_pose=True)
                if not mgr.realtime_active:
                    st = mgr.states.get(obj.name)
                    if st is not None:
                        st.saved_base_rotations.clear()
                        st.saved_base_locations.clear()
        mgr.last_frame = None
        mgr.realtime_elapsed = 0.0
        now = time.monotonic()
        mgr.realtime_start_time = now
        mgr.last_realtime_tick = now
        if not mgr.realtime_active:
            mgr.realtime_paused = False
        _redraw_view3d(context)
        return {'FINISHED'}


class YUME_OT_toggle_realtime(bpy.types.Operator):
    bl_idname = "yume.toggle_realtime"
    bl_label = "Toggle Real-time"
    bl_description = "Start or pause live physics preview (pausing keeps the current pose)"

    _timer = None

    @classmethod
    def description(cls, context, properties):
        mgr = simulation.get_manager()
        if mgr.realtime_active:
            return "Pause live physics and keep bones in their current pose"
        if mgr.realtime_paused:
            return "Resume live physics from the current paused pose"
        return "Start live physics preview in the 3D Viewport"

    def modal(self, context, event):
        mgr = simulation.get_manager()
        if not mgr.realtime_active:
            self._finish(context)
            return {'CANCELLED'}

        if event.type == 'TIMER':
            if mgr.is_rendering or (hasattr(bpy.app, "is_job_running") and bpy.app.is_job_running('RENDER')):
                return {'PASS_THROUGH'}
            now = time.monotonic()
            dt = max(1e-4, min(0.05, now - mgr.last_realtime_tick))
            mgr.last_realtime_tick = now
            mgr.realtime_elapsed += dt
            sim_time = mgr.realtime_elapsed
            depsgraph = context.evaluated_depsgraph_get()
            try:
                mgr.step_scene(context.scene, depsgraph, dt, sim_time, is_reset=False)
            except ReferenceError:
                mgr.mark_all_dirty()
            _redraw_view3d(context)

        return {'PASS_THROUGH'}

    def _finish(self, context):
        wm = context.window_manager
        if self._timer is not None:
            wm.event_timer_remove(self._timer)
            self._timer = None
        _redraw_view3d(context)

    def execute(self, context):
        mgr = simulation.get_manager()
        if mgr.realtime_active:
            mgr.realtime_active = False
            mgr.realtime_paused = True
            _redraw_view3d(context)
            return {'FINISHED'}

        if not bridge.is_native_available():
            self.report({'ERROR'}, bridge.get_load_error())
            return {'CANCELLED'}

        resuming = mgr.realtime_paused
        for obj in context.scene.objects:
            if obj.type == 'ARMATURE':
                mgr.save_base_pose(obj, overwrite=not resuming)

        mgr.realtime_active = True
        mgr.realtime_paused = False
        now = time.monotonic()
        mgr.realtime_start_time = now
        mgr.last_realtime_tick = now
        if not resuming:
            mgr.realtime_elapsed = 0.0
            mgr.mark_all_dirty()

        wm = context.window_manager
        self._timer = wm.event_timer_add(1.0 / 60.0, window=context.window)
        wm.modal_handler_add(self)
        _redraw_view3d(context)
        return {'RUNNING_MODAL'}


class YUME_OT_wind_set_angles(bpy.types.Operator):
    bl_idname = "yume.wind_set_angles"
    bl_label = "Set Wind Direction"
    bl_description = "Set wind direction to a quick preset"
    bl_options = {'REGISTER', 'UNDO'}

    yaw: FloatProperty(default=0.0, description="Horizontal wind angle in degrees")
    pitch: FloatProperty(default=0.0, description="Vertical wind tilt in degrees")

    @classmethod
    def description(cls, context, properties):
        yaw = round(getattr(properties, "yaw", 0.0))
        pitch = round(getattr(properties, "pitch", 0.0))
        if pitch == 0:
            labels = {
                0: "Blow wind toward +X (Right)",
                180: "Blow wind toward -X (Left)",
                -180: "Blow wind toward -X (Left)",
                90: "Blow wind toward Front (+Y)",
                -90: "Blow wind toward Back (-Y)",
            }
            if yaw in labels:
                return labels[yaw]
        return f"Point wind to Yaw {yaw}°, Pitch {pitch}°"

    def execute(self, context):
        s = context.scene.yume_settings
        s.wind_object = None
        s.wind_yaw = self.yaw
        s.wind_pitch = self.pitch
        return {'FINISHED'}


class YUME_OT_wind_from_view(bpy.types.Operator):
    bl_idname = "yume.wind_from_view"
    bl_label = "Wind From View"
    bl_description = "Point wind in the direction the viewport camera is looking"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        r3d = getattr(context, "region_data", None)
        if r3d is None:
            return {'CANCELLED'}
        # View forward vector (-Z in view space)
        fwd = (r3d.view_rotation @ Vector((0.0, 0.0, -1.0))).normalized()
        s = context.scene.yume_settings
        s.wind_object = None
        s.wind_yaw = math.degrees(math.atan2(fwd.y, fwd.x))
        s.wind_pitch = math.degrees(math.asin(max(-1.0, min(1.0, fwd.z))))
        return {'FINISHED'}


class YUME_OT_spawn_wind_arrow(bpy.types.Operator):
    bl_idname = "yume.spawn_wind_arrow"
    bl_label = "Spawn Wind Arrow"
    bl_description = "Create an arrow object you can rotate to aim the wind"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        s = context.scene.yume_settings
        arrow = bpy.data.objects.get("Yume_Wind_Arrow")
        if arrow is None:
            arrow = bpy.data.objects.new("Yume_Wind_Arrow", None)
            arrow.empty_display_type = 'SINGLE_ARROW'
            arrow.empty_display_size = 0.6
            context.scene.collection.objects.link(arrow)
            if context.active_object:
                arrow.location = context.active_object.location + Vector((0.0, 0.0, 1.85))
            else:
                arrow.location = Vector((0.0, 0.0, 1.5))

        wdir = simulation.get_effective_wind_direction(context.scene)
        arrow.rotation_mode = 'QUATERNION'
        arrow.rotation_quaternion = wdir.to_track_quat('Z', 'Y')
        s.wind_object = arrow
        s.wind_enabled = True
        self.report({'INFO'}, "Wind Arrow linked! Rotate 'Yume_Wind_Arrow' with R to steer wind live")
        return {'FINISHED'}


class YUME_OT_add_blender_wind(bpy.types.Operator):
    bl_idname = "yume.add_blender_wind"
    bl_label = "Add Blender Wind"
    bl_description = "Add a Blender Wind Force Field that Yume Physics reacts to"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        prev_active = context.active_object
        prev_mode = context.mode
        loc = Vector((-1.0, 0.0, 1.4))
        if prev_active is not None:
            loc = prev_active.location + Vector((-1.0, 0.0, 1.4))

        if prev_mode != 'OBJECT' and prev_active is not None:
            bpy.ops.object.mode_set(mode='OBJECT')

        bpy.ops.object.effector_add(type='WIND', location=loc, rotation=(0.0, math.radians(90.0), 0.0))
        wind_obj = context.active_object
        wind_obj.name = "Yume_Blender_Wind"
        wind_obj.field.strength = 6.0
        wind_obj.field.noise = 1.5

        # Restore previous Armature & Pose Mode so user doesn't lose selection if they were posing
        if prev_active is not None and prev_mode == 'POSE':
            context.view_layer.objects.active = prev_active
            bpy.ops.object.mode_set(mode='POSE')

        context.scene.yume_settings.use_blender_wind = True
        _redraw_view3d(context)
        self.report({'INFO'}, "Added Blender Force Field (Wind) — rotate/animate it and Yume reacts automatically")
        return {'FINISHED'}


class YUME_OT_bake(bpy.types.Operator):
    bl_idname = "yume.bake"
    bl_label = "Bake to Keyframes"
    bl_description = "Bake physics into keyframes for a chosen frame range, step, and layer scope"
    bl_options = {'REGISTER', 'UNDO'}

    use_custom_range: BoolProperty(
        name="Custom Frame Range",
        default=False,
        description="Bake a custom start and end frame instead of the scene timeline range",
    )
    frame_start: IntProperty(
        name="Start Frame",
        default=1,
        description="First frame to bake",
    )
    frame_end: IntProperty(
        name="End Frame",
        default=250,
        description="Last frame to bake",
    )
    frame_step: IntProperty(
        name="Frame Step",
        default=1,
        min=1,
        max=10,
        description="Insert a keyframe every N frames (1 = every frame, 2 = every 2nd frame)",
    )
    bake_target: EnumProperty(
        name="Bake Scope",
        description="Choose which bones or layers to bake into keyframes",
        items=[
            ('ALL_LAYERS', "All Active Layers", "Bake every enabled physics layer on this character"),
            ('ACTIVE_LAYER', "Active Layer Only", "Bake only the currently selected layer in the Layers list"),
            ('SELECTED_BONES', "Selected Bones Only", "Bake only the currently selected pose bones"),
        ],
        default='ALL_LAYERS',
    )
    bake_loop: BoolProperty(
        name="Seamless Loop",
        default=False,
        description="Warm up one full cycle and smoothly blend end-to-start for looping animations",
    )
    preroll: IntProperty(
        name="Pre-Roll Frames",
        default=15,
        min=0,
        max=120,
        description="Extra warm-up frames simulated before Start Frame so hair and cloth settle naturally",
    )
    overwrite_range: BoolProperty(
        name="Overwrite Existing Keys",
        default=True,
        description="Clear old rotation keyframes inside the baked range before writing new ones",
    )
    mute_layers: BoolProperty(
        name="Mute Baked Layers",
        default=True,
        description="Turn off live physics on baked layers so it doesn't stack on top of the keyframes",
    )

    def invoke(self, context, event):
        arm = context.active_object
        if not arm or arm.type != 'ARMATURE':
            self.report({'WARNING'}, "Select an Armature first")
            return {'CANCELLED'}
        scene = context.scene
        settings = scene.yume_settings
        if scene.use_preview_range:
            self.frame_start = int(scene.frame_preview_start)
            self.frame_end = int(scene.frame_preview_end)
        else:
            self.frame_start = int(scene.frame_start)
            self.frame_end = int(scene.frame_end)
        self.use_custom_range = True
        self.bake_loop = bool(settings.bake_loop)
        self.preroll = int(settings.bake_preroll)
        return context.window_manager.invoke_props_dialog(self, width=300)

    def draw(self, context):
        layout = self.layout
        arm = context.active_object

        # Frame Range
        box_r = layout.box()
        box_r.label(text="Frame Range", icon='TIME')
        row = box_r.row(align=True)
        row.prop(self, "frame_start", text="Start")
        row.prop(self, "frame_end", text="End")
        box_r.prop(self, "frame_step", text="Frame Step")

        # Scope
        box_s = layout.box()
        box_s.label(text="What to Bake", icon='BONE_DATA')
        box_s.prop(self, "bake_target", text="")
        if self.bake_target == 'ACTIVE_LAYER' and arm and arm.type == 'ARMATURE' and len(arm.data.yume_layers) > 0:
            idx = max(0, min(len(arm.data.yume_layers) - 1, arm.data.yume_layer_index))
            box_s.label(text=f"Layer: {arm.data.yume_layers[idx].name}", icon='INFO')
        elif self.bake_target == 'SELECTED_BONES':
            sel_n = sum(1 for pb in _get_selected_pose_bones(context) if pb.yume_enabled)
            box_s.label(text=f"Selected physics bones: {sel_n}", icon='INFO')

        # Options
        box_o = layout.box()
        box_o.label(text="Options", icon='PREFERENCES')
        box_o.prop(self, "bake_loop")
        if not self.bake_loop:
            box_o.prop(self, "preroll")
        box_o.prop(self, "overwrite_range")
        if self.bake_target != 'SELECTED_BONES':
            box_o.prop(self, "mute_layers")

    def execute(self, context):
        arm = context.active_object
        if not arm or arm.type != 'ARMATURE':
            self.report({'WARNING'}, "Select an Armature first")
            return {'CANCELLED'}
        if not bridge.is_native_available():
            self.report({'ERROR'}, bridge.get_load_error())
            return {'CANCELLED'}

        settings = context.scene.yume_settings
        if self.use_custom_range:
            settings.bake_loop = bool(self.bake_loop)
            settings.bake_preroll = int(self.preroll)

        layer_names = None
        bone_names = None
        if self.bake_target == 'ACTIVE_LAYER':
            if len(arm.data.yume_layers) == 0:
                self.report({'WARNING'}, "No physics layers found on this armature")
                return {'CANCELLED'}
            idx = max(0, min(len(arm.data.yume_layers) - 1, arm.data.yume_layer_index))
            layer_names = [arm.data.yume_layers[idx].name]
        elif self.bake_target == 'SELECTED_BONES':
            bone_names = [pb.name for pb in _get_selected_pose_bones(context) if pb.yume_enabled]
            if not bone_names:
                self.report({'WARNING'}, "Select one or more pose bones with physics enabled")
                return {'CANCELLED'}

        frames = simulation.get_manager().bake_armature(
            context,
            arm,
            layer_names=layer_names,
            bone_names=bone_names,
            frame_start=self.frame_start if self.use_custom_range else None,
            frame_end=self.frame_end if self.use_custom_range else None,
            frame_step=self.frame_step,
            preroll=self.preroll if self.use_custom_range else None,
            use_loop=self.bake_loop if self.use_custom_range else None,
            overwrite_range=self.overwrite_range,
            mute_layers=self.mute_layers,
        )
        if frames == 0:
            self.report({'WARNING'}, "No active physics bones to bake")
            return {'CANCELLED'}

        _redraw_view3d(context)
        self.report({'INFO'}, f"Baked {frames} keyframe(s) cleanly")
        return {'FINISHED'}


_CLASSES = (
    YUME_OT_apply_physics,
    YUME_OT_setup_chain,
    YUME_OT_auto_detect_rig,
    YUME_OT_remove_selected,
    YUME_OT_remove_all,
    YUME_OT_layer_add,
    YUME_OT_layer_remove,
    YUME_OT_layer_select_bones,
    YUME_OT_collider_autogen,
    YUME_OT_collider_autodetect_body,
    YUME_OT_enable_all_layer_collisions,
    YUME_OT_collider_mirror,
    YUME_OT_collider_remove,
    YUME_OT_collider_clear_all,
    YUME_OT_collider_pick_active,
    YUME_OT_scene_collider_add,
    YUME_OT_spawn_collision_box,
    YUME_OT_scene_collider_remove,
    YUME_OT_apply_preset,
    YUME_OT_save_preset,
    YUME_OT_reset,
    YUME_OT_toggle_realtime,
    YUME_OT_wind_set_angles,
    YUME_OT_wind_from_view,
    YUME_OT_spawn_wind_arrow,
    YUME_OT_add_blender_wind,
    YUME_OT_bake,
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
