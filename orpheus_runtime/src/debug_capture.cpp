#include "orpheus_runtime/debug_capture.h"

#include <algorithm>
#include <cstring>
#include <stdexcept>

namespace orpheus {
namespace debug {

const char* reason(Read result) {
    switch (result) {
    case Read::Ready: return "READY";
    case Read::Wait: return "WAIT_INPUT";
    case Read::End: return "END";
    case Read::Gap: return "GAP";
    default: return "INCOMPATIBLE";
    }
}

static size_t checked_samples(const Format& f) {
    if (!f.quantum || f.period < f.quantum || f.period > UINT32_MAX / 2 ||
        f.capacity < uint64_t(f.period) * 2 || !f.inputs || f.inputs > 32 || f.outputs > 32 ||
        f.capacity > (128u * 1024u * 1024u / sizeof(float)) / f.inputs || !f.depth ||
        uint64_t(f.depth) * f.quantum > (32u * 1024u * 1024u / sizeof(float)) / (f.inputs + f.outputs))
        throw std::invalid_argument("invalid capture format or budget");
    return size_t(f.capacity) * f.inputs;
}

Recorder::Recorder(const Format& f) : f_(f), pcm_(checked_samples(f)) {}

void Recorder::trigger(uint64_t start) {
    uint64_t empty = UINT64_MAX;
    request_.compare_exchange_strong(empty, start);
}

void Recorder::anchor() {
    const uint64_t at = request_.load();
    if (at == UINT64_MAX || frozen_.load()) return;
    // 触发前最多半窗。触发块只计一次，至少为一个后继块留空间。
    const uint64_t pre = std::min(f_.capacity / 2, f_.capacity - 2u * f_.quantum);
    const uint64_t start = at > pre ? at - pre : 0;
    limit_ = start + f_.capacity;
    const uint64_t earliest = next_ > f_.capacity ? next_ - f_.capacity : 0;
    // 已到达的设备数据可能领先图线程多拍。迟到的冻结请求不能把丢失的前缀「移到」新输入。
    const uint64_t end = std::min(next_, limit_);
    const uint64_t begin = std::min(end, std::max(start, earliest));
    begin_.store(begin);
    end_.store(end);
    if (earliest > at + f_.quantum) gap_.store(at + f_.quantum);
    if (next_ > end) dropped_.fetch_add(next_ - end);
    frozen_.store(true, std::memory_order_release);
    if (next_ >= limit_) sealed_.store(true);
}

void Recorder::write(uint64_t first, const float* src, uint32_t frames) {
    anchor();
    if (sealed_.load()) {
        dropped_.fetch_add(frames);
        return;
    }
    if (first != next_ || !src || !frames || frames > f_.capacity || first > UINT64_MAX - frames) {
        gap_.store(next_);
        sealed_.store(true);
        dropped_.fetch_add(frames);
        return;
    }
    const uint64_t count = std::min<uint64_t>(frames, limit_ - next_);
    // 单次回调不超过录波区。滚动期仅写者可见，触发后只在受保护区间尾部追加。
    const uint64_t slot = next_ % f_.capacity;
    const size_t head = size_t(std::min(count, f_.capacity - slot)) * f_.inputs;
    std::memcpy(pcm_.data() + slot * f_.inputs, src, head * sizeof(float));
    std::memcpy(pcm_.data(), src + head, (size_t(count) * f_.inputs - head) * sizeof(float));
    next_ += count;
    end_.store(next_, std::memory_order_release);
    dropped_.fetch_add(frames - count);
    if (next_ == limit_) sealed_.store(true);
    anchor();
}

void Recorder::finish() {
    anchor();
    sealed_.store(true);
}

Window Recorder::window() const {
    const bool frozen = frozen_.load(std::memory_order_acquire);
    const bool sealed = sealed_.load();
    const uint64_t end = end_.load(std::memory_order_acquire);
    const uint64_t begin = frozen ? begin_.load() : (end > f_.capacity ? end - f_.capacity : 0);
    return Window{begin, end, dropped_.load(), gap_.load(), frozen, sealed};
}

Read Recorder::copy(uint64_t first, uint32_t frames, float* staging) const {
    if (!staging || !frames || frames > f_.capacity || first > UINT64_MAX - frames)
        return Read::Incompatible;
    const Window w = window();
    if (!w.frozen) return Read::Wait;
    if (first < w.begin || first + frames > w.gap) return Read::Gap;
    if (first + frames > w.end) return w.sealed ? Read::End : Read::Wait;
    const uint64_t slot = first % f_.capacity;
    const size_t head = size_t(std::min<uint64_t>(frames, f_.capacity - slot)) * f_.inputs;
    std::memcpy(staging, pcm_.data() + slot * f_.inputs, head * sizeof(float));
    std::memcpy(staging + head, pcm_.data(), (size_t(frames) * f_.inputs - head) * sizeof(float));
    return Read::Ready;
}

Blocks::Blocks(uint32_t depth, uint32_t samples)
    : depth_(depth), samples_(samples), frames_(depth), pcm_(size_t(depth) * samples) {}

bool Blocks::put(uint64_t first, const float* data) {
    const uint64_t w = write_.load(std::memory_order_relaxed);
    if (w - read_.load(std::memory_order_acquire) >= depth_) return false;
    const size_t slot = size_t(w % depth_);
    std::memcpy(pcm_.data() + slot * samples_, data, samples_ * sizeof(float));
    frames_[slot] = first;
    write_.store(w + 1, std::memory_order_release);
    return true;
}

bool Blocks::take(uint64_t& first, float* dst) {
    const uint64_t r = read_.load(std::memory_order_relaxed);
    if (r == write_.load(std::memory_order_acquire)) return false;
    first = frames_[r % depth_];
    std::memcpy(dst, pcm_.data() + size_t(r % depth_) * samples_, samples_ * sizeof(float));
    read_.store(r + 1, std::memory_order_release);
    return true;
}

bool Blocks::play(uint64_t deadline, float* dst, uint64_t& late) {
    uint64_t r = read_.load(std::memory_order_relaxed);
    const uint64_t end = write_.load(std::memory_order_acquire);
    // 只扫描入口时的一个队列深度；迟到的块不能推迟到下一个播放位置。
    while (r != end && frames_[r % depth_] < deadline) {
        ++late;
        ++r;
    }
    const bool ready = r != end && frames_[r % depth_] == deadline;
    if (ready) {
        std::memcpy(dst, pcm_.data() + size_t(r % depth_) * samples_, samples_ * sizeof(float));
        ++r;
    }
    read_.store(r, std::memory_order_release);
    return ready;
}

Handoff::Handoff(const Format& f)
    : format(f), recorder(new Recorder(f)), input_queue(f.depth, f.quantum * f.inputs),
      output_queue(f.depth, f.quantum * f.outputs) {
    if (!paused.is_lock_free() || !received.is_lock_free())
        throw std::runtime_error("device debug requires lock-free atomic indices");
}

void Handoff::pause(uint64_t first) {
    recorder->trigger(first);
    silence();
}

void Handoff::silence() { paused.store(true); }

void Handoff::callback(const float* input, float* output, uint32_t frames) {
    const Format& f = format;
    if (output) std::memset(output, 0, size_t(frames) * f.outputs * sizeof(float));
    callbacks.fetch_add(1);
    const bool held = paused.load();
    if (held && mute_frame.load() == UINT64_MAX) mute_frame.store(cursor_);
    bool played = false;
    // 入口交接过载不等于原始采集丢失。即使图不能再接这一拍，也保留真实可读的旁录。
    const bool captured = input && frames && frames <= 2u * f.period && frames <= f.capacity;
    recorder->write(cursor_, captured ? input : nullptr, frames);
    if (!captured) {
        capture_lost.fetch_add(frames);
        failed.store(true);
    } else if (frames % f.quantum || (f.outputs && !output)) {
        incompatible.fetch_add(frames);
        failed.store(true);
    }
    if (held) {
        input_ignored.fetch_add(frames);
    } else if (failed.load()) {
        input_dropped.fetch_add(frames);
    } else {
        for (uint32_t n = 0; n < frames; n += f.quantum) {
            if (!input_queue.put(cursor_ + n, input + size_t(n) * f.inputs)) {
                queue_overrun.fetch_add(frames - n);
                input_dropped.fetch_add(frames - n);
                failed.store(true);
                break;
            }
        }
        if (output && !failed.load()) {
            uint64_t missed = 0;
            for (uint32_t n = 0; n < frames; n += f.quantum) {
                if (output_queue.play(cursor_ + n, output + size_t(n) * f.outputs, missed))
                    played = true;
                else output_silent.fetch_add(f.quantum);
            }
            late.fetch_add(missed * f.quantum);
        }
    }
    if (output && (held || failed.load())) output_silent.fetch_add(frames);
    muted.store(!played);
    cursor_ += frames;
    received.store(cursor_);
}

} // namespace debug
} // namespace orpheus
