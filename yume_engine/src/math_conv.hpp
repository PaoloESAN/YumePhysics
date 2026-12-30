#pragma once

#include <Jolt/Jolt.h>
#include <Jolt/Math/Vec3.h>
#include <Jolt/Math/Quat.h>

#include "yume_jolt_capi.h"

#include <cmath>

namespace yume {

inline JPH::Vec3 to_jolt_vec3(const float v[3]) {
    return JPH::Vec3(v[0], v[1], v[2]);
}

inline JPH::Quat to_jolt_quat(const float q[4]) {
    JPH::Quat jq(q[0], q[1], q[2], q[3]);
    float len_sq = jq.LengthSq();
    if (len_sq < 1e-12f || !std::isfinite(len_sq)) {
        return JPH::Quat::sIdentity();
    }
    return jq.Normalized();
}

inline void from_jolt_vec3(const JPH::Vec3& v, float out[3]) {
    out[0] = v.GetX();
    out[1] = v.GetY();
    out[2] = v.GetZ();
}

inline void from_jolt_quat(const JPH::Quat& q, float out[4]) {
    JPH::Quat nq = q.Normalized();
    out[0] = nq.GetX();
    out[1] = nq.GetY();
    out[2] = nq.GetZ();
    out[3] = nq.GetW();
}

inline bool is_finite_vec3(const JPH::Vec3& v) {
    return std::isfinite(v.GetX()) && std::isfinite(v.GetY()) && std::isfinite(v.GetZ());
}

inline bool is_finite_quat(const JPH::Quat& q) {
    return std::isfinite(q.GetX()) && std::isfinite(q.GetY()) &&
           std::isfinite(q.GetZ()) && std::isfinite(q.GetW());
}

} // namespace yume
