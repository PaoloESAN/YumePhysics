#pragma once

#include <Jolt/Jolt.h>
#include <Jolt/Math/Vec3.h>
#include <Jolt/Math/Quat.h>

#include "yume_jolt_capi.h"

namespace yume {

// Deterministic procedural sway (Flow) evaluated in bone local space.
// Returns local rotation quaternion around bone head.
JPH::Quat eval_flow_local_rotation(const YumeBoneDesc& bone, float sim_time);

// Deterministic 3D wind acceleration (m/s^2) with FBM turbulence.
JPH::Vec3 eval_wind_accel(const YumeWindParams& wind, const JPH::Vec3& world_pos, float sim_time, float phase_rad);

} // namespace yume
