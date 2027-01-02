#ifndef YUME_JOLT_CAPI_H
#define YUME_JOLT_CAPI_H

#include <stdint.h>

#if defined(_WIN32) || defined(__CYGWIN__)
  #if defined(YUME_JOLT_BUILDING)
    #define YUME_API __declspec(dllexport)
  #else
    #define YUME_API __declspec(dllimport)
  #endif
#else
  #define YUME_API __attribute__((visibility("default")))
#endif

#ifdef __cplusplus
extern "C" {
#endif

#define YUME_JOLT_ABI_VERSION 5

typedef enum YumeMotionMode {
    YUME_MOTION_ROTATION = 0,
    YUME_MOTION_LOCATION = 1,
    YUME_MOTION_BOTH     = 2
} YumeMotionMode;

typedef struct YumeWorld YumeWorld;

typedef struct YumeTransform {
    float pos[3]; // World position (x, y, z)
    float rot[4]; // World quaternion (x, y, z, w)
} YumeTransform;

typedef struct YumeLateralLink {
    int32_t bone_a;
    int32_t bone_b;
    float rest_distance;
    float min_factor;     // e.g. 0.80 (prevents panels overlapping)
    float max_factor;     // e.g. 1.12 (pulls neighbor panels together)
    float stiffness;      // 0..1
    float damping;        // 0..1
    uint8_t is_cloth_edge;// 1 = collide this virtual cloth edge against body colliders
    uint8_t _pad[3];
} YumeLateralLink;

typedef struct YumeBoneDesc {
    int32_t id;
    int32_t parent_id;          // -1 if root of chain or single bone (anchored to kinematic parent)
    int32_t chain_depth;        // 0 = root bone in chain, 1 = child, etc.

    float length;               // Bone length in meters (> 0)
    float radius;               // Collision radius in meters (> 0)
    float mass;                 // Mass in kg (> 0)
    float stiffness;            // 0..1 (pose return stiffness)
    float damping;              // 0..1 (velocity damping)
    float air_drag;             // 0..10 (aerodynamic drag)
    float gravity_scale;        // 0..3 (multiplier on world gravity)
    float swing_limit_rad;      // Max swing cone half-angle in radians (0.01..3.10)
    float twist_limit_rad;      // Max twist half-angle in radians (0.0..3.10)
    float friction;             // 0..1
    float restitution;          // 0..1

    uint16_t collision_layer;   // Bitmask of groups this bone belongs to
    uint16_t collision_mask;    // Bitmask of groups this bone collides with
    uint8_t use_physics;        // 1 = simulate, 0 = kinematic / flow-only
    uint8_t use_flow;           // 1 = apply procedural sway
    uint8_t use_collisions;     // 1 = enable collisions for this bone
    uint8_t self_collision;     // 1 = collide with other self-colliding bones

    // Procedural Flow (Sway) parameters
    float flow_amplitude;       // Radians
    float flow_frequency;       // Hz
    float flow_delay;           // Phase delay per bone depth (radians)
    float flow_offset;          // Base phase offset (radians)
    float flow_falloff;         // Amplitude multiplier at root vs tip (0..2)
    float flow_speed;           // Time speed multiplier
    float flow_roll;            // Twist/roll sway amplitude (radians)
    float flow_sub_amplitude;   // Secondary wave amplitude (radians)
    float flow_sub_frequency;   // Secondary wave frequency (Hz)
    float flow_sub_delay;       // Secondary wave phase delay (radians)
    float flow_axis[3];         // Local sway bend axis (normalized, default 1,0,0)

    // Wind parameters
    float wind_influence;       // 0..5
    float wind_phase;           // Spatial phase offset (radians)

    // Cloth/Skirt virtual surface & motion parameters
    uint8_t bone_shape_type;    // 0 = Hair/Tail chain, 1 = Skirt/Cloth surface
    uint8_t has_outward;        // 1 = outward_local defines the exterior side of the cloth/skirt
    uint8_t motion_mode;        // YumeMotionMode: 0 = Rotation, 1 = Location, 2 = Rotation + Location
    uint8_t _pad_shape;
    float panel_width;          // Extra margin / virtual width hint
    float panel_thickness;      // Cloth surface thickness (meters)
    float outward_local[3];     // Outward unit vector in kinematic parent (waist) local space
    float translation_limit;    // Max head translation radius in meters (0 = unlimited)
} YumeBoneDesc;

typedef enum YumeColliderShape {
    YUME_SHAPE_SPHERE = 0,
    YUME_SHAPE_CAPSULE = 1,
    YUME_SHAPE_BOX = 2
} YumeColliderShape;

typedef struct YumeColliderDesc {
    int32_t id;
    int32_t shape_type;         // YumeColliderShape
    float radius;               // Sphere / Capsule radius
    float half_height;          // Capsule cylinder half-height (aligned on local Y)
    float half_extents[3];      // Box half-extents (x, y, z)
    float friction;
    float restitution;
    uint16_t collision_layer;   // Bitmask of groups this collider belongs to
    uint8_t enabled;            // 1 = active, 0 = disabled
    uint8_t _pad;
} YumeColliderDesc;

typedef struct YumeWindParams {
    uint8_t enabled;
    uint8_t _pad[3];
    float direction[3];
    float strength;
    float turbulence;
    float noise_scale;
    float noise_speed;
    int32_t seed;
} YumeWindParams;

typedef struct YumeFloorParams {
    uint8_t enabled;
    uint8_t _pad[3];
    float z_height;
    float friction;
    float restitution;
    uint16_t collision_layer;
    uint16_t _pad2;
} YumeFloorParams;

// Version & lifecycle
YUME_API int32_t    yume_get_abi_version(void);
YUME_API YumeWorld* yume_world_create(void);
YUME_API void       yume_world_destroy(YumeWorld* world);

// Global environment
YUME_API void yume_world_set_gravity(YumeWorld* world, float gx, float gy, float gz);
YUME_API void yume_world_set_wind(YumeWorld* world, const YumeWindParams* wind);
YUME_API void yume_world_set_floor(YumeWorld* world, const YumeFloorParams* floor_params);

// Scene mesh / convex colliders (powered by Jolt Physics NarrowPhaseQuery)
YUME_API void    yume_world_clear_scene_colliders(YumeWorld* world);
YUME_API int32_t yume_world_add_static_mesh(
    YumeWorld* world,
    const float* vertices_xyz, int32_t vertex_count,
    const uint32_t* indices, int32_t index_count,
    float friction, float restitution, uint16_t collision_layer);
YUME_API int32_t yume_world_add_kinematic_convex(
    YumeWorld* world,
    const float* vertices_xyz, int32_t vertex_count,
    const YumeTransform* initial_transform,
    float friction, float restitution, uint16_t collision_layer);
YUME_API void yume_world_update_kinematic_convex(
    YumeWorld* world,
    int32_t collider_handle,
    const YumeTransform* target_transform,
    float dt);

// Rig build & simulation
YUME_API int32_t yume_world_rebuild_rig(
    YumeWorld* world,
    const YumeBoneDesc* bones, int32_t bone_count,
    const YumeTransform* rest_bone_transforms,
    const YumeTransform* kinematic_parent_rest,
    const YumeColliderDesc* colliders, int32_t collider_count,
    const YumeTransform* collider_rest);

// Lateral cloth/skirt ring & shear links
YUME_API int32_t yume_world_set_lateral_links(
    YumeWorld* world,
    const YumeLateralLink* links,
    int32_t link_count);

// Reset all dynamic particles to exact pose & zero velocity
YUME_API void yume_world_reset(
    YumeWorld* world,
    const YumeTransform* bone_transforms,
    const YumeTransform* kinematic_parents,
    const YumeTransform* collider_transforms);

// Advance simulation by dt seconds using `substeps` internal steps.
// `target_local_poses` is optional (NULL = static rest pose; non-NULL = live per-bone animated target relative to parent).
YUME_API void yume_world_step(
    YumeWorld* world,
    float dt,
    float sim_time,
    int32_t substeps,
    const YumeTransform* kinematic_parents,
    const YumeTransform* target_local_poses,
    const YumeTransform* collider_transforms,
    YumeTransform* out_bone_transforms);

#ifdef __cplusplus
}
#endif

#endif // YUME_JOLT_CAPI_H
