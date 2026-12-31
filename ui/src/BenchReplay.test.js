import { mergeRecordedTrack, parseRecording, replayValues, recordingTrackDescriptor } from './BenchReplay';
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


test('replay data elements are indexed across the entire payload, not PCM frames or channels', () => {
  const row = { values: [1,2,3,4,5,6], frames: 2 };
  const track = { channels: 3, frame_capacity: 2, interleaved: true };
  expect(replayValues({ ...track, signal_type: 'audio' }, row, 2)).toEqual([3,6]);
  expect(replayValues({ ...track, signal_type: 'bulk', semantic: 'matrix', shape: [2,3] }, row, 4)).toEqual([5]);
});


test('legacy recordings remain PCM unless exact target metadata identifies a BULK payload', () => {
  const audio = { node: 'speaker', kind: 'output', name: 'out' };
  const bulk = { node: 'osc', kind: 'output', name: 'rpm', signal_type: 'bulk', semantic: 'scalar', shape: [], unit: 'rpm' };
  const selection = [bulk, { ...audio, signal_type: 'audio' }];
  expect(mergeRecordedTrack(audio, [bulk]).signal_type).toBe('audio');
  expect(mergeRecordedTrack(audio, selection).signal_type).toBe('audio');
  const recorded = { node: 'osc', kind: 'output', name: 'rpm' };
  expect(mergeRecordedTrack(recorded, selection).signal_type).toBe('audio');
  expect(mergeRecordedTrack(recorded, selection, undefined, true).signal_type).toBe('bulk');
  expect(mergeRecordedTrack(recorded, selection, [], true).signal_type).toBe('audio');
  expect(mergeRecordedTrack(recorded, selection, selection)).toMatchObject({ semantic:'scalar', shape:[], signal_type:'bulk', unit:'rpm', selection:bulk });
  expect(mergeRecordedTrack({ ...recorded, signal_type: 'audio' }, selection, selection).signal_type).toBe('audio');
});


test('archive preserves explicitly declared complex logical metadata and returns selected physical word',()=>{
 const target={node:'n',kind:'output',name:'out',signal_type:'bulk',logical_type:'complex<f32>',semantic:'vector',shape:[2]};
 const track=mergeRecordedTrack({node:'n',kind:'output',name:'out',channels:4,frame_capacity:1},[target],[target]);
 expect(track).toMatchObject({signal_type:'bulk',logical_type:'complex<f32>',shape:[2]});
 expect(replayValues(track,{values:[1,-2,10,20]},1)).toEqual([-2]);
});

test('legacy capture without capture-time declaration stays raw stereo, no complex inference',()=>{
 const old={node:'n',kind:'output',name:'out',channels:2,frame_capacity:24};
 const t=mergeRecordedTrack(old,[{...old,logical_type:'complex<f32>',semantic:'scalar',shape:[]}]);
 expect(t.signal_type).toBe('audio');expect(t.logical_type).toBeUndefined();
});

test('unverified capture metadata cannot silently fall back to a frozen complex choice',()=>{
 const raw={node:'n',kind:'output',name:'out',channels:2,frame_capacity:24};
 const selection=[{...raw,logical_type:'complex<f32>',semantic:'scalar',shape:[]}];
 const result={selection,selection_scope:'capture_request'};
 expect(recordingTrackDescriptor(raw,result).logical_type).toBe('complex<f32>');
 expect(recordingTrackDescriptor(raw,{...result,metadata_status:'unverified'}).logical_type).toBeUndefined();
 expect(recordingTrackDescriptor(raw,{...result,metadata_status:'verified',track_metadata:selection}).logical_type).toBe('complex<f32>');
});


test('captured whole-block spectra replay raw elements, not an audio timeline',()=>{
 const raw={node:'fft',kind:'output',name:'out',channels:2,signal_type:'audio'};
 const capture={...raw,logical_type:'complex<f32>',logical_layout:'halfcomplex',semantic:'tensor',shape:[1,3,2],axes:['batch','bin','channel']};
 const track=mergeRecordedTrack(raw,[],[capture]);
 expect(track).toMatchObject({logical_layout:'halfcomplex',axes:['batch','bin','channel']});
 const row={frames:4,values:[0,1,2,3,4,5,6,7]};
 expect(replayValues({...track,interleaved:true},row,3)).toEqual([3]);
 expect(replayValues({...track,interleaved:false},row,3)).toEqual([5]);
 expect(mergeRecordedTrack(raw,[capture],[]).logical_layout).toBeUndefined();
});
