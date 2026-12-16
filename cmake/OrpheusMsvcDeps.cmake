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
    # 注意：不要在此 set(CMAKE_CL_SHOWINCLUDES_PREFIX)。cmake 4.4.x + Ninja 下一旦显式
    # 设置该变量，生成阶段不再写 CMakeFiles/rules.ninja（build.ninja 仍引用
    # C_COMPILER__<target>_unscanned_* 规则，ninja 报 unknown build rule，已二分证实）。
    # 前缀探测仅作编译环境健全性校验；VSLANG=1033 下 cl 输出英文包含行，
    # cmake 可自行识别前缀。builder 已统一注入 VSLANG=1033；
    # 非 1033 环境回退旧 launcher 路径，保证 /showIncludes 语言与探测一致。
    if(NOT "$ENV{VSLANG}" STREQUAL "1033")
        foreach(language C CXX)
            set(orpheus_launcher "${CMAKE_COMMAND}" -E env VSLANG=1033)
            list(APPEND orpheus_launcher ${CMAKE_${language}_COMPILER_LAUNCHER})
            set(CMAKE_${language}_COMPILER_LAUNCHER "${orpheus_launcher}")
        endforeach()
    endif()
endif()
