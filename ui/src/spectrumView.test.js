import {
  SPECTRUM_POINTS, spectrumSampleRate, spectrumFftSize, spectrumSnapshot, spectrumView,
  amplitudeDb, advanceAutoRange, formatSpectrumFrequency,
} from './spectrumView';

function fixture(rate, window_size = 4096, values = Array(SPECTRUM_POINTS).fill(0)) {
  return { probe: { spectrum: values }, rate: { sample_rate: rate }, params: { window_size } };
}

test('uses resolved audio input sample rate before the graph/task fallback and never invents 48 kHz', () => {
  expect(spectrumSampleRate({
    rate: { sample_rate: 48000 },
    ports: [{ id: 'out', direction: 'output', type: 'audio', sample_rate: 48000 }],
    portResolution: { status: 'resolved', ports: [{ id: 'in', direction: 'input', type: 'audio', sample_rate: 2000 }] },
  })).toBe(2000);
  expect(spectrumSampleRate({ rate: { sample_rate: 2000 } })).toBe(2000);
  expect(spectrumSampleRate({ ports: [{ id: 'in', type: 'audio', direction: 'input', sample_rate: 0 }] })).toBeNull();
  expect(spectrumSampleRate({})).toBeNull();
  const unresolved = { ports: [{ id: 'in', direction: 'input', type: 'audio', sample_rate: 48000 }],
    rate: { sample_rate: 2000 } };
  expect(spectrumSampleRate({ ...unresolved, portResolution: { status: 'pending' } })).toBe(2000);
  expect(spectrumSampleRate({ ...unresolved, rate: undefined, portResolution: { status: 'pending' } })).toBeNull();
  expect(spectrumSampleRate({ ...unresolved, portResolution: { status: 'error' } })).toBeNull();
  expect(spectrumSampleRate({ ...unresolved, portResolution: { status: 'blocked' } })).toBeNull();
});

test('FFT size is power-of-two ceiling and the last published point excludes Nyquist', () => {
  expect(spectrumFftSize(64)).toBe(64);
  expect(spectrumFftSize(1000)).toBe(1024);
  expect(spectrumFftSize('2050')).toBe(4096);
  expect(spectrumFftSize(4097)).toBeNull();
  expect(spectrumFftSize(0)).toBeNull();
  const s = spectrumSnapshot(fixture(48000));
  expect(s.nativeSpacing).toBeCloseTo(48000 / 4096);
  expect(s.ceiling).toBeCloseTo(24000 - 48000 / 4096);
  expect(s.spacing).toBeCloseTo(s.ceiling / 1022);
  const view = spectrumView(s, 'full');
  expect(view.x.length).toBe(1023);
  expect(view.x[1022]).toBeCloseTo(s.ceiling);
});

test('2 kHz control cadence, low band, log axis excludes DC and peak is the observed point', () => {
  const values = Array(SPECTRUM_POINTS).fill(0);
  values[0] = .9;
  values[97] = .5;
  values[900] = 1;
  const s = spectrumSnapshot(fixture(2000, 256, values));
  const linear = spectrumView(s, '250', 'linear');
  expect(linear.domain).toEqual([0, 250]);
  expect(linear.peak.index).toBe(0);
  const log = spectrumView(s, '250', 'log');
  expect(log.x[0]).toBeCloseTo(s.spacing);
  expect(log.x).not.toContain(0);
  expect(log.dc).toBeCloseTo(20 * Math.log10(.9));
  expect(log.peak.index).toBe(97);
  expect(log.peak.position).toBeCloseTo(97 * s.spacing);
  expect(log.peak.db).toBeCloseTo(-6.0206);
  expect(s.nativeSpacing).toBeCloseTo(7.8125);
  expect(spectrumView(s, 'full', 'linear').peak.index).toBe(900);
});

test('invalid and zero points are not replaced with a fictitious noise floor', () => {
  const values = Array(SPECTRUM_POINTS).fill(0);
  values[1] = NaN; values[2] = -1; values[3] = 1e-9;
  const view = spectrumView(spectrumSnapshot(fixture(2000, 4096, values)), 'full');
  expect(amplitudeDb(0)).toBe(-Infinity);
  expect(amplitudeDb(-1)).toBeNaN();
  expect(amplitudeDb(1e-9)).toBeCloseTo(-180);
  expect(view.y[0]).toBeNaN();
  expect(view.y[1]).toBeNaN();
  expect(view.invalidCount).toBe(2);
  expect(view.peak.db).toBeCloseTo(-180);
  const silence = spectrumView(spectrumSnapshot(fixture(2000)), 'full');
  expect(silence.peak).toBeNull();
  expect(silence.zeroCount).toBe(1023);
  const bad = spectrumView(spectrumSnapshot(fixture(2000, 4096, [1, 2, 3])), 'full');
  expect(bad.x).toEqual([]);
  expect(spectrumSnapshot(fixture(2000, 4096, [1, 2, 3])).malformed).toBe(true);
});

test('frequency unknown uses explicit point numbering, not incorrect Hz coordinates', () => {
  const source = Array(SPECTRUM_POINTS).fill(0); source[1] = 1;
  const result = spectrumView(spectrumSnapshot(fixture(undefined, 4096, source)), '500', 'log');
  expect(result.frequencyKnown).toBe(false);
  expect(result.domain).toEqual([0, 1022]);
  expect(result.scale).toBe('linear');
  expect(result.peak.position).toBe(1);
});

test('auto y range can describe real −180 dB residual, remains steady and recovers from large changes', () => {
  let state = advanceAutoRange(null, -176.32);
  expect(state.domain).toEqual([-250, -170]);
  let next = advanceAutoRange(state, -178);
  expect(next.domain).toBe(state.domain);
  state = advanceAutoRange(state, -215);
  expect(state.domain).toEqual([-250, -170]);
  state = advanceAutoRange(state, -215);
  expect(state.domain).toEqual([-250, -170]);
  state = advanceAutoRange(state, -215);
  expect(state.domain).toEqual([-280, -200]);
  const louder = advanceAutoRange(state, -23.49);
  expect(louder.domain).toEqual([-90, -10]);
  const silent = advanceAutoRange(louder, -Infinity);
  expect(silent.domain).toBe(louder.domain);
  expect(advanceAutoRange(null, NaN).domain).toBeNull();
});

test('frequency formatting keeps low-frequency precision and does not strip whole-number zeroes', () => {
  expect(formatSpectrumFrequency(28.32)).toBe('28.32 Hz');
  expect(formatSpectrumFrequency(500)).toBe('500 Hz');
  expect(formatSpectrumFrequency(1000)).toBe('1 kHz');
  expect(formatSpectrumFrequency(0.977)).toBe('0.977 Hz');
});
