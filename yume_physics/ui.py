import bpy

from . import auto_detect, bridge, presets, simulation


class YUME_UL_layers(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        arm = context.active_object
        count = sum(1 for pb in arm.pose.bones if pb.yume_enabled and pb.yume_layer == item.name)
        icon_name = auto_detect.get_layer_icon(item.name)

        split = layout.split(factor=0.54, align=True)
        left = split.row(align=True)
        left.prop(item, "enabled", text="")
        left.prop(item, "name", text="", emboss=False, icon=icon_name)

        right = split.row(align=True)
        right.alignment = 'RIGHT'

        badges = []
        if getattr(item, "use_wind", False):
            badges.append("W")
        if item.use_collisions:
            badges.append("C")
        suffix = f" {'/'.join(badges)}" if badges else ""
        right.label(text=f"({count}){suffix}")

        op = right.operator("yume.layer_select_bones", text="", icon='RESTRICT_SELECT_OFF', emboss=False)
        op.layer_name = item.name


class YUME_UL_bone_colliders(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        row.prop(item, "enabled", text="")
        shape_icon = 'MESH_UVSPHERE' if item.shape_type == 'SPHERE' else ('MESH_CUBE' if item.shape_type == 'BOX' else 'MESH_CAPSULE')
        row.label(text=item.bone_name or item.name, icon=shape_icon)


class YUME_UL_scene_colliders(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        row.prop(item, "enabled", text="")
        name = item.obj.name if item.obj else "<Missing>"
        row.label(text=name, icon='OBJECT_DATA')
        row.label(text="Static" if item.mode == 'STATIC_MESH' else "Anim")


class VIEW3D_PT_yume_main(bpy.types.Panel):
    bl_label = "Yume Physics"
    bl_idname = "VIEW3D_PT_yume_main"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Yume Physics"

    def draw(self, context):
        layout = self.layout
        settings = context.scene.yume_settings
        mgr = simulation.get_manager()

        if not bridge.is_native_available():
            warn = layout.box()
            warn.alert = True
            lib_name = bridge.get_expected_lib_path().name
            warn.label(text=f"Native engine error ({lib_name})", icon='ERROR')
            err = bridge.get_load_error()
            if err:
                warn.label(text=err[:68])

        # Playback / Real-time & Viewport Overlays
        box = layout.box()
        row = box.row(align=True)
        running = mgr.realtime_active
        paused = mgr.realtime_paused
        rt_label = "Pause Real-time" if running else ("Resume Real-time" if paused else "Start Real-time")
        row.operator(
            "yume.toggle_realtime",
            text=rt_label,
            icon='PAUSE' if running else 'PLAY',
            depress=running,
        )
        row.operator("yume.reset", text="", icon='FILE_REFRESH')

        row_vis = box.row(align=True)
        row_vis.prop(settings, "show_colliders", text="Colliders", toggle=True, icon='HIDE_OFF' if settings.show_colliders else 'HIDE_ON')
        row_vis.prop(settings, "show_cloth_panels", text="Panels", toggle=True, icon='MESH_GRID')
        row_vis.prop(settings, "show_guides", text="Guides", toggle=True, icon='FORCE_WIND')
        box.prop(settings, "show_advanced", text="Advanced Settings", toggle=True, icon='PREFERENCES')

        obj = context.active_object
        if not obj or obj.type != 'ARMATURE':
            layout.label(text="Select an Armature", icon='INFO')
            return

        # --- Auto-Detect ---
        auto_box = layout.box()
        auto_box.label(text="Auto-Detect", icon='SHADERFX')
        col_auto = auto_box.column(align=True)
        col_auto.operator("yume.auto_detect_rig", text="Auto-Detect Rig", icon='SHADERFX')
        col_auto.operator("yume.collider_autodetect_body", text="Auto-Detect Colliders", icon='MOD_PHYSICS')

        # --- Manual Setup ---
        man_box = layout.box()
        man_box.label(text="Manual Setup", icon='BONE_DATA')
        col_ops = man_box.column(align=True)
        if context.mode == 'POSE':
            row_setup = col_ops.row(align=True)
            row_setup.operator("yume.apply_physics", text="Apply Physics", icon='PHYSICS')
            row_setup.operator("yume.setup_chain", text="Setup Chain", icon='LINKED')
        row_rm = col_ops.row(align=True)
        if context.mode == 'POSE':
            row_rm.operator("yume.remove_selected", text="Remove Selected", icon='X')
        row_rm.operator("yume.remove_all", text="Clear Rig", icon='TRASH')

        # --- Bake ---
        bake_box = layout.box()
        bake_box.operator("yume.bake", text="Bake to Keyframes...", icon='ACTION_TWEAK')


def _draw_collapsible(layout, panel_id: str, settings, prop_name: str, title: str, icon: str, default_closed: bool = True):
    """Use native layout.panel on Blender 4.2+, with a clean collapsible header fallback for Blender 4.1."""
    if hasattr(layout, "panel"):
        header, body = layout.panel(panel_id, default_closed=default_closed)
        header.label(text=title, icon=icon)
        return body

    is_open = bool(getattr(settings, prop_name, not default_closed))
    row = layout.row(align=True)
    row.prop(
        settings, prop_name,
        text="",
        icon='TRIA_DOWN' if is_open else 'TRIA_RIGHT',
        emboss=False,
    )
    row.label(text=title, icon=icon)
    return layout.column() if is_open else None


class VIEW3D_PT_yume_layers(bpy.types.Panel):
    bl_label = "Layers"
    bl_idname = "VIEW3D_PT_yume_layers"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Yume Physics"

    @classmethod
    def poll(cls, context):
        return context.active_object is not None and context.active_object.type == 'ARMATURE'

    def draw(self, context):
        layout = self.layout
        arm = context.active_object
        arm_data = arm.data
        adv = context.scene.yume_settings.show_advanced

        row = layout.row()
        row.template_list("YUME_UL_layers", "", arm_data, "yume_layers", arm_data, "yume_layer_index", rows=4)
        col = row.column(align=True)
        col.operator("yume.layer_add", text="", icon='ADD')
        col.operator("yume.layer_remove", text="", icon='REMOVE')

        if len(arm_data.yume_layers) == 0:
            return

        idx = max(0, min(len(arm_data.yume_layers) - 1, arm_data.yume_layer_index))
        layer = arm_data.yume_layers[idx]

        # Per-Layer Module Toggles (Physics is always active on enabled layers) + Layer Influence
        mod_row = layout.row(align=True)
        mod_row.prop(layer, "use_wind", text="Wind", toggle=True, icon='FORCE_WIND')
        mod_row.prop(layer, "use_collisions", text="Collisions", toggle=True, icon='MOD_PHYSICS')
        layout.prop(layer, "influence", slider=True)
        if context.mode == 'POSE':
            apb = context.active_pose_bone
            if apb is not None and apb.yume_enabled:
                layout.prop(apb, "yume_influence", text=f"Bone ({apb.name})", slider=True)

        # --- Presets FIRST & expanded by default (filtered by active layer category) ---
        settings = context.scene.yume_settings
        cat_label, cat_presets = presets.get_presets_for_layer(layer.name)
        body = _draw_collapsible(
            layout, "yume_layer_presets", settings, "ui_show_presets",
            f"Presets ({cat_label})", 'PRESET', default_closed=False,
        )
        if body is not None:
            pr_box = body.box()
            grid = pr_box.grid_flow(columns=2, even_columns=True, align=True)
            for pname in cat_presets.keys():
                op = grid.operator("yume.apply_preset", text=pname)
                op.preset_name = pname

            user_p = presets.load_user_presets()
            if user_p:
                pr_box.label(text="Custom Presets", icon='USER')
                ugrid = pr_box.grid_flow(columns=2, even_columns=True, align=True)
                for pname in user_p.keys():
                    op = ugrid.operator("yume.apply_preset", text=pname)
                    op.preset_name = pname

            pr_box.operator("yume.save_preset", text="Save Current as Preset", icon='ADD')

        # --- Collapsible: Physics (collapsed by default) ---
        body = _draw_collapsible(
            layout, "yume_layer_physics", settings, "ui_show_physics",
            "Physics", 'PHYSICS', default_closed=True,
        )
        if body is not None:
            pbox = body.box()
            col = pbox.column(align=True)
            row_mm = col.row(align=True)
            row_mm.prop(layer, "motion_mode", expand=True)
            col.separator(factor=0.4)
            col.prop(layer, "stiffness", slider=True)
            col.prop(layer, "damping", slider=True)
            col.prop(layer, "gravity_scale", slider=True)
            col.separator(factor=0.4)
            col.prop(layer, "use_animation", icon='ACTION')

            if adv:
                col.separator()
                col.prop(layer, "mass")
                col.prop(layer, "air_drag")
                col.prop(layer, "chain_falloff")
                if layer.motion_mode != 'LOCATION':
                    col.prop(layer, "swing_limit")
                    col.prop(layer, "twist_limit")
                if layer.motion_mode != 'ROTATION':
                    col.prop(layer, "translation_limit")

        # --- Collapsible: Wind (collapsed by default, right below Physics — active immediately when Wind toggle is ON!) ---
        if layer.use_wind:
            body = _draw_collapsible(
                layout, "yume_layer_wind", settings, "ui_show_flow",
                "Wind", 'FORCE_WIND', default_closed=True,
            )
            if body is not None:
                wbox = body.box()
                row_m = wbox.row(align=True)
                row_m.prop(settings, "wind_mode", expand=True)

                if settings.wind_mode in ('WAVE', 'BOTH'):
                    wcol = wbox.column(align=True)
                    if settings.wind_mode == 'BOTH':
                        wcol.label(text="Sway", icon='FORCE_HARMONIC')
                    wcol.prop(settings, "wave_amplitude", slider=True)
                    wcol.prop(settings, "wave_frequency", slider=True)
                    wcol.prop(settings, "wave_delay", slider=True)
                    wcol.prop(settings, "wave_spread", slider=True)
                    wcol.prop(settings, "wave_speed", slider=True)
                    wcol.separator()
                    wcol.prop(settings, "wave_axis")
                    if adv:
                        wcol.separator()
                        wcol.prop(settings, "wave_offset")
                        wcol.prop(settings, "wave_falloff")
                        wcol.prop(settings, "wave_roll")
                        wcol.prop(settings, "wave_sub_amplitude")
                        wcol.prop(settings, "wave_sub_frequency")
                        wcol.prop(settings, "wave_sub_delay")

                if settings.wind_mode in ('DIRECTIONAL', 'BOTH'):
                    if settings.wind_mode == 'BOTH':
                        wbox.separator()
                    col = wbox.column(align=True)
                    if settings.wind_mode == 'BOTH':
                        col.label(text="Force", icon='FORCE_WIND')
                    row_q = col.row(align=True)
                    op = row_q.operator("yume.wind_set_angles", text="-X")
                    op.yaw, op.pitch = 180.0, 0.0
                    op = row_q.operator("yume.wind_set_angles", text="+X")
                    op.yaw, op.pitch = 0.0, 0.0
                    op = row_q.operator("yume.wind_set_angles", text="Front")
                    op.yaw, op.pitch = 90.0, 0.0
                    op = row_q.operator("yume.wind_set_angles", text="Back")
                    op.yaw, op.pitch = -90.0, 0.0

                    col.prop(settings, "wind_yaw", slider=True)
                    col.prop(settings, "wind_pitch", slider=True)
                    col.separator()
                    col.prop(settings, "wind_strength", slider=True)
                    col.prop(settings, "wind_turbulence", slider=True)
                    if adv:
                        col.prop(settings, "wind_noise_scale")
                        col.prop(settings, "wind_noise_speed")
                        col.prop(settings, "wind_seed")

                    col.separator()
                    row_bf = col.row(align=True)
                    row_bf.prop(settings, "use_blender_wind", text="Blender Force Fields", toggle=True, icon='FORCE_TURBULENCE')
                    row_bf.operator("yume.add_blender_wind", text="", icon='ADD')
                    if settings.use_blender_wind:
                        bf_count = sum(
                            1 for o in context.scene.objects
                            if getattr(o, "field", None)
                            and o.field.type in ('WIND', 'TURBULENCE', 'VORTEX', 'FORCE')
                            and not o.hide_viewport
                        )
                        col.label(text=f"Active Force Fields: {bf_count}", icon='INFO')
                        col.prop(settings, "blender_wind_scale", slider=True)

                wbox.separator()
                lcol = wbox.column(align=True)
                lcol.prop(layer, "wind_influence", text="Layer Wind Scale", slider=True)
                if adv:
                    lcol.prop(layer, "wind_phase")

        # --- Collapsible: Layer Collisions (collapsed by default) ---
        if layer.use_collisions:
            body = _draw_collapsible(
                layout, "yume_layer_collisions", settings, "ui_show_layer_col",
                "Layer Collisions", 'MOD_PHYSICS', default_closed=True,
            )
            if body is not None:
                cbox = body.box()
                col = cbox.column(align=True)
                col.prop(layer, "bone_shape")
                if layer.bone_shape == 'PANEL_BOX':
                    col.prop(layer, "panel_width", slider=True)
                    col.prop(layer, "panel_thickness", slider=True)
                else:
                    col.prop(layer, "radius_factor", slider=True)
                col.prop(layer, "use_cloth_links", icon='MESH_GRID')
                if layer.use_cloth_links:
                    col.prop(layer, "cloth_link_stiffness", slider=True)
                    if adv:
                        col.prop(layer, "cloth_link_max_dist", slider=True)
                col.prop(layer, "friction", slider=True)
                col.separator(factor=0.5)
                col.label(text="Collide With:")
                row_m = col.row(align=True)
                row_m.prop(layer, "collide_torso", toggle=True)
                row_m.prop(layer, "collide_legs", toggle=True)
                row_m.prop(layer, "collide_arms", toggle=True)
                row_m.prop(layer, "collide_head", toggle=True)
                row_m.prop(layer, "collide_scene", toggle=True)
                if adv:
                    col.prop(layer, "restitution", slider=True)
                    col.prop(layer, "collision_group")
                    col.prop(layer, "collision_mask_all")
                    if not layer.collision_mask_all:
                        col.prop(layer, "collision_mask_group")
                    col.prop(layer, "self_collision")


class VIEW3D_PT_yume_colliders(bpy.types.Panel):
    bl_label = "Collisions (Rig & Scene)"
    bl_idname = "VIEW3D_PT_yume_colliders"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Yume Physics"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        settings = context.scene.yume_settings
        adv = settings.show_advanced
        obj = context.active_object

        # Rig Bone Colliders (collapsible, expanded by default)
        if obj and obj.type == 'ARMATURE':
            arm_data = obj.data
            if len(arm_data.yume_colliders) > 0 and len(arm_data.yume_layers) > 0:
                if not any(l.use_collisions for l in arm_data.yume_layers):
                    warn = layout.box()
                    warn.label(text="Collisions are OFF on all layers", icon='INFO')
                    warn.operator("yume.enable_all_layer_collisions", icon='CHECKMARK')

            bc_count = len(arm_data.yume_colliders)
            bc_title = f"Rig Bone Colliders ({bc_count})" if bc_count > 0 else "Rig Bone Colliders"
            b_body = _draw_collapsible(
                layout, "yume_rig_bone_colliders", settings, "ui_show_rig_cols",
                bc_title, 'BONE_DATA', default_closed=False,
            )
            if b_body is not None:
                bbox = b_body.box()
                row_col = bbox.row(align=True)
                row_col.operator("yume.collider_autogen", text="Add", icon='ADD')
                row_col.operator("yume.collider_remove", text="Remove", icon='REMOVE')
                row_col.operator("yume.collider_clear_all", text="", icon='TRASH')

                list_rows = 3 if bc_count > 0 else 2
                bbox.template_list("YUME_UL_bone_colliders", "", arm_data, "yume_colliders", arm_data, "yume_collider_index", rows=list_rows)

                # Collapsible Collider Settings (collapsed by default to keep panel clean)
                if bc_count > 0:
                    cidx = max(0, min(bc_count - 1, arm_data.yume_collider_index))
                    c = arm_data.yume_colliders[cidx]
                    c_body = _draw_collapsible(
                        bbox, "yume_collider_settings", settings, "ui_show_col_settings",
                        "Collider Settings", 'PREFERENCES', default_closed=True,
                    )
                    if c_body is not None:
                        col = c_body.column(align=True)
                        col.prop(c, "shape_type")
                        if c.shape_type == 'BOX':
                            col.prop(c, "box_extents")
                        else:
                            col.prop(c, "radius")
                            if c.shape_type == 'CAPSULE':
                                col.prop(c, "length")
                        col.prop(c, "offset")
                        if adv:
                            col.prop(c, "rotation_offset")
                            col.prop(c, "friction", slider=True)
                            col.prop(c, "restitution", slider=True)
                            col.prop(c, "collision_group")

        # Scene Object Colliders (expanded by default)
        sc_count = len(settings.scene_colliders)
        sc_title = f"Scene Colliders ({sc_count})" if sc_count > 0 else "Scene Colliders"
        s_body = _draw_collapsible(
            layout, "yume_scene_colliders", settings, "ui_show_scene_cols",
            sc_title, 'OBJECT_DATA', default_closed=False,
        )
        if s_body is not None:
            sbox = s_body.box()
            row_s = sbox.row(align=True)
            row_s.operator("yume.spawn_collision_box", text="Spawn Box", icon='MESH_CUBE')
            row_s.operator("yume.scene_collider_add", text="Add Selected", icon='ADD')
            row_s.operator("yume.scene_collider_remove", text="", icon='REMOVE')

            s_rows = 3 if sc_count > 0 else 2
            sbox.template_list("YUME_UL_scene_colliders", "", settings, "scene_colliders", settings, "scene_collider_index", rows=s_rows)
            if sc_count > 0:
                sidx = max(0, min(sc_count - 1, settings.scene_collider_index))
                sc = settings.scene_colliders[sidx]
                col = sbox.column(align=True)
                col.prop(sc, "mode")
                if adv:
                    col.prop(sc, "friction", slider=True)
                    col.prop(sc, "restitution", slider=True)
                    col.prop(sc, "collision_group")


class VIEW3D_PT_yume_solver(bpy.types.Panel):
    bl_label = "Solver"
    bl_idname = "VIEW3D_PT_yume_solver"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Yume Physics"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        settings = context.scene.yume_settings

        sbox = layout.box()
        col = sbox.column(align=True)
        col.prop(settings, "gravity")
        col.separator(factor=0.5)
        col.prop(settings, "world_inertia", slider=True)
        col.prop(settings, "substeps")


_CLASSES = (
    YUME_UL_layers,
    YUME_UL_bone_colliders,
    YUME_UL_scene_colliders,
    VIEW3D_PT_yume_main,
    VIEW3D_PT_yume_layers,
    VIEW3D_PT_yume_colliders,
    VIEW3D_PT_yume_solver,
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
