import importlib

from . import (
    auto_detect,
    bridge,
    colliders,
    compat,
    operators,
    presets,
    properties,
    simulation,
    ui,
    visualizer,
)

bl_info = {
    "name": "Yume Physics",
    "author": "Zutomi",
    "version": (1, 0, 1),
    "blender": (4, 1, 0),
    "location": "View3D > Sidebar > Yume Physics",
    "description": "Fast bone physics with Jolt, collisions, and wind",
    "category": "Animation",
}

_MODULES = (
    compat,
    bridge,
    presets,
    auto_detect,
    colliders,
    properties,
    simulation,
    visualizer,
    operators,
    ui,
)


def register():
    for mod in _MODULES:
        if hasattr(mod, "register"):
            mod.register()


def unregister():
    for mod in reversed(_MODULES):
        if hasattr(mod, "unregister"):
            mod.unregister()
