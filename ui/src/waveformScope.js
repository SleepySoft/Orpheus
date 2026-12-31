/** Scope helpers. Each input is one native publication, never a stream chunk. */
export const WAVEFORM_CAPACITY = 1023;
export const DEFAULT_SCOPE_SETTINGS = {
  mode: 'trigger', slope: 'rising', level: 0, hysteresis: 0.005,
  timebase: 'auto', vertical: 'fixed',
};

const positiveRate = value => typeof value === 'number' && Number.isFinite(value) && value > 0 ? value : null;

/** Prefer an actual input port rate. A blocked/conflicting signature must not
 * be shown as a plausible time axis (e.g. an assumed 48 kHz). */
export function waveformSampleRate(data = {}) {
  if (['blocked', 'error', 'pending', 'conflict'].includes(data.portResolution?.status)) return null;
  const inputs = (data.ports || []).filter(p => p.direction === 'input' && p.type === 'audio');
  const input = inputs.find(p => p.id === 'in') || inputs[0];
  if (input?.resolution?.status === 'conflict') return null;
  if (input && (!input.resolution || input.resolution.status === 'resolved')) {
    const fs = positiveRate(input.sample_rate);
    if (fs !== null) return fs;
  }
  return positiveRate(data.rate?.sample_rate);
}

/** Native capacity includes startup zero padding. Do not fill/extend shorter
 * arrays; non-numeric JSON values (including null) become explicit gaps. */
export function waveformSnapshot(values) {
  if (!Array.isArray(values)) return [];
  return values.slice(-WAVEFORM_CAPACITY).map(v => typeof v === 'number' && Number.isFinite(v) ? v : NaN);
}

function spanForMs(ms, fs) {
  return Math.floor(ms * fs / 1000 + 1e-9) + 1;
}

const NICE_MS = [0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000];

/** Options represent the span between real sample timestamps, not the
 * count divided by Fs. An unknown rate permits only sample-count windows. */
export function scopeTimebases(count, fs) {
  const result = [{ value: 'auto', label: null }];
  if (positiveRate(fs) && count >= 2) {
    for (const ms of NICE_MS) {
      const n = spanForMs(ms, fs);
      if (n >= 2 && n <= count) result.push({ value: 'ms:' + ms, label: ms + ' ms' });
    }
  } else if (count >= 2) {
    for (const n of [16, 32, 64, 128, 256, 512]) {
      if (n <= count) result.push({ value: 'n:' + n, label: n + ' samples' });
    }
  }
  result.push({ value: 'full', label: null });
  return result;
}

export function scopeWindowCount(count, fs, timebase) {
  count = Math.min(WAVEFORM_CAPACITY, Math.max(0, Math.trunc(count)));
  if (count <= 1 || timebase === 'full') return count;
  if (typeof timebase === 'string' && timebase.startsWith('ms:') && positiveRate(fs)) {
    const ms = Number(timebase.slice(3));
    if (Number.isFinite(ms) && ms > 0) return Math.max(2, Math.min(count, spanForMs(ms, fs)));
  }
  if (typeof timebase === 'string' && timebase.startsWith('n:')) {
    const n = Number(timebase.slice(2));
    if (Number.isFinite(n) && n >= 2) return Math.min(count, Math.trunc(n));
  }
  // Automatic defaults to a useful fraction of the real snapshot, leaving
  // room to find a crossing and still display the post-trigger interval.
  const half = Math.max(2, Math.floor(count / 2));
  if (positiveRate(fs)) {
    const nice = NICE_MS.filter(ms => spanForMs(ms, fs) >= 2 && spanForMs(ms, fs) <= half);
    if (nice.length) return spanForMs(nice[nice.length - 1], fs);
  }
  return half;
}

export function waveformStats(values) {
  let min = Infinity, max = -Infinity, valid = 0;
  for (const v of values) {
    if (!Number.isFinite(v)) continue;
    min = Math.min(min, v);
    max = Math.max(max, v);
    valid += 1;
  }
  return valid ? { min, max, peak: Math.max(Math.abs(min), Math.abs(max)), valid } :
    { min: null, max: null, peak: null, valid: 0 };
}

/** Schmitt-qualified actual threshold crossing. Keep the fractional
 * interpolated crossing for time-axis alignment, never generate samples.
 * A crossing is eligible only if the represented real interval exists in
 * this exact publication, with enough pre/post samples. NaNs disarm it. */
export function findScopeTrigger(samples, count, { level = 0, hysteresis = 0.005, slope = 'rising' } = {}) {
  if (count < 3 || samples.length < count || !Number.isFinite(level) ||
      !Number.isFinite(hysteresis) || hysteresis < 0) return null;
  const sign = slope === 'falling' ? -1 : 1;
  const pre = Math.max(1, Math.floor((count - 1) * 0.25));
  let armed = false, previous = NaN, crossing = null, latest = null;
  for (let i = 0; i < samples.length; ++i) {
    const value = samples[i];
    if (!Number.isFinite(value)) {
      armed = false; previous = NaN; crossing = null;
      continue;
    }
    const current = sign * (value - level);
    if (current <= -hysteresis) {
      armed = true;
      crossing = null;
    }
    if (armed && crossing === null && Number.isFinite(previous) && previous < 0 && current >= 0) {
      const fraction = -previous / (current - previous);
      crossing = i - 1 + fraction;
    }
    if (crossing !== null) {
      if (current < 0) {
        crossing = null;
      } else if (current >= hysteresis) {
        const start = Math.floor(crossing) - pre;
        const end = start + count - 1;
        if (start >= 0 && end < samples.length && i <= end) latest = { index: crossing, start, count };
        armed = false;
        crossing = null;
      }
    }
    previous = current;
  }
  return latest;
}

export function scopeFrame(samples, fs, timebase, trigger = null) {
  const count = trigger?.count ?? scopeWindowCount(samples.length, fs, timebase);
  const start = trigger?.start ?? Math.max(0, samples.length - count);
  const values = samples.slice(start, start + count);
  const unit = positiveRate(fs) && values.length >= 2 ? 'ms' : 'sample';
  const dx = unit === 'ms' ? 1000 / fs : 1;
  const zero = trigger ? trigger.index - start : Math.max(0, values.length - 1);
  // Trigger is time zero; latest mode uses newest sample as time zero.
  // A single sample has no measured time span.
  const domain = values.length < 2 ? [-0.5, 0.5] : [-zero * dx, (values.length - 1 - zero) * dx];
  return {
    values, domain, unit, fs: positiveRate(fs), sourceCount: samples.length,
    spanMs: positiveRate(fs) ? Math.max(0, values.length - 1) * 1000 / fs : null,
    sourceSpanMs: positiveRate(fs) ? Math.max(0, samples.length - 1) * 1000 / fs : null,
    triggerAt: trigger?.index ?? null, stats: waveformStats(values),
  };
}

function niceRange(target) {
  target = Math.max(0.001, target);
  const decade = 10 ** Math.floor(Math.log10(target));
  const relative = target / decade;
  return (relative <= 1 ? 1 : relative <= 2 ? 2 : relative <= 5 ? 5 : 10) * decade;
}

/** Symmetric engineering scale: expand immediately for headroom, shrink
 * only after 12 consecutive displayed publications significantly smaller.
 * No per-frame y-axis fit and no clipping hidden behind automatic ranges. */
export function scopeVertical(previous, peak, mode, sameSettings) {
  if (mode !== 'auto') return { range: 1, smallFrames: 0 };
  if (peak === null) return { range: sameSettings ? previous?.range || 1 : 1, smallFrames: 0 };
  const target = niceRange(peak * 1.1);
  let range = sameSettings ? previous?.range || target : target;
  let smallFrames = sameSettings ? previous?.smallFrames || 0 : 0;
  if (peak > 0.9 * range) {
    range = Math.max(range, target); smallFrames = 0;
  } else if (target < range && peak < 0.35 * range) {
    smallFrames += 1;
    if (smallFrames >= 12) { range = target; smallFrames = 0; }
  } else smallFrames = 0;
  return { range, smallFrames };
}

/** Pure update used by the UI. HOLD and PAUSE own an entire captured frame
 * (array, Fs, axis, metadata and vertical scale), not a later Fs/axis. */
export function advanceScope(previous, raw, fs, settings = DEFAULT_SCOPE_SETTINGS, paused = false) {
  if (paused && previous?.frame) return previous;
  const config = { ...DEFAULT_SCOPE_SETTINGS, ...settings };
  const samples = waveformSnapshot(raw);
  const count = scopeWindowCount(samples.length, fs, config.timebase);
  const key = JSON.stringify([config.mode, config.slope, config.level, config.hysteresis,
    config.timebase, config.vertical, fs, count]);
  const same = previous?.key === key;
  const sourceStats = waveformStats(samples);
  const enough = count >= 2 && sourceStats.valid > 0;
  let frame, status, lastTrigger = same ? previous?.lastTrigger : null, vertical;
  const trigger = enough && config.mode === 'trigger' ? findScopeTrigger(samples, count, config) : null;
  if (trigger) {
    frame = scopeFrame(samples, fs, config.timebase, trigger);
    vertical = scopeVertical(previous?.vertical, frame.stats.peak, config.vertical, same);
    status = 'triggered';
    lastTrigger = { frame, vertical };
  } else if (enough && config.mode === 'trigger' && lastTrigger &&
      sourceStats.valid === samples.length && sourceStats.max !== sourceStats.min) {
    // No complete triggered window in this publication. Do not pretend an
    // earlier/latest edge exists; deliberately preserve the prior capture.
    ({ frame, vertical } = lastTrigger);
    status = 'hold';
  } else {
    frame = scopeFrame(samples, fs, config.timebase);
    vertical = scopeVertical(previous?.vertical, frame.stats.peak, config.vertical, same);
    status = !enough ? 'empty' : config.mode === 'latest' ? 'latest' : 'auto';
    if (!enough || sourceStats.valid !== samples.length || sourceStats.max === sourceStats.min) lastTrigger = null;
  }
  return { key, frame, status, lastTrigger, vertical };
}


/** Read generation belongs to the Bridge read, not a native capture sequence.
 * Repeated/stale HTTP snapshots do not advance hold or autoscale counters. */
export function advanceScopeRead(previous, raw, fs, settings=DEFAULT_SCOPE_SETTINGS, paused=false, metadata, session) {
  if (paused && previous?.frame) return previous;
  const generation = Number.isSafeInteger(metadata?.generation) && metadata.generation >= 0 ? metadata.generation : null;
  const identity = generation === null ? null : JSON.stringify([session || '', generation]);
  const settingsKey = JSON.stringify([fs,settings]);
  if (identity !== null && previous?.readIdentity === identity && previous?.readSettingsKey === settingsKey) return previous;
  // A new session cannot inherit a frozen trigger window from an old one.
  const sourcePrevious = previous?.readSession && session && previous.readSession !== session ? null : previous;
  const next=advanceScope(sourcePrevious,raw,fs,settings,paused);
  return { ...next, readIdentity:identity, readSession:session, readSettingsKey:settingsKey,
    displayedGeneration:next.status==='hold'?sourcePrevious?.displayedGeneration??null:generation };
}
