# /showIncludes 的实际语言可能回退到本机语言包；按 UTF-8 探测，不猜前缀。
if(MSVC)
    set(orpheus_probe "${CMAKE_CURRENT_BINARY_DIR}/orpheus_deps_probe.c")
    file(WRITE "${orpheus_probe}" "#include <stddef.h>\n")
    execute_process(
        COMMAND "${CMAKE_COMMAND}" -E env VSLANG=1033 "${CMAKE_C_COMPILER}"
            /nologo /utf-8 /showIncludes /c "${orpheus_probe}"
            "/Fo${CMAKE_CURRENT_BINARY_DIR}/orpheus_deps_probe.obj"
        OUTPUT_VARIABLE orpheus_probe_out ERROR_VARIABLE orpheus_probe_err
        RESULT_VARIABLE orpheus_probe_rc ENCODING UTF-8)
    string(REGEX MATCH "(^|\n)([^:\n]+: [^:\n]+: +)[A-Za-z]:" orpheus_probe_match
        "${orpheus_probe_err}${orpheus_probe_out}")
    if(NOT orpheus_probe_rc EQUAL 0 OR NOT orpheus_probe_match)
        message(FATAL_ERROR "无法识别 MSVC 头文件依赖前缀；继续构建会使依赖追踪失效")
    endif()
    set(CMAKE_CL_SHOWINCLUDES_PREFIX "${CMAKE_MATCH_2}")
    foreach(language C CXX)
        set(orpheus_launcher "${CMAKE_COMMAND}" -E env VSLANG=1033)
        list(APPEND orpheus_launcher ${CMAKE_${language}_COMPILER_LAUNCHER})
        set(CMAKE_${language}_COMPILER_LAUNCHER "${orpheus_launcher}")
    endforeach()
endif()
