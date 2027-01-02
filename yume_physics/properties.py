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
    _redraw_view3d(context)


def _on_wind_param_changed(self, context):
    _mark_dirty(self, context)
    _redraw_view3d(context)


def _on_env_param_changed(self, context):
    _redraw_view3d(context)


def _on_layer_name_changed(self, context):
    old_name = self.prev_name
    new_name = self.name.strip()
    if not new_name:
        self.name = old_name or "Main"
        return
    if new_name == old_name:
        return
    if old_name and context and context.active_object and context.active_object.type == 'ARMATURE':
        for pb in context.active_object.pose.bones:
            if pb.yume_enabled and pb.yume_layer == old_name:
                pb.yume_layer = new_name
    self.prev_name = new_name


class YUME_LayerItem(bpy.types.PropertyGroup):
    name: StringProperty(
        name="Layer Name",
        default="Main",
        description="Layer name (double-click to rename)",
        update=_on_layer_name_changed,
    )
    prev_name: StringProperty(
        default="Main",
        description="Previous layer name",
    )
    enabled: BoolProperty(
        name="Enabled",
        default=True,
        description="Turn simulation on or off for this layer",
        update=_mark_dirty,
    )
    influence: FloatProperty(
        name="Influence", default=1.0, min=0.0, max=1.0,
        description="Blend between the original pose (0) and full physics (1) — can be keyframed",
    )

    # Independent module toggles (Physics ON by default; Wind & Collisions per layer)
    use_physics: BoolProperty(
        name="Physics",
        default=True,
        description="Simulate bone movement with physics",
        update=_mark_dirty,
    )
    use_wind: BoolProperty(
        name="Wind",
        default=False,
        description="Turn on Wind / Sway for this layer",
        update=_on_layer_wind_changed,
    )
    use_flow: BoolProperty(
        name="Flow (Sway)",
        default=False,
        description="Legacy sway toggle kept for older files",
        update=_mark_dirty,
    )
    use_collisions: BoolProperty(
        name="Collisions",
        default=False,
        description="Collide this layer with body colliders, floor, and scene objects",
        update=_mark_dirty,
    )

    # --- Physics (Simple) ---
    motion_mode: EnumProperty(
        name="Motion",
        description="Choose whether physics drives bone rotation, location, or both",
        items=[
            ('ROTATION', "Rotation", "Swing bones by rotation (best for hair, skirts, tails, clothes)"),
            ('LOCATION', "Location", "Move bone position without changing rotation (unconnected bones)"),
            ('BOTH', "Both", "Simulate both bone position and rotation together (unconnected bones)"),
        ],
        default='ROTATION',
        update=_mark_dirty,
    )
    use_animation: BoolProperty(
        name="Follow Animation", default=True,
        description="Layer physics on top of keyframed bone animations instead of overwriting them",
        update=_mark_dirty,
    )
    stiffness: FloatProperty(
        name="Stiffness", default=0.20, min=0.0, max=1.0,
        description="How strongly bones spring back to their pose (0 = free, 1 = stiff)",
        update=_mark_dirty,
    )
    damping: FloatProperty(
        name="Damping", default=0.40, min=0.0, max=1.0,
        description="How quickly motion slows down (0 = keeps oscillating with Air Drag 0, 1 = heavy damping)",
        update=_mark_dirty,
    )
    gravity_scale: FloatProperty(
        name="Gravity", default=0.45, min=-16.0, max=16.0, soft_min=-4.0, soft_max=4.0,
        description="How strongly gravity pulls on this layer (0 = weightless, negative = floats upward, -16 to 16)",
        update=_mark_dirty,
    )

    # --- Physics (Advanced) ---
    mass: FloatProperty(
        name="Mass", default=0.22, min=0.01, max=20.0,
        description="Weight of each bone",
        update=_mark_dirty,
    )
    air_drag: FloatProperty(
        name="Air Drag", default=0.14, min=0.0, max=5.0,
        description="Air resistance that slows down fast whipping or snapping (set to 0 with Damping 0 for perpetual motion)",
        update=_mark_dirty,
    )
    chain_falloff: FloatProperty(
        name="Chain Falloff", default=0.88, min=0.2, max=1.5,
        description="Stiffness change toward chain tips (<1 = softer tips, >1 = stiffer tips)",
        update=_mark_dirty,
    )
    swing_limit: FloatProperty(
        name="Swing Limit", default=75.0, min=1.0, max=175.0, subtype='ANGLE', unit='NONE',
        description="Maximum bend angle in degrees",
        update=_mark_dirty,
    )
    twist_limit: FloatProperty(
        name="Twist Limit", default=30.0, min=0.0, max=175.0, subtype='ANGLE', unit='NONE',
        description="Maximum twist angle in degrees",
        update=_mark_dirty,
    )
    translation_limit: FloatProperty(
        name="Location Limit", default=0.15, min=0.0, max=2.0,
        description="Maximum distance a bone can move from its rest or animated position (0 = unlimited)",
        update=_mark_dirty,
    )

    # --- Collisions (Layer) ---
    bone_shape: EnumProperty(
        name="Bone Shape",
        description="Collision shape for bones in this layer (Capsule for hair/tails, Cloth Panel for skirts)",
        items=[
            ('CAPSULE', "Capsule (Hair/Tail)", "Round capsule per bone (best for hair, tails, and ribbons)"),
            ('PANEL_BOX', "Cloth Panel (Skirt/Dress)", "Wide flat panel per bone (best for skirts, dresses, and capes)"),
        ],
        default='CAPSULE',
        update=_mark_dirty,
    )
    panel_width: FloatProperty(
        name="Panel Width", default=0.085, min=0.01, max=0.50,
        description="Width of each cloth panel (bridges gaps between skirt bones)",
        update=_mark_dirty,
    )
    panel_thickness: FloatProperty(
        name="Panel Thickness", default=0.025, min=0.005, max=0.20,
        description="Thickness of each cloth panel",
        update=_mark_dirty,
    )
    use_cloth_links: BoolProperty(
        name="Skirt / Cloth Ring Links", default=False,
        description="Connect neighboring chains together so skirts move like continuous fabric",
        update=_mark_dirty,
    )
    cloth_link_stiffness: FloatProperty(
        name="Link Stiffness", default=0.65, min=0.0, max=1.0,
        description="How tightly neighboring skirt panels pull on each other",
        update=_mark_dirty,
    )
    cloth_link_max_dist: FloatProperty(
        name="Link Max Distance", default=0.22, min=0.03, max=1.0,
        description="Maximum distance between neighboring bones to connect them",
        update=_mark_dirty,
    )
    radius_factor: FloatProperty(
        name="Radius Factor", default=0.18, min=0.02, max=1.0,
        description="Collision thickness relative to each bone's length",
        update=_mark_dirty,
    )
    friction: FloatProperty(
        name="Friction", default=0.30, min=0.0, max=1.0,
        description="How much bones grip or resist sliding on colliders",
        update=_mark_dirty,
    )
    restitution: FloatProperty(
        name="Bounce", default=0.0, min=0.0, max=1.0,
        description="How much bones bounce off colliders (0 = no bounce)",
        update=_mark_dirty,
    )
    collision_group: IntProperty(
        name="Group", default=1, min=1, max=16,
        description="Collision group number (1–16) for this layer",
        update=_mark_dirty,
    )
    collide_torso: BoolProperty(
        name="Torso", default=True,
        description="Collide with torso and pelvis colliders",
        update=_mark_dirty,
    )
    collide_legs: BoolProperty(
        name="Legs", default=True,
        description="Collide with thigh and lower leg colliders",
        update=_mark_dirty,
    )
    collide_arms: BoolProperty(
        name="Arms", default=True,
        description="Collide with arm and forearm colliders",
        update=_mark_dirty,
    )
    collide_head: BoolProperty(
        name="Head", default=True,
        description="Collide with head and neck colliders",
        update=_mark_dirty,
    )
    collide_scene: BoolProperty(
        name="Scene", default=True,
        description="Collide with the floor and scene objects",
        update=_mark_dirty,
    )
    collision_mask_all: BoolProperty(
        name="Use Region Filters", default=True,
        description="Use body part toggles (Torso/Legs/Arms/Head/Scene) instead of a single group number",
        update=_mark_dirty,
    )
    collision_mask_group: IntProperty(
        name="Target Group", default=1, min=1, max=16,
        description="Single collider group number (1–16) to collide with",
        update=_mark_dirty,
    )
    self_collision: BoolProperty(
        name="Self Collision", default=False,
        description="Let bones collide with other self-colliding layers",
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
        description="How strongly Wind affects this layer (0 = off, higher = stronger)",
        update=_mark_dirty,
    )
    wind_phase: FloatProperty(
        name="Wind Phase", default=0.0, min=-360.0, max=360.0,
        description="Shift wind timing so this layer moves out of sync with other layers",
        update=_mark_dirty,
    )


class YUME_BoneColliderItem(bpy.types.PropertyGroup):
    name: StringProperty(
        name="Name",
        default="Collider",
        description="Collider name",
    )
    bone_name: StringProperty(
        name="Bone",
        default="",
        description="Bone that this collider follows",
        update=_mark_dirty,
    )
    enabled: BoolProperty(
        name="Enabled",
        default=True,
        description="Turn this collider on or off",
        update=_mark_dirty,
    )
    shape_type: EnumProperty(
        name="Shape",
        description="Collider shape (Capsule, Sphere, or Box)",
        items=[
            ('CAPSULE', "Capsule", "Capsule along the bone"),
            ('SPHERE', "Sphere", "Sphere centered on the bone"),
            ('BOX', "Box", "Box aligned with the bone"),
        ],
        default='CAPSULE',
        update=_mark_dirty,
    )
    radius: FloatProperty(
        name="Radius",
        default=0.08,
        min=0.005,
        max=2.0,
        description="Collider radius",
        update=_mark_dirty,
    )
    length: FloatProperty(
        name="Length",
        default=0.20,
        min=0.005,
        max=5.0,
        description="Capsule length along the bone",
        update=_mark_dirty,
    )
    box_extents: FloatVectorProperty(
        name="Half Extents",
        size=3,
        default=(0.08, 0.12, 0.08),
        min=0.005,
        max=2.0,
        description="Box size (half-width, half-length, half-depth)",
        update=_mark_dirty,
    )
    offset: FloatVectorProperty(
        name="Offset",
        size=3,
        default=(0.0, 0.0, 0.0),
        subtype='TRANSLATION',
        description="Position offset relative to the bone",
        update=_mark_dirty,
    )
    rotation_offset: FloatVectorProperty(
        name="Rotation",
        size=3,
        default=(0.0, 0.0, 0.0),
        subtype='EULER',
        description="Rotation offset relative to the bone",
        update=_mark_dirty,
    )
    friction: FloatProperty(
        name="Friction",
        default=0.35,
        min=0.0,
        max=1.0,
        description="Surface grip when bones slide against this collider",
        update=_mark_dirty,
    )
    restitution: FloatProperty(
        name="Bounce",
        default=0.0,
        min=0.0,
        max=1.0,
        description="Bounciness when bones hit this collider",
        update=_mark_dirty,
    )
    collision_group: IntProperty(
        name="Group",
        default=1,
        min=1,
        max=16,
        description="Body region group (1=Torso, 2=Legs, 3=Arms, 4=Head, 5–16=Custom)",
        update=_mark_dirty,
    )


class YUME_SceneColliderItem(bpy.types.PropertyGroup):
    obj: PointerProperty(
        name="Object",
        type=bpy.types.Object,
        description="Scene mesh object used as a collider",
        update=_mark_dirty,
    )
    enabled: BoolProperty(
        name="Enabled",
        default=True,
        description="Turn this collider on or off",
        update=_mark_dirty,
    )
    mode: EnumProperty(
        name="Mode",
        description="Use Static Mesh for non-moving props or Animated Convex for moving objects",
        items=[
            ('STATIC_MESH', "Static Mesh", "Exact mesh collider for static walls, floors, and props"),
            ('KINEMATIC_CONVEX', "Animated Convex", "Moving collider shape that follows object animation"),
        ],
        default='STATIC_MESH',
        update=_mark_dirty,
    )
    friction: FloatProperty(
        name="Friction",
        default=0.40,
        min=0.0,
        max=1.0,
        description="Surface grip when bones slide against this object",
        update=_mark_dirty,
    )
    restitution: FloatProperty(
        name="Bounce",
        default=0.0,
        min=0.0,
        max=1.0,
        description="Bounciness when bones hit this object",
        update=_mark_dirty,
    )
    collision_group: IntProperty(
        name="Group",
        default=1,
        min=1,
        max=16,
        description="Collision group (1–16) for filtering which layers hit this object",
        update=_mark_dirty,
    )


class YUME_SceneSettings(bpy.types.PropertyGroup):
    # Global solver
    gravity: FloatVectorProperty(
        name="Gravity",
        size=3,
        default=(0.0, 0.0, -9.81),
        subtype='ACCELERATION',
        description="Scene gravity strength and direction (default Z = -9.81)",
    )
    substeps: IntProperty(
        name="Substeps", default=2, min=1, max=8,
        description="Simulation quality per frame (higher = cleaner collisions, slightly slower)",
    )
    world_inertia: FloatProperty(
        name="World Inertia", default=1.0, min=0.0, max=1.0,
        description="How much character movement affects physics (lower for fast runs or dashes)",
    )
    bake_preroll: IntProperty(
        name="Bake Pre-Roll", default=15, min=0, max=120,
        description="Extra warm-up frames simulated before the start frame when baking",
    )
    bake_loop: BoolProperty(
        name="Seamless Loop Bake", default=False,
        description="Make baked animations loop seamlessly for walk, run, and idle cycles",
    )

    # Floor collider
    floor_enabled: BoolProperty(
        name="Enable Floor", default=False,
        description="Enable a flat floor collider",
        update=_on_env_param_changed,
    )
    floor_z: FloatProperty(
        name="Floor Z", default=0.0, min=-1000.0, max=1000.0,
        description="Height of the floor",
        update=_on_env_param_changed,
    )
    floor_friction: FloatProperty(
        name="Floor Friction",
        default=0.45,
        min=0.0,
        max=1.0,
        description="Surface grip of the floor",
    )
    floor_restitution: FloatProperty(
        name="Floor Bounce",
        default=0.0,
        min=0.0,
        max=1.0,
        description="Bounciness of the floor",
    )

    # Scene mesh colliders
    scene_colliders: CollectionProperty(type=YUME_SceneColliderItem)
    scene_collider_index: IntProperty(
        default=0,
        description="Selected scene collider",
    )

    # Global wind / Blender force fields
    use_blender_wind: BoolProperty(
        name="Use Blender Force Fields", default=False,
        description="React to Blender Force Fields (Wind, Turbulence, Vortex, Force)",
        update=_on_env_param_changed,
    )
    blender_wind_scale: FloatProperty(
        name="Force Field Scale", default=1.0, min=0.0, max=20.0,
        description="Strength multiplier for Blender Force Fields",
    )
    wind_enabled: BoolProperty(
        name="Enable Wind", default=False,
        description="Legacy global wind toggle",
        update=_on_wind_enabled_changed,
    )
    wind_mode: EnumProperty(
        name="Wind Mode",
        description="Sway = smooth wave, Force = directional wind with gusts, Both = combine both",
        items=[
            ('WAVE', "Sway", "Smooth back-and-forth wave motion"),
            ('DIRECTIONAL', "Force", "Wind blowing in one direction with gusts"),
            ('BOTH', "Both", "Combine wave sway with directional wind"),
        ],
        default='WAVE',
        update=_on_wind_param_changed,
    )
    wind_yaw: FloatProperty(
        name="Yaw (Horizontal)", default=0.0, min=-180.0, max=180.0,
        description="Horizontal wind angle (0° = +X, 90° = Front, 180° = -X, -90° = Back)",
        update=_on_wind_angle_changed,
    )
    wind_pitch: FloatProperty(
        name="Pitch (Up/Down)", default=0.0, min=-90.0, max=90.0,
        description="Vertical wind tilt (positive = up, negative = down)",
        update=_on_wind_angle_changed,
    )
    wind_object: PointerProperty(
        name="Wind Arrow Object", type=bpy.types.Object,
        description="Optional object whose arrow controls wind direction",
        update=_on_env_param_changed,
    )
    wind_direction: FloatVectorProperty(
        name="Direction",
        size=3,
        default=(1.0, 0.0, 0.0),
        subtype='DIRECTION',
        description="Wind direction",
        update=_on_env_param_changed,
    )
    wind_strength: FloatProperty(
        name="Strength",
        default=4.0,
        min=0.0,
        max=35.0,
        description="How hard the wind pushes",
        update=_on_env_param_changed,
    )
    wind_turbulence: FloatProperty(
        name="Turbulence",
        default=1.0,
        min=0.0,
        max=25.0,
        description="Random gust intensity",
    )
    wind_noise_scale: FloatProperty(
        name="Noise Scale",
        default=1.5,
        min=0.05,
        max=20.0,
        description="Size of wind gusts (higher = finer, choppier gusts)",
    )
    wind_noise_speed: FloatProperty(
        name="Noise Speed",
        default=0.5,
        min=0.0,
        max=10.0,
        description="How fast wind gusts change over time",
    )
    wind_seed: IntProperty(
        name="Seed",
        default=0,
        min=0,
        max=99999,
        description="Random pattern seed for wind gusts",
    )

    # Unified Sway (Procedural Flow) controls inside Wind
    wave_amplitude: FloatProperty(
        name="Amplitude", default=14.0, min=0.0, max=90.0,
        description="How far bones sway back and forth (degrees)",
        update=_on_wind_param_changed,
    )
    wave_frequency: FloatProperty(
        name="Frequency", default=0.85, min=0.0, max=10.0,
        description="How fast the sway repeats",
        update=_mark_dirty,
    )
    wave_delay: FloatProperty(
        name="Delay", default=160.0, min=-360.0, max=360.0,
        description="Wave lag from root to tip (0 = rigid, 180 = S-curve, negative = reverse)",
        update=_mark_dirty,
    )
    wave_spread: FloatProperty(
        name="Strand Offset", default=60.0, min=0.0, max=360.0,
        description="Offset timing between strands so they don't move identically",
        update=_mark_dirty,
    )
    wave_speed: FloatProperty(
        name="Speed", default=1.0, min=-5.0, max=5.0,
        description="Overall speed of the sway",
        update=_mark_dirty,
    )
    wave_axis: FloatVectorProperty(
        name="Sway Direction", size=3, default=(1.0, 0.0, 0.0), subtype='DIRECTION',
        description="Direction bones sway back and forth (shown by the purple arrow)",
        update=_on_wind_param_changed,
    )
    wave_offset: FloatProperty(
        name="Time Offset", default=0.0, min=-360.0, max=360.0,
        description="Shift the starting point of the wave",
        update=_mark_dirty,
    )
    wave_falloff: FloatProperty(
        name="Tip Falloff", default=1.50, min=0.2, max=3.0,
        description="Extra motion at chain tips (>1 = softer trailing tips, <1 = stiffer tips)",
        update=_mark_dirty,
    )
    wave_roll: FloatProperty(
        name="Roll", default=0.0, min=0.0, max=90.0,
        description="Twist motion added to the sway",
        update=_mark_dirty,
    )
    wave_sub_amplitude: FloatProperty(
        name="Sub Amplitude", default=0.0, min=0.0, max=60.0,
        description="Strength of the secondary wave detail",
        update=_mark_dirty,
    )
    wave_sub_frequency: FloatProperty(
        name="Sub Frequency", default=2.3, min=0.0, max=15.0,
        description="Speed of the secondary wave detail",
        update=_mark_dirty,
    )
    wave_sub_delay: FloatProperty(
        name="Sub Delay", default=25.0, min=-180.0, max=180.0,
        description="Lag of the secondary wave detail",
        update=_mark_dirty,
    )

    # Blender 4.1 fallback flags for collapsible sub-panels (4.2+ uses native layout.panel)
    ui_show_presets: BoolProperty(
        name="Presets",
        default=True,
        description="Show or hide Presets",
    )
    ui_show_physics: BoolProperty(
        name="Physics",
        default=False,
        description="Show or hide Physics settings",
    )
    ui_show_flow: BoolProperty(
        name="Wind",
        default=False,
        description="Show or hide Wind settings",
    )
    ui_show_layer_col: BoolProperty(
        name="Layer Collisions",
        default=False,
        description="Show or hide Layer Collisions",
    )
    ui_show_col_settings: BoolProperty(
        name="Collider Settings",
        default=False,
        description="Show or hide Collider Settings",
    )
    ui_show_rig_cols: BoolProperty(
        name="Rig Bone Colliders",
        default=True,
        description="Show or hide Rig Bone Colliders",
    )
    ui_show_scene_cols: BoolProperty(
        name="Scene Object Colliders",
        default=True,
        description="Show or hide Scene Colliders",
    )

    # UI & Viewport helpers
    show_advanced: BoolProperty(
        name="Advanced", default=False,
        description="Show extra tuning options",
    )
    show_colliders: BoolProperty(
        name="Colliders", default=True,
        description="Show or hide body colliders in the 3D Viewport",
        update=_on_overlay_changed,
    )
    show_cloth_panels: BoolProperty(
        name="Panels", default=True,
        description="Show or hide skirt cloth panels in the 3D Viewport",
        update=_on_overlay_changed,
    )
    show_guides: BoolProperty(
        name="Guides", default=True,
        description="Show or hide wind direction arrows in the 3D Viewport",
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
    bpy.types.Armature.yume_layer_index = IntProperty(
        default=0,
        description="Selected physics layer",
    )
    bpy.types.Armature.yume_colliders = CollectionProperty(type=YUME_BoneColliderItem)
    bpy.types.Armature.yume_collider_index = IntProperty(
        default=0,
        description="Selected bone collider",
    )

    bpy.types.PoseBone.yume_enabled = BoolProperty(
        name="Yume Active",
        default=False,
        description="Enable physics on this bone",
        update=_mark_dirty,
    )
    bpy.types.PoseBone.yume_layer = StringProperty(
        name="Yume Layer",
        default="Main",
        description="Physics layer assigned to this bone",
        update=_mark_dirty,
    )
    bpy.types.PoseBone.yume_radius_override = FloatProperty(
        name="Radius Override", default=0.0, min=0.0, max=1.0,
        description="Custom collision thickness for this bone (0 = use layer setting)",
        update=_mark_dirty,
    )
    bpy.types.PoseBone.yume_influence = FloatProperty(
        name="Bone Influence", default=1.0, min=0.0, max=1.0,
        description="Physics strength for this bone — supports keyframes and drivers",
    )


def unregister():
    for attr in ("yume_influence", "yume_radius_override", "yume_layer", "yume_enabled"):
        if hasattr(bpy.types.PoseBone, attr):
            delattr(bpy.types.PoseBone, attr)

    for attr in ("yume_collider_index", "yume_colliders", "yume_layer_index", "yume_layers"):
        if hasattr(bpy.types.Armature, attr):
            delattr(bpy.types.Armature, attr)

    if hasattr(bpy.types.Scene, "yume_settings"):
        delattr(bpy.types.Scene, "yume_settings")

    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
