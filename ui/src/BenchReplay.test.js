import { parseRecording } from './BenchReplay';
import { savedPort } from './modelPorts';

test('首个真实任务执行定位到原根拍，空拍、无效值和重复发布各自保留语义', () => {
  const sample = (track, graph_tick, value, valid = true) =>
    ({ record: 'sample', track, graph_tick, values: [value], valid });
  const text = [{ tracks: [{ kind: 'task' }, { kind: 'output' }] },
    sample(0, 14, 0), sample(0, 78, 1), sample(0, 79, 1), sample(0, 142, 2),
    sample(1, 14, 4, false), sample(1, 78, 0), sample(1, 78, 5), { record: 'footer' },
  ].map(e => JSON.stringify(e)).join('\n');
  const { tracks, end } = parseRecording(text);
  expect(end).toBe(142);
  expect(tracks[0].jumps).toEqual([78, 142]);
  expect(tracks[1].samples.has(14)).toBe(false);
  expect(tracks[1].samples.get(78).map(e => e.values[0])).toEqual([0, 5]);
});

test.each([
  [160, 9, [{ record: 'sample', graph_tick: 2, track: 0, valid: true, values: [1] }]],
  [160, 9, []],
  [161, 10, [{ record: 'sample', graph_tick: 10, track: 0, valid: false, values: [] }]],
  [0, 0, []],
])('按实际处理的 %i 帧保留尾部空拍，不补样本', (processed_frames, last, samples) => {
  const text = [{ record: 'header', tracks: [{ kind: 'output' }], requested_frames: 1000 },
    ...samples, { record: 'footer', processed_frames },
  ].map(e => JSON.stringify(e)).join('\n');
  const { tracks, end } = parseRecording(text, 16);
  expect(end).toBe(last);
  expect(tracks[0].samples.size).toBe(samples.filter(e => e.valid).length);
  expect(tracks[0].samples.has(last)).toBe(false);
});

test('修改任务释放保留快照声明，也可单独取消回传', () => {
  const request = { from: 'fft:payload', sequence: 'sequence', to: 'task/in:payload', ready: 'ready' };
  const port = { model_port: { release: { request, response: request } } };
  const draft = { release: true, source: 'A', target: 'B', snapshots: { request, response: undefined } };
  expect(JSON.parse(JSON.stringify(savedPort(port, draft))).model_port.release)
    .toEqual({ source: 'A', target: 'B', request });
});
