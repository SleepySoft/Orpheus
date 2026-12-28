#include "component_state.h"
#include "component_api.h"
#include <math.h>
#include <string.h>

typedef orpheus_builtin_linked_dynamics_State LinkedState;
typedef orpheus_builtin_linked_dynamics_AlgorithmState LinkedDelay;

int orpheus_builtin_linked_dynamics_reset(LinkedState* s) {
    LinkedDelay* d = &s->algorithm;
    memset(d->audio, 0, sizeof(d->audio));
    memset(d->compression_db, 0, sizeof(d->compression_db));
    for (unsigned j = 0; j < ORPHEUS_LINKED_DELAY; ++j) d->limit[j] = 1.0f;
    d->head = 0;
    d->key_frames = 0;
    d->envelope_db = 0.0f;
    d->guard = 1.0f;
    s->gain_reduction_db = 0.0f;
    s->peak_reduction_db = 0.0f;
    return ORPHEUS_OK;
}

int orpheus_builtin_linked_dynamics_prepare(LinkedState* s, const OrpheusConfig* config) {
    if (!isfinite(config->sample_rate) || config->sample_rate <= 0.0 ||
        s->channels < 1 || s->channels > ORPHEUS_LINKED_MAX_CHANNELS)
        return ORPHEUS_ERR_INVALID_ARG;
    s->algorithm.sample_rate = config->sample_rate;
    s->algorithm.ceiling = powf(10.0f, s->ceiling_db / 20.0f);
    return orpheus_builtin_linked_dynamics_reset(s);
}

static float step_for(float ms, double rate) {
    return ms == 0.0f ? 1.0f : (float)-expm1(-1000.0 / (ms * rate));
}

static float peak_of(const float* samples, int channels) {
    float peak = 0.0f;
    for (int c = 0; c < channels; ++c) {
        float a = fabsf(samples[c]);
        if (a > peak) peak = a;
    }
    return peak;
}

/* 同一帧共享一个增益；检测用侧链，前视约束永远用压缩后的主信号。
   threshold_db / ratio 经参数传入以支持图槽覆盖。 */
static void enqueue(LinkedState* s, const float* frame, float detector,
                    float attack, float release, float threshold_db, float ratio) {
    LinkedDelay* d = &s->algorithm;
    float over = detector > 0.0f ? 20.0f * log10f(detector) - threshold_db : 0.0f;
    float target = over > 0.0f ? over * (1.0f - 1.0f / ratio) : 0.0f;
    float step = target > d->envelope_db ? attack : release;
    d->envelope_db += step * (target - d->envelope_db);
    float gain = powf(10.0f, -d->envelope_db / 20.0f);
    float* row = d->audio[d->head];
    for (int c = 0; c < s->channels; ++c) row[c] = frame[c] * gain;
    float peak = peak_of(row, s->channels);
    d->compression_db[d->head] = d->envelope_db;
    d->limit[d->head] = peak > d->ceiling ? d->ceiling / peak : 1.0f;
    if (++d->head == ORPHEUS_LINKED_DELAY) d->head = 0;
}

/* 每个未来峰规定一条提前 D 帧从 1 开始的线性增益上界，取其下包络。
   第 0 项是待输出帧自身的硬上界；距离 D 的新输入此时约束为 1。 */
static float guard_for(LinkedDelay* d, float release) {
    float gain = d->guard + release * (1.0f - d->guard);
    unsigned slot = d->head;
    for (unsigned j = 0; j < ORPHEUS_LINKED_DELAY; ++j) {
        float bound = d->limit[slot];
        if (bound < gain) {
            bound += (1.0f - bound) * ((float)j / ORPHEUS_LINKED_DELAY);
            if (bound < gain) gain = bound;
        }
        if (++slot == ORPHEUS_LINKED_DELAY) slot = 0;
    }
    d->guard = gain;
    return gain;
}

static bool overlaps(const void* a, size_t na, const void* b, size_t nb) {
    uintptr_t x = (uintptr_t)a, y = (uintptr_t)b;
    return x >= y ? x-y < nb : y-x < na;
}

static bool valid_input(const LinkedState* s, const OrpheusBuffer* b,
                        uint32_t frames, const float* out, size_t out_bytes) {
    if (!b || b->frame_count < frames) return false;
    size_t count = (size_t)frames * b->channels;
    const float* p = (const float*)b->data;
    if (overlaps(p, count * sizeof(float), s, sizeof(*s)) ||
        (out && overlaps(p, count * sizeof(float), out, out_bytes))) return false;
    for (size_t i = 0; i < count; ++i)
        if (!isfinite(p[i])) return false;
    return true;
}

int orpheus_builtin_linked_dynamics_algorithm(LinkedState* s,
    orpheus_builtin_linked_dynamics_IO* io, const OrpheusProcessContext* ctx) {
    if (!ctx->frame_count) return ORPHEUS_OK;
    LinkedDelay* d = &s->algorithm;
    float* out = io->out.samples;
    size_t bytes = (size_t)ctx->frame_count * s->channels * sizeof(float);
    if (ctx->sample_rate != d->sample_rate) return ORPHEUS_ERR_INVALID_ARG;
    /* 不借用上游缓存：只有同一时间片的下一次主路调用才能取走侧链。 */
    if (ctx->trigger_input == io->key.input_index) {
        if (!s->external_key || d->key_frames || ctx->frame_count > ORPHEUS_LINKED_KEY_MAX ||
            !valid_input(s, io->key.buffer, ctx->frame_count, out, bytes))
            return ORPHEUS_ERR_INVALID_ARG;
        for (uint32_t n = 0; n < ctx->frame_count; ++n)
            d->key_peak[n] = peak_of(io->key.samples + (size_t)n * s->key_channels, s->key_channels);
        d->key_epoch = ctx->epoch;
        d->key_frame = ctx->frame_index;
        d->key_valid = ctx->valid_frames;
        d->key_frames = ctx->frame_count;
        return ORPHEUS_OK;
    }
    /* 整次预检后才更新状态；无效或过期配对需重新对齐或复位。 */
    if (ctx->trigger_input != io->in.input_index ||
        (out && overlaps(out, bytes, s, sizeof(*s))) ||
        !valid_input(s, io->in.buffer, ctx->frame_count, out, bytes))
        return ORPHEUS_ERR_INVALID_ARG;
    if (s->external_key && (d->key_frames != ctx->frame_count || d->key_epoch != ctx->epoch ||
        d->key_frame != ctx->frame_index || d->key_valid != ctx->valid_frames))
        return ORPHEUS_ERR_INVALID_ARG;
    d->key_frames = 0;
    /* 图槽：已连接时用槽值替代 threshold_db / ratio / attack_ms / release_ms / peak_release_ms。 */
    float threshold_db=(*s->tune.threshold_db),ratio=(*s->tune.ratio);
    if(io->threshold_db_slot.buffer) {
        if(!io->threshold_db_slot.samples || io->threshold_db_slot.buffer->frame_count!=1) return ORPHEUS_ERR_INVALID_ARG;
        threshold_db=io->threshold_db_slot.samples[0];
        if(!isfinite(threshold_db)) return ORPHEUS_ERR_INVALID_ARG;
    }
    if(io->ratio_slot.buffer) {
        if(!io->ratio_slot.samples || io->ratio_slot.buffer->frame_count!=1) return ORPHEUS_ERR_INVALID_ARG;
        ratio=io->ratio_slot.samples[0];
        if(!isfinite(ratio) || ratio<1.0f) return ORPHEUS_ERR_INVALID_ARG;
    }
    float attack_ms=(*s->tune.attack_ms),release_ms=(*s->tune.release_ms),peak_release_ms=(*s->tune.peak_release_ms);
    if(io->attack_ms_slot.buffer) {
        if(!io->attack_ms_slot.samples || io->attack_ms_slot.buffer->frame_count!=1) return ORPHEUS_ERR_INVALID_ARG;
        attack_ms=io->attack_ms_slot.samples[0];
        if(!isfinite(attack_ms) || attack_ms<0.0f) return ORPHEUS_ERR_INVALID_ARG;
    }
    if(io->release_ms_slot.buffer) {
        if(!io->release_ms_slot.samples || io->release_ms_slot.buffer->frame_count!=1) return ORPHEUS_ERR_INVALID_ARG;
        release_ms=io->release_ms_slot.samples[0];
        if(!isfinite(release_ms) || release_ms<0.0f) return ORPHEUS_ERR_INVALID_ARG;
    }
    if(io->peak_release_ms_slot.buffer) {
        if(!io->peak_release_ms_slot.samples || io->peak_release_ms_slot.buffer->frame_count!=1) return ORPHEUS_ERR_INVALID_ARG;
        peak_release_ms=io->peak_release_ms_slot.samples[0];
        if(!isfinite(peak_release_ms) || peak_release_ms<0.0f) return ORPHEUS_ERR_INVALID_ARG;
    }
    float attack = step_for(attack_ms, d->sample_rate);
    float release = step_for(release_ms, d->sample_rate);
    float recovery = step_for(peak_release_ms, d->sample_rate);
    float total_db = 0.0f, peak_db = 0.0f;
    for (uint32_t n = 0; n < ctx->frame_count; ++n) {
        size_t pos = (size_t)n * s->channels;
        const float* main = io->in.samples + pos;
        float detector = s->external_key ? d->key_peak[n] : peak_of(main, s->channels);
        float guard = guard_for(d, recovery);
        if (out) {
            for (int c = 0; c < s->channels; ++c) {
                float sample = d->audio[d->head][c] * guard;
                /* 浮点舍入的最后一道边界，不作为峰前衰减的替代。 */
                out[pos+c] = sample > d->ceiling ? d->ceiling :
                             sample < -d->ceiling ? -d->ceiling : sample;
            }
        }
        float gr = guard < 1.0f ? -20.0f * log10f(fmaxf(guard, 1.0e-37f)) : 0.0f;
        float combined = d->compression_db[d->head] + gr;
        if (gr > peak_db) peak_db = gr;
        if (combined > total_db) total_db = combined;
        enqueue(s, main, detector, attack, release, threshold_db, ratio);
    }
    s->gain_reduction_db = total_db;
    s->peak_reduction_db = peak_db;
    return out ? orpheus_builtin_linked_dynamics_emit_out(ctx, &io->out) : ORPHEUS_OK;
}
