cmake_minimum_required(VERSION 3.20)
project(yume_jolt VERSION 1.0.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)

# Jolt Physics build options (static lib linked into our single shared library)
set(TARGET_UNIT_TESTS OFF CACHE BOOL "" FORCE)
set(TARGET_HELLO_WORLD OFF CACHE BOOL "" FORCE)
set(TARGET_PERFORMANCE_TEST OFF CACHE BOOL "" FORCE)
set(TARGET_SAMPLES OFF CACHE BOOL "" FORCE)
set(TARGET_VIEWER OFF CACHE BOOL "" FORCE)
set(BUILD_SHARED_LIBS OFF CACHE BOOL "" FORCE)
set(USE_STATIC_MSVC_RUNTIME_LIBRARY ON CACHE BOOL "" FORCE)
if(MSVC)
    set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
    add_compile_definitions(_DISABLE_CONSTEXPR_MUTEX_CONSTRUCTOR)
endif()
set(INTERPROCEDURAL_OPTIMIZATION OFF CACHE BOOL "" FORCE)
set(ENABLE_ALL_WARNINGS OFF CACHE BOOL "" FORCE)
set(GENERATE_DEBUG_SYMBOLS OFF CACHE BOOL "" FORCE)
set(DOUBLE_PRECISION OFF CACHE BOOL "" FORCE)
set(CROSS_PLATFORM_DETERMINISTIC OFF CACHE BOOL "" FORCE)
set(FLOATING_POINT_EXCEPTIONS_ENABLED OFF CACHE BOOL "" FORCE)
set(OBJECT_LAYER_BITS 16 CACHE STRING "" FORCE)
# Disable Jolt 5.6+ GPU compute backends so Windows/Linux/macOS build cleanly without Vulkan SDK / dxc
set(JPH_USE_DX12 OFF CACHE BOOL "" FORCE)
set(JPH_USE_VK OFF CACHE BOOL "" FORCE)
set(JPH_USE_MTL OFF CACHE BOOL "" FORCE)
set(JPH_USE_CPU_COMPUTE OFF CACHE BOOL "" FORCE)

# Keep x86_64 binaries broadly compatible (no AVX-512/AVX2 requirement)
if(CMAKE_SYSTEM_PROCESSOR MATCHES "^(x86_64|AMD64|amd64)$")
    set(USE_AVX512 OFF CACHE BOOL "" FORCE)
    set(USE_AVX2 OFF CACHE BOOL "" FORCE)
    set(USE_AVX OFF CACHE BOOL "" FORCE)
    set(USE_SSE4_2 ON CACHE BOOL "" FORCE)
    set(USE_SSE4_1 ON CACHE BOOL "" FORCE)
endif()

include(FetchContent)
FetchContent_Declare(
    JoltPhysics
    GIT_REPOSITORY https://github.com/jrouwe/JoltPhysics.git
    GIT_TAG v5.7.0
    SOURCE_SUBDIR Build
)
FetchContent_MakeAvailable(JoltPhysics)

add_library(yume_jolt SHARED
    src/capi.cpp
    src/yume_world.cpp
    src/flow_wind.cpp
)

target_include_directories(yume_jolt
    PUBLIC
        $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
    PRIVATE
        ${CMAKE_CURRENT_SOURCE_DIR}/src
)

target_compile_definitions(yume_jolt PRIVATE YUME_JOLT_BUILDING)
target_link_libraries(yume_jolt PRIVATE Jolt)

set_target_properties(yume_jolt PROPERTIES
    OUTPUT_NAME "yume_jolt"
    PREFIX ""
)

if(UNIX AND NOT APPLE)
    set_target_properties(yume_jolt PROPERTIES PREFIX "lib")
    target_link_options(yume_jolt PRIVATE -static-libstdc++ -static-libgcc)
elseif(APPLE)
    set_target_properties(yume_jolt PROPERTIES PREFIX "lib")
endif()

if(MSVC)
    target_compile_options(yume_jolt PRIVATE /W3 /MP /GR-)
else()
    target_compile_options(yume_jolt PRIVATE -Wall -Wextra -fno-rtti -fvisibility=hidden)
endif()

# Unit tests
enable_testing()
add_executable(test_yume_jolt tests/test_yume_jolt.cpp)
target_include_directories(test_yume_jolt PRIVATE ${CMAKE_CURRENT_SOURCE_DIR}/include)
target_link_libraries(test_yume_jolt PRIVATE yume_jolt)

if(WIN32)
    add_custom_command(TARGET test_yume_jolt POST_BUILD
        COMMAND ${CMAKE_COMMAND} -E copy_if_different
        $<TARGET_FILE:yume_jolt>
        $<TARGET_FILE_DIR:test_yume_jolt>
    )
endif()

add_test(NAME yume_jolt_unit_tests COMMAND test_yume_jolt)
