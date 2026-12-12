#pragma once
#include "orpheus_abi.h"

/* input_index、drive_port_no、active 由壳填写，算法不得改写。
   count 组仅 [0, <接口名>_count) 有效；零上界数组保留一个无效占位。 */

/* 非音频载荷按 block_size，缺省继承 ctx；不改写 Task 量子。 */

typedef struct example_s09_inspect_i32_InputF32 {
    const OrpheusBuffer* buffer;
    const float* samples;
    uint32_t input_index;
} example_s09_inspect_i32_InputF32;
typedef struct example_s09_inspect_i32_OutputF32 {
    OrpheusBuffer* buffer;
    float* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} example_s09_inspect_i32_OutputF32;

typedef struct example_s09_inspect_i32_InputI32 {
    const OrpheusBuffer* buffer;
    const int32_t* samples;
    uint32_t input_index;
} example_s09_inspect_i32_InputI32;
typedef struct example_s09_inspect_i32_OutputI32 {
    OrpheusBuffer* buffer;
    int32_t* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} example_s09_inspect_i32_OutputI32;

typedef struct example_s09_inspect_i32_InputI16 {
    const OrpheusBuffer* buffer;
    const int16_t* samples;
    uint32_t input_index;
} example_s09_inspect_i32_InputI16;
typedef struct example_s09_inspect_i32_OutputI16 {
    OrpheusBuffer* buffer;
    int16_t* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} example_s09_inspect_i32_OutputI16;

enum {
    EXAMPLE_S09_INSPECT_I32_INPUT_IN = 0,
};
typedef struct example_s09_inspect_i32_IO {
    example_s09_inspect_i32_InputI32 in;
} example_s09_inspect_i32_IO;
