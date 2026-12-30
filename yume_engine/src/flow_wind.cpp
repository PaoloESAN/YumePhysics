#include <Jolt/Jolt.h>
#include "flow_wind.hpp"

#include <cmath>
#include <cstdint>

namespace yume {

namespace {

constexpr float kTwoPi = 6.28318530717958647692f;

inline uint32_t hash3(int32_t x, int32_t y, int32_t z, int32_t seed) {
    uint32_t h = static_cast<uint32_t>(x) * 374761393u +
                 static_cast<uint32_t>(y) * 668265263u +
                 static_cast<uint32_t>(z) * 2147483647u +
                 static_cast<uint32_t>(seed) * 1274126177u;
    h = (h ^ (h >> 13)) * 1274126177u;
    return h ^ (h >> 16);
}

inline float hash_to_signed(uint32_t h) {
    return (static_cast<float>(h & 0x00FFFFFFu) / 8388607.5f) - 1.0f;
}

inline float fade(float t) {
    return t * t * t * (t * (t * 6.0f - 15.0f) + 10.0f);
}

inline float lerp(float a, float b, float t) {
    return a + (b - a) * t;
}

float value_noise_3d(float x, float y, float z, int32_t seed) {
    int32_t xi = static_cast<int32_t>(std::floor(x));
    int32_t yi = static_cast<int32_t>(std::floor(y));
    int32_t zi = static_cast<int32_t>(std::floor(z));

    float xf = x - static_cast<float>(xi);
    float yf = y - static_cast<float>(yi);
    float zf = z - static_cast<float>(zi);

    float u = fade(xf);
    float v = fade(yf);
    float w = fade(zf);

    float n000 = hash_to_signed(hash3(xi,     yi,     zi,     seed));
    float n100 = hash_to_signed(hash3(xi + 1, yi,     zi,     seed));
    float n010 = hash_to_signed(hash3(xi,     yi + 1, zi,     seed));
    float n110 = hash_to_signed(hash3(xi + 1, yi + 1, zi,     seed));
    float n001 = hash_to_signed(hash3(xi,     yi,     zi + 1, seed));
    float n101 = hash_to_signed(hash3(xi + 1, yi,     zi + 1, seed));
    float n011 = hash_to_signed(hash3(xi,     yi + 1, zi + 1, seed));
    float n111 = hash_to_signed(hash3(xi + 1, yi + 1, zi + 1, seed));

    float nx00 = lerp(n000, n100, u);
    float nx10 = lerp(n010, n110, u);
    float nx01 = lerp(n001, n101, u);
    float nx11 = lerp(n011, n111, u);

    float nxy0 = lerp(nx00, nx10, v);
    float nxy1 = lerp(nx01, nx11, v);

    return lerp(nxy0, nxy1, w);
}

float fbm_3d(float x, float y, float z, int32_t seed) {
    float sum = 0.0f;
    float amp = 0.55f;
    float freq = 1.0f;
    for (int i = 0; i < 3; ++i) {
        sum += amp * value_noise_3d(x * freq, y * freq, z * freq, seed + i * 1013);
        freq *= 2.03f;
        amp *= 0.5f;
    }
    return sum;
}

} // namespace

JPH::Quat eval_flow_local_rotation(const YumeBoneDesc& bone, float sim_time) {
    if (!bone.use_flow) {
        return JPH::Quat::sIdentity();
    }

    float t = sim_time * bone.flow_speed;
    float depth = static_cast<float>(bone.chain_depth);

    // Falloff: 1.0 at depth 0, scales smoothly along chain
    float falloff_scale = 1.0f;
    if (bone.flow_falloff > 1e-4f) {
        falloff_scale = std::pow(bone.flow_falloff, depth);
    }

    // Primary wave
    float phase1 = kTwoPi * bone.flow_frequency * t - depth * bone.flow_delay + bone.flow_offset;
    float angle = std::sin(phase1) * bone.flow_amplitude * falloff_scale;

    // Secondary wave (sub-wave for organic motion)
    if (std::fabs(bone.flow_sub_amplitude) > 1e-5f) {
        float phase2 = kTwoPi * bone.flow_sub_frequency * t - depth * bone.flow_sub_delay + bone.flow_offset * 1.37f;
        angle += std::sin(phase2) * bone.flow_sub_amplitude * falloff_scale;
    }

    // Bend axis in bone local space
    JPH::Vec3 axis(bone.flow_axis[0], bone.flow_axis[1], bone.flow_axis[2]);
    float axis_len = axis.Length();
    if (axis_len < 1e-5f) {
        axis = JPH::Vec3(1.0f, 0.0f, 0.0f);
    } else {
        axis /= axis_len;
    }

    JPH::Quat q_bend = JPH::Quat::sRotation(axis, angle);

    // Optional roll (twist around bone Y axis)
    if (std::fabs(bone.flow_roll) > 1e-5f) {
        float roll_angle = std::cos(phase1) * bone.flow_roll * falloff_scale;
        JPH::Quat q_roll = JPH::Quat::sRotation(JPH::Vec3(0.0f, 1.0f, 0.0f), roll_angle);
        return (q_bend * q_roll).Normalized();
    }

    return q_bend.Normalized();
}

JPH::Vec3 eval_wind_accel(const YumeWindParams& wind, const JPH::Vec3& world_pos, float sim_time, float phase_rad) {
    if (!wind.enabled) {
        return JPH::Vec3::sZero();
    }

    JPH::Vec3 dir(wind.direction[0], wind.direction[1], wind.direction[2]);
    float dlen = dir.Length();
    if (dlen < 1e-5f) {
        dir = JPH::Vec3(1.0f, 0.0f, 0.0f);
    } else {
        dir /= dlen;
    }

    JPH::Vec3 base = dir * wind.strength;

    if (std::fabs(wind.turbulence) < 1e-5f) {
        return base;
    }

    float scale = (wind.noise_scale > 1e-4f) ? wind.noise_scale : 1.0f;
    float shift = sim_time * wind.noise_speed;
    JPH::Vec3 sample_pos = world_pos * scale - dir * shift +
                           JPH::Vec3(std::cos(phase_rad), std::sin(phase_rad), 0.37f * phase_rad);

    float tx = fbm_3d(sample_pos.GetX(), sample_pos.GetY(), sample_pos.GetZ(), wind.seed + 17);
    float ty = fbm_3d(sample_pos.GetX() + 31.4f, sample_pos.GetY() - 12.7f, sample_pos.GetZ() + 7.1f, wind.seed + 53);
    float tz = fbm_3d(sample_pos.GetX() - 19.2f, sample_pos.GetY() + 23.8f, sample_pos.GetZ() - 41.5f, wind.seed + 97);

    return base + JPH::Vec3(tx, ty, tz) * wind.turbulence;
}

} // namespace yume
