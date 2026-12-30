#include "yume_jolt_capi.h"

#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <vector>

static void assert_true(bool cond, const char* msg) {
    if (!cond) {
        std::fprintf(stderr, "FAIL: %s\n", msg);
        std::exit(1);
    }
}

static YumeTransform make_transform(float x, float y, float z, float qx = 0.0f, float qy = 0.0f, float qz = 0.0f, float qw = 1.0f) {
    YumeTransform t{};
    t.pos[0] = x; t.pos[1] = y; t.pos[2] = z;
    t.rot[0] = qx; t.rot[1] = qy; t.rot[2] = qz; t.rot[3] = qw;
    return t;
}

static YumeBoneDesc make_default_bone(int32_t id, int32_t parent_id, int32_t depth) {
    YumeBoneDesc b{};
    b.id = id;
    b.parent_id = parent_id;
    b.chain_depth = depth;
    b.length = 0.20f;
    b.radius = 0.02f;
    b.mass = 0.2f;
    b.stiffness = 0.25f;
    b.damping = 0.35f;
    b.air_drag = 0.1f;
    b.gravity_scale = 1.0f;
    b.swing_limit_rad = 1.4f;
    b.twist_limit_rad = 0.5f;
    b.friction = 0.3f;
    b.restitution = 0.0f;
    b.collision_layer = 0x0001u;
    b.collision_mask = 0xFFFFu;
    b.use_physics = 1;
    b.use_flow = 0;
    b.use_collisions = 1;
    b.self_collision = 0;
    b.flow_amplitude = 0.35f;
    b.flow_frequency = 1.2f;
    b.flow_delay = 0.5f;
    b.flow_offset = 0.0f;
    b.flow_falloff = 1.0f;
    b.flow_speed = 1.0f;
    b.flow_roll = 0.1f;
    b.flow_sub_amplitude = 0.1f;
    b.flow_sub_frequency = 2.5f;
    b.flow_sub_delay = 0.3f;
    b.flow_axis[0] = 1.0f; b.flow_axis[1] = 0.0f; b.flow_axis[2] = 0.0f;
    b.wind_influence = 1.0f;
    b.wind_phase = 0.0f;
    b.bone_shape_type = 0;
    b.has_outward = 0;
    b.panel_width = 0.08f;
    b.panel_thickness = 0.02f;
    return b;
}

int main() {
    assert_true(yume_get_abi_version() == YUME_JOLT_ABI_VERSION, "ABI version mismatch");

    YumeWorld* world = yume_world_create();
    assert_true(world != nullptr, "Failed to create YumeWorld");

    yume_world_set_gravity(world, 0.0f, 0.0f, -9.81f);

    // Enable floor at Z = 0.0
    YumeFloorParams floor_p{};
    floor_p.enabled = 1;
    floor_p.z_height = 0.0f;
    floor_p.friction = 0.4f;
    floor_p.restitution = 0.0f;
    floor_p.collision_layer = 0xFFFFu;
    yume_world_set_floor(world, &floor_p);

    // Enable wind
    YumeWindParams wind_p{};
    wind_p.enabled = 1;
    wind_p.direction[0] = 1.0f;
    wind_p.direction[1] = 0.0f;
    wind_p.direction[2] = 0.0f;
    wind_p.strength = 2.0f;
    wind_p.turbulence = 1.5f;
    wind_p.noise_scale = 1.5f;
    wind_p.noise_speed = 0.5f;
    wind_p.seed = 42;
    yume_world_set_wind(world, &wind_p);

    // Add a static mesh collider (horizontal quad at Z = 0.05)
    const float mesh_verts[] = {
        -2.0f, -2.0f, 0.05f,
         2.0f, -2.0f, 0.05f,
         2.0f,  2.0f, 0.05f,
        -2.0f,  2.0f, 0.05f,
    };
    const uint32_t mesh_indices[] = { 0, 1, 2, 0, 2, 3 };
    int32_t mesh_handle = yume_world_add_static_mesh(world, mesh_verts, 4, mesh_indices, 6, 0.4f, 0.0f, 0xFFFFu);
    assert_true(mesh_handle >= 0, "Failed to add static mesh collider");

    // Test: 8-chain cloth skirt ring (3 bones/chain = 24 bones) + 1 Flow-only bone
    const int32_t CHAINS = 8;
    const int32_t DEPTH = 3;
    const int32_t N = CHAINS * DEPTH + 1;
    std::vector<YumeBoneDesc> bones(N);
    std::vector<YumeTransform> rest(N);
    std::vector<YumeTransform> kparents(N);
    std::vector<YumeTransform> out(N);

    // Quaternion rotating +Y down to -Z: -90 deg around X -> (sin(-45), 0, 0, cos(-45))
    const float qx_down = -0.70710678f;
    const float qw_down =  0.70710678f;
    const float ring_r = 0.14f;
    const float bone_len = 0.10f;

    for (int32_t c = 0; c < CHAINS; ++c) {
        float ang = (6.2831853f * c) / CHAINS;
        float cx = std::cos(ang);
        float cy = std::sin(ang);
        for (int32_t d = 0; d < DEPTH; ++d) {
            int32_t idx = c * DEPTH + d;
            int32_t pid = (d == 0) ? -1 : (idx - 1);
            bones[idx] = make_default_bone(idx, pid, d);
            bones[idx].length = bone_len;
            bones[idx].bone_shape_type = 1;
            bones[idx].has_outward = 1;
            bones[idx].outward_local[0] = cx;
            bones[idx].outward_local[1] = cy;
            bones[idx].outward_local[2] = 0.0f;
            bones[idx].panel_thickness = 0.024f;
            bones[idx].use_flow = 0;

            rest[idx] = make_transform(cx * ring_r, cy * ring_r, 0.8f - d * bone_len, qx_down, 0.0f, 0.0f, qw_down);
            kparents[idx] = make_transform(0.0f, 0.0f, 0.8f);
        }
    }

    // Flow-only bone
    int32_t flow_idx = CHAINS * DEPTH;
    bones[flow_idx] = make_default_bone(flow_idx, -1, 0);
    bones[flow_idx].use_physics = 0;
    bones[flow_idx].use_flow = 1;
    rest[flow_idx] = make_transform(1.0f, 0.0f, 1.0f);
    kparents[flow_idx] = make_transform(1.0f, 0.0f, 1.0f);

    // Thigh capsule moving directly outward through the front of the skirt (+X)
    YumeColliderDesc col{};
    col.id = 0;
    col.shape_type = YUME_SHAPE_CAPSULE;
    col.radius = 0.085f;
    col.half_height = 0.20f;
    col.friction = 0.3f;
    col.restitution = 0.0f;
    col.collision_layer = 0xFFFFu;
    col.enabled = 1;
    YumeTransform col_tf = make_transform(0.05f, 0.0f, 0.65f, 0.0f, 0.0f, -0.70710678f, 0.70710678f);

    int32_t rc = yume_world_rebuild_rig(world, bones.data(), N, rest.data(), kparents.data(), &col, 1, &col_tf);
    assert_true(rc == 0, "rebuild_rig failed");

    // Add ring cloth edge links
    std::vector<YumeLateralLink> links;
    for (int32_t d = 0; d < DEPTH; ++d) {
        for (int32_t c = 0; c < CHAINS; ++c) {
            int32_t a = c * DEPTH + d;
            int32_t b = ((c + 1) % CHAINS) * DEPTH + d;
            YumeLateralLink ln{};
            ln.bone_a = a;
            ln.bone_b = b;
            ln.rest_distance = 0.11f;
            ln.min_factor = 0.80f;
            ln.max_factor = 1.15f;
            ln.stiffness = 0.70f;
            ln.damping = 0.50f;
            ln.is_cloth_edge = 1;
            links.push_back(ln);
        }
    }
    int32_t link_cnt = yume_world_set_lateral_links(world, links.data(), static_cast<int32_t>(links.size()));
    assert_true(link_cnt == static_cast<int32_t>(links.size()), "set_lateral_links failed");

    auto t0 = std::chrono::high_resolution_clock::now();
    const int steps = 90;
    const float dt = 1.0f / 60.0f;
    for (int f = 0; f < steps; ++f) {
        // Push thigh capsule outward along +X directly into the front skirt panels
        float push_x = 0.05f + 0.25f * std::min(1.0f, f / 40.0f);
        col_tf.pos[0] = push_x;
        yume_world_step(world, dt, f * dt, 2, kparents.data(), &col_tf, out.data());

        for (int i = 0; i < N; ++i) {
            for (int k = 0; k < 3; ++k) assert_true(std::isfinite(out[i].pos[k]), "NaN in pos");
            for (int k = 0; k < 4; ++k) assert_true(std::isfinite(out[i].rot[k]), "NaN in rot");
        }
    }
    auto t1 = std::chrono::high_resolution_clock::now();
    double ms_per_step = std::chrono::duration<double, std::milli>(t1 - t0).count() / steps;

    // Verify front skirt (chain 0, bone 2 head) was pushed cleanly outward/upward over the raised thigh
    bool front_lifted = (out[2].pos[0] > 0.18f) || (out[2].pos[2] > 0.68f);
    assert_true(front_lifted, "Front skirt was not pushed outward/upward by thigh collider");

    // Verify Flow-only bone moved
    bool flow_moved = std::fabs(out[flow_idx].rot[0]) > 1e-3f ||
                      std::fabs(out[flow_idx].rot[1]) > 1e-3f ||
                      std::fabs(out[flow_idx].rot[2]) > 1e-3f;
    assert_true(flow_moved, "Flow-only bone did not sway");

    std::printf("PASS: %d steps XPBD+Jolt simulated (avg %.4f ms/step)\n", steps, ms_per_step);

    yume_world_destroy(world);
    return 0;
}
