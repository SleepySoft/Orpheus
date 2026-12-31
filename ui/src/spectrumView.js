// 与 probe_spectrum 的真实发布契约一致，不能用于未知归一化/量纲的 PSD。
export const SPECTRUM_POINTS = 1023;
export const DEFAULT_DB_DOMAIN = [-120, 0];
export const FIXED_DB_DOMAINS = { compare: [-120, 0], deep: [-240, 0] };

const positive = value => typeof value === 'number' && Number.isFinite(value) && value > 0;

export function spectrumSampleRate(data = {}) {
  const status = data.portResolution?.status;
  // 未解析的 manifest 端口可能含固定/旧速率；失败状态也不使用旧编译率。
  if (status === 'error' || status === 'blocked') return null;
  if (status === 'resolved') {
    const ports = data.portResolution.ports || data.ports;
    const input = ports?.find(port => port.id === 'in' && port.direction === 'input' && port.type === 'audio');
    if (positive(input?.sample_rate)) return input.sample_rate;
  }
  return positive(data.rate?.sample_rate) ? data.rate.sample_rate : null;
}

export function spectrumFftSize(windowSize = 1024) {
  const requested = typeof windowSize === 'string' && windowSize.trim()
    ? Number(windowSize) : windowSize;
  if (!Number.isInteger(requested) || requested < 64 || requested > 4096) return null;
  return 2 ** Math.ceil(Math.log2(requested));
}

export function amplitudeDb(value) {
  if (value === 0) return -Infinity;
  return positive(value) ? 20 * Math.log10(value) : NaN;
}

export function spectrumSnapshot(data = {}) {
  const source = data.probe?.spectrum;
  const values = Array.isArray(source) || (ArrayBuffer.isView(source) && !(source instanceof DataView))
    ? source : null;
  const sampleRate = spectrumSampleRate(data);
  const fftSize = spectrumFftSize(data.params?.window_size ?? 1024);
  const nativeSpacing = sampleRate && fftSize ? sampleRate / fftSize : null;
  // C 端未包含 Nyquist 点，1023 个发布值是对原始半谱线性重采样的结果。
  const ceiling = nativeSpacing ? nativeSpacing * (fftSize / 2 - 1) : null;
  return {
    values, sampleRate, fftSize, nativeSpacing, ceiling,
    spacing: ceiling ? ceiling / (SPECTRUM_POINTS - 1) : null,
    malformed: values != null && values.length !== 0 && values.length !== SPECTRUM_POINTS,
  };
}

export function spectrumView(snapshot, range = '500', wantedScale = 'linear') {
  const { spacing, ceiling, values, malformed } = snapshot;
  const frequencyKnown = positive(spacing);
  const scale = frequencyKnown && wantedScale === 'log' ? 'log' : 'linear';
  let domain;
  if (frequencyKnown) {
    const requested = Number(range);
    const max = positive(requested) ? Math.min(ceiling, requested) : ceiling;
    domain = [scale === 'log' ? spacing : 0, Math.min(ceiling, Math.max(max, 2 * spacing))];
  } else domain = [0, SPECTRUM_POINTS - 1];
  let peak = null, zeroCount = 0, invalidCount = 0;
  const x = [], y = [];
  if (!malformed && values?.length === SPECTRUM_POINTS) {
    for (let i = 0; i < values.length; i++) {
      const position = frequencyKnown ? i * spacing : i;
      // 禁止把 DC 挤到对数轴最低处。边界容差只用于避免浮点乘法落出末点。
      if ((scale === 'log' && i === 0)
          || position < domain[0] || position > domain[1] + Math.abs(domain[1]) * 1e-12) continue;
      const db = amplitudeDb(values[i]);
      x.push(position);
      y.push(Number.isFinite(db) ? db : NaN);  // 0 幅度是 −∞，而非任意有限底噪。
      if (Number.isFinite(db) && (!peak || db > peak.db)) peak = { index: i, position, db, value: values[i] };
      if (db === -Infinity) zeroCount++;
      else if (!Number.isFinite(db)) invalidCount++;
    }
  }
  return { x, y, domain, scale, peak, zeroCount, invalidCount, dc: values?.length === SPECTRUM_POINTS ? amplitudeDb(values[0]) : NaN, frequencyKnown };
}

export function advanceAutoRange(previous, peakDb) {
  const old = previous?.domain;
  if (!Number.isFinite(peakDb)) return old
    ? { domain: old, quietFrames: 0 }
    : { domain: null, quietFrames: 0 };
  const top = Math.ceil((peakDb + 6) / 10) * 10;
  const desired = [top - 80, top];
  if (!old || peakDb > old[1] - 2 || peakDb < old[0] + 5)
    return { domain: desired, quietFrames: 0 };
  const quietFrames = peakDb < old[1] - 30 ? (previous.quietFrames || 0) + 1 : 0;
  if (quietFrames >= 3) return { domain: desired, quietFrames: 0 };
  return { domain: old, quietFrames };
}

export function formatSpectrumFrequency(value) {
  if (!Number.isFinite(value)) return '—';
  if (value >= 1000) return (value / 1000).toFixed(3).replace(/\.?0+$/, '') + ' kHz';
  const digits = value >= 100 ? 1 : value >= 1 ? 2 : 3;
  return value.toFixed(digits).replace(/\.?0+$/, '') + ' Hz';
}
export function formatSpectrumDb(value) {
  return value === -Infinity ? '−∞ dB' : Number.isFinite(value) ? value.toFixed(1) + ' dB' : '—';
}
