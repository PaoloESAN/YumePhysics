#include <Jolt/Jolt.h>
#include <Jolt/RegisterTypes.h>
#include <Jolt/Core/Factory.h>
#include <Jolt/Physics/Body/BodyCreationSettings.h>
#include <Jolt/Physics/Collision/Shape/SphereShape.h>
#include <Jolt/Physics/Collision/Shape/MeshShape.h>
#include <Jolt/Physics/Collision/Shape/ConvexHullShape.h>
#include <Jolt/Physics/Collision/CollideShape.h>
#include <Jolt/Physics/Collision/CollisionCollectorImpl.h>
#include <Jolt/Physics/Collision/NarrowPhaseQuery.h>

#include "yume_world.hpp"
#include "flow_wind.hpp"
#include "math_conv.hpp"

#include <algorithm>
#include <cmath>
#include <mutex>
#include <thread>

namespace yume {

namespace {

std::once_flag gJoltInitFlag;

void ensure_jolt_initialized() {
    std::call_once(gJoltInitFlag, []() {
        JPH::RegisterDefaultAllocator();
        JPH::Factory::sInstance = new JPH::Factory();
        JPH::RegisterTypes();
    });
}

inline float clampf(float v, float lo, float hi) {
    return std::max(lo, std::min(hi, v));
}

// Closest point on segment [a, b] to point p
inline JPH::Vec3 closest_point_on_segment(const JPH::Vec3& p, const JPH::Vec3& a, const JPH::Vec3& b, float& out_t) {
    JPH::Vec3 ab = b - a;
    float len_sq = ab.LengthSq();
    if (len_sq < 1e-10f) {
        out_t = 0.0f;
        return a;
    }
    out_t = clampf((p - a).Dot(ab) / len_sq, 0.0f, 1.0f);
    return a + ab * out_t;
}

// Closest points between segment [p1, q1] and segment [p2, q2] (Ericson, Real-Time Collision Detection)
inline void closest_points_segment_segment(
    const JPH::Vec3& p1, const JPH::Vec3& q1,
    const JPH::Vec3& p2, const JPH::Vec3& q2,
    float& out_s, float& out_t,
    JPH::Vec3& out_c1, JPH::Vec3& out_c2) {
    JPH::Vec3 d1 = q1 - p1;
    JPH::Vec3 d2 = q2 - p2;
    JPH::Vec3 r = p1 - p2;
    float a = d1.Dot(d1);
    float e = d2.Dot(d2);
    float f = d2.Dot(r);

    float s = 0.0f;
    float t = 0.0f;

    if (a <= 1e-10f && e <= 1e-10f) {
        s = t = 0.0f;
    } else if (a <= 1e-10f) {
        s = 0.0f;
        t = clampf(f / e, 0.0f, 1.0f);
    } else {
        float c = d1.Dot(r);
        if (e <= 1e-10f) {
            t = 0.0f;
            s = clampf(-c / a, 0.0f, 1.0f);
        } else {
            float b = d1.Dot(d2);
            float denom = a * e - b * b;
            if (denom > 1e-10f) {
                s = clampf((b * f - c * e) / denom, 0.0f, 1.0f);
            } else {
                s = 0.0f;
            }
            t = (b * s + f) / e;
            if (t < 0.0f) {
                t = 0.0f;
                s = clampf(-c / a, 0.0f, 1.0f);
            } else if (t > 1.0f) {
                t = 1.0f;
                s = clampf((b - c) / a, 0.0f, 1.0f);
            }
        }
    }

    out_s = s;
    out_t = t;
    out_c1 = p1 + d1 * s;
    out_c2 = p2 + d2 * t;
}

// Compute push-out vector from capsule/sphere/box with outward-side anti-tunneling bias
inline bool push_point_out_of_collider(
    const JPH::Vec3& point,
    float point_radius,
    const RuntimeCollider& c,
    bool has_outward,
    const JPH::Vec3& outward_world,
    JPH::Vec3& out_push) {
    const int st = c.desc.shape_type;

    if (st == YUME_SHAPE_BOX) {
        // Transform point into box local space
        JPH::Quat inv_r = c.cur_rot.Conjugated();
        JPH::Vec3 lp = inv_r * (point - c.cur_pos);
        float hx = std::max(0.002f, c.desc.half_extents[0]) + point_radius;
        float hy = std::max(0.002f, c.desc.half_extents[1]) + point_radius;
        float hz = std::max(0.002f, c.desc.half_extents[2]) + point_radius;

        if (std::fabs(lp.GetX()) >= hx || std::fabs(lp.GetY()) >= hy || std::fabs(lp.GetZ()) >= hz) {
            return false;
        }

        float dx = hx - std::fabs(lp.GetX());
        float dy = hy - std::fabs(lp.GetY());
        float dz = hz - std::fabs(lp.GetZ());

        JPH::Vec3 lpush = JPH::Vec3::sZero();
        if (dx <= dy && dx <= dz) {
            lpush = JPH::Vec3((lp.GetX() >= 0.0f ? dx : -dx), 0.0f, 0.0f);
        } else if (dy <= dz) {
            lpush = JPH::Vec3(0.0f, (lp.GetY() >= 0.0f ? dy : -dy), 0.0f);
        } else {
            lpush = JPH::Vec3(0.0f, 0.0f, (lp.GetZ() >= 0.0f ? dz : -dz));
        }

        out_push = c.cur_rot * lpush;
        return true;
    }

    // Sphere or Capsule
    JPH::Vec3 closest;
    if (st == YUME_SHAPE_SPHERE) {
        closest = c.cur_pos;
    } else {
        float t = 0.0f;
        closest = closest_point_on_segment(point, c.cap_a, c.cap_b, t);
    }

    float min_dist = std::max(0.002f, c.desc.radius) + point_radius;
    JPH::Vec3 diff = point - closest;
    float dist_sq = diff.LengthSq();

    if (dist_sq >= min_dist * min_dist) {
        return false;
    }

    float dist = std::sqrt(dist_sq);
    JPH::Vec3 normal;

    if (dist > 1e-6f) {
        normal = diff / dist;
    } else if (has_outward && outward_world.LengthSq() > 1e-6f) {
        normal = outward_world.Normalized();
    } else {
        normal = JPH::Vec3(0.0f, 0.0f, 1.0f);
    }

    // C1-continuous outward-side guidance for skirts & cloth:
    // ZERO discontinuous teleport cliffs, with per-iteration push cap so deep contacts glide out smoothly!
    if (has_outward && outward_world.LengthSq() > 1e-6f) {
        JPH::Vec3 out_horiz = outward_world;
        out_horiz.SetZ(0.0f);
        if (out_horiz.LengthSq() > 1e-6f) {
            out_horiz = out_horiz.Normalized();
        } else {
            out_horiz = outward_world.Normalized();
        }

        float lift = 0.0f;
        if (st == YUME_SHAPE_CAPSULE) {
            // Only apply upward lift when the capsule is clearly tilted/raised (e.g. lifted thigh)
            float tilt = clampf(1.0f - std::fabs(c.cap_axis.GetZ()), 0.0f, 1.0f);
            lift = clampf((tilt - 0.25f) / 0.60f, 0.0f, 1.0f);
        }

        JPH::Vec3 out_dir = out_horiz + JPH::Vec3(0.0f, 0.0f, 1.10f * lift);
        if (st == YUME_SHAPE_CAPSULE) {
            out_dir = out_dir - c.cap_axis * out_dir.Dot(c.cap_axis);
        }
        float olen = out_dir.Length();
        if (olen > 1e-4f) {
            out_dir /= olen;
            float alignment = normal.Dot(out_dir);
            float pen = min_dist - dist;
            float pen_ratio = clampf(pen / std::max(0.005f, min_dist), 0.0f, 1.0f);
            float misalign = clampf((0.45f - alignment) / 1.45f, 0.0f, 1.0f);
            // Grazing contacts (<12% depth) keep pure geometric normal; deeper contacts steer smoothly outward
            float deepness = clampf((pen_ratio - 0.12f) / 0.52f, 0.0f, 1.0f);
            float guide = clampf(0.32f * lift * misalign + 0.88f * deepness * misalign, 0.0f, 0.90f);

            if (guide > 1e-4f) {
                JPH::Vec3 blended = normal * (1.0f - guide) + out_dir * guide;
                if (blended.LengthSq() < 1e-5f) {
                    // Exact anti-parallel case: glide smoothly up and around the capsule
                    JPH::Vec3 side = out_dir + JPH::Vec3(0.0f, 0.0f, 0.55f);
                    if (st == YUME_SHAPE_CAPSULE) {
                        side = side - c.cap_axis * side.Dot(c.cap_axis);
                    }
                    blended = (side.LengthSq() > 1e-5f) ? side : out_dir;
                }
                normal = blended.Normalized();
            }
        }
    }

    JPH::Vec3 raw_push = (closest + normal * min_dist) - point;
    // Cap per-iteration displacement so fast leg kicks glide out smoothly instead of snapping/exploding
    constexpr float kMaxPushPerIter = 0.040f;
    float plen = raw_push.Length();
    if (plen > kMaxPushPerIter) {
        raw_push *= (kMaxPushPerIter / plen);
    }
    out_push = raw_push;
    return true;
}

inline void record_particle_hit(XPBDParticle& p, const JPH::Vec3& push, const JPH::Vec3& collider_vel) {
    float plen = push.Length();
    if (plen > 1e-7f) {
        p.hit_normal += push / plen;
        p.hit_vel_accum += collider_vel;
        p.hit_count += 1;
    }
    p.collided_this_step = 1;
}

// Enforce |pt.pos - head_pos| == length while keeping pt on/outside a colliding convex surface.
// Uses minimum-displacement supporting-plane slide WITHOUT ever reversing the existing tangent!
inline void project_bone_length_tangent(
    const JPH::Vec3& head_pos,
    XPBDParticle& pt,
    float length) {
    JPH::Vec3 d = pt.pos - head_pos;
    float dist = d.Length();
    if (dist <= 1e-6f) {
        return;
    }

    if (pt.collided_this_step && pt.hit_normal.LengthSq() > 1e-8f) {
        JPH::Vec3 n = pt.hit_normal.Normalized();
        float dn = d.Dot(n);
        // Only slide tangentially when radial elongation would push back into the collider
        // and stay away from the |dn| ~= length singularity
        if (dist < length && dn < -0.02f * length && (-dn) < length * 0.85f) {
            JPH::Vec3 tang = d - n * dn;
            float tlen = tang.Length();
            if (tlen > 1e-4f) {
                tang /= tlen;
                float req_t = std::sqrt(std::max(0.0f, length * length - dn * dn));
                pt.pos = head_pos + n * dn + tang * req_t;
                return;
            }
            if (pt.has_outward && pt.outward_world.LengthSq() > 1e-6f) {
                JPH::Vec3 out_t = pt.outward_world - n * pt.outward_world.Dot(n);
                float olen = out_t.Length();
                if (olen > 1e-4f) {
                    float req_t = std::sqrt(std::max(0.0f, length * length - dn * dn));
                    pt.pos = head_pos + n * dn + (out_t / olen) * req_t;
                    return;
                }
            }
        }
    }

    pt.pos = head_pos + (d / dist) * length;
}

} // namespace

// ---------------------------------------------------------------------------
// Jolt Layer filters (for scene static meshes & kinematic convex colliders)
// ---------------------------------------------------------------------------

YumeBroadPhaseLayerInterface::YumeBroadPhaseLayerInterface() {
    mObjectToBroadPhase[Layers::STATIC]    = BroadPhaseLayers::NON_MOVING;
    mObjectToBroadPhase[Layers::KINEMATIC] = BroadPhaseLayers::MOVING;
}

#if defined(JPH_EXTERNAL_PROFILE) || defined(JPH_PROFILE_ENABLED)
const char* YumeBroadPhaseLayerInterface::GetBroadPhaseLayerName(JPH::BroadPhaseLayer inLayer) const {
    return (static_cast<JPH::BroadPhaseLayer::Type>(inLayer) == 0) ? "NON_MOVING" : "MOVING";
}
#endif

bool YumeObjectVsBroadPhaseLayerFilter::ShouldCollide(
    JPH::ObjectLayer, JPH::BroadPhaseLayer) const {
    return true;
}

bool YumeObjectLayerPairFilter::ShouldCollide(
    JPH::ObjectLayer, JPH::ObjectLayer) const {
    return false; // Scene colliders only respond to explicit NarrowPhase queries
}

// ---------------------------------------------------------------------------
// YumeWorldImpl
// ---------------------------------------------------------------------------

YumeWorldImpl::YumeWorldImpl() {
    ensure_jolt_initialized();

    mTempAllocator = std::make_unique<JPH::TempAllocatorImpl>(4 * 1024 * 1024);
    int threads = std::max(1, static_cast<int>(std::thread::hardware_concurrency()) - 1);
    mJobSystem = std::make_unique<JPH::JobSystemThreadPool>(
        JPH::cMaxPhysicsJobs, JPH::cMaxPhysicsBarriers, threads);

    mPhysicsSystem.Init(
        1024, 0, 2048, 1024,
        mBroadPhaseLayerInterface, mObjectVsBroadPhaseLayerFilter, mObjectLayerPairFilter);

    mWind.enabled = 0;
    mWind.direction[0] = 1.0f;
    mWind.direction[1] = 0.0f;
    mWind.direction[2] = 0.0f;
    mWind.strength = 1.0f;
    mWind.turbulence = 1.5f;
    mWind.noise_scale = 1.5f;
    mWind.noise_speed = 0.5f;
    mWind.seed = 0;

    mFloor.enabled = 0;
    mFloor.z_height = 0.0f;
    mFloor.friction = 0.5f;
    mFloor.restitution = 0.0f;
    mFloor.collision_layer = 0xFFFFu;
}

YumeWorldImpl::~YumeWorldImpl() {
    clear_rig();
    clear_scene_colliders();
}

void YumeWorldImpl::remove_body_safe(JPH::BodyID& id) {
    if (!id.IsInvalid()) {
        JPH::BodyInterface& bi = mPhysicsSystem.GetBodyInterface();
        if (bi.IsAdded(id)) {
            bi.RemoveBody(id);
        }
        bi.DestroyBody(id);
        id = JPH::BodyID();
    }
}

void YumeWorldImpl::clear_rig() {
    mParticles.clear();
    mBones.clear();
    mBoneColliders.clear();
    mLateralLinks.clear();
}

void YumeWorldImpl::set_gravity(float gx, float gy, float gz) {
    mGravity = JPH::Vec3(gx, gy, gz);
}

void YumeWorldImpl::set_wind(const YumeWindParams& wind) {
    mWind = wind;
}

void YumeWorldImpl::set_floor(const YumeFloorParams& floor_params) {
    mFloor = floor_params;
}

void YumeWorldImpl::clear_scene_colliders() {
    for (auto& id : mSceneColliders) {
        remove_body_safe(id);
    }
    mSceneColliders.clear();
}

int32_t YumeWorldImpl::add_static_mesh(
    const float* vertices_xyz, int32_t vertex_count,
    const uint32_t* indices, int32_t index_count,
    float friction, float restitution, uint16_t /*collision_layer*/) {
    if (!vertices_xyz || !indices || vertex_count < 3 || index_count < 3) {
        return -1;
    }

    JPH::VertexList verts;
    verts.reserve(static_cast<size_t>(vertex_count));
    for (int32_t i = 0; i < vertex_count; ++i) {
        verts.push_back(JPH::Float3(
            vertices_xyz[i * 3 + 0],
            vertices_xyz[i * 3 + 1],
            vertices_xyz[i * 3 + 2]));
    }

    JPH::IndexedTriangleList tris;
    int32_t tri_count = index_count / 3;
    tris.reserve(static_cast<size_t>(tri_count));
    for (int32_t t = 0; t < tri_count; ++t) {
        uint32_t i0 = indices[t * 3 + 0];
        uint32_t i1 = indices[t * 3 + 1];
        uint32_t i2 = indices[t * 3 + 2];
        if (i0 < static_cast<uint32_t>(vertex_count) &&
            i1 < static_cast<uint32_t>(vertex_count) &&
            i2 < static_cast<uint32_t>(vertex_count)) {
            tris.push_back(JPH::IndexedTriangle(i0, i1, i2));
        }
    }

    if (tris.empty()) {
        return -1;
    }

    JPH::MeshShapeSettings mesh_settings(verts, tris);
    JPH::ShapeSettings::ShapeResult res = mesh_settings.Create();
    if (res.HasError()) {
        return -1;
    }

    JPH::BodyCreationSettings bcs(
        res.Get(),
        JPH::RVec3::sZero(),
        JPH::Quat::sIdentity(),
        JPH::EMotionType::Static,
        Layers::STATIC);
    bcs.mFriction = clampf(friction, 0.0f, 1.0f);
    bcs.mRestitution = clampf(restitution, 0.0f, 1.0f);

    JPH::BodyInterface& bi = mPhysicsSystem.GetBodyInterface();
    JPH::BodyID id = bi.CreateAndAddBody(bcs, JPH::EActivation::DontActivate);
    if (id.IsInvalid()) {
        return -1;
    }

    mPhysicsSystem.OptimizeBroadPhase();
    int32_t handle = static_cast<int32_t>(mSceneColliders.size());
    mSceneColliders.push_back(id);
    return handle;
}

int32_t YumeWorldImpl::add_kinematic_convex(
    const float* vertices_xyz, int32_t vertex_count,
    const YumeTransform& initial_transform,
    float friction, float restitution, uint16_t /*collision_layer*/) {
    if (!vertices_xyz || vertex_count < 4) {
        return -1;
    }

    JPH::Array<JPH::Vec3> pts;
    pts.reserve(static_cast<size_t>(vertex_count));
    for (int32_t i = 0; i < vertex_count; ++i) {
        pts.push_back(JPH::Vec3(
            vertices_xyz[i * 3 + 0],
            vertices_xyz[i * 3 + 1],
            vertices_xyz[i * 3 + 2]));
    }

    JPH::ConvexHullShapeSettings hull_settings(pts);
    JPH::ShapeSettings::ShapeResult res = hull_settings.Create();
    if (res.HasError()) {
        return -1;
    }

    JPH::BodyCreationSettings bcs(
        res.Get(),
        JPH::RVec3(to_jolt_vec3(initial_transform.pos)),
        to_jolt_quat(initial_transform.rot),
        JPH::EMotionType::Kinematic,
        Layers::KINEMATIC);
    bcs.mFriction = clampf(friction, 0.0f, 1.0f);
    bcs.mRestitution = clampf(restitution, 0.0f, 1.0f);

    JPH::BodyInterface& bi = mPhysicsSystem.GetBodyInterface();
    JPH::BodyID id = bi.CreateAndAddBody(bcs, JPH::EActivation::DontActivate);
    if (id.IsInvalid()) {
        return -1;
    }

    mPhysicsSystem.OptimizeBroadPhase();
    int32_t handle = static_cast<int32_t>(mSceneColliders.size());
    mSceneColliders.push_back(id);
    return handle;
}

void YumeWorldImpl::update_kinematic_convex(
    int32_t handle, const YumeTransform& target_transform, float /*dt*/) {
    if (handle < 0 || handle >= static_cast<int32_t>(mSceneColliders.size())) {
        return;
    }
    JPH::BodyID id = mSceneColliders[handle];
    if (id.IsInvalid()) {
        return;
    }
    JPH::BodyInterface& bi = mPhysicsSystem.GetBodyInterface();
    bi.SetPositionAndRotation(
        id,
        JPH::RVec3(to_jolt_vec3(target_transform.pos)),
        to_jolt_quat(target_transform.rot),
        JPH::EActivation::DontActivate);
}

int32_t YumeWorldImpl::rebuild_rig(
    const YumeBoneDesc* bones, int32_t bone_count,
    const YumeTransform* rest_bone_transforms,
    const YumeTransform* kinematic_parent_rest,
    const YumeColliderDesc* colliders, int32_t collider_count,
    const YumeTransform* collider_rest) {
    clear_rig();

    if (bone_count < 0 || collider_count < 0) {
        return -1;
    }

    // 1. Store bone colliders (primitive capsules/spheres/boxes evaluated analytically in XPBD)
    mBoneColliders.resize(static_cast<size_t>(collider_count));
    for (int32_t i = 0; i < collider_count; ++i) {
        RuntimeCollider& rc = mBoneColliders[i];
        rc.desc = colliders[i];
        rc.prev_pos = to_jolt_vec3(collider_rest[i].pos);
        rc.prev_rot = to_jolt_quat(collider_rest[i].rot);
        rc.cur_pos = rc.prev_pos;
        rc.cur_rot = rc.prev_rot;
    }

    // 2. Build topological bone list & shared XPBD particles
    mBones.resize(static_cast<size_t>(bone_count));
    mParticles.reserve(static_cast<size_t>(bone_count * 2));

    for (int32_t i = 0; i < bone_count; ++i) {
        RuntimeBone& rb = mBones[i];
        rb.desc = bones[i];

        JPH::Vec3 head_pos = to_jolt_vec3(rest_bone_transforms[i].pos);
        JPH::Quat bone_rot = to_jolt_quat(rest_bone_transforms[i].rot);
        float length = std::max(0.01f, rb.desc.length);
        JPH::Vec3 tail_pos = head_pos + bone_rot * JPH::Vec3(0.0f, length, 0.0f);

        JPH::Vec3 parent_pos = JPH::Vec3::sZero();
        JPH::Quat parent_rot = JPH::Quat::sIdentity();
        bool has_sim_parent = (rb.desc.parent_id >= 0 && rb.desc.parent_id < i);

        if (has_sim_parent) {
            parent_pos = to_jolt_vec3(rest_bone_transforms[rb.desc.parent_id].pos);
            parent_rot = to_jolt_quat(rest_bone_transforms[rb.desc.parent_id].rot);
            rb.root_bone_index = mBones[rb.desc.parent_id].root_bone_index;
        } else {
            if (kinematic_parent_rest) {
                parent_pos = to_jolt_vec3(kinematic_parent_rest[i].pos);
                parent_rot = to_jolt_quat(kinematic_parent_rest[i].rot);
            }
            rb.root_bone_index = i;
        }

        rb.prev_parent_pos = parent_pos;
        rb.prev_parent_rot = parent_rot;
        rb.cur_parent_pos = parent_pos;
        rb.cur_parent_rot = parent_rot;

        JPH::Quat inv_parent = parent_rot.Conjugated();
        rb.rest_local_pos = inv_parent * (head_pos - parent_pos);
        rb.rest_local_rot = (inv_parent * bone_rot).Normalized();
        rb.rest_from_root_rot = has_sim_parent
            ? (mBones[rb.desc.parent_id].rest_from_root_rot * rb.rest_local_rot).Normalized()
            : rb.rest_local_rot;
        rb.prev_target_local_pos = rb.rest_local_pos;
        rb.prev_target_local_rot = rb.rest_local_rot;
        rb.cur_target_local_pos = rb.rest_local_pos;
        rb.cur_target_local_rot = rb.rest_local_rot;
        rb.cur_from_root_rot = rb.rest_from_root_rot;
        rb.out_rot = bone_rot;

        // Share particle with parent's tail when bone is connected (or nearly connected) to parent tail
        if (has_sim_parent) {
            int32_t p_tail_idx = mBones[rb.desc.parent_id].tail_particle;
            JPH::Vec3 p_tail_pos = mParticles[p_tail_idx].pos;
            if ((head_pos - p_tail_pos).LengthSq() < 0.03f * 0.03f) {
                rb.head_particle = p_tail_idx;
                rb.head_is_parent_tail = true;
            }
        }

        const bool loc_dyn = (rb.desc.use_physics != 0) &&
            (rb.desc.motion_mode == YUME_MOTION_LOCATION || rb.desc.motion_mode == YUME_MOTION_BOTH) &&
            !rb.head_is_parent_tail;
        const bool rot_dyn = (rb.desc.use_physics != 0) &&
            (rb.desc.motion_mode != YUME_MOTION_LOCATION);
        const float bone_inv_mass = 1.0f / std::max(0.02f, rb.desc.mass);
        const float clamped_grav = clampf(rb.desc.gravity_scale, -16.0f, 16.0f);

        if (rb.head_particle < 0) {
            XPBDParticle hp{};
            hp.pos = head_pos;
            hp.prev_pos = head_pos;
            hp.goal_pos = head_pos;
            hp.prev_goal_pos = head_pos;
            hp.goal_vel = JPH::Vec3::sZero();
            hp.vel = JPH::Vec3::sZero();
            hp.inv_mass = loc_dyn ? bone_inv_mass : 0.0f;
            hp.radius = std::max(0.004f, rb.desc.radius);
            hp.friction = clampf(rb.desc.friction, 0.0f, 1.0f);
            hp.gravity_scale = clamped_grav;
            hp.stiffness = clampf(rb.desc.stiffness, 0.0f, 1.0f);
            hp.damping = clampf(rb.desc.damping, 0.0f, 1.0f);
            hp.air_drag = clampf(rb.desc.air_drag, 0.0f, 10.0f);
            hp.wind_influence = rb.desc.wind_influence;
            hp.wind_phase = rb.desc.wind_phase;
            hp.collision_layer = rb.desc.collision_layer ? rb.desc.collision_layer : 0xFFFFu;
            hp.collision_mask = rb.desc.collision_mask ? rb.desc.collision_mask : 0xFFFFu;
            hp.use_collisions = rb.desc.use_collisions;
            hp.self_collision = rb.desc.self_collision;
            hp.has_outward = rb.desc.has_outward;
            hp.root_bone_index = rb.root_bone_index;
            hp.outward_local = to_jolt_vec3(rb.desc.outward_local);
            rb.head_particle = static_cast<int32_t>(mParticles.size());
            mParticles.push_back(hp);
        }

        // Create tail particle for this bone
        XPBDParticle tp{};
        tp.pos = tail_pos;
        tp.prev_pos = tail_pos;
        tp.goal_pos = tail_pos;
        tp.prev_goal_pos = tail_pos;
        tp.goal_vel = JPH::Vec3::sZero();
        tp.vel = JPH::Vec3::sZero();
        tp.inv_mass = rot_dyn ? bone_inv_mass : 0.0f;
        tp.radius = (rb.desc.bone_shape_type == 1)
            ? std::max(0.006f, rb.desc.panel_thickness * 0.5f)
            : std::max(0.004f, rb.desc.radius);
        tp.friction = clampf(rb.desc.friction, 0.0f, 1.0f);
        tp.gravity_scale = clamped_grav;
        tp.stiffness = clampf(rb.desc.stiffness, 0.0f, 1.0f);
        tp.damping = clampf(rb.desc.damping, 0.0f, 1.0f);
        tp.air_drag = clampf(rb.desc.air_drag, 0.0f, 10.0f);
        tp.wind_influence = rb.desc.wind_influence;
        tp.wind_phase = rb.desc.wind_phase;
        tp.collision_layer = rb.desc.collision_layer ? rb.desc.collision_layer : 0xFFFFu;
        tp.collision_mask = rb.desc.collision_mask ? rb.desc.collision_mask : 0xFFFFu;
        tp.use_collisions = rb.desc.use_collisions;
        tp.self_collision = rb.desc.self_collision;
        tp.has_outward = rb.desc.has_outward;
        tp.root_bone_index = rb.root_bone_index;
        tp.outward_local = to_jolt_vec3(rb.desc.outward_local);

        rb.tail_particle = static_cast<int32_t>(mParticles.size());
        mParticles.push_back(tp);
    }

    return 0;
}

int32_t YumeWorldImpl::set_lateral_links(const YumeLateralLink* links, int32_t link_count) {
    mLateralLinks.clear();
    if (!links || link_count <= 0) {
        return 0;
    }

    int32_t created = 0;
    for (int32_t i = 0; i < link_count; ++i) {
        const YumeLateralLink& ln = links[i];
        if (ln.bone_a < 0 || ln.bone_a >= static_cast<int32_t>(mBones.size()) ||
            ln.bone_b < 0 || ln.bone_b >= static_cast<int32_t>(mBones.size()) ||
            ln.bone_a == ln.bone_b) {
            continue;
        }
        int32_t pa = mBones[ln.bone_a].tail_particle;
        int32_t pb = mBones[ln.bone_b].tail_particle;
        if (pa < 0 || pb < 0 || pa == pb) {
            continue;
        }

        float rest_d = (mParticles[pb].pos - mParticles[pa].pos).Length();
        if (rest_d < 1e-4f) {
            rest_d = std::max(0.005f, ln.rest_distance);
        }

        RuntimeLateralLink rl{};
        rl.particle_a = pa;
        rl.particle_b = pb;
        rl.rest_dist = rest_d;
        rl.min_dist = std::max(0.002f, rest_d * clampf(ln.min_factor, 0.2f, 1.0f));
        rl.max_dist = std::max(rl.min_dist, rest_d * clampf(ln.max_factor, 1.0f, 2.5f));
        rl.stiffness = clampf(ln.stiffness, 0.0f, 1.0f);
        rl.is_cloth_edge = ln.is_cloth_edge;
        rl.edge_radius = 0.5f * (mParticles[pa].radius + mParticles[pb].radius);
        rl.collision_mask = mParticles[pa].collision_mask | mParticles[pb].collision_mask;
        rl.use_collisions = (mParticles[pa].use_collisions || mParticles[pb].use_collisions) ? 1 : 0;

        mLateralLinks.push_back(rl);
        ++created;
    }

    return created;
}

void YumeWorldImpl::reset(
    const YumeTransform* bone_transforms,
    const YumeTransform* kinematic_parents,
    const YumeTransform* collider_transforms) {
    if (collider_transforms) {
        for (size_t i = 0; i < mBoneColliders.size(); ++i) {
            mBoneColliders[i].prev_pos = to_jolt_vec3(collider_transforms[i].pos);
            mBoneColliders[i].prev_rot = to_jolt_quat(collider_transforms[i].rot);
            mBoneColliders[i].cur_pos = mBoneColliders[i].prev_pos;
            mBoneColliders[i].cur_rot = mBoneColliders[i].prev_rot;
        }
    }

    for (size_t i = 0; i < mBones.size(); ++i) {
        RuntimeBone& rb = mBones[i];
        rb.prev_target_local_pos = rb.rest_local_pos;
        rb.prev_target_local_rot = rb.rest_local_rot;
        rb.cur_target_local_pos = rb.rest_local_pos;
        rb.cur_target_local_rot = rb.rest_local_rot;
        rb.cur_from_root_rot = rb.rest_from_root_rot;
        if (kinematic_parents && rb.desc.parent_id < 0) {
            rb.prev_parent_pos = to_jolt_vec3(kinematic_parents[i].pos);
            rb.prev_parent_rot = to_jolt_quat(kinematic_parents[i].rot);
            rb.cur_parent_pos = rb.prev_parent_pos;
            rb.cur_parent_rot = rb.prev_parent_rot;
        }
        if (bone_transforms) {
            JPH::Vec3 head = to_jolt_vec3(bone_transforms[i].pos);
            JPH::Quat rot = to_jolt_quat(bone_transforms[i].rot);
            float length = std::max(0.01f, rb.desc.length);
            JPH::Vec3 tail = head + rot * JPH::Vec3(0.0f, length, 0.0f);

            if (rb.head_particle >= 0 && !rb.head_is_parent_tail) {
                mParticles[rb.head_particle].pos = head;
                mParticles[rb.head_particle].prev_pos = head;
                mParticles[rb.head_particle].goal_pos = head;
                mParticles[rb.head_particle].prev_goal_pos = head;
                mParticles[rb.head_particle].goal_vel = JPH::Vec3::sZero();
                mParticles[rb.head_particle].vel = JPH::Vec3::sZero();
            }
            if (rb.tail_particle >= 0) {
                // Keep prev_goal_pos synced to rest-derived goal tail so live rebuilds never inject fake goal_vel!
                JPH::Quat p_rot = (rb.desc.parent_id >= 0 && rb.desc.parent_id < static_cast<int32_t>(i))
                    ? mBones[rb.desc.parent_id].out_rot
                    : rb.cur_parent_rot;
                JPH::Quat goal_rot = (p_rot * rb.rest_local_rot).Normalized();
                JPH::Vec3 rest_goal_tail = head + goal_rot * JPH::Vec3(0.0f, length, 0.0f);

                mParticles[rb.tail_particle].pos = tail;
                mParticles[rb.tail_particle].prev_pos = tail;
                mParticles[rb.tail_particle].goal_pos = rest_goal_tail;
                mParticles[rb.tail_particle].prev_goal_pos = rest_goal_tail;
                mParticles[rb.tail_particle].goal_vel = JPH::Vec3::sZero();
                mParticles[rb.tail_particle].vel = JPH::Vec3::sZero();
            }
            rb.out_rot = rot;
        }
    }
}

void YumeWorldImpl::solve_particle_body_collisions(XPBDParticle& p) {
    if (!p.use_collisions || p.inv_mass <= 0.0f) {
        return;
    }

    for (const auto& c : mBoneColliders) {
        if (!c.desc.enabled) {
            continue;
        }
        uint16_t clayer = c.desc.collision_layer ? c.desc.collision_layer : 0xFFFFu;
        if ((p.collision_mask & clayer) == 0) {
            continue;
        }
        JPH::Vec3 push;
        if (push_point_out_of_collider(p.pos, p.radius, c, p.has_outward != 0, p.outward_world, push)) {
            p.pos += push;
            record_particle_hit(p, push, c.lin_vel);
        }
    }
}

void YumeWorldImpl::solve_edge_body_collisions(
    XPBDParticle& pa, XPBDParticle& pb, float edge_radius, uint16_t mask) {
    if (pa.inv_mass <= 0.0f && pb.inv_mass <= 0.0f) {
        return;
    }

    JPH::Vec3 avg_out = JPH::Vec3::sZero();
    if (pa.has_outward) avg_out += pa.outward_world;
    if (pb.has_outward) avg_out += pb.outward_world;
    bool has_out = (avg_out.LengthSq() > 0.25f);
    if (has_out) {
        avg_out = avg_out.Normalized();
    }

    // If pa is a pinned waist/root particle (inv_mass == 0), start edge check 35% down the bone
    // so waist hip colliders never launch the distal skirt tip upward!
    JPH::Vec3 seg_a = (pa.inv_mass <= 0.0f) ? (pa.pos + (pb.pos - pa.pos) * 0.35f) : pa.pos;
    JPH::Vec3 seg_b = pb.pos;

    for (const auto& c : mBoneColliders) {
        if (!c.desc.enabled) {
            continue;
        }
        uint16_t clayer = c.desc.collision_layer ? c.desc.collision_layer : 0xFFFFu;
        if ((mask & clayer) == 0) {
            continue;
        }

        float s = 0.5f;
        JPH::Vec3 edge_pt;

        if (c.desc.shape_type == YUME_SHAPE_SPHERE) {
            edge_pt = closest_point_on_segment(c.cur_pos, seg_a, seg_b, s);
        } else if (c.desc.shape_type == YUME_SHAPE_CAPSULE) {
            float t = 0.0f;
            JPH::Vec3 col_pt;
            closest_points_segment_segment(seg_a, seg_b, c.cap_a, c.cap_b, s, t, edge_pt, col_pt);
        } else {
            s = 0.5f;
            edge_pt = (seg_a + seg_b) * 0.5f;
        }

        JPH::Vec3 push;
        if (push_point_out_of_collider(edge_pt, edge_radius, c, has_out, avg_out, push)) {
            // Cap edge push gently so cloth panels drape over limbs without launching neighboring strands
            constexpr float kMaxEdgePush = 0.024f;
            float plen = push.Length();
            if (plen > kMaxEdgePush) {
                push *= (kMaxEdgePush / plen);
            }
            float wa = (1.0f - s) * pa.inv_mass;
            float wb = s * pb.inv_mass;
            float wsum = wa + wb;
            if (wsum > 1e-8f) {
                constexpr float kEdgeRelax = 0.45f;
                if (pa.inv_mass > 0.0f) {
                    JPH::Vec3 da = push * ((wa / wsum) * kEdgeRelax);
                    pa.pos += da;
                    record_particle_hit(pa, push, c.lin_vel);
                }
                if (pb.inv_mass > 0.0f) {
                    JPH::Vec3 db = push * ((wb / wsum) * kEdgeRelax);
                    pb.pos += db;
                    record_particle_hit(pb, push, c.lin_vel);
                }
            }
        }
    }
}

void YumeWorldImpl::solve_particle_world_collisions(XPBDParticle& p) {
    if (!p.use_collisions || p.inv_mass <= 0.0f) {
        return;
    }

    // 1. Floor plane collision
    if (mFloor.enabled) {
        uint16_t flayer = mFloor.collision_layer ? mFloor.collision_layer : 0xFFFFu;
        if ((p.collision_mask & flayer) != 0) {
            float min_z = mFloor.z_height + p.radius;
            if (p.pos.GetZ() < min_z) {
                float dz = min_z - p.pos.GetZ();
                p.pos.SetZ(min_z);
                record_particle_hit(p, JPH::Vec3(0.0f, 0.0f, dz), JPH::Vec3::sZero());
            }
        }
    }

    // 2. Scene static meshes & kinematic convex hulls via Jolt NarrowPhaseQuery
    if (!mSceneColliders.empty()) {
        JPH::SphereShape sphere(std::max(0.004f, p.radius));
        JPH::CollideShapeSettings settings;
        settings.mMaxSeparationDistance = 0.0f;
        JPH::AllHitCollisionCollector<JPH::CollideShapeCollector> collector;

        mPhysicsSystem.GetNarrowPhaseQuery().CollideShape(
            &sphere,
            JPH::Vec3::sReplicate(1.0f),
            JPH::RMat44::sTranslation(JPH::RVec3(p.pos)),
            settings,
            JPH::RVec3::sZero(),
            collector);

        for (const JPH::CollideShapeResult& hit : collector.mHits) {
            if (hit.mPenetrationDepth > 0.0f && hit.mPenetrationAxis.LengthSq() > 1e-10f) {
                JPH::Vec3 n = -hit.mPenetrationAxis.Normalized();
                JPH::Vec3 dp = n * hit.mPenetrationDepth;
                p.pos += dp;
                record_particle_hit(p, dp, JPH::Vec3::sZero());
            }
        }
    }
}

void YumeWorldImpl::step(
    float dt, float sim_time, int32_t substeps,
    const YumeTransform* kinematic_parents,
    const YumeTransform* target_local_poses,
    const YumeTransform* collider_transforms,
    YumeTransform* out_bone_transforms) {
    if (!out_bone_transforms || mBones.empty()) {
        return;
    }

    dt = clampf(dt, 1e-4f, 0.1f);
    // XPBD substeps are very fast (~0.02 ms each), use at least 4 substeps for smooth anti-tunneling
    int32_t steps = std::max(4, std::min(16, substeps * 3));
    float sub_dt = dt / static_cast<float>(steps);

    // Pre-sample wind once per particle per tick
    if (mWind.enabled) {
        for (auto& p : mParticles) {
            if (p.inv_mass > 0.0f && p.wind_influence > 1e-5f) {
                p.wind_accel = eval_wind_accel(mWind, p.pos, sim_time, p.wind_phase) * p.wind_influence;
            } else {
                p.wind_accel = JPH::Vec3::sZero();
            }
        }
    } else {
        for (auto& p : mParticles) {
            p.wind_accel = JPH::Vec3::sZero();
        }
    }

    // Evaluate Flow local rotations once per bone per tick
    std::vector<JPH::Quat> flow_quats(mBones.size(), JPH::Quat::sIdentity());
    for (size_t i = 0; i < mBones.size(); ++i) {
        if (mBones[i].desc.use_flow) {
            flow_quats[i] = eval_flow_local_rotation(mBones[i].desc, sim_time);
        }
    }

    // Precompute collider linear velocities once per frame (clamped against teleports)
    if (collider_transforms) {
        const float inv_dt = 1.0f / dt;
        for (size_t i = 0; i < mBoneColliders.size(); ++i) {
            RuntimeCollider& rc = mBoneColliders[i];
            JPH::Vec3 tp = to_jolt_vec3(collider_transforms[i].pos);
            JPH::Vec3 lv = (tp - rc.prev_pos) * inv_dt;
            float lsq = lv.LengthSq();
            if (lsq > 100.0f) {
                lv *= (10.0f / std::sqrt(lsq));
            }
            rc.lin_vel = lv;
        }
    }

    // Run XPBD substeps
    for (int32_t s = 1; s <= steps; ++s) {
        float alpha = static_cast<float>(s) / static_cast<float>(steps);

        // 1. Interpolate body colliders
        if (collider_transforms) {
            for (size_t i = 0; i < mBoneColliders.size(); ++i) {
                RuntimeCollider& rc = mBoneColliders[i];
                JPH::Vec3 tp = to_jolt_vec3(collider_transforms[i].pos);
                JPH::Quat tq = to_jolt_quat(collider_transforms[i].rot);
                rc.cur_pos = rc.prev_pos + (tp - rc.prev_pos) * alpha;
                rc.cur_rot = rc.prev_rot.SLERP(tq, alpha);
                if (rc.desc.shape_type == YUME_SHAPE_CAPSULE) {
                    rc.cap_axis = (rc.cur_rot * JPH::Vec3(0.0f, 1.0f, 0.0f)).Normalized();
                    float hh = std::max(0.001f, rc.desc.half_height);
                    rc.cap_a = rc.cur_pos - rc.cap_axis * hh;
                    rc.cap_b = rc.cur_pos + rc.cap_axis * hh;
                }
            }
        }

        // 2. Interpolate kinematic root parents & live animated targets, then compute goal poses
        for (size_t i = 0; i < mBones.size(); ++i) {
            RuntimeBone& rb = mBones[i];
            JPH::Vec3 ppos = JPH::Vec3::sZero();
            JPH::Quat prot = JPH::Quat::sIdentity();

            if (target_local_poses) {
                JPH::Vec3 tlp = to_jolt_vec3(target_local_poses[i].pos);
                JPH::Quat tlq = to_jolt_quat(target_local_poses[i].rot);
                rb.cur_target_local_pos = rb.prev_target_local_pos + (tlp - rb.prev_target_local_pos) * alpha;
                rb.cur_target_local_rot = rb.prev_target_local_rot.SLERP(tlq, alpha);
            } else {
                rb.cur_target_local_pos = rb.rest_local_pos;
                rb.cur_target_local_rot = rb.rest_local_rot;
            }

            if (rb.desc.parent_id >= 0 && rb.desc.parent_id < static_cast<int32_t>(i)) {
                const RuntimeBone& parent = mBones[rb.desc.parent_id];
                prot = parent.out_rot;
                rb.cur_from_root_rot = (parent.cur_from_root_rot * rb.cur_target_local_rot).Normalized();
                if (rb.head_is_parent_tail) {
                    rb.goal_head = mParticles[rb.head_particle].pos;
                } else {
                    rb.goal_head = mParticles[parent.head_particle].pos + prot * rb.cur_target_local_pos;
                }
            } else {
                rb.cur_from_root_rot = rb.cur_target_local_rot;
                if (kinematic_parents) {
                    JPH::Vec3 tp = to_jolt_vec3(kinematic_parents[i].pos);
                    JPH::Quat tq = to_jolt_quat(kinematic_parents[i].rot);
                    ppos = rb.prev_parent_pos + (tp - rb.prev_parent_pos) * alpha;
                    prot = rb.prev_parent_rot.SLERP(tq, alpha);
                    rb.cur_parent_pos = ppos;
                    rb.cur_parent_rot = prot;
                }
                rb.goal_head = ppos + prot * rb.cur_target_local_pos;
            }

            JPH::Quat local_goal_rot = (prot * rb.cur_target_local_rot * flow_quats[i]).Normalized();
            if (rb.desc.parent_id >= 0 && rb.root_bone_index >= 0 && rb.desc.use_physics) {
                // Cohesive hair/chain "pose-back": blend local-parent continuation (drapes under tilt)
                // with root kinematic hairstyle/animated silhouette (prevents wet-string curling!)
                JPH::Quat kin_rot = (mBones[rb.root_bone_index].cur_parent_rot * rb.cur_from_root_rot * flow_quats[i]).Normalized();
                float pose_back = clampf(
                    rb.desc.stiffness * 0.55f / (1.0f + 0.25f * static_cast<float>(rb.desc.chain_depth)),
                    0.0f, 0.35f);
                rb.goal_rot = (pose_back > 1e-4f) ? local_goal_rot.SLERP(kin_rot, pose_back) : local_goal_rot;
            } else {
                rb.goal_rot = local_goal_rot;
            }
            float length = std::max(0.01f, rb.desc.length);

            // Head particle goal update (dynamic for LOCATION/BOTH, pinned for ROTATION)
            JPH::Vec3 head_ref_for_tail = rb.goal_head;
            if (!rb.head_is_parent_tail && rb.head_particle >= 0) {
                XPBDParticle& hp = mParticles[rb.head_particle];
                if (hp.inv_mass > 0.0f) {
                    JPH::Vec3 hgvel = (rb.goal_head - hp.prev_goal_pos) / sub_dt;
                    float hgspd = hgvel.Length();
                    if (hgspd > 1e-4f) {
                        constexpr float kSoftRefSpeed = 2.8f;
                        hgvel *= ((hgspd / (1.0f + hgspd / kSoftRefSpeed)) / hgspd);
                    }
                    hp.goal_vel = hgvel;
                    hp.prev_goal_pos = rb.goal_head;
                    hp.goal_pos = rb.goal_head;
                    if (hp.has_outward && hp.root_bone_index >= 0) {
                        hp.outward_world = (mBones[hp.root_bone_index].cur_parent_rot * hp.outward_local).Normalized();
                    }
                    head_ref_for_tail = hp.pos;
                } else {
                    hp.vel = (rb.desc.parent_id >= 0)
                        ? ((rb.goal_head - hp.goal_pos) / sub_dt)
                        : JPH::Vec3::sZero();
                    hp.pos = rb.goal_head;
                    hp.prev_pos = rb.goal_head;
                    hp.goal_pos = rb.goal_head;
                    hp.prev_goal_pos = rb.goal_head;
                }
            }

            JPH::Vec3 goal_tail = head_ref_for_tail + rb.goal_rot * JPH::Vec3(0.0f, length, 0.0f);
            if (rb.tail_particle >= 0) {
                XPBDParticle& tp = mParticles[rb.tail_particle];
                JPH::Vec3 gvel = (rb.desc.parent_id >= 0 && rb.head_particle >= 0)
                    ? mParticles[rb.head_particle].vel
                    : ((rb.head_particle >= 0 && mParticles[rb.head_particle].inv_mass > 0.0f)
                        ? mParticles[rb.head_particle].vel
                        : ((goal_tail - tp.prev_goal_pos) / sub_dt));
                float gspd = gvel.Length();
                if (gspd > 1e-4f) {
                    constexpr float kSoftRefSpeed = 2.8f;
                    float sat_spd = gspd / (1.0f + gspd / kSoftRefSpeed);
                    gvel *= (sat_spd / gspd);
                }
                tp.goal_vel = gvel;
                tp.prev_goal_pos = goal_tail;
                tp.goal_pos = goal_tail;
                if (tp.has_outward && tp.root_bone_index >= 0) {
                    tp.outward_world = (mBones[tp.root_bone_index].cur_parent_rot * tp.outward_local).Normalized();
                }
            }
        }

        // 3. Damped harmonic oscillator with true zero-damping & zero-stiffness support:
        //    - stiffness == 0 -> exact 0 spring return; >= 0.05 matches classic organic feel
        //    - damping == 0 & air_drag == 0 -> pure symplectic integration (perpetual motion!)
        for (auto& p : mParticles) {
            p.collided_this_step = 0;
            p.hit_normal = JPH::Vec3::sZero();
            p.hit_vel_accum = JPH::Vec3::sZero();
            p.hit_count = 0;
            if (p.inv_mass <= 0.0f) {
                p.pos = p.goal_pos;
                p.prev_pos = p.goal_pos;
                continue;
            }

            float w = (p.stiffness < 0.05f)
                ? (p.stiffness * (1.8f + 0.05f * 22.0f) / 0.05f)
                : (1.8f + p.stiffness * 22.0f);
            float zeta = (p.damping < 0.15f)
                ? (p.damping * (0.12f + 0.15f * 1.48f) / 0.15f)
                : (0.12f + p.damping * 1.48f);
            float c_struct = 2.0f * zeta * w;
            float speed = p.vel.Length();
            float c_air = p.air_drag * (3.5f + 5.0f * speed);
            float k = w * w;

            JPH::Vec3 accel = mGravity * p.gravity_scale + p.wind_accel;
            float c_tot = c_struct + c_air;
            bool undamped = (p.damping <= 1e-4f && p.air_drag <= 1e-4f);
            float impl_k = undamped ? 0.0f : ((sub_dt * sub_dt) * k);
            float denom = 1.0f + sub_dt * c_tot + impl_k;
            p.vel = (p.vel + sub_dt * (accel + (p.goal_pos - p.pos) * k + p.goal_vel * c_struct)) / denom;

            p.prev_pos = p.pos;
            p.pos += p.vel * sub_dt;
        }

        // 4. Constraint & Collision projection iterations (collisions win at the end of every iteration!)
        constexpr int kSolverIters = 4;
        for (int iter = 0; iter < kSolverIters; ++iter) {
            // 4a. Bone length (stretch) constraints & head translation sphere limit — root to tip
            for (size_t i = 0; i < mBones.size(); ++i) {
                const RuntimeBone& rb = mBones[i];
                if (!rb.desc.use_physics) continue;
                XPBDParticle& ph = mParticles[rb.head_particle];
                XPBDParticle& pt = mParticles[rb.tail_particle];

                // Enforce optional spherical translation limit on dynamic head particles
                if (!rb.head_is_parent_tail && ph.inv_mass > 0.0f && rb.desc.translation_limit > 1e-4f) {
                    JPH::Vec3 disp = ph.pos - ph.goal_pos;
                    float dlen = disp.Length();
                    if (dlen > rb.desc.translation_limit) {
                        ph.pos = ph.goal_pos + (disp / dlen) * rb.desc.translation_limit;
                    }
                }

                // If disconnected pinned child of a dynamic bone, re-anchor head to parent's simulated pose
                if (!rb.head_is_parent_tail && ph.inv_mass <= 0.0f && rb.desc.parent_id >= 0) {
                    const RuntimeBone& pb = mBones[rb.desc.parent_id];
                    ph.pos = mParticles[pb.head_particle].pos + pb.out_rot * rb.cur_target_local_pos;
                }

                float length = std::max(0.01f, rb.desc.length);
                if (pt.inv_mass <= 0.0f) {
                    // Location-only bone: keep tail rigidly aligned with goal_rot from dynamic head
                    pt.pos = ph.pos + rb.goal_rot * JPH::Vec3(0.0f, length, 0.0f);
                } else if (ph.inv_mass <= 0.0f) {
                    project_bone_length_tangent(ph.pos, pt, length);
                } else {
                    JPH::Vec3 d = pt.pos - ph.pos;
                    float dist = d.Length();
                    if (dist > 1e-6f) {
                        float err = dist - length;
                        JPH::Vec3 corr = (d / dist) * err;
                        // Weight strongly on child so distal tips never yank roots into zig-zag waves
                        float wh = ph.inv_mass * 0.12f;
                        float wt = pt.inv_mass * 0.88f;
                        float wsum = wh + wt;
                        ph.pos += corr * (wh / wsum);
                        pt.pos -= corr * (wt / wsum);
                    }
                }
            }

            // 4b. Swing cone angle limit (applied BEFORE collisions so collisions can always lift skirts freely!)
            for (size_t i = 0; i < mBones.size(); ++i) {
                const RuntimeBone& rb = mBones[i];
                if (!rb.desc.use_physics || rb.desc.motion_mode == YUME_MOTION_LOCATION) continue;
                float limit = clampf(rb.desc.swing_limit_rad, 0.05f, 3.10f);
                if (limit >= 3.05f) continue;

                XPBDParticle& ph = mParticles[rb.head_particle];
                XPBDParticle& pt = mParticles[rb.tail_particle];
                JPH::Vec3 ref_dir = (rb.goal_rot * JPH::Vec3(0.0f, 1.0f, 0.0f)).Normalized();
                JPH::Vec3 cur = pt.pos - ph.pos;
                float cur_len = cur.Length();
                if (cur_len < 1e-6f) continue;
                JPH::Vec3 cur_dir = cur / cur_len;

                float cos_ang = clampf(ref_dir.Dot(cur_dir), -1.0f, 1.0f);
                float ang = std::acos(cos_ang);
                if (ang > limit) {
                    JPH::Vec3 axis = ref_dir.Cross(cur_dir);
                    if (axis.LengthSq() > 1e-8f) {
                        // Tight smooth cone on chain segments (no string kinks), plush cushion on roots (chest)
                        float softness = (rb.desc.parent_id >= 0) ? 0.10f : 0.20f;
                        float soft_ang = limit + (ang - limit) * softness;
                        JPH::Quat q_lim = JPH::Quat::sRotation(axis.Normalized(), soft_ang);
                        JPH::Vec3 clamped_dir = q_lim * ref_dir;
                        pt.pos = ph.pos + clamped_dir * cur_len;
                    }
                }
            }

            // 4c. Compliant XPBD lateral cloth ring & diagonal shear distance constraints
            for (const auto& ln : mLateralLinks) {
                XPBDParticle& pa = mParticles[ln.particle_a];
                XPBDParticle& pb = mParticles[ln.particle_b];
                if (pa.inv_mass <= 0.0f && pb.inv_mass <= 0.0f) continue;

                JPH::Vec3 d = pb.pos - pa.pos;
                float dist = d.Length();
                if (dist < 1e-6f) continue;

                float target = dist;
                float raw_stiff = clampf(ln.stiffness, 0.02f, 0.92f);
                // Per-iteration compliant stiffness so cloth drapes smoothly and never fights colliders
                float eff_stiff = 1.0f - std::pow(1.0f - raw_stiff, 1.0f / static_cast<float>(kSolverIters));
                if (dist < ln.min_dist) {
                    target = ln.min_dist;
                    eff_stiff *= 0.65f;
                } else if (dist > ln.max_dist) {
                    target = ln.max_dist;
                    // Gentle stretch limit so high kicks drape smoothly without yanking back panels
                    eff_stiff *= 0.35f;
                } else {
                    continue;
                }

                float err = (dist - target) * eff_stiff;
                // Cap per-iteration lateral pull to prevent chain-reaction snaps across skirt rings
                err = clampf(err, -0.018f, 0.018f);
                JPH::Vec3 corr = (d / dist) * err;
                float wsum = pa.inv_mass + pb.inv_mass;
                if (wsum > 1e-8f) {
                    pa.pos += corr * (pa.inv_mass / wsum);
                    pb.pos -= corr * (pb.inv_mass / wsum);
                }
            }

            // 4d. Virtual cloth edge vs body collider projection (eliminates gaps between skirt chains!)
            for (const auto& ln : mLateralLinks) {
                if (!ln.is_cloth_edge || !ln.use_collisions) continue;
                solve_edge_body_collisions(
                    mParticles[ln.particle_a], mParticles[ln.particle_b],
                    ln.edge_radius, ln.collision_mask);
            }

            // 4e. Vertical bone segment vs body collider projection
            for (size_t i = 0; i < mBones.size(); ++i) {
                const RuntimeBone& rb = mBones[i];
                if (!rb.desc.use_physics || !rb.desc.use_collisions) continue;
                XPBDParticle& ph = mParticles[rb.head_particle];
                XPBDParticle& pt = mParticles[rb.tail_particle];
                solve_edge_body_collisions(ph, pt, pt.radius, pt.collision_mask);
            }

            // 4f. Particle vs body colliders & world/floor/scene meshes (Jolt NarrowPhase)
            for (auto& p : mParticles) {
                if (p.inv_mass <= 0.0f) continue;
                solve_particle_body_collisions(p);
                solve_particle_world_collisions(p);
            }

            // 4g. Optional particle self-collision (between non-linked self-colliding particles)
            for (size_t i = 0; i < mParticles.size(); ++i) {
                XPBDParticle& pi = mParticles[i];
                if (!pi.self_collision || !pi.use_collisions || pi.inv_mass <= 0.0f) continue;
                for (size_t j = i + 1; j < mParticles.size(); ++j) {
                    XPBDParticle& pj = mParticles[j];
                    if (!pj.self_collision || !pj.use_collisions || pj.inv_mass <= 0.0f) continue;
                    if ((pi.collision_layer & pj.collision_mask) == 0 ||
                        (pj.collision_layer & pi.collision_mask) == 0) continue;
                    float min_d = pi.radius + pj.radius;
                    JPH::Vec3 d = pj.pos - pi.pos;
                    float dsq = d.LengthSq();
                    if (dsq > 1e-8f && dsq < min_d * min_d) {
                        float dist = std::sqrt(dsq);
                        JPH::Vec3 corr = (d / dist) * (min_d - dist) * 0.5f;
                        pi.pos -= corr;
                        pj.pos += corr;
                    }
                }
            }
        }

        // Final exact length pass (root to tip) + surface safety push + live orientation update
        for (size_t i = 0; i < mBones.size(); ++i) {
            RuntimeBone& rb = mBones[i];
            JPH::Quat prot = (rb.desc.parent_id >= 0 && rb.desc.parent_id < static_cast<int32_t>(i))
                ? mBones[rb.desc.parent_id].out_rot
                : rb.cur_parent_rot;
            JPH::Quat base_rot = (prot * rb.cur_target_local_rot * flow_quats[i]).Normalized();

            if (!rb.desc.use_physics) {
                rb.out_rot = base_rot;
                continue;
            }

            XPBDParticle& ph = mParticles[rb.head_particle];
            XPBDParticle& pt = mParticles[rb.tail_particle];

            // Dynamic head translation limit & collision safety
            if (!rb.head_is_parent_tail && ph.inv_mass > 0.0f) {
                if (ph.use_collisions) {
                    solve_particle_body_collisions(ph);
                    solve_particle_world_collisions(ph);
                }
                if (rb.desc.translation_limit > 1e-4f) {
                    JPH::Vec3 disp = ph.pos - ph.goal_pos;
                    float dlen = disp.Length();
                    if (dlen > rb.desc.translation_limit) {
                        ph.pos = ph.goal_pos + (disp / dlen) * rb.desc.translation_limit;
                    }
                }
            }

            // Keep disconnected pinned child head anchored to its parent's freshly updated live orientation!
            if (!rb.head_is_parent_tail && ph.inv_mass <= 0.0f && rb.desc.parent_id >= 0 && rb.desc.parent_id < static_cast<int32_t>(i)) {
                const RuntimeBone& pb = mBones[rb.desc.parent_id];
                ph.pos = mParticles[pb.head_particle].pos + pb.out_rot * rb.cur_target_local_pos;
            }

            float length = std::max(0.01f, rb.desc.length);
            if (rb.desc.motion_mode == YUME_MOTION_LOCATION) {
                pt.pos = ph.pos + (base_rot * JPH::Vec3(0.0f, length, 0.0f));
                rb.out_rot = base_rot;
                continue;
            }

            project_bone_length_tangent(ph.pos, pt, length);
            if (pt.use_collisions) {
                solve_particle_body_collisions(pt);
                solve_particle_world_collisions(pt);
                // Slide along collider supporting plane to preserve exact bone length AND zero clipping!
                project_bone_length_tangent(ph.pos, pt, length);
            }

            // Final swing cone guard for non-colliding bones (prevents hair kinks on violent jerks!)
            float limit = clampf(rb.desc.swing_limit_rad, 0.05f, 3.10f);
            if (!pt.collided_this_step && limit < 3.05f) {
                JPH::Vec3 ref_dir = (base_rot * JPH::Vec3(0.0f, 1.0f, 0.0f)).Normalized();
                JPH::Vec3 cur = pt.pos - ph.pos;
                float cur_len = cur.Length();
                if (cur_len > 1e-6f) {
                    JPH::Vec3 cur_dir = cur / cur_len;
                    float cos_ang = clampf(ref_dir.Dot(cur_dir), -1.0f, 1.0f);
                    float ang = std::acos(cos_ang);
                    if (ang > limit) {
                        JPH::Vec3 axis = ref_dir.Cross(cur_dir);
                        if (axis.LengthSq() > 1e-8f) {
                            float softness = (rb.desc.parent_id >= 0) ? 0.08f : 0.16f;
                            float clamped_ang = limit + (ang - limit) * softness;
                            JPH::Quat q_lim = JPH::Quat::sRotation(axis.Normalized(), clamped_ang);
                            pt.pos = ph.pos + (q_lim * ref_dir) * length;
                        }
                    }
                }
            }

            // Update live out_rot immediately so child bones in this pass see exact parent orientation
            JPH::Vec3 sim_dir = pt.pos - ph.pos;
            float slen = sim_dir.Length();
            if (slen > 1e-6f) {
                sim_dir /= slen;
                JPH::Vec3 base_dir = (base_rot * JPH::Vec3(0.0f, 1.0f, 0.0f)).Normalized();
                JPH::Quat q_swing = JPH::Quat::sFromTo(base_dir, sim_dir);
                JPH::Quat out_q = (q_swing * base_rot).Normalized();
                rb.out_rot = is_finite_quat(out_q) ? out_q : base_rot;
            } else {
                rb.out_rot = base_rot;
            }
        }

        // 5. Energy-conserving velocity update from XPBD displacement:
        //    Preserves real momentum & collider ride-along while preventing constraint/collision
        //    position projections from injecting artificial kinetic energy (substep-independent!).
        const float inv_sub_dt = 1.0f / sub_dt;
        constexpr float kMaxSpeed = 4.8f;
        constexpr float kMaxContactTangSpeed = 2.0f;
        for (auto& p : mParticles) {
            if (p.inv_mass <= 0.0f) continue;
            if (!is_finite_vec3(p.pos)) {
                p.pos = p.goal_pos;
                p.vel = JPH::Vec3::sZero();
                continue;
            }
            JPH::Vec3 v_pred = p.vel;
            JPH::Vec3 v = (p.pos - p.prev_pos) * inv_sub_dt;
            if (p.collided_this_step && p.hit_count > 0 && p.hit_normal.LengthSq() > 1e-8f) {
                JPH::Vec3 n = p.hit_normal.Normalized();
                JPH::Vec3 c_vel = p.hit_vel_accum / static_cast<float>(p.hit_count);
                JPH::Vec3 v_rel = v - c_vel;
                // Kill all normal launch/rebound velocity relative to collider
                v_rel -= n * v_rel.Dot(n);
                // Smooth tangential friction
                v_rel *= (1.0f - clampf(p.friction * 0.78f, 0.0f, 0.96f));
                // Energy conservation: passive collision projection never amplifies speed above pre-impact
                float pred_rel_spd = (v_pred - c_vel).Length();
                float max_rel_spd = std::min(kMaxContactTangSpeed, pred_rel_spd + 0.12f);
                float rel_spd = v_rel.Length();
                if (rel_spd > max_rel_spd && rel_spd > 1e-6f) {
                    v_rel *= (max_rel_spd / rel_spd);
                }
                v = c_vel + v_rel;
            } else {
                // Non-colliding constraint projection (bone length / lateral cloth links):
                // prevent small sub_dt projection deltas from launching short skirt bones!
                JPH::Vec3 v_rel = v - p.goal_vel;
                float pred_rel_spd = (v_pred - p.goal_vel).Length();
                float rel_spd = v_rel.Length();
                if (p.damping <= 1e-4f && p.air_drag <= 1e-4f && !p.collided_this_step) {
                    // Undamped perpetual-motion mode: keep exact tangential kinetic energy on pendulum arcs
                    if (rel_spd > 1e-6f && pred_rel_spd > 1e-6f) {
                        float keep_spd = std::min(kMaxSpeed, pred_rel_spd);
                        v_rel *= (keep_spd / rel_spd);
                    }
                } else {
                    float max_rel_spd = std::min(kMaxSpeed, pred_rel_spd + 0.45f);
                    if (rel_spd > max_rel_spd && rel_spd > 1e-6f) {
                        v_rel *= (max_rel_spd / rel_spd);
                    }
                }
                v = p.goal_vel + v_rel;
                if (p.collided_this_step) {
                    v *= (1.0f - p.friction * 0.70f);
                }
            }
            float spd_sq = v.LengthSq();
            if (spd_sq > kMaxSpeed * kMaxSpeed) {
                v *= (kMaxSpeed / std::sqrt(spd_sq));
            }
            p.vel = v;
        }
    }

    // Commit previous kinematic transforms & animated target local poses
    if (collider_transforms) {
        for (size_t i = 0; i < mBoneColliders.size(); ++i) {
            mBoneColliders[i].prev_pos = to_jolt_vec3(collider_transforms[i].pos);
            mBoneColliders[i].prev_rot = to_jolt_quat(collider_transforms[i].rot);
        }
    }
    if (kinematic_parents) {
        for (size_t i = 0; i < mBones.size(); ++i) {
            if (mBones[i].desc.parent_id < 0) {
                mBones[i].prev_parent_pos = to_jolt_vec3(kinematic_parents[i].pos);
                mBones[i].prev_parent_rot = to_jolt_quat(kinematic_parents[i].rot);
            }
        }
    }
    if (target_local_poses) {
        for (size_t i = 0; i < mBones.size(); ++i) {
            mBones[i].prev_target_local_pos = to_jolt_vec3(target_local_poses[i].pos);
            mBones[i].prev_target_local_rot = to_jolt_quat(target_local_poses[i].rot);
        }
    } else {
        for (size_t i = 0; i < mBones.size(); ++i) {
            mBones[i].prev_target_local_pos = mBones[i].rest_local_pos;
            mBones[i].prev_target_local_rot = mBones[i].rest_local_rot;
        }
    }

    // 6. Reconstruct twist-free Swing-Only world bone orientations (head -> tail) & dynamic head positions
    for (size_t i = 0; i < mBones.size(); ++i) {
        RuntimeBone& rb = mBones[i];
        JPH::Vec3 ppos = JPH::Vec3::sZero();
        JPH::Quat prot = JPH::Quat::sIdentity();
        if (rb.desc.parent_id >= 0 && rb.desc.parent_id < static_cast<int32_t>(i)) {
            ppos = to_jolt_vec3(out_bone_transforms[rb.desc.parent_id].pos);
            prot = mBones[rb.desc.parent_id].out_rot;
        } else if (kinematic_parents) {
            ppos = to_jolt_vec3(kinematic_parents[i].pos);
            prot = to_jolt_quat(kinematic_parents[i].rot);
        }

        JPH::Quat base_rot = (prot * rb.cur_target_local_rot * flow_quats[i]).Normalized();

        if (!rb.desc.use_physics) {
            JPH::Vec3 head = ppos + prot * rb.cur_target_local_pos;
            rb.out_rot = base_rot;
            from_jolt_vec3(head, out_bone_transforms[i].pos);
            from_jolt_quat(base_rot, out_bone_transforms[i].rot);
            continue;
        }

        JPH::Vec3 head = mParticles[rb.head_particle].pos;
        if (rb.desc.motion_mode == YUME_MOTION_LOCATION) {
            rb.out_rot = base_rot;
            from_jolt_vec3(head, out_bone_transforms[i].pos);
            from_jolt_quat(base_rot, out_bone_transforms[i].rot);
            continue;
        }

        JPH::Vec3 tail = mParticles[rb.tail_particle].pos;
        JPH::Vec3 sim_dir = tail - head;
        float slen = sim_dir.Length();

        JPH::Quat final_rot = base_rot;
        if (slen > 1e-6f) {
            sim_dir /= slen;
            JPH::Vec3 base_dir = (base_rot * JPH::Vec3(0.0f, 1.0f, 0.0f)).Normalized();
            JPH::Quat q_swing = JPH::Quat::sFromTo(base_dir, sim_dir);
            final_rot = (q_swing * base_rot).Normalized();
        }

        if (!is_finite_quat(final_rot)) {
            final_rot = base_rot;
        }
        rb.out_rot = final_rot;
        from_jolt_vec3(head, out_bone_transforms[i].pos);
        from_jolt_quat(final_rot, out_bone_transforms[i].rot);
    }
}

} // namespace yume
