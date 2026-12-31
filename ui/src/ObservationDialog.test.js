import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import ObservationDialog, { observationSignalText } from './ObservationDialog';
import * as api from './api';

jest.mock('./LiveRecordingViewer',()=>({__esModule:true,default:()=>null}));
jest.mock('./api', () => ({
  getObservationTargets: jest.fn(),
  projectFileUrl: (_project, path) => '/file/' + path,
  errorDetail: e => e.message,
}));

const targets = [
  { node: 'example__harmonic__adapt__weights', kind: 'output', name: 'old_weights', dtype: 'f32',
    channels: 80, frames: 1, signal_type: 'bulk', modes: ['publication', 'block_end'] },
  { node: 'example__as_classifier', kind: 'output', name: 'action', dtype: 'i32',
    channels: 40, frames: 1, signal_type: 'bulk', modes: ['publication', 'block_end'] },
  { node: 'weights', kind: 'slot', name: 'values', dtype: 'f32', channels: 1, frames: 1024,
    signal_type: 'bulk', modes: ['block_end'] },
];
let div, root;
const d = () => document.querySelector('.observation-dialog');
const btn = label => [...d().querySelectorAll('button')].find(b => b.textContent === label || b.getAttribute('aria-label') === label);
const click = async label => act(async () => btn(label).click());
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  div = document.createElement('div'); document.body.append(div); root = createRoot(div);
  jest.clearAllMocks();
  api.getObservationTargets.mockResolvedValue({ revision: 'r1', plan_identity: { graph_hash: '1921270375482094585', plan_hash: '13664334384899622242', id_map_hash: '7406495379731520076' }, targets });
});
afterEach(() => { act(() => root.unmount()); div.remove(); });

test('strict internal target and registered array slot can be selected and sent to native offline job', async () => {
  const run = jest.fn().mockResolvedValue({
    status: 'ok', observation: { status: 'complete', rows: 15000, bytes: 3000000,
      processed_frames: 2880000, artifact: 'outputs/trace.jsonl', request: 'outputs/request.json',
      tracks: [targets[0], targets[2]], track_summary: [{ rows: 15000, invalid: 0 }, { rows: 10, invalid: 0 }] },
  });
  await act(async () => root.render(<ObservationDialog project="example" revision="r1" run={run} onClose={jest.fn()}/>));
  await act(async () => {});
  expect(btn('运行并记录').disabled).toBe(true);
  await click('加入 example__harmonic__adapt__weights:old_weights');
  await click('加入 weights:values');
  const duration = d().querySelector('input[placeholder="工程自动时长"]');
  expect(duration).toBeTruthy();
  // native input setter is needed for controlled React number inputs
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(duration, '60');
    duration.dispatchEvent(new Event('input', { bubbles: true }));
    duration.dispatchEvent(new Event('change', { bubbles: true }));
  });
  await click('运行并记录');
  expect(run).toHaveBeenCalledWith(expect.objectContaining({ schema: 1, revision: 'r1', plan_identity: { graph_hash: '1921270375482094585', plan_hash: '13664334384899622242', id_map_hash: '7406495379731520076' }, tracks: [
    {node: targets[0].node, name: 'old_weights', kind: 'output', mode: 'publication', every: 1},
    {node: 'weights', name: 'values', kind: 'slot', mode: 'block_end', every: 1}
  ] }));
  expect(d().textContent).toContain('15000');
  expect(d().querySelector('a[href="/file/outputs/trace.jsonl"]')).not.toBeNull();
});


test('observation targets use logical BULK descriptors and distinguish audio channels', () => {
  expect(observationSignalText({ signal_type: 'bulk', semantic:'scalar', shape: [], unit:'rpm', channels:1, frames:1, dtype:'f32' })).toBe('标量 · f32 · rpm');
  expect(observationSignalText({ signal_type: 'bulk', semantic:'matrix', shape: [2,3], channels:3, frames:2, dtype:'f32' })).toBe('矩阵 · [2×3] · f32');
  expect(observationSignalText({ signal_type: 'audio', channels:2, frames:24, dtype:'f32' })).toBe('audio · f32 · 2ch × 24 帧');
});

test('live mode selects true eligible publications, starts bounded 60s and excludes legacy slots',async()=>{
 const audio=['dry_observe_rate','mic_observe_rate','spk_observe_rate'].map(node=>({node,kind:'output',name:'out',
  dtype:'f32',signal_type:'audio',channels:1,frames:6,rate:12000,live_supported:true,modes:['publication','block_end']}));
 api.getObservationTargets.mockResolvedValue({revision:'r1',plan_identity:{},targets:[...targets,...audio]});
 const run=jest.fn().mockResolvedValue({mode:'offline_live',observation:{run_id:'recording',tracks:audio,status:'recording'}});
 await act(async()=>root.render(<ObservationDialog project="example" revision="r1" run={run} onClose={jest.fn()}/>));
 await act(async()=>{});await click('实时记录与示波');
 expect(d().querySelectorAll('.observation-selected')).toHaveLength(3);
 await click('实时运行并录波');
 expect(run).toHaveBeenCalledWith(expect.objectContaining({duration_seconds:60,max_bytes:64*1024*1024,
  tracks:audio.map(t=>({node:t.node,name:'out',kind:'output',mode:'publication',every:1}))}),true);
});
test('legacy target catalog cannot start live recording',async()=>{
 const run=jest.fn();
 await act(async()=>root.render(<ObservationDialog project="example" revision="r1" run={run} onClose={jest.fn()}/>));
 await act(async()=>{});await click('实时记录与示波');
 expect(btn('实时运行并录波').disabled).toBe(true);
 expect(d().textContent).toContain('当前宿主未声明支持实时录波');
 expect(run).not.toHaveBeenCalled();
});
