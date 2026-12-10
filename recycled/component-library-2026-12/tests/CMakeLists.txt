cmake_minimum_required(VERSION 3.16)
project(OrpheusArchivedComponents C)
set(CMAKE_C_STANDARD 11)
enable_testing()
if(MSVC)
    add_compile_options(/utf-8)
endif()

add_executable(psd_smoke ${CMAKE_CURRENT_LIST_DIR}/psd_smoke.c
    ${CMAKE_CURRENT_LIST_DIR}/../components/psd/generated/component_shell.c
    ${CMAKE_CURRENT_LIST_DIR}/../components/psd/user/algorithm.c)
target_include_directories(psd_smoke PRIVATE
    ${CMAKE_CURRENT_LIST_DIR}/../../../orpheus_abi/include
    ${CMAKE_CURRENT_LIST_DIR}/../components/psd/generated
    ${CMAKE_CURRENT_LIST_DIR}/../components/psd/user)
target_compile_definitions(psd_smoke PRIVATE ORPHEUS_BUILDING_COMPONENT)
if(UNIX)
    target_link_libraries(psd_smoke PRIVATE m)
endif()
add_test(NAME psd_smoke COMMAND psd_smoke)

add_executable(spectral_reduce_smoke ${CMAKE_CURRENT_LIST_DIR}/spectral_reduce_smoke.c
    ${CMAKE_CURRENT_LIST_DIR}/../components/spectral_reduce/generated/component_shell.c
    ${CMAKE_CURRENT_LIST_DIR}/../components/spectral_reduce/user/algorithm.c)
target_include_directories(spectral_reduce_smoke PRIVATE
    ${CMAKE_CURRENT_LIST_DIR}/../../../orpheus_abi/include
    ${CMAKE_CURRENT_LIST_DIR}/../components/spectral_reduce/generated
    ${CMAKE_CURRENT_LIST_DIR}/../components/spectral_reduce/user)
target_compile_definitions(spectral_reduce_smoke PRIVATE ORPHEUS_BUILDING_COMPONENT)
add_test(NAME spectral_reduce_smoke COMMAND spectral_reduce_smoke)

add_executable(anc_fxlms_smoke ${CMAKE_CURRENT_LIST_DIR}/anc_fxlms_smoke.c
    ${CMAKE_CURRENT_LIST_DIR}/../components/anc_fxlms/generated/component_shell.c
    ${CMAKE_CURRENT_LIST_DIR}/../components/anc_fxlms/user/algorithm.c)
target_include_directories(anc_fxlms_smoke PRIVATE
    ${CMAKE_CURRENT_LIST_DIR}/../../../orpheus_abi/include
    ${CMAKE_CURRENT_LIST_DIR}/../components/anc_fxlms/generated)
target_compile_definitions(anc_fxlms_smoke PRIVATE ORPHEUS_BUILDING_COMPONENT
    calloc=anc_fxlms_test_calloc free=anc_fxlms_test_free snprintf=anc_fxlms_test_snprintf)
if(MSVC)
    target_compile_options(anc_fxlms_smoke PRIVATE "/FI${CMAKE_CURRENT_LIST_DIR}/../../../tests/printf_hook.h")
else()
    target_compile_options(anc_fxlms_smoke PRIVATE -include "${CMAKE_CURRENT_LIST_DIR}/../../../tests/printf_hook.h")
endif()
add_test(NAME anc_fxlms_smoke COMMAND anc_fxlms_smoke)

add_executable(explicit_fade_smoke ${CMAKE_CURRENT_LIST_DIR}/explicit_fade_smoke.c
    ${CMAKE_CURRENT_LIST_DIR}/../components/fade/generated/component_shell.c
    ${CMAKE_CURRENT_LIST_DIR}/../components/fade/user/algorithm.c)
target_include_directories(explicit_fade_smoke PRIVATE
    ${CMAKE_CURRENT_LIST_DIR}/../../../orpheus_abi/include
    ${CMAKE_CURRENT_LIST_DIR}/../components/fade/generated
    ${CMAKE_CURRENT_LIST_DIR}/../components/fade/user)
target_compile_definitions(explicit_fade_smoke PRIVATE ORPHEUS_BUILDING_COMPONENT)
if(NOT WIN32)
    target_link_libraries(explicit_fade_smoke PRIVATE m)
endif()
add_test(NAME explicit_fade_smoke COMMAND explicit_fade_smoke)

add_executable(indexed_gain_smoke ${CMAKE_CURRENT_LIST_DIR}/indexed_gain_smoke.c
    ${CMAKE_CURRENT_LIST_DIR}/../components/indexed_gain/generated/component_shell.c
    ${CMAKE_CURRENT_LIST_DIR}/../components/indexed_gain/user/algorithm.c)
target_include_directories(indexed_gain_smoke PRIVATE
    ${CMAKE_CURRENT_LIST_DIR}/../../../orpheus_abi/include
    ${CMAKE_CURRENT_LIST_DIR}/../components/indexed_gain/generated
    ${CMAKE_CURRENT_LIST_DIR}/../components/indexed_gain/user)
target_compile_definitions(indexed_gain_smoke PRIVATE ORPHEUS_BUILDING_COMPONENT)
if(NOT WIN32)
    target_link_libraries(indexed_gain_smoke PRIVATE m)
endif()
add_test(NAME indexed_gain_smoke COMMAND indexed_gain_smoke)
