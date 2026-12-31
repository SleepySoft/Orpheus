import {
  advanceScope, DEFAULT_SCOPE_SETTINGS, findScopeTrigger, scopeFrame, scopeTimebases,
  scopeVertical, scopeWindowCount, waveformSampleRate, waveformSnapshot, waveformStats,
} from './waveformScope';

const sine = (n, shift = 0, period = 64, amplitude = 0.5) =>
  Array.from({ length: n }, (_, i) => amplitude * Math.sin(2 * Math.PI * (i + shift) / period));

test('prioritizes real resolved audio input rate; never guesses a sample rate', () => {
  const port = { id: 'in', type: 'audio', direction: 'input', sample_rate: 2000,
    resolution: { status: 'resolved' } };
  const data = { ports: [port], rate: { sample_rate: 48000 } };
  expect(waveformSampleRate(data)).toBe(2000);
  expect(waveformSampleRate({ rate: { sample_rate: 48000 } })).toBe(48000);
  expect(waveformSampleRate({ ports: [{ ...port, sample_rate: 'param:rate' }] })).toBeNull();
  expect(waveformSampleRate({ ...data, portResolution: { status: 'error' } })).toBeNull();
  expect(waveformSampleRate({ ...data, ports: [{ ...port, resolution: { status: 'conflict' } }] })).toBeNull();
  expect(waveformSampleRate({ rate: { sample_rate: 0 } })).toBeNull();
  expect(waveformSampleRate({})).toBeNull();
});

test('a publication is not a chunk: keep real samples only, invalid JSON data as gaps', () => {
  expect(waveformSnapshot([0, null, NaN, Infinity, '2', -0.5])).toEqual([0, NaN, NaN, NaN, NaN, -0.5]);
  expect(waveformSnapshot([1])).toHaveLength(1);
  expect(waveformSnapshot(Array.from({ length: 1100 }, (_, i) => i))[0]).toBe(77);
  expect(waveformSnapshot(null)).toEqual([]);
  expect(waveformStats([NaN, -0.6, 0.25, 0])).toEqual({ min: -0.6, max: 0.25, peak: 0.6, valid: 3 });
});

test('time bases never overstep the publication; axis span is (N-1)/Fs', () => {
  const options = scopeTimebases(1023, 48000).map(x => x.value);
  expect(options).toContain('ms:20');
  expect(options).not.toContain('ms:50');
  expect(scopeWindowCount(1023, 48000, 'auto')).toBe(481);
  expect(scopeWindowCount(1023, 2000, 'auto')).toBe(401);
  expect(scopeWindowCount(1023, 48000, 'ms:50')).toBe(1023);
  expect(scopeWindowCount(17, null, 'n:32')).toBe(17);
  const samples = Array.from({ length: 1023 }, (_, i) => i);
  const frame = scopeFrame(samples, 48000, 'full');
  expect(frame.values).toHaveLength(1023);
  expect(frame.spanMs).toBeCloseTo(1022 / 48);
  expect(frame.domain[0]).toBeCloseTo(-1022 / 48);
  expect(frame.domain[1]).toBe(0);
  const unknown = scopeFrame(samples, null, 'n:16');
  expect(unknown.unit).toBe('sample');
  expect(unknown.spanMs).toBeNull();
  expect(unknown.domain).toEqual([-15, 0]);
});

test('Schmitt qualification rejects chatter and NaN-spanning crossings, supports both slopes', () => {
  const up = findScopeTrigger([-2, -1, -0.5, 0.5, 1, 0.8, 0.1, -0.4], 5, { level: 0, hysteresis: 0.6 });
  expect(up).toEqual({ index: 2.5, start: 1, count: 5 });
  const down = findScopeTrigger([2, 1, 0.5, -0.5, -1, -0.8, -0.1, 0.4], 5,
    { level: 0, hysteresis: 0.6, slope: 'falling' });
  expect(down).toEqual(up);
  expect(findScopeTrigger([-0.1, 0.1, -0.1, 0.1, -0.1, 0.1], 4, { hysteresis: 0.2 })).toBeNull();
  expect(findScopeTrigger([-2, -1, NaN, 1, 2, 2, 2], 4, { hysteresis: 0.2 })).toBeNull();
  expect(findScopeTrigger([-1, 1, 2, 2], 4, { hysteresis: 0.2 })).toBeNull();
  expect(findScopeTrigger([-2, -2, -1, 1], 4, { hysteresis: 0.2 })).toBeNull();
  expect(findScopeTrigger(new Array(1023).fill(0), 481)).toBeNull();
});

test('automatic trigger aligns real periodic windows, no synthetic interpolation samples', () => {
  const first = sine(1023, 0);
  const second = sine(1023, 18);
  const a = advanceScope(null, first, 48000, {mode:'trigger'});
  const b = advanceScope(a, second, 48000, {mode:'trigger'});
  expect(a.status).toBe('triggered');
  expect(b.status).toBe('triggered');
  expect(a.frame.values).toHaveLength(481);
  expect(b.frame.values).toHaveLength(481);
  expect(a.frame.spanMs).toBeCloseTo(10);
  expect(b.frame.domain[0]).toBeCloseTo(a.frame.domain[0], 2);
  expect(a.frame.domain[0]).toBeCloseTo(-2.5, 1);
  expect(b.frame.domain[1]).toBeCloseTo(7.5, 1);
  expect(b.frame.values.every((x, i) => {
    const start = Math.floor(b.frame.triggerAt) - Math.floor((b.frame.values.length - 1) * .25);
    return x === second[start + i];
  })).toBe(true);
});

test('HOLD retains a full previous capture, pause retains Fs and axes, silence clears hold', () => {
  const a = advanceScope(null, sine(1023), 48000, {mode:'trigger'});
  const noTrigger = Array.from({ length: 1023 }, (_, i) => 0.5 + i * 0.0001);
  const b = advanceScope(a, noTrigger, 48000, {mode:'trigger'});
  expect(b.status).toBe('hold');
  expect(b.frame).toBe(a.frame);
  expect(b.vertical).toBe(a.vertical);
  const frozen = advanceScope(b, sine(1023), 2000, { ...DEFAULT_SCOPE_SETTINGS, mode:'trigger', vertical: 'auto' }, true);
  expect(frozen).toBe(b);
  expect(frozen.frame.fs).toBe(48000);
  const changedRate = advanceScope(b, noTrigger, 2000, {mode:'trigger'});
  expect(changedRate.status).toBe('auto');
  expect(changedRate.frame.fs).toBe(2000);
  const silent = advanceScope(b, new Array(1023).fill(0), 48000, {mode:'trigger'});
  expect(silent.status).toBe('auto');
  expect(silent.frame.stats.peak).toBe(0);
  expect(silent.lastTrigger).toBeNull();
});

test('first scope capture defaults to latest; explicit trigger mode stays available', () => {
  const samples=sine(1023);
  expect(DEFAULT_SCOPE_SETTINGS.mode).toBe('latest');
  const latest=advanceScope(null,samples,48000);
  expect(latest.status).toBe('latest');
  expect(latest.frame.values).toEqual(samples.slice(-latest.frame.values.length));
  expect(advanceScope(latest,samples,48000,{mode:'trigger'}).status).toBe('triggered');
});

test('latest mode does not concatenate overlapping captures; gaps remain gaps', () => {
  const cfg = { mode: 'latest', timebase: 'full' };
  const a = advanceScope(null, [0, 1, 2, 3], 2000, cfg);
  const b = advanceScope(a, [2, 3, null, 5], 2000, cfg);
  expect(b.frame.values).toEqual([2, 3, NaN, 5]);
  expect(b.frame.sourceCount).toBe(4);
  expect(b.frame.spanMs).toBe(1.5);
  expect(b.status).toBe('latest');
  expect(advanceScope(b, [null, null], 2000, cfg).status).toBe('empty');
});

test('auto range expands quickly but only shrinks after 12 consistently quiet windows', () => {
  const high = scopeVertical(null, 1.2, 'auto', false);
  expect(high.range).toBe(2);
  let quiet = high;
  for (let i = 0; i < 11; i++) {
    quiet = scopeVertical(quiet, 0.09, 'auto', true);
    expect(quiet.range).toBe(2);
  }
  quiet = scopeVertical(quiet, 0.09, 'auto', true);
  expect(quiet.range).toBeCloseTo(0.1);
  expect(scopeVertical(quiet, 1.2, 'auto', true).range).toBe(2);
  expect(scopeVertical(quiet, 20, 'fixed', true).range).toBe(1);
});


test('same Bridge read generation does not advance display; stale and HOLD retain honest identity', () => {
  const {advanceScopeRead, DEFAULT_SCOPE_SETTINGS}=require('./waveformScope');
  const settings={...DEFAULT_SCOPE_SETTINGS,mode:'latest'};
  let a=advanceScopeRead(null,[1,2,3],1000,settings,false,{generation:5},'run-a');
  expect(a.displayedGeneration).toBe(5);
  expect(advanceScopeRead(a,[1,2,3],1000,settings,false,{generation:5,stale:true},'run-a')).toBe(a);
  const b=advanceScopeRead(a,[1,2,3],1000,settings,false,{generation:6},'run-a');
  expect(b.displayedGeneration).toBe(6);expect(b).not.toBe(a);
  expect(advanceScopeRead(b,[2,3,4],1000,settings,true,{generation:7},'run-a')).toBe(b);
});
