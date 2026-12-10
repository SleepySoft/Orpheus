cmake_minimum_required(VERSION 3.16)

# 可独立构建历史 C 冒烟测试，不把专用组件重新装回全局库。
if(CMAKE_SOURCE_DIR STREQUAL CMAKE_CURRENT_SOURCE_DIR)
    project(OrpheusBafArchive C)
    set(CMAKE_C_STANDARD 11)
    enable_testing()
    if(MSVC)
        add_compile_options(/utf-8)
    endif()
endif()

set(sequence_state_dir ${CMAKE_CURRENT_LIST_DIR}/../components/sequence_envelope_state)
add_executable(sequence_envelope_state_smoke ${CMAKE_CURRENT_LIST_DIR}/sequence_envelope_state_smoke.c
    ${sequence_state_dir}/generated/component_shell.c ${sequence_state_dir}/user/algorithm.c)
target_include_directories(sequence_envelope_state_smoke PRIVATE
    ${CMAKE_CURRENT_LIST_DIR}/../../../orpheus_abi/include ${sequence_state_dir}/generated ${sequence_state_dir}/user)
target_compile_definitions(sequence_envelope_state_smoke PRIVATE ORPHEUS_BUILDING_COMPONENT)
if(MSVC)
    target_compile_options(sequence_envelope_state_smoke PRIVATE /utf-8)
endif()
if(UNIX)
    target_link_libraries(sequence_envelope_state_smoke PRIVATE m)
endif()
add_test(NAME sequence_envelope_state_smoke COMMAND sequence_envelope_state_smoke)

add_executable(rnc_mimo_smoke ${CMAKE_CURRENT_LIST_DIR}/rnc_mimo_smoke.c
    ${CMAKE_CURRENT_LIST_DIR}/../components/rnc_mimo_nlms/generated/component_shell.c
    ${CMAKE_CURRENT_LIST_DIR}/../components/rnc_mimo_nlms/user/algorithm.c)
target_include_directories(rnc_mimo_smoke PRIVATE ${CMAKE_CURRENT_LIST_DIR}/../../../orpheus_abi/include
    ${CMAKE_CURRENT_LIST_DIR}/../components/rnc_mimo_nlms/generated)
target_compile_definitions(rnc_mimo_smoke PRIVATE ORPHEUS_BUILDING_COMPONENT)
add_test(NAME rnc_mimo_smoke COMMAND rnc_mimo_smoke)

add_executable(phased_tone_smoke ${CMAKE_CURRENT_LIST_DIR}/phased_tone_smoke.c
    ${CMAKE_CURRENT_LIST_DIR}/../components/indexed_tone/generated/component_shell.c
    ${CMAKE_CURRENT_LIST_DIR}/../components/indexed_tone/user/algorithm.c)
target_include_directories(phased_tone_smoke PRIVATE
    ${CMAKE_CURRENT_LIST_DIR}/../../../orpheus_abi/include
    ${CMAKE_CURRENT_LIST_DIR}/../components/indexed_tone/generated
    ${CMAKE_CURRENT_LIST_DIR}/../components/indexed_tone/user)
target_compile_definitions(phased_tone_smoke PRIVATE ORPHEUS_BUILDING_COMPONENT)
if(NOT WIN32)
    target_link_libraries(phased_tone_smoke PRIVATE m)
endif()
add_test(NAME phased_tone_smoke COMMAND phased_tone_smoke)

add_executable(sequence_matrix_smoke ${CMAKE_CURRENT_LIST_DIR}/sequence_matrix_smoke.c
    ${CMAKE_CURRENT_LIST_DIR}/../components/slc_matrix_mul/generated/component_shell.c
    ${CMAKE_CURRENT_LIST_DIR}/../components/slc_matrix_mul/user/algorithm.c)
target_include_directories(sequence_matrix_smoke PRIVATE
    ${CMAKE_CURRENT_LIST_DIR}/../../../orpheus_abi/include
    ${CMAKE_CURRENT_LIST_DIR}/../components/slc_matrix_mul/generated)
target_compile_definitions(sequence_matrix_smoke PRIVATE ORPHEUS_BUILDING_COMPONENT)
if(NOT WIN32)
    target_link_libraries(sequence_matrix_smoke PRIVATE m)
endif()
add_test(NAME sequence_matrix_smoke COMMAND sequence_matrix_smoke)

add_executable(sleeping_beauty_smoke ${CMAKE_CURRENT_LIST_DIR}/sleeping_beauty_smoke.c
    ${CMAKE_CURRENT_LIST_DIR}/../components/sleeping_beauty/generated/component_shell.c
    ${CMAKE_CURRENT_LIST_DIR}/../components/sleeping_beauty/user/algorithm.c)
target_include_directories(sleeping_beauty_smoke PRIVATE
    ${CMAKE_CURRENT_LIST_DIR}/../../../orpheus_abi/include
    ${CMAKE_CURRENT_LIST_DIR}/../components/sleeping_beauty/generated)
target_compile_definitions(sleeping_beauty_smoke PRIVATE ORPHEUS_BUILDING_COMPONENT)
if(NOT WIN32)
    target_link_libraries(sleeping_beauty_smoke PRIVATE m)
endif()
add_test(NAME sleeping_beauty_smoke COMMAND sleeping_beauty_smoke)

add_executable(input_mixer_smoke ${CMAKE_CURRENT_LIST_DIR}/input_mixer_smoke.c
    ${CMAKE_CURRENT_LIST_DIR}/../components/input_mixer_3d/generated/component_shell.c
    ${CMAKE_CURRENT_LIST_DIR}/../components/input_mixer_3d/user/algorithm.c)
target_include_directories(input_mixer_smoke PRIVATE
    ${CMAKE_CURRENT_LIST_DIR}/../../../orpheus_abi/include
    ${CMAKE_CURRENT_LIST_DIR}/../components/input_mixer_3d/generated)
target_compile_definitions(input_mixer_smoke PRIVATE ORPHEUS_BUILDING_COMPONENT)
if(NOT WIN32)
    target_link_libraries(input_mixer_smoke PRIVATE m)
endif()
add_test(NAME input_mixer_smoke COMMAND input_mixer_smoke)

add_executable(level_tracker_smoke ${CMAKE_CURRENT_LIST_DIR}/level_tracker_smoke.c
    ${CMAKE_CURRENT_LIST_DIR}/../components/level_tracker/generated/component_shell.c
    ${CMAKE_CURRENT_LIST_DIR}/../components/level_tracker/user/algorithm.c)
target_include_directories(level_tracker_smoke PRIVATE
    ${CMAKE_CURRENT_LIST_DIR}/../../../orpheus_abi/include
    ${CMAKE_CURRENT_LIST_DIR}/../components/level_tracker/generated
    ${CMAKE_CURRENT_LIST_DIR}/../components/level_tracker/user)
target_compile_definitions(level_tracker_smoke PRIVATE ORPHEUS_BUILDING_COMPONENT)
if(NOT WIN32)
    target_link_libraries(level_tracker_smoke PRIVATE m)
endif()
add_test(NAME level_tracker_smoke COMMAND level_tracker_smoke)

add_executable(rnc_mimo_nlms_smoke
	${CMAKE_CURRENT_LIST_DIR}/rnc_mimo_nlms_smoke.c
	${CMAKE_CURRENT_LIST_DIR}/../components/rnc_mimo_nlms/generated/component_shell.c
	${CMAKE_CURRENT_LIST_DIR}/../components/rnc_mimo_nlms/user/algorithm.c
)
target_include_directories(rnc_mimo_nlms_smoke PRIVATE
	${CMAKE_CURRENT_LIST_DIR}/../../../orpheus_abi/include
	${CMAKE_CURRENT_LIST_DIR}/../components/rnc_mimo_nlms/generated
)
target_compile_definitions(rnc_mimo_nlms_smoke PRIVATE ORPHEUS_BUILDING_COMPONENT)
add_test(NAME rnc_mimo_nlms_smoke COMMAND rnc_mimo_nlms_smoke)

add_executable(piecewise_soft_clipper_smoke
	${CMAKE_CURRENT_LIST_DIR}/piecewise_soft_clipper_smoke.c
	${CMAKE_CURRENT_LIST_DIR}/../components/piecewise_soft_clipper/generated/component_shell.c
	${CMAKE_CURRENT_LIST_DIR}/../components/piecewise_soft_clipper/user/algorithm.c
)
target_include_directories(piecewise_soft_clipper_smoke PRIVATE
	${CMAKE_CURRENT_LIST_DIR}/../../../orpheus_abi/include
	${CMAKE_CURRENT_LIST_DIR}/../components/piecewise_soft_clipper/generated
	${CMAKE_CURRENT_LIST_DIR}/../components/piecewise_soft_clipper/user
)
target_compile_definitions(piecewise_soft_clipper_smoke PRIVATE ORPHEUS_BUILDING_COMPONENT)
add_test(NAME piecewise_soft_clipper_smoke COMMAND piecewise_soft_clipper_smoke)
