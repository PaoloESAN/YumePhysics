#include <Jolt/Jolt.h>
#include "yume_jolt_capi.h"
#include "yume_world.hpp"

struct YumeWorld {
    yume::YumeWorldImpl impl;
};

extern "C" {

YUME_API int32_t yume_get_abi_version(void) {
    return YUME_JOLT_ABI_VERSION;
}

YUME_API YumeWorld* yume_world_create(void) {
    return new YumeWorld();
}

YUME_API void yume_world_destroy(YumeWorld* world) {
    delete world;
}

YUME_API void yume_world_set_gravity(YumeWorld* world, float gx, float gy, float gz) {
    if (world) {
        world->impl.set_gravity(gx, gy, gz);
    }
}

YUME_API void yume_world_set_wind(YumeWorld* world, const YumeWindParams* wind) {
    if (world && wind) {
        world->impl.set_wind(*wind);
    }
}

YUME_API void yume_world_set_floor(YumeWorld* world, const YumeFloorParams* floor_params) {
    if (world && floor_params) {
        world->impl.set_floor(*floor_params);
    }
}

YUME_API void yume_world_clear_scene_colliders(YumeWorld* world) {
    if (world) {
        world->impl.clear_scene_colliders();
    }
}

YUME_API int32_t yume_world_add_static_mesh(
    YumeWorld* world,
    const float* vertices_xyz, int32_t vertex_count,
    const uint32_t* indices, int32_t index_count,
    float friction, float restitution, uint16_t collision_layer) {
    if (!world) {
        return -1;
    }
    return world->impl.add_static_mesh(
        vertices_xyz, vertex_count, indices, index_count,
        friction, restitution, collision_layer);
}

YUME_API int32_t yume_world_add_kinematic_convex(
    YumeWorld* world,
    const float* vertices_xyz, int32_t vertex_count,
    const YumeTransform* initial_transform,
    float friction, float restitution, uint16_t collision_layer) {
    if (!world || !initial_transform) {
        return -1;
    }
    return world->impl.add_kinematic_convex(
        vertices_xyz, vertex_count, *initial_transform,
        friction, restitution, collision_layer);
}

YUME_API void yume_world_update_kinematic_convex(
    YumeWorld* world,
    int32_t collider_handle,
    const YumeTransform* target_transform,
    float dt) {
    if (world && target_transform) {
        world->impl.update_kinematic_convex(collider_handle, *target_transform, dt);
    }
}

YUME_API int32_t yume_world_rebuild_rig(
    YumeWorld* world,
    const YumeBoneDesc* bones, int32_t bone_count,
    const YumeTransform* rest_bone_transforms,
    const YumeTransform* kinematic_parent_rest,
    const YumeColliderDesc* colliders, int32_t collider_count,
    const YumeTransform* collider_rest) {
    if (!world) {
        return -1;
    }
    return world->impl.rebuild_rig(
        bones, bone_count, rest_bone_transforms, kinematic_parent_rest,
        colliders, collider_count, collider_rest);
}

YUME_API int32_t yume_world_set_lateral_links(
    YumeWorld* world,
    const YumeLateralLink* links,
    int32_t link_count) {
    if (!world) {
        return -1;
    }
    return world->impl.set_lateral_links(links, link_count);
}

YUME_API void yume_world_reset(
    YumeWorld* world,
    const YumeTransform* bone_transforms,
    const YumeTransform* kinematic_parents,
    const YumeTransform* collider_transforms) {
    if (world) {
        world->impl.reset(bone_transforms, kinematic_parents, collider_transforms);
    }
}

YUME_API void yume_world_step(
    YumeWorld* world,
    float dt,
    float sim_time,
    int32_t substeps,
    const YumeTransform* kinematic_parents,
    const YumeTransform* target_local_poses,
    const YumeTransform* collider_transforms,
    YumeTransform* out_bone_transforms) {
    if (world) {
        world->impl.step(dt, sim_time, substeps, kinematic_parents, target_local_poses, collider_transforms, out_bone_transforms);
    }
}

} // extern "C"
