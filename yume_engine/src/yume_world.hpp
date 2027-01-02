#pragma once

#include <Jolt/Jolt.h>
#include <Jolt/Core/TempAllocator.h>
#include <Jolt/Core/JobSystemThreadPool.h>
#include <Jolt/Physics/PhysicsSystem.h>
#include <Jolt/Physics/Collision/GroupFilter.h>

#include "yume_jolt_capi.h"

#include <memory>
#include <vector>

namespace yume {

namespace Layers {
static constexpr JPH::ObjectLayer STATIC     = 0;
static constexpr JPH::ObjectLayer KINEMATIC  = 1;
static constexpr JPH::ObjectLayer NUM_LAYERS = 2;
}

namespace BroadPhaseLayers {
static constexpr JPH::BroadPhaseLayer NON_MOVING(0);
static constexpr JPH::BroadPhaseLayer MOVING(1);
static constexpr JPH::uint NUM_LAYERS(2);
}

class YumeBroadPhaseLayerInterface final : public JPH::BroadPhaseLayerInterface {
public:
    YumeBroadPhaseLayerInterface();
    JPH::uint GetNumBroadPhaseLayers() const override { return BroadPhaseLayers::NUM_LAYERS; }
    JPH::BroadPhaseLayer GetBroadPhaseLayer(JPH::ObjectLayer inLayer) const override {
        return mObjectToBroadPhase[inLayer];
    }
#if defined(JPH_EXTERNAL_PROFILE) || defined(JPH_PROFILE_ENABLED)
    const char* GetBroadPhaseLayerName(JPH::BroadPhaseLayer inLayer) const override;
#endif
private:
    JPH::BroadPhaseLayer mObjectToBroadPhase[Layers::NUM_LAYERS];
};

class YumeObjectVsBroadPhaseLayerFilter final : public JPH::ObjectVsBroadPhaseLayerFilter {
public:
    bool ShouldCollide(JPH::ObjectLayer inLayer1, JPH::BroadPhaseLayer inLayer2) const override;
};

class YumeObjectLayerPairFilter final : public JPH::ObjectLayerPairFilter {
public:
    bool ShouldCollide(JPH::ObjectLayer inLayer1, JPH::ObjectLayer inLayer2) const override;
};

// XPBD particle representing a bone joint or bone tip
struct XPBDParticle {
    JPH::Vec3 pos = JPH::Vec3::sZero();
    JPH::Vec3 prev_pos = JPH::Vec3::sZero();
    JPH::Vec3 vel = JPH::Vec3::sZero();
    float inv_mass = 1.0f;       // 0.0 = pinned root particle
    float radius = 0.015f;
    float friction = 0.3f;
    float gravity_scale = 1.0f;
    float stiffness = 0.25f;
    float damping = 0.35f;
    float air_drag = 0.1f;
    float wind_influence = 1.0f;
    float wind_phase = 0.0f;
    uint16_t collision_layer = 0xFFFFu;
    uint16_t collision_mask = 0xFFFFu;
    uint8_t use_collisions = 0;
    uint8_t self_collision = 0;
    uint8_t has_outward = 0;
    uint8_t collided_this_step = 0;
    int32_t hit_count = 0;
    int32_t root_bone_index = -1; // Index of kinematic root bone for outward reference
    JPH::Vec3 hit_normal = JPH::Vec3::sZero();
    JPH::Vec3 hit_vel_accum = JPH::Vec3::sZero();
    JPH::Vec3 outward_local = JPH::Vec3::sZero();
    JPH::Vec3 outward_world = JPH::Vec3::sZero();
    JPH::Vec3 goal_pos = JPH::Vec3::sZero();
    JPH::Vec3 prev_goal_pos = JPH::Vec3::sZero();
    JPH::Vec3 goal_vel = JPH::Vec3::sZero();
    JPH::Vec3 wind_accel = JPH::Vec3::sZero();
};

struct RuntimeBone {
    YumeBoneDesc desc{};
    int32_t head_particle = -1;
    int32_t tail_particle = -1;
    int32_t root_bone_index = -1;
    bool head_is_parent_tail = false;

    // Local rest offset relative to parent
    JPH::Vec3 rest_local_pos = JPH::Vec3::sZero();
    JPH::Quat rest_local_rot = JPH::Quat::sIdentity();
    // Cumulative rest rotation relative to kinematic root parent (for cohesive hair pose-back)
    JPH::Quat rest_from_root_rot = JPH::Quat::sIdentity();
    // Live animated local target relative to parent (interpolated across substeps)
    JPH::Vec3 prev_target_local_pos = JPH::Vec3::sZero();
    JPH::Quat prev_target_local_rot = JPH::Quat::sIdentity();
    JPH::Vec3 cur_target_local_pos = JPH::Vec3::sZero();
    JPH::Quat cur_target_local_rot = JPH::Quat::sIdentity();
    JPH::Quat cur_from_root_rot = JPH::Quat::sIdentity();

    // Cached previous kinematic parent transform for smooth substep interpolation
    JPH::Vec3 prev_parent_pos = JPH::Vec3::sZero();
    JPH::Quat prev_parent_rot = JPH::Quat::sIdentity();

    // Per-substep evaluated goal & output orientation
    JPH::Vec3 cur_parent_pos = JPH::Vec3::sZero();
    JPH::Quat cur_parent_rot = JPH::Quat::sIdentity();
    JPH::Vec3 goal_head = JPH::Vec3::sZero();
    JPH::Quat goal_rot = JPH::Quat::sIdentity();
    JPH::Quat out_rot = JPH::Quat::sIdentity();
};

struct RuntimeCollider {
    YumeColliderDesc desc{};
    JPH::Vec3 prev_pos = JPH::Vec3::sZero();
    JPH::Quat prev_rot = JPH::Quat::sIdentity();
    // Substep-interpolated pose
    JPH::Vec3 cur_pos = JPH::Vec3::sZero();
    JPH::Quat cur_rot = JPH::Quat::sIdentity();
    JPH::Vec3 lin_vel = JPH::Vec3::sZero();
    JPH::Vec3 cap_a = JPH::Vec3::sZero();
    JPH::Vec3 cap_b = JPH::Vec3::sZero();
    JPH::Vec3 cap_axis = JPH::Vec3(0.0f, 1.0f, 0.0f);
};

struct RuntimeLateralLink {
    int32_t particle_a = -1;
    int32_t particle_b = -1;
    float rest_dist = 0.05f;
    float min_dist = 0.04f;
    float max_dist = 0.06f;
    float stiffness = 0.65f;
    uint8_t is_cloth_edge = 0;
    float edge_radius = 0.012f;
    uint16_t collision_mask = 0xFFFFu;
    uint8_t use_collisions = 0;
};

class YumeWorldImpl {
public:
    YumeWorldImpl();
    ~YumeWorldImpl();

    void set_gravity(float gx, float gy, float gz);
    void set_wind(const YumeWindParams& wind);
    void set_floor(const YumeFloorParams& floor_params);

    void clear_scene_colliders();
    int32_t add_static_mesh(
        const float* vertices_xyz, int32_t vertex_count,
        const uint32_t* indices, int32_t index_count,
        float friction, float restitution, uint16_t collision_layer);
    int32_t add_kinematic_convex(
        const float* vertices_xyz, int32_t vertex_count,
        const YumeTransform& initial_transform,
        float friction, float restitution, uint16_t collision_layer);
    void update_kinematic_convex(
        int32_t handle, const YumeTransform& target_transform, float dt);

    int32_t rebuild_rig(
        const YumeBoneDesc* bones, int32_t bone_count,
        const YumeTransform* rest_bone_transforms,
        const YumeTransform* kinematic_parent_rest,
        const YumeColliderDesc* colliders, int32_t collider_count,
        const YumeTransform* collider_rest);

    int32_t set_lateral_links(const YumeLateralLink* links, int32_t link_count);

    void reset(
        const YumeTransform* bone_transforms,
        const YumeTransform* kinematic_parents,
        const YumeTransform* collider_transforms);

    void step(
        float dt, float sim_time, int32_t substeps,
        const YumeTransform* kinematic_parents,
        const YumeTransform* target_local_poses,
        const YumeTransform* collider_transforms,
        YumeTransform* out_bone_transforms);

private:
    void clear_rig();
    void remove_body_safe(JPH::BodyID& id);
    void solve_particle_body_collisions(XPBDParticle& p);
    void solve_edge_body_collisions(XPBDParticle& pa, XPBDParticle& pb, float edge_radius, uint16_t mask);
    void solve_particle_world_collisions(XPBDParticle& p);

    std::unique_ptr<JPH::TempAllocatorImpl> mTempAllocator;
    std::unique_ptr<JPH::JobSystemThreadPool> mJobSystem;

    YumeBroadPhaseLayerInterface mBroadPhaseLayerInterface;
    YumeObjectVsBroadPhaseLayerFilter mObjectVsBroadPhaseLayerFilter;
    YumeObjectLayerPairFilter mObjectLayerPairFilter;

    // Jolt PhysicsSystem holds static meshes & kinematic convex scene colliders for fast BVH queries
    JPH::PhysicsSystem mPhysicsSystem;

    JPH::Vec3 mGravity = JPH::Vec3(0.0f, 0.0f, -9.81f);
    YumeWindParams mWind{};
    YumeFloorParams mFloor{};

    std::vector<XPBDParticle> mParticles;
    std::vector<RuntimeBone> mBones;
    std::vector<RuntimeCollider> mBoneColliders;
    std::vector<RuntimeLateralLink> mLateralLinks;
    std::vector<JPH::BodyID> mSceneColliders;
};

} // namespace yume
