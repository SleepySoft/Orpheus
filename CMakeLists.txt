cmake_minimum_required(VERSION 3.16)
project(Orpheus VERSION 0.1.0 LANGUAGES C CXX)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_CXX_STANDARD 11)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

# MSVC: source files are UTF-8 (Chinese comments/strings); enable exceptions.
if(MSVC)
    include(${CMAKE_CURRENT_SOURCE_DIR}/cmake/OrpheusMsvcDeps.cmake)
    add_compile_options(/utf-8 /EHsc)
endif()

# Runtime loads components as "lib<name>.dll" on Windows; MinGW already
# prefixes DLLs with "lib", MSVC does not. Unify the prefix for both.
if(WIN32)
    set(CMAKE_SHARED_LIBRARY_PREFIX "lib")
endif()

option(ORPHEUS_BUILD_RUNTIME "Build Orpheus Runtime" ON)
option(ORPHEUS_BUILD_COMPONENTS "Build built-in components" ON)
option(ORPHEUS_BUILD_TESTS "Build tests" ON)
option(ORPHEUS_BUILD_UI "Build UI" OFF)
option(ORPHEUS_STRICT_WARNINGS "Enable strict compiler warnings" OFF)
option(ORPHEUS_ENABLE_SANITIZERS "Enable AddressSanitizer and UndefinedBehaviorSanitizer" OFF)
set(ORPHEUS_EXTRA_COMPONENT_DIRS "" CACHE STRING "Semicolon-separated external component source directories")

if(ORPHEUS_STRICT_WARNINGS)
    if(MSVC)
        add_compile_options(/W4)
    else()
        add_compile_options(-Wall -Wextra -Wpedantic)
    endif()
endif()

if(ORPHEUS_ENABLE_SANITIZERS)
    if(MSVC)
        message(FATAL_ERROR "ORPHEUS_ENABLE_SANITIZERS currently requires GCC or Clang")
    endif()
    add_compile_options(-fsanitize=address,undefined -fno-omit-frame-pointer)
    add_link_options(-fsanitize=address,undefined)
endif()

# 平台检测
if(WIN32)
    add_definitions(-D_CRT_SECURE_NO_WARNINGS -DNOMINMAX)
endif()

add_subdirectory(orpheus_abi)

if(ORPHEUS_BUILD_RUNTIME)
    if(WIN32)
        add_subdirectory(orpheus_runtime)
    else()
        # On POSIX the executable is build/orpheus_runtime (without .exe).
        # A same-named binary subdirectory prevents the linker creating it.
        add_subdirectory(orpheus_runtime runtime_objects)
    endif()
endif()

if(ORPHEUS_BUILD_COMPONENTS)
    add_subdirectory(components)
    set(_orpheus_external_index 0)
    foreach(_orpheus_component_dir IN LISTS ORPHEUS_EXTRA_COMPONENT_DIRS)
        if(NOT EXISTS "${_orpheus_component_dir}/CMakeLists.txt")
            message(FATAL_ERROR "External component has no CMakeLists.txt: ${_orpheus_component_dir}")
        endif()
        math(EXPR _orpheus_external_index "${_orpheus_external_index} + 1")
        add_subdirectory(
            "${_orpheus_component_dir}"
            "${CMAKE_BINARY_DIR}/external_components/${_orpheus_external_index}"
        )
    endforeach()
endif()

if(ORPHEUS_BUILD_TESTS)
    enable_testing()
    add_subdirectory(tests)
endif()
