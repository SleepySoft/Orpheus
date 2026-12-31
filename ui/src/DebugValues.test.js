import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import DebugWaveforms, { portComparison, previousPort } from './DebugWaveforms';

const bulk = { type: 'bulk', channels: 1, frames: 1, sample_format: 'f32' };
const node = { id: 'split', inputs: [], outputs: ['fast', 'slow'], signatures: { fast: bulk, slow: bulk } };
const publish = (seq, port, samples, tick = 0, id = 'split') => ({
  kind: 'PUBLISH', node: id, seq, call_id: 1, tick, port, inspection: { outputs: [
    { port, samples, channels: 1, valid_frames: samples.length || 1, format: 'f32', status: 'captured' },
  ] },
});
const fast = publish(1, 'fast', [2]);
const slow = publish(2, 'slow', [90]);
const other = publish(3, 'fast', [100], 0, 'other-instance');
const nextFast = publish(4, 'fast', [5], 1);
const draw = (events, stop = nextFast) =>
  renderToStaticMarkup(<DebugWaveforms node={node} events={events} stop={stop} links={[]} />);

test('shows actual output and change across steps using only the matching instance and outlet', () => {
  expect(previousPort([fast, slow, other, nextFast], nextFast, 'fast', 'output').event).toBe(fast);
  expect(draw([fast, slow, other, nextFast])).toContain('本步发布');
  expect(draw([fast, slow, other, nextFast])).toContain('2 → 5');
  expect(draw([fast, slow, other, nextFast])).toContain('+3');
  expect(draw([nextFast])).toContain('无可比较的前次记录');
});

test('a missed capture and a different shape are not presented as numbers', () => {
  const lost = { ...fast, seq: 3, inspection: { outputs: [] } };
  expect(draw([fast, lost, nextFast])).toContain('前次或本次数值未记录');
  expect(draw([publish(3, 'fast', [1, 2]), nextFast])).toContain('形状或格式不同');
});

test('array delta reports retained comparable values only and ignores non-finite samples', () => {
  const a = { samples: [1, 2, null], format: 'f32', channels: 1, valid_frames: 32 };
  const b = { ...a, samples: [1, 4, 3] };
  expect(portComparison(a, b)).toEqual({ kind: 'values', total: 32, retained: 3, finite: 2, changed: 1, max: 2,
    changes: [{ index: 1, before: 2, after: 4, delta: 2 }] });
});

test('bounded scalar history preserves missed observations as gaps', () => {
  const unavailable = { ...publish(3, 'fast', []), inspection: { outputs: [] } };
  const markup = draw([fast, slow, unavailable, nextFast]);
  expect(markup).toContain('最近同端口标量记录');
  expect(markup).toContain('<code>—</code>');
  expect(markup).not.toContain('<code>90</code>');
});


test('debug values name matrix shape and show logical row and column positions', () => {
  const matrix = { type: 'bulk', sample_format: 'f32', channels: 3, frames: 2, semantic: 'matrix', shape: [2,3], unit: 'Pa' };
  const selected = { id: 'split', inputs: [], outputs: ['fast'], signatures: { fast: matrix } };
  const event = publish(1, 'fast', [1,2,3,4,5,6]);
  Object.assign(event.inspection.outputs[0], { channels: 3, valid_frames: 2 });
  const markup = renderToStaticMarkup(<DebugWaveforms node={selected} events={[event]} stop={event} links={[]} />);
  expect(markup).toContain('矩阵');
  expect(markup).toContain('[2×3]');
  expect(markup).toContain('[1,2]');
  expect(markup).toContain('Pa');
  expect(markup).not.toContain('CH ');
});
