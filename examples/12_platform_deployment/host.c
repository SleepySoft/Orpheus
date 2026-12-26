#include <math.h>
#include <stdio.h>
#include "orpheus_graph.h"
#include "orpheus_control.h"

#define CHECK(expr) do { if (!(expr)) { fprintf(stderr, "失败：%s，行 %d\n", #expr, __LINE__); return 1; } } while (0)

int main(void) {
    float input[256], output[256], coefficients[5];
    OrpheusValue value;
    CHECK(orpheus_graph_init(48000, 128) == ORPHEUS_OK);
    /* 真实平台在 DMA 完成后提交；这里只用已知幅值验证图及访问接口。 */
    for (unsigned i=0; i<256; ++i) input[i] = i%2 ? -.25f : .25f;
    value.type = ORPHEUS_VALUE_FLOAT;
    value.value.f32 = -12.0f;
    CHECK(orpheus_control_set_value("model__gain", "gain_db", value) == ORPHEUS_OK);
    CHECK(orpheus_control_get_bulk("model__eq", "bq0.coefs", coefficients, 5) == ORPHEUS_OK);
    CHECK(fabsf(coefficients[0]-1.0f) < 1e-6f);
    coefficients[0]=.5f;
    for (unsigned i=1; i<5; ++i) coefficients[i]=0.0f;
    CHECK(orpheus_control_write_bulk("model__eq", "bq0.coefs", coefficients, 5) == ORPHEUS_OK);
    CHECK(orpheus_host_audio_submit_in_dsp(input, 256) == ORPHEUS_OK);
    CHECK(PROCESS(128) == ORPHEUS_OK);
    CHECK(orpheus_host_audio_read_out_dsp(output, 256) == ORPHEUS_OK);
    float amplitude=.25f * powf(10.0f, -12.0f/20.0f) * .5f;
    for (unsigned i=0; i<256; ++i) CHECK(fabsf(output[i] - (i%2 ? -amplitude : amplitude)) < 1e-6f);
    CHECK(orpheus_control_get_value("model__gain", "gain_db", &value) == ORPHEUS_OK);
    CHECK(value.value.f32 == -12.0f);
    CHECK(orpheus_control_get_bulk("model__eq", "bq0.coefs", coefficients, 5) == ORPHEUS_OK);
    CHECK(coefficients[0] == .5f);
    CHECK(orpheus_control_get_value("model__rms", "rms", &value) == ORPHEUS_OK);
    CHECK(fabsf(value.value.f32-amplitude) < 1e-6f);
    orpheus_graph_teardown();
    puts("通过：模拟 DSP 供数、参数写入、BULK 块边界提交、输出与 RMS 读回；未连接真实板卡。");
    return 0;
}
