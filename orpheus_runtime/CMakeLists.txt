cmake_minimum_required(VERSION 3.16)
project(orpheus_runtime CXX)

find_package(Threads REQUIRED)

add_library(orpheus_runtime_lib STATIC)

target_sources(orpheus_runtime_lib
    PRIVATE
        src/plan.cpp
        src/loader.cpp
        src/runtime.cpp
        src/model_resources.cpp
        src/debug_execution.cpp
        src/runtime_bridge.cpp
        src/wav_io.cpp
        src/tuning_bundle.cpp
        src/runtime_tuning.cpp
)

target_include_directories(orpheus_runtime_lib
    PUBLIC
        ${CMAKE_CURRENT_SOURCE_DIR}/include
        ${CMAKE_SOURCE_DIR}/orpheus_abi/include
        ${CMAKE_SOURCE_DIR}/third_party
)

target_link_libraries(orpheus_runtime_lib PUBLIC orpheus_abi orpheus_bridge_endpoint Threads::Threads ${CMAKE_DL_LIBS})

set_target_properties(orpheus_runtime_lib PROPERTIES
    CXX_STANDARD 11
    CXX_STANDARD_REQUIRED ON
)

add_executable(orpheus_runtime src/main.cpp)
target_link_libraries(orpheus_runtime PRIVATE orpheus_runtime_lib)
set_target_properties(orpheus_runtime PROPERTIES
    CXX_STANDARD 11
    CXX_STANDARD_REQUIRED ON
    RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}
)

add_executable(orpheus_rt_host src/rt_host.cpp)
target_link_libraries(orpheus_rt_host PRIVATE orpheus_runtime_lib)
set_target_properties(orpheus_rt_host PROPERTIES
    CXX_STANDARD 11
    CXX_STANDARD_REQUIRED ON
    RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}
)

# 独立调试宿主：声卡回调不进入可暂停的图执行线程。
add_executable(orpheus_debug_host src/debug_host.cpp src/debug_capture.cpp src/debug_host_replay.cpp)
target_link_libraries(orpheus_debug_host PRIVATE orpheus_runtime_lib)
set_target_properties(orpheus_debug_host PROPERTIES
    CXX_STANDARD 11
    CXX_STANDARD_REQUIRED ON
    RUNTIME_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}
)

# MinGW 宿主不从 PATH 加载其他软件附带的同名 C++／线程运行库。
if(MINGW)
    foreach(host orpheus_runtime orpheus_rt_host orpheus_debug_host)
        target_link_options(${host} PRIVATE -static)
    endforeach()
endif()

# 两个宿主均使用 miniaudio，分别拥有设备生命周期。
foreach(host orpheus_rt_host orpheus_debug_host)
    if(WIN32)
        target_link_libraries(${host} PRIVATE ole32 oleaut32 uuid winmm)
    elseif(APPLE)
        target_link_libraries(${host} PRIVATE
            "-framework CoreFoundation" "-framework CoreAudio" "-framework AudioToolbox" pthread m)
    elseif(UNIX)
        target_link_libraries(${host} PRIVATE pthread m ${CMAKE_DL_LIBS})
    endif()
endforeach()

# Keep shared C++ layouts consistent even if a localized MSVC/Ninja build
# fails to parse /showIncludes. Also covers builds outside the web app.
if(CMAKE_GENERATOR MATCHES "Ninja" AND MSVC)
    file(GLOB_RECURSE _runtime_headers CONFIGURE_DEPENDS
        "${CMAKE_CURRENT_SOURCE_DIR}/include/*.h"
        "${CMAKE_CURRENT_SOURCE_DIR}/src/*.h"
        "${CMAKE_SOURCE_DIR}/orpheus_abi/include/*.h")
    foreach(_runtime_target orpheus_runtime_lib orpheus_runtime orpheus_rt_host orpheus_debug_host)
        get_target_property(_runtime_sources ${_runtime_target} SOURCES)
        foreach(_runtime_source IN LISTS _runtime_sources)
            set_property(SOURCE "${_runtime_source}" APPEND PROPERTY OBJECT_DEPENDS "${_runtime_headers}")
        endforeach()
    endforeach()
endif()
