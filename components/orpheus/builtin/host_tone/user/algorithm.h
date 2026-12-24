#ifndef ORPHEUS_BUILTIN_HOST_TONE_ALGORITHM_H
#define ORPHEUS_BUILTIN_HOST_TONE_ALGORITHM_H

typedef struct {
    float data[8192]; /* 宿主提交块存储（host_binding 写入口，与 host_audio 相同） */
    double phase;     /* 正弦相位（弧度，连续累加避免块间跳变） */
} orpheus_builtin_host_tone_AlgorithmState;

#endif
