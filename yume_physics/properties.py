import math
import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)


def _redraw_view3d(context) -> None:
    wm = getattr(context, "window_manager", None) if context else getattr(bpy.context, "window_manager", None)
    if wm is None:
        return
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def _mark_dirty(self, context):
    from . import simulation
    simulation.mark_all_dirty()


def _on_overlay_changed(self, context):
    _redraw_view3d(context)


def _on_layer_wind_changed(self, context):
    if self.use_wind and context and getattr(context, "scene", None) and hasattr(context.scene, "yume_settings"):
        s = context.scene.yume_settings
        if not s.show_guides:
            s.show_guides = True
    _mark_dirty(self, context)
    _redraw_view3d(context)


def _on_wind_enabled_changed(self, context):
    if self.wind_enabled and not self.show_guides:
        self.show_guides = True
    _mark_dirty(self, context)
    _redraw_view3d(context)


def _on_wind_angle_changed(self, context):
    yaw = math.radians(self.wind_yaw)
    pitch = math.radians(self.wind_pitch)
    cp = math.cos(pitch)
    self.wind_direction = (cp * math.cos(yaw), cp * math.sin(yaw), math.sin(pitch))
    _mark_dirty(self, context)
    _redraw_view3d(context)


def _on_wind_param_changed(self, context):
    _mark_dirty(self, context)
    _redraw_view3d(context)


def _on_layer_name_changed(self, context):
    old_name = self.prev_name
    new_name = self.name.strip()
    if not new_name:
        self.name = old_name or "Main"
        return
    if old_name and old_name != new_name and context and context.active_object and context.active_object.type == 'ARMATURE':
        for pb in context.active_object.pose.bones:
            if pb.yume_enabled and pb.yume_layer == old_name:
                pb.yume_layer = new_name
    self.prev_name = new_name
    _mark_dirty(self, context)


class YUME_LayerItem(bpy.types.PropertyGroup):
    name: StringProperty(name="Layer Name", default="Main", update=_on_layer_name_changed)
    prev_name: StringProperty(default="Main")
    enabled: BoolProperty(name="Enabled", default=True, description="Enable or mute this layer", update=_mark_dirty)
    influence: FloatProperty(
        name="Influence", default=1.0, min=0.0, max=1.0,
        description="Blend between manual/rest pose (0.0) and full Yume simulation (1.0) — keyframeable",
    )

    # Independent module toggles (Physics ON by default; Wind & Collisions per layer)
    use_physics: BoolProperty(
        name="Physics",
        default=True,
        description="Simulate dynamic bone physics using Jolt Physics",
        update=_mark_dirty,
    )
    use_wind: BoolProperty(
        name="Wind",
        default=False,
        description="Enable Wind / Sway on this layer",
        update=_on_layer_wind_changed,
    )
    use_flow: BoolProperty(
        name="Flow (Sway)",
        default=False,
        description="Legacy per-layer procedural sway flag (kept for presets and saved scenes)",
        update=_mark_dirty,
    )
    use_collisions: BoolProperty(
        name="Collisions",
        default=False,
        description="Collide bones in this layer with rig colliders, floor and scene objects",
        update=_mark_dirty,
    )

    # --- Physics (Simple) ---
    stiffness: FloatProperty(
        name="Stiffness", default=0.20, min=0.0, max=1.0,
        description="Spring return strength (0 = loose, 1 = firm)",
        update=_mark_dirty,
    )
    damping: FloatProperty(
        name="Damping", default=0.40, min=0.0, max=1.0,
        description="Energy absorption (0.35-0.48 = smooth organic settle; >=0.60 = zero overshoot)",
        update=_mark_dirty,
    )
    gravity_scale: FloatProperty(
        name="Gravity", default=0.45, min=0.0, max=3.0,
        description="Gravity multiplier for bones in this layer",
        update=_mark_dirty,
    )

    # --- Physics (Advanced) ---
    mass: FloatProperty(
        name="Mass", default=0.22, min=0.01, max=20.0,
        description="Mass per bone in kg",
        update=_mark_dirty,
    )
    air_drag: FloatProperty(
        name="Air Drag", default=0.14, min=0.0, max=5.0,
        description="Additional aerodynamic drag",
        update=_mark_dirty,
    )
    chain_falloff: FloatProperty(
        name="Chain Falloff", default=0.88, min=0.2, max=1.5,
        description="Stiffness multiplier per bone depth along chains (<1 = floppier tips)",
        update=_mark_dirty,
    )
    swing_limit: FloatProperty(
        name="Swing Limit", default=75.0, min=1.0, max=175.0, subtype='ANGLE', unit='NONE',
        description="Maximum bend cone half-angle in degrees",
        update=_mark_dirty,
    )
    twist_limit: FloatProperty(
        name="Twist Limit", default=30.0, min=0.0, max=175.0, subtype='ANGLE', unit='NONE',
        description="Maximum twist half-angle in degrees",
        update=_mark_dirty,
    )

    # --- Collisions (Layer) ---
    bone_shape: EnumProperty(
        name="Bone Shape",
        items=[
            ('CAPSULE', "Capsule (Hair/Tail)", "Round capsule per bone (ideal for hair strands, tails, ribbons)"),
            ('PANEL_BOX', "Cloth Panel (Skirt/Dress)", "Wide flat panel box per bone (ideal for skirts and capes)"),
        ],
        default='CAPSULE',
        update=_mark_dirty,
    )
    panel_width: FloatProperty(
        name="Panel Width", default=0.085, min=0.01, max=0.50,
        description="Full width of each cloth panel (covers gaps between skirt chains)",
        update=_mark_dirty,
    )
    panel_thickness: FloatProperty(
        name="Panel Thickness", default=0.025, min=0.005, max=0.20,
        description="Thickness of each cloth panel",
        update=_mark_dirty,
    )
    use_cloth_links: BoolProperty(
        name="Skirt / Cloth Ring Links", default=False,
        description="Connect neighboring chains laterally with springs so skirts move as a continuous cloth",
        update=_mark_dirty,
    )
    cloth_link_stiffness: FloatProperty(
        name="Link Stiffness", default=0.65, min=0.0, max=1.0,
        description="Strength of lateral springs between neighboring skirt panels",
        update=_mark_dirty,
    )
    cloth_link_max_dist: FloatProperty(
        name="Link Max Distance", default=0.22, min=0.03, max=1.0,
        description="Maximum rest distance between neighboring bones to create a lateral link",
        update=_mark_dirty,
    )
    radius_factor: FloatProperty(
        name="Radius Factor", default=0.18, min=0.02, max=1.0,
        description="Bone collision radius as a fraction of bone length",
        update=_mark_dirty,
    )
    friction: FloatProperty(
        name="Friction", default=0.30, min=0.0, max=1.0,
        description="Surface sliding friction during collision",
        update=_mark_dirty,
    )
    restitution: FloatProperty(
        name="Bounce", default=0.0, min=0.0, max=1.0,
        description="Restitution (bounciness) on impact",
        update=_mark_dirty,
    )
    collision_group: IntProperty(
        name="Group", default=1, min=1, max=16,
        description="Collision group index (1..16) this layer belongs to",
        update=_mark_dirty,
    )
    collide_torso: BoolProperty(
        name="Torso", default=True,
        description="Collide with Torso / Pelvis body colliders (Group 1)",
        update=_mark_dirty,
    )
    collide_legs: BoolProperty(
        name="Legs", default=True,
        description="Collide with Thigh / Shin body colliders (Group 2)",
        update=_mark_dirty,
    )
    collide_arms: BoolProperty(
        name="Arms", default=True,
        description="Collide with Arm / Forearm body colliders (Group 3)",
        update=_mark_dirty,
    )
    collide_head: BoolProperty(
        name="Head", default=True,
        description="Collide with Head / Neck body colliders (Group 4)",
        update=_mark_dirty,
    )
    collide_scene: BoolProperty(
        name="Scene", default=True,
        description="Collide with Floor, Scene Objects, and custom groups (5..16)",
        update=_mark_dirty,
    )
    collision_mask_all: BoolProperty(
        name="Use Region Filters", default=True,
        description="Use body region toggles (Torso/Legs/Arms/Head/Scene) instead of a single custom group",
        update=_mark_dirty,
    )
    collision_mask_group: IntProperty(
        name="Target Group", default=1, min=1, max=16,
        description="Specific collider group (1..16) when 'Use Region Filters' is off",
        update=_mark_dirty,
    )
    self_collision: BoolProperty(
        name="Self Collision", default=False,
        description="Allow bones in self-colliding layers to collide with each other",
        update=_mark_dirty,
    )

    # --- Flow (Sway) Simple ---
    flow_amplitude: FloatProperty(
        name="Amplitude", default=15.0, min=0.0, max=90.0,
        description="Primary sway bend amplitude in degrees",
        update=_mark_dirty,
    )
    flow_frequency: FloatProperty(
        name="Frequency", default=1.0, min=0.0, max=10.0,
        description="Primary sway wave frequency (Hz)",
        update=_mark_dirty,
    )
    flow_delay: FloatProperty(
        name="Delay", default=35.0, min=-180.0, max=180.0,
        description="Phase delay in degrees per bone along the chain",
        update=_mark_dirty,
    )
    flow_speed: FloatProperty(
        name="Speed", default=1.0, min=0.0, max=5.0,
        description="Time speed multiplier for Flow sway",
        update=_mark_dirty,
    )
    flow_axis: FloatVectorProperty(
        name="Axis", size=3, default=(1.0, 0.0, 0.0), subtype='DIRECTION',
        description="Local bend axis for procedural sway",
        update=_mark_dirty,
    )

    # --- Flow (Sway) Advanced ---
    flow_offset: FloatProperty(
        name="Phase Offset", default=0.0, min=-360.0, max=360.0,
        description="Base wave phase offset in degrees",
        update=_mark_dirty,
    )
    flow_falloff: FloatProperty(
        name="Flow Falloff", default=1.10, min=0.2, max=2.0,
        description="Amplitude multiplier per bone depth (>1 increases sway at tips)",
        update=_mark_dirty,
    )
    flow_roll: FloatProperty(
        name="Roll", default=0.0, min=0.0, max=90.0,
        description="Twist/roll sway amplitude in degrees",
        update=_mark_dirty,
    )
    flow_sub_amplitude: FloatProperty(
        name="Sub Amplitude", default=0.0, min=0.0, max=60.0,
        description="Secondary wave amplitude in degrees",
        update=_mark_dirty,
    )
    flow_sub_frequency: FloatProperty(
        name="Sub Frequency", default=2.3, min=0.0, max=15.0,
        description="Secondary wave frequency (Hz)",
        update=_mark_dirty,
    )
    flow_sub_delay: FloatProperty(
        name="Sub Delay", default=25.0, min=-180.0, max=180.0,
        description="Secondary wave phase delay in degrees",
        update=_mark_dirty,
    )

    # --- Wind (Layer) ---
    wind_influence: FloatProperty(
        name="Wind Influence", default=1.0, min=0.0, max=5.0,
        description="Multiplier for global wind force on this layer",
        update=_mark_dirty,
    )
    wind_phase: FloatProperty(
        name="Wind Phase", default=0.0, min=-360.0, max=360.0,
        description="Spatial phase offset (degrees) to desync wind across layers",
        update=_mark_dirty,
    )


class YUME_BoneColliderItem(bpy.types.PropertyGroup):
    name: StringProperty(name="Name", default="Collider")
    bone_name: StringProperty(name="Bone", default="", update=_mark_dirty)
    enabled: BoolProperty(name="Enabled", default=True, update=_mark_dirty)
    shape_type: EnumProperty(
        name="Shape",
        items=[
            ('CAPSULE', "Capsule", "Capsule aligned along bone Y axis"),
            ('SPHERE', "Sphere", "Sphere centered on bone"),
            ('BOX', "Box", "Box aligned with bone"),
        ],
        default='CAPSULE',
        update=_mark_dirty,
    )
    radius: FloatProperty(name="Radius", default=0.08, min=0.005, max=2.0, update=_mark_dirty)
    length: FloatProperty(name="Length", default=0.20, min=0.005, max=5.0, update=_mark_dirty)
    box_extents: FloatVectorProperty(
        name="Half Extents", size=3, default=(0.08, 0.12, 0.08), min=0.005, max=2.0, update=_mark_dirty
    )
    offset: FloatVectorProperty(
        name="Offset", size=3, default=(0.0, 0.0, 0.0), subtype='TRANSLATION', update=_mark_dirty
    )
    rotation_offset: FloatVectorProperty(
        name="Rotation", size=3, default=(0.0, 0.0, 0.0), subtype='EULER', update=_mark_dirty
    )
    friction: FloatProperty(name="Friction", default=0.35, min=0.0, max=1.0, update=_mark_dirty)
    restitution: FloatProperty(name="Bounce", default=0.0, min=0.0, max=1.0, update=_mark_dirty)
    collision_group: IntProperty(name="Group", default=1, min=1, max=16, update=_mark_dirty)


class YUME_SceneColliderItem(bpy.types.PropertyGroup):
    obj: PointerProperty(name="Object", type=bpy.types.Object, update=_mark_dirty)
    enabled: BoolProperty(name="Enabled", default=True, update=_mark_dirty)
    mode: EnumProperty(
        name="Mode",
        items=[
            ('STATIC_MESH', "Static Mesh", "Exact triangle mesh collider for static props/walls"),
            ('KINEMATIC_CONVEX', "Animated Convex", "Kinematic convex hull that follows object animation"),
        ],
        default='STATIC_MESH',
        update=_mark_dirty,
    )
    friction: FloatProperty(name="Friction", default=0.40, min=0.0, max=1.0, update=_mark_dirty)
    restitution: FloatProperty(name="Bounce", default=0.0, min=0.0, max=1.0, update=_mark_dirty)
    collision_group: IntProperty(name="Group", default=1, min=1, max=16, update=_mark_dirty)


class YUME_SceneSettings(bpy.types.PropertyGroup):
    # Global solver
    gravity: FloatVectorProperty(
        name="Gravity", size=3, default=(0.0, 0.0, -9.81), subtype='ACCELERATION', update=_mark_dirty
    )
    substeps: IntProperty(
        name="Substeps", default=2, min=1, max=8,
        description="Physics substeps per tick (higher = more accurate collisions)",
    )
    world_inertia: FloatProperty(
        name="World Inertia", default=1.0, min=0.0, max=1.0,
        description="Scale global armature movement inertia (lower for fast runs/dashes to prevent over-stretching)",
    )
    bake_preroll: IntProperty(
        name="Bake Pre-Roll", default=15, min=0, max=120,
        description="Warm-up frames simulated before frame_start when baking",
    )
    bake_loop: BoolProperty(
        name="Seamless Loop Bake", default=False,
        description="Warm up one full animation cycle and smoothly blend end-to-start for Walk/Run/Idle loops",
    )

    # Floor collider
    floor_enabled: BoolProperty(
        name="Enable Floor", default=False,
        description="Enable infinite static floor plane collider",
        update=_mark_dirty,
    )
    floor_z: FloatProperty(
        name="Floor Z", default=0.0, min=-1000.0, max=1000.0,
        description="Height of the floor plane in meters",
        update=_mark_dirty,
    )
    floor_friction: FloatProperty(
        name="Floor Friction", default=0.45, min=0.0, max=1.0, update=_mark_dirty
    )
    floor_restitution: FloatProperty(
        name="Floor Bounce", default=0.0, min=0.0, max=1.0, update=_mark_dirty
    )

    # Scene mesh colliders
    scene_colliders: CollectionProperty(type=YUME_SceneColliderItem)
    scene_collider_index: IntProperty(default=0)

    # Global wind / Blender force fields
    use_blender_wind: BoolProperty(
        name="Use Blender Force Fields", default=False,
        description="React to Blender Force Fields (Wind, Turbulence, Vortex, Radial Force)",
        update=_mark_dirty,
    )
    blender_wind_scale: FloatProperty(
        name="Force Field Scale", default=1.0, min=0.0, max=20.0,
        description="Multiplier applied to Blender Force Field strength",
        update=_mark_dirty,
    )
    wind_enabled: BoolProperty(
        name="Enable Wind", default=False,
        description="Enable Wind & Wave sway and show the wind direction arrow in the viewport",
        update=_on_wind_enabled_changed,
    )
    wind_mode: EnumProperty(
        name="Wind Mode",
        items=[
            ('WAVE', "Sway", "Rhythmic back-and-forth oscillating sway along the chosen direction"),
            ('DIRECTIONAL', "Force", "Physical wind pushing in one direction with gusts and turbulence"),
            ('BOTH', "Both", "Combine rhythmic Sway with directional Force wind"),
        ],
        default='WAVE',
        update=_on_wind_param_changed,
    )
    wind_yaw: FloatProperty(
        name="Yaw (Horizontal)", default=0.0, min=-180.0, max=180.0,
        description="Horizontal wind direction in degrees (0=+X, 90=+Y, 180=-X, -90=-Y)",
        update=_on_wind_angle_changed,
    )
    wind_pitch: FloatProperty(
        name="Pitch (Up/Down)", default=0.0, min=-90.0, max=90.0,
        description="Vertical wind tilt in degrees (+up, -down)",
        update=_on_wind_angle_changed,
    )
    wind_object: PointerProperty(
        name="Wind Arrow Object", type=bpy.types.Object,
        description="Optional Empty/Object whose local +Z arrow controls wind direction live in the 3D Viewport",
        update=_on_wind_param_changed,
    )
    wind_direction: FloatVectorProperty(
        name="Direction", size=3, default=(1.0, 0.0, 0.0), subtype='DIRECTION', update=_on_wind_param_changed
    )
    wind_strength: FloatProperty(
        name="Strength", default=4.0, min=0.0, max=35.0, update=_on_wind_param_changed
    )
    wind_turbulence: FloatProperty(
        name="Turbulence", default=1.0, min=0.0, max=25.0, update=_mark_dirty
    )
    wind_noise_scale: FloatProperty(
        name="Noise Scale", default=1.5, min=0.05, max=20.0, update=_mark_dirty
    )
    wind_noise_speed: FloatProperty(
        name="Noise Speed", default=0.5, min=0.0, max=10.0, update=_mark_dirty
    )
    wind_seed: IntProperty(name="Seed", default=0, min=0, max=99999, update=_mark_dirty)

    # Unified Sway (Procedural Flow) controls inside Wind
    wave_amplitude: FloatProperty(
        name="Amplitude", default=14.0, min=0.0, max=90.0,
        description="Primary sway amplitude in degrees",
        update=_on_wind_param_changed,
    )
    wave_frequency: FloatProperty(
        name="Frequency", default=0.85, min=0.0, max=10.0,
        description="Sway oscillation frequency (Hz)",
        update=_mark_dirty,
    )
    wave_delay: FloatProperty(
        name="Delay", default=160.0, min=-360.0, max=360.0,
        description="Total wave lag from root to tip of each chain in degrees (0 = stiff, 180 = S-curve, 360 = full wave; negative reverses direction)",
        update=_mark_dirty,
    )
    wave_spread: FloatProperty(
        name="Strand Offset", default=60.0, min=0.0, max=360.0,
        description="Stagger phase between different hair strands / chains (0 = all move together, 180-360 = organic desynced strands)",
        update=_mark_dirty,
    )
    wave_speed: FloatProperty(
        name="Speed", default=1.0, min=-5.0, max=5.0,
        description="Global sway time multiplier",
        update=_mark_dirty,
    )
    wave_axis: FloatVectorProperty(
        name="Sway Direction", size=3, default=(1.0, 0.0, 0.0), subtype='DIRECTION',
        description="World direction along which bones sway back and forth (shown by the double-headed arrow)",
        update=_on_wind_param_changed,
    )
    wave_offset: FloatProperty(
        name="Time Offset", default=0.0, min=-360.0, max=360.0,
        description="Global starting phase shift in degrees (useful to align loop start frame)",
        update=_mark_dirty,
    )
    wave_falloff: FloatProperty(
        name="Tip Falloff", default=1.50, min=0.2, max=3.0,
        description="Tip-to-root amplitude ratio across each chain (>1 = fluid trailing tips, <1 = stiffer tips)",
        update=_mark_dirty,
    )
    wave_roll: FloatProperty(
        name="Roll", default=0.0, min=0.0, max=90.0,
        description="Twist/roll sway amplitude in degrees",
        update=_mark_dirty,
    )
    wave_sub_amplitude: FloatProperty(
        name="Sub Amplitude", default=0.0, min=0.0, max=60.0,
        description="Secondary wave amplitude in degrees",
        update=_mark_dirty,
    )
    wave_sub_frequency: FloatProperty(
        name="Sub Frequency", default=2.3, min=0.0, max=15.0,
        description="Secondary wave frequency (Hz)",
        update=_mark_dirty,
    )
    wave_sub_delay: FloatProperty(
        name="Sub Delay", default=25.0, min=-180.0, max=180.0,
        description="Secondary wave phase delay in degrees",
        update=_mark_dirty,
    )

    # Blender 4.1 fallback flags for collapsible sub-panels (4.2+ uses native layout.panel)
    ui_show_presets: BoolProperty(name="Presets", default=True)
    ui_show_physics: BoolProperty(name="Physics", default=False)
    ui_show_flow: BoolProperty(name="Flow", default=False)
    ui_show_layer_col: BoolProperty(name="Layer Collisions", default=False)
    ui_show_col_settings: BoolProperty(name="Collider Settings", default=False)
    ui_show_scene_cols: BoolProperty(name="Scene Object Colliders", default=True)

    # UI & Viewport helpers
    show_advanced: BoolProperty(
        name="Advanced", default=False,
        description="Show advanced physics, collision and Flow tuning parameters",
    )
    show_colliders: BoolProperty(
        name="Colliders", default=True,
        description="Show/hide body bone colliders and floor overlay in the 3D Viewport",
        update=_on_overlay_changed,
    )
    show_cloth_panels: BoolProperty(
        name="Panels", default=True,
        description="Show/hide cloth/skirt panel boxes overlay in the 3D Viewport",
        update=_on_overlay_changed,
    )
    show_guides: BoolProperty(
        name="Guides", default=True,
        description="Show/hide Wind direction and Flow sway guides in the 3D Viewport",
        update=_on_overlay_changed,
    )


_CLASSES = (
    YUME_LayerItem,
    YUME_BoneColliderItem,
    YUME_SceneColliderItem,
    YUME_SceneSettings,
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)

    bpy.types.Scene.yume_settings = PointerProperty(type=YUME_SceneSettings)
    bpy.types.Armature.yume_layers = CollectionProperty(type=YUME_LayerItem)
    bpy.types.Armature.yume_layer_index = IntProperty(default=0)
    bpy.types.Armature.yume_colliders = CollectionProperty(type=YUME_BoneColliderItem)
    bpy.types.Armature.yume_collider_index = IntProperty(default=0)

    bpy.types.PoseBone.yume_enabled = BoolProperty(name="Yume Active", default=False, update=_mark_dirty)
    bpy.types.PoseBone.yume_layer = StringProperty(name="Yume Layer", default="Main", update=_mark_dirty)
    bpy.types.PoseBone.yume_radius_override = FloatProperty(
        name="Radius Override", default=0.0, min=0.0, max=1.0,
        description="0 = use layer radius factor",
        update=_mark_dirty,
    )


def unregister():
    for attr in ("yume_radius_override", "yume_layer", "yume_enabled"):
        if hasattr(bpy.types.PoseBone, attr):
            delattr(bpy.types.PoseBone, attr)

    for attr in ("yume_collider_index", "yume_colliders", "yume_layer_index", "yume_layers"):
        if hasattr(bpy.types.Armature, attr):
            delattr(bpy.types.Armature, attr)

    if hasattr(bpy.types.Scene, "yume_settings"):
        delattr(bpy.types.Scene, "yume_settings")

    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
