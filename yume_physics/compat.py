import bpy


def is_pose_bone_selected(pb) -> bool:
    """Blender 4.2-4.5 uses pb.bone.select; Blender 5.x uses pb.select."""
    try:
        if bpy.app.version[0] >= 5:
            return bool(pb.select)
        return bool(pb.bone.select)
    except AttributeError:
        return bool(getattr(pb, "select", getattr(pb.bone, "select", False)))


def set_pose_bone_selected(pb, state: bool) -> None:
    try:
        if bpy.app.version[0] >= 5:
            pb.select = state
        else:
            pb.bone.select = state
    except AttributeError:
        if hasattr(pb, "select"):
            pb.select = state
        elif hasattr(pb, "bone"):
            pb.bone.select = state
