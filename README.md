# Yume Physics

Fast, lightweight bone physics add-on for **Blender 4.1+ and 5.x**, powered by [**Jolt Physics**](https://github.com/jrouwe/joltphysics) (native in-process C library, zero IPC).

## Features

- **1-Click Setup & Optional Auto-Detect Rig:** apply physics to selected bones or chains manually, or use **Auto-Detect Rig** to automatically classify `Hair`, `Skirt`, `Clothes`, `Chest`, `Tail`, `Ears`, and `Accessories`.
- **Modular Layers (Physics by Default):** every layer enables **Physics** by default, while **Flow (Procedural Sway)**, **Collisions**, and **Wind** can be toggled and combined independently.
- **Category Presets:** tailored presets per layer category (`Natural Hair`, `Natural Skirt`, `Subtle / Natural` chest, etc.) plus custom user presets.
- **Smart Body, Floor & Scene Collisions:** fitted body bone colliders (`Capsule`, `Sphere`, `Box` with `.L/.R` mirror and per-region filters: `Torso`, `Legs`, `Arms`, `Head`, `Scene`), virtual cloth skirt links, infinite **Floor Plane**, and **Scene Object Colliders** (`Static Mesh` / `Kinematic Convex`).
- **Wind & Blender Force Fields:** built-in 3D turbulent wind plus automatic support for native Blender Force Fields (`Wind`, `Turbulence`, `Vortex`, `Force`).
- **Safe & Seamless Loop Baking:** samples frames with optional pre-roll and Seamless Loop mode without deleting foreign rig constraints or creating helper empties.

## Installation

1. Download the latest `YumePhysics_v*.zip` from **Releases**.
2. In **Blender 4.2+ / 5.x**: go to **Edit > Preferences > Get Extensions > Install from Disk** and select the `.zip`.
   *(In **Blender 4.1**: install via **Edit > Preferences > Add-ons > Install**.)*
3. Open the **Yume Physics** tab in the 3D Viewport sidebar (`N`).

## Credits & Inspiration

Original clean-room implementation inspired by and built thanks to ideas from:
- [**EXea Jiggle**](https://github.com/asnise/EXeaJiggle) (asnise) — simple 1-click layers workflow and clean UX.
- [**Flow**](https://github.com/festivities/Flow) (festivities / Anthony Possobon's AFPHairRig) — procedural wavy sway and visual guides.
- [**BoneX**](https://superhivemarket.com/products/bonex) — inspiration for using a dedicated native C++ physics engine with bone-attached colliders, implemented here using [**Jolt Physics**](https://github.com/jrouwe/joltphysics) (Jorrit Rouwe).

## License

Licensed under the **GNU General Public License v3.0 or later** (`GPL-3.0-or-later`). See [LICENSE](LICENSE) for details.
