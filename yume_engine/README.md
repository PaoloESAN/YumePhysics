# Yume Engine (`yume_jolt`)

Native C++17 physics library (`yume_jolt.dll` / `libyume_jolt.so` / `libyume_jolt.dylib`) for the **Yume Physics** Blender add-on, built on top of [**Jolt Physics**](https://github.com/jrouwe/JoltPhysics).

## Architecture

Exposes a zero-IPC **C ABI** loaded directly in-process by Blender via `ctypes`, combining:

- **Jolt Physics v5.7.0** (`NarrowPhaseQuery`, `MeshShape`, `ConvexHullShape`, broadphase/narrowphase collision detection) for static scene meshes and animated kinematic convex colliders.
- **XPBD Bone & Virtual Cloth Solver** for real-time bone chains, relative-velocity inertia follow-through, skirt/cloth ring links, bone-attached colliders (`Sphere`, `Capsule`, `Box`), and infinite floor collision.
- **Procedural Flow Sway & Deterministic 3D Wind** evaluated natively in C++ with FBM turbulence.

## Building

Pre-built binaries are compiled automatically via GitHub Actions (`.github/workflows/build_engine.yml`):

- **Windows x64:** MSVC with static CRT (`/MT`) → `yume_jolt.dll`
- **Linux x64:** `manylinux_2_28_x86_64` (`GLIBC <= 2.28`, `-static-libstdc++ -static-libgcc`) → `libyume_jolt.so`
- **macOS arm64:** `CMAKE_OSX_DEPLOYMENT_TARGET=11.0` → `libyume_jolt.dylib`

To build locally with CMake 3.20+ and a C++17 compiler:

```bash
cmake -S yume_engine -B yume_engine/build -DCMAKE_BUILD_TYPE=Release
cmake --build yume_engine/build --config Release --parallel
ctest --test-dir yume_engine/build -C Release --output-on-failure
```

Copy the resulting binary into `yume_physics/lib/`.

## Credits & Third-Party Licenses

- [**Jolt Physics**](https://github.com/jrouwe/JoltPhysics) by **Jorrit Rouwe** — core rigid-body, convex hull, and mesh collision physics engine, fetched automatically at build time (`v5.7.0`, CPU-only with GPU/Vulkan compute disabled) and licensed under the **MIT License**.
- **Yume Engine wrapper & XPBD solver** — licensed under the **GNU General Public License v3.0 or later** (`GPL-3.0-or-later`), see the root [LICENSE](../LICENSE).
