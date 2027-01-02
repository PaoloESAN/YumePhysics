import ctypes
import hashlib
import os
import platform
import shutil
import tempfile
from pathlib import Path
from typing import Optional

YUME_JOLT_ABI_VERSION = 5

YUME_SHAPE_SPHERE = 0
YUME_SHAPE_CAPSULE = 1
YUME_SHAPE_BOX = 2

YUME_MOTION_ROTATION = 0
YUME_MOTION_LOCATION = 1
YUME_MOTION_BOTH = 2


class YumeTransform(ctypes.Structure):
    _fields_ = [
        ("pos", ctypes.c_float * 3),
        ("rot", ctypes.c_float * 4),  # x, y, z, w
    ]


class YumeLateralLink(ctypes.Structure):
    _fields_ = [
        ("bone_a", ctypes.c_int32),
        ("bone_b", ctypes.c_int32),
        ("rest_distance", ctypes.c_float),
        ("min_factor", ctypes.c_float),
        ("max_factor", ctypes.c_float),
        ("stiffness", ctypes.c_float),
        ("damping", ctypes.c_float),
        ("is_cloth_edge", ctypes.c_uint8),
        ("_pad", ctypes.c_uint8 * 3),
    ]


class YumeBoneDesc(ctypes.Structure):
    _fields_ = [
        ("id", ctypes.c_int32),
        ("parent_id", ctypes.c_int32),
        ("chain_depth", ctypes.c_int32),
        ("length", ctypes.c_float),
        ("radius", ctypes.c_float),
        ("mass", ctypes.c_float),
        ("stiffness", ctypes.c_float),
        ("damping", ctypes.c_float),
        ("air_drag", ctypes.c_float),
        ("gravity_scale", ctypes.c_float),
        ("swing_limit_rad", ctypes.c_float),
        ("twist_limit_rad", ctypes.c_float),
        ("friction", ctypes.c_float),
        ("restitution", ctypes.c_float),
        ("collision_layer", ctypes.c_uint16),
        ("collision_mask", ctypes.c_uint16),
        ("use_physics", ctypes.c_uint8),
        ("use_flow", ctypes.c_uint8),
        ("use_collisions", ctypes.c_uint8),
        ("self_collision", ctypes.c_uint8),
        ("flow_amplitude", ctypes.c_float),
        ("flow_frequency", ctypes.c_float),
        ("flow_delay", ctypes.c_float),
        ("flow_offset", ctypes.c_float),
        ("flow_falloff", ctypes.c_float),
        ("flow_speed", ctypes.c_float),
        ("flow_roll", ctypes.c_float),
        ("flow_sub_amplitude", ctypes.c_float),
        ("flow_sub_frequency", ctypes.c_float),
        ("flow_sub_delay", ctypes.c_float),
        ("flow_axis", ctypes.c_float * 3),
        ("wind_influence", ctypes.c_float),
        ("wind_phase", ctypes.c_float),
        ("bone_shape_type", ctypes.c_uint8),
        ("has_outward", ctypes.c_uint8),
        ("motion_mode", ctypes.c_uint8),
        ("_pad_shape", ctypes.c_uint8),
        ("panel_width", ctypes.c_float),
        ("panel_thickness", ctypes.c_float),
        ("outward_local", ctypes.c_float * 3),
        ("translation_limit", ctypes.c_float),
    ]


class YumeColliderDesc(ctypes.Structure):
    _fields_ = [
        ("id", ctypes.c_int32),
        ("shape_type", ctypes.c_int32),
        ("radius", ctypes.c_float),
        ("half_height", ctypes.c_float),
        ("half_extents", ctypes.c_float * 3),
        ("friction", ctypes.c_float),
        ("restitution", ctypes.c_float),
        ("collision_layer", ctypes.c_uint16),
        ("enabled", ctypes.c_uint8),
        ("_pad", ctypes.c_uint8),
    ]


class YumeWindParams(ctypes.Structure):
    _fields_ = [
        ("enabled", ctypes.c_uint8),
        ("_pad", ctypes.c_uint8 * 3),
        ("direction", ctypes.c_float * 3),
        ("strength", ctypes.c_float),
        ("turbulence", ctypes.c_float),
        ("noise_scale", ctypes.c_float),
        ("noise_speed", ctypes.c_float),
        ("seed", ctypes.c_int32),
    ]


class YumeFloorParams(ctypes.Structure):
    _fields_ = [
        ("enabled", ctypes.c_uint8),
        ("_pad", ctypes.c_uint8 * 3),
        ("z_height", ctypes.c_float),
        ("friction", ctypes.c_float),
        ("restitution", ctypes.c_float),
        ("collision_layer", ctypes.c_uint16),
        ("_pad2", ctypes.c_uint16),
    ]


_LIB: Optional[ctypes.CDLL] = None
_LOAD_ERROR: str = ""
_DLL_DIR_COOKIE = None


def get_expected_lib_path() -> Path:
    lib_dir = Path(__file__).resolve().parent / "lib"
    sys_name = platform.system()
    if sys_name == "Windows":
        return lib_dir / "yume_jolt.dll"
    if sys_name == "Darwin":
        return lib_dir / "libyume_jolt.dylib"
    return lib_dir / "libyume_jolt.so"


def _prepare_windows_shadow_dll(lib_path: Path) -> Path:
    """Copy yume_jolt.dll to a temp shadow location before loading on Windows.

    Prevents Windows file-locking (WinError 5: Access is denied) when Blender
    uninstalls or updates the add-on while the process is still running.
    """
    try:
        h = hashlib.sha256(lib_path.read_bytes()).hexdigest()[:12]
        shadow_dir = Path(tempfile.gettempdir()) / "yume_physics_bin"
        shadow_dir.mkdir(parents=True, exist_ok=True)
        shadow_path = shadow_dir / f"yume_jolt_{h}.dll"
        if not shadow_path.exists() or shadow_path.stat().st_size != lib_path.stat().st_size:
            tmp_copy = shadow_dir / f"yume_jolt_{h}_{os.getpid()}.tmp"
            shutil.copy2(lib_path, tmp_copy)
            try:
                os.replace(tmp_copy, shadow_path)
            except OSError:
                # Another Blender instance already wrote the identical hash file
                if tmp_copy.exists():
                    tmp_copy.unlink(missing_ok=True)
        return shadow_path
    except Exception:
        return lib_path


def unload_library() -> None:
    """Release the loaded native DLL handle cleanly on add-on unregister."""
    global _LIB, _DLL_DIR_COOKIE
    lib = _LIB
    _LIB = None

    if _DLL_DIR_COOKIE is not None:
        try:
            _DLL_DIR_COOKIE.close()
        except Exception:
            pass
        _DLL_DIR_COOKIE = None

    if lib is not None and platform.system() == "Windows":
        try:
            handle = getattr(lib, "_handle", None)
            if handle:
                k32 = ctypes.WinDLL("kernel32", use_last_error=True)
                k32.FreeLibrary.argtypes = [ctypes.c_void_p]
                k32.FreeLibrary.restype = ctypes.c_int
                k32.FreeLibrary(ctypes.c_void_p(handle))
        except Exception:
            pass


def unregister() -> None:
    unload_library()


def load_library() -> Optional[ctypes.CDLL]:
    global _LIB, _LOAD_ERROR, _DLL_DIR_COOKIE
    if _LIB is not None:
        return _LIB

    lib_path = get_expected_lib_path()
    if not lib_path.exists():
        _LOAD_ERROR = f"Native library not found: {lib_path}"
        return None

    try:
        load_path = lib_path
        if platform.system() == "Windows":
            load_path = _prepare_windows_shadow_dll(lib_path)
            if hasattr(os, "add_dll_directory"):
                if _DLL_DIR_COOKIE is not None:
                    try:
                        _DLL_DIR_COOKIE.close()
                    except Exception:
                        pass
                _DLL_DIR_COOKIE = os.add_dll_directory(str(load_path.parent))
        lib = ctypes.CDLL(str(load_path))
        _bind_signatures(lib)
        abi = lib.yume_get_abi_version()
        if abi != YUME_JOLT_ABI_VERSION:
            _LOAD_ERROR = f"ABI mismatch: expected {YUME_JOLT_ABI_VERSION}, got {abi}"
            return None
        _LIB = lib
        _LOAD_ERROR = ""
        return _LIB
    except Exception as exc:
        _LOAD_ERROR = f"Failed to load native library: {exc}"
        return None


def is_native_available() -> bool:
    return load_library() is not None


def get_load_error() -> str:
    if _LIB is None and not _LOAD_ERROR:
        load_library()
    return _LOAD_ERROR


def _bind_signatures(lib: ctypes.CDLL) -> None:
    c_void_p = ctypes.c_void_p
    c_int32 = ctypes.c_int32
    c_uint16 = ctypes.c_uint16
    c_float = ctypes.c_float

    lib.yume_get_abi_version.argtypes = []
    lib.yume_get_abi_version.restype = c_int32

    lib.yume_world_create.argtypes = []
    lib.yume_world_create.restype = c_void_p

    lib.yume_world_destroy.argtypes = [c_void_p]
    lib.yume_world_destroy.restype = None

    lib.yume_world_set_gravity.argtypes = [c_void_p, c_float, c_float, c_float]
    lib.yume_world_set_gravity.restype = None

    lib.yume_world_set_wind.argtypes = [c_void_p, ctypes.POINTER(YumeWindParams)]
    lib.yume_world_set_wind.restype = None

    lib.yume_world_set_floor.argtypes = [c_void_p, ctypes.POINTER(YumeFloorParams)]
    lib.yume_world_set_floor.restype = None

    lib.yume_world_clear_scene_colliders.argtypes = [c_void_p]
    lib.yume_world_clear_scene_colliders.restype = None

    lib.yume_world_add_static_mesh.argtypes = [
        c_void_p,
        ctypes.POINTER(c_float), c_int32,
        ctypes.POINTER(ctypes.c_uint32), c_int32,
        c_float, c_float, c_uint16,
    ]
    lib.yume_world_add_static_mesh.restype = c_int32

    lib.yume_world_add_kinematic_convex.argtypes = [
        c_void_p,
        ctypes.POINTER(c_float), c_int32,
        ctypes.POINTER(YumeTransform),
        c_float, c_float, c_uint16,
    ]
    lib.yume_world_add_kinematic_convex.restype = c_int32

    lib.yume_world_update_kinematic_convex.argtypes = [
        c_void_p, c_int32, ctypes.POINTER(YumeTransform), c_float,
    ]
    lib.yume_world_update_kinematic_convex.restype = None

    lib.yume_world_rebuild_rig.argtypes = [
        c_void_p,
        ctypes.POINTER(YumeBoneDesc), c_int32,
        ctypes.POINTER(YumeTransform),
        ctypes.POINTER(YumeTransform),
        ctypes.POINTER(YumeColliderDesc), c_int32,
        ctypes.POINTER(YumeTransform),
    ]
    lib.yume_world_rebuild_rig.restype = c_int32

    lib.yume_world_set_lateral_links.argtypes = [
        c_void_p,
        ctypes.POINTER(YumeLateralLink),
        c_int32,
    ]
    lib.yume_world_set_lateral_links.restype = c_int32

    lib.yume_world_reset.argtypes = [
        c_void_p,
        ctypes.POINTER(YumeTransform),
        ctypes.POINTER(YumeTransform),
        ctypes.POINTER(YumeTransform),
    ]
    lib.yume_world_reset.restype = None

    lib.yume_world_step.argtypes = [
        c_void_p, c_float, c_float, c_int32,
        ctypes.POINTER(YumeTransform),
        ctypes.POINTER(YumeTransform),
        ctypes.POINTER(YumeTransform),
        ctypes.POINTER(YumeTransform),
    ]
    lib.yume_world_step.restype = None
