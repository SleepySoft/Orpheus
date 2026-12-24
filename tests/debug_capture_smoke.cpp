// 与真实调试宿主共享交接/录波实现，不打开音频设备。Release 也执行全部检查。
#include "orpheus_runtime/debug_capture.h"
#include <cstdio>
#include <stdexcept>

#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "%d: %s\n", __LINE__, #x); return 1; } } while (0)

int main() {
    using namespace orpheus::debug;
    const Format f = {48000, 32, 1, 1, 480, 32, 960};
    float source[2048], output[480], read[480];
    for (int i = 0; i < 2048; ++i) source[i] = float(i + 1);

    Handoff host(f);
    host.callback(source, output, 480); // 一次设备回调，15 拍
    uint64_t first;
    CHECK(host.input_queue.take(first, read) && first == 0 && read[31] == source[31]);
    CHECK(host.input_queue.take(first, read) && first == 32 && read[0] == source[32]);
    host.pause(first);
    CHECK(host.recorder->copy(64, 32, read) == Read::Wait); // 写者尚未确认，不读滚动区
    CHECK(host.output_queue.put(480, source));             // 迟到的旧声音不得外放
    host.callback(source + 480, output, 480);
    CHECK(host.mute_frame == 480 && host.muted && !host.failed);
    for (float sample : output) CHECK(sample == 0);
    CHECK(host.recorder->copy(64, 32, read) == Read::Ready && read[0] == source[64]);
    read[0] = -1; // 图可改自己的副本
    CHECK(host.recorder->copy(64, 32, read) == Read::Ready && read[0] == source[64]);
    CHECK(host.recorder->copy(96, 32, read) == Read::Ready && read[31] == source[127]);
    host.callback(source + 960, output, 480);
    CHECK(host.recorder->window().sealed && host.recorder->window().dropped == 480);
    CHECK(host.recorder->copy(960, 32, read) == Read::End);
    CHECK(host.recorder->copy(0, 32, read) == Read::Ready && read[0] == source[0]);

    Recorder partial(f);
    partial.write(0, source, 416);
    partial.trigger(384);
    partial.write(416, source + 416, 16);
    read[0] = -1;
    CHECK(partial.copy(416, 32, read) == Read::Wait && read[0] == -1);
    partial.write(432, source + 432, 16);
    CHECK(partial.copy(416, 32, read) == Read::Ready && read[31] == source[447]);
    partial.write(456, source + 456, 32); // 448..456 之间存在缺口
    CHECK(partial.copy(448, 32, read) == Read::Gap);
    CHECK(partial.copy(456, 32, read) == Read::Gap);
    Recorder tail(f);
    tail.write(0, source, 432);
    tail.trigger(384);
    tail.finish();
    CHECK(tail.copy(416, 32, read) == Read::End && tail.window().end == 432);
    CHECK(tail.copy(416, 16, read) == Read::Ready && read[15] == source[431]);

    const Format small = {48000, 32, 1, 1, 64, 2, 128};
    Recorder wrap(small);
    wrap.write(0, source, 96);
    wrap.write(96, source + 96, 96);
    wrap.trigger(128);
    wrap.write(192, source + 192, 32);
    CHECK(wrap.copy(96, 64, read) == Read::Ready);
    for (int i = 0; i < 64; ++i) CHECK(read[i] == source[i + 96]);
    CHECK(wrap.window().begin == 64 && wrap.window().end == 192);
    Recorder delayed(small);
    delayed.write(0, source, 128);
    delayed.write(128, source + 128, 128);
    delayed.trigger(0);
    delayed.finish();
    CHECK(delayed.copy(32, 32, read) == Read::Gap);

    Handoff gap(small);
    gap.callback(source, output, 64);
    gap.callback(source + 64, output, 32);
    CHECK(gap.failed && gap.input_dropped == 32);
    CHECK(gap.queue_overrun == 32 && gap.capture_lost == 0);
    gap.pause(0);
    gap.callback(source + 96, output, 32);
    CHECK(gap.recorder->window().gap == UINT64_MAX && gap.input_ignored == 32);
    CHECK(gap.recorder->copy(64, 64, read) == Read::Ready && read[63] == source[127]);
    Recorder guarded(small);
    guarded.write(0, source, 129); // 超过槽总容量，即使传入指针合法也须拒绝
    guarded.trigger(0);
    guarded.finish();
    CHECK(guarded.copy(0, 32, read) == Read::Gap && guarded.window().dropped == 129);
    bool rejected = false;
    try {
        Format invalid = small;
        invalid.capacity = 127;
        Handoff bad(invalid);
    } catch (const std::invalid_argument&) { rejected = true; }
    CHECK(rejected);
    Handoff missing(small);
    missing.callback(nullptr, output, 32);
    CHECK(missing.capture_lost == 32 && !missing.queue_overrun);
    Handoff incompatible(small);
    incompatible.callback(source, output, 33);
    CHECK(incompatible.failed && incompatible.input_dropped == 33 && incompatible.incompatible == 33);
    for (int i = 0; i < 33; ++i) CHECK(output[i] == 0);
    Blocks queue(2, 32);
    CHECK(queue.put(32, source) && queue.put(64, source + 32) && !queue.put(96, source + 64));
    uint64_t late = 0;
    CHECK(queue.play(64, output, late) && late == 1 && output[0] == source[32]);
    CHECK(!queue.play(96, output, late));
    return 0;
}
