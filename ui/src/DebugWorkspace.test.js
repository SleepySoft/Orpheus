import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import * as api from './api';
import DebugWorkspace from './DebugWorkspace';
import { snapshotStore } from './DebugBlock';
import {
  channelSamples, commandFields, sourceBindings, sourcePick, historyChannel, isHostReplayDemo, mergeTrace,
  stepReason, evidenceForPick, parentPublication, fifoReadout,
} from './audioDebugModel';

jest.mock('./api', () => ({
  debugStatus: jest.fn(), debugOpen: jest.fn(), debugCommand: jest.fn(), debugClose: jest.fn(),
  errorDetail: (error) => error.message,
}));

const closed = { ok: true, state: 'closed', session_id: null };
const publish = { kind: 'PUBLISH', node: 'right__gain', port: 'out', call_id: 4, seq: 2, samples: [0.25, 0.5], channels: 2 };
const paused = {
  ok: true, session_id: 'test-session', run_id: 8, pause_id: 2, state_revision: 5,
  state: 'PAUSED', paused: true, source: 'synthetic', capabilities: { stepping: true, history: true },
  nodes: ['left__gain', 'right__gain'].map((id) => ({ id, component: 'gain', inputs: ['in'], outputs: ['out'] })),
  current: publish, events: [{ seq: 1, kind: 'ENTER' }, publish], capture: { start_frame: 0, end_frame: 64, frozen: true },
};

test('只从后端确认的原图路径定位，双下划线不是分隔符；未知、冲突和错误类型不猜', () => {
  const views = {
    main: { nodes: ['left__ear', 'right'].map((id) => ({ id, data: { component: 'sub:eq' } })) },
    'sub:eq': { nodes: [{ id: 'gain__a', data: { component: 'gain' } }] },
  };
  const path = ['left__ear', 'gain__a'];
  const expected = { id: 'opaque', component: 'gain', source_path: path };
  const edge = { type: 'audio', source: 'gain__a', sourceHandle: 'out' };
  expect(sourcePick(['left__ear'], null, edge)).toEqual({ path, port: 'out' });
  expect(sourcePick(null, { id: 'gain__a' }).path).toBeNull();
  const address = sourceBindings(views, [expected]).byId.get('opaque');
  expect(address.trail).toEqual([{ viewKey: 'main' }, { viewKey: 'sub:eq', nodeId: 'left__ear' }]);
  expect(sourceBindings(views, [{ ...expected, source_path: null }]).byId.size).toBe(0);
  expect(sourceBindings(views, [{ ...expected, component: 'delay' }]).byId.size).toBe(0);
  expect(sourceBindings(views, [expected, { ...expected, id: 'other' }]).byId.size).toBe(0);
  expect(sourceBindings(views, [{ ...expected, source_path: ['left', 'ear', 'gain__a'] }]).byId.size).toBe(0);
});

test('按图推荐宿主模式，节点重名、错误方向或声卡图不误判；拼接通道按接口布局标注', () => {
  const nodes = [
    ['program_clock', 'task_source'], ['vehicle', 'host_audio'], ['audio_in', 'host_audio'],
    ['select_ch0', 'channel_selector'], ['delay_program', 'delay_line'],
  ].map(([id, kind]) => ({ id, component: 'orpheus.builtin.' + kind }));
  expect(isHostReplayDemo(nodes)).toBe(true);
  expect(isHostReplayDemo([{ id: 'audio_in', component: 'orpheus.builtin.device_in' }, ...nodes])).toBe(false);
  expect(isHostReplayDemo(nodes.map((n) => n.id === 'vehicle' ? { ...n, params: { mode: 1 } } : n))).toBe(false);
  expect(isHostReplayDemo(nodes.filter((n) => n.id !== 'program_clock'))).toBe(false);
  const inputs = [{ node: 'audio_in', channel_offset: 2, channels: 30 }, { node: 'vehicle', channel_offset: 0, channels: 2 }];
  expect(historyChannel(inputs, 1)).toBe('声道 2 · vehicle 第 2 路');
  expect(historyChannel(inputs, 2)).toBe('声道 3 · audio_in 第 1 路');
  expect(historyChannel(inputs, 31)).toBe('声道 32 · audio_in 第 30 路');
});

test('同序号不改旧记录，历史有界，空值不替换成零', () => {
  const retained = mergeTrace([], paused);
  const changed = mergeTrace(retained, { ...paused, current: { ...publish, samples: [3] } });
  expect(changed[1].samples).toEqual([0.25, 0.5]);
  expect(channelSamples([1, 2, 3, null], 2, 1)).toEqual([2, null]);
  const more = Array.from({ length: 170 }, (_, i) => ({ ...publish, seq: i + 3 }));
  const recent = mergeTrace(retained, { ...paused, events: more });
  expect(recent).toHaveLength(128);
  expect(recent[127].seq).toBe(172);
  expect(mergeTrace(recent, closed)).toEqual([]);
});

test('命令绑定 session、运行段、暂停代次与服务端状态版本，拍末不越界', () => {
  expect(commandFields(paused, 'step_tick', { session_id: 'bad', op: 'bad' }, 57))
    .toEqual({ session_id: 'test-session', run_id: 8, pause_id: 2, expected_state_revision: 5, op: 'step_tick', command_id: 57 });
  const end = { ...paused, current: { kind: 'TICK_END' } };
  expect(stepReason(end, 'step_into')).toBeTruthy();
  expect(stepReason(end, 'step_delivery')).toBeTruthy();
  expect(stepReason(end, 'step_tick')).toBe('');
  expect(stepReason(end, 'continue')).toBe('');
  expect(stepReason({ ...end, reason: 'GAP' }, 'continue')).toBeTruthy();
  expect(stepReason({ ...end, reason: 'QUEUE_OVERRUN' }, 'continue')).toBeTruthy();
  expect(stepReason({ ...end, reason: 'END' }, 'step_tick')).toBeTruthy();
  expect(stepReason({ ...paused, current: { kind: 'RETURN', call_id: 3 } }, 'step_over')).toBeTruthy();
  expect(stepReason({ ...paused, current: { kind: 'TICK_BEGIN' } }, 'step_into')).toBe('');
  expect(stepReason({ ...paused, paused: false }, 'step_into')).toBeTruthy();
  for (const reason of ['HOST_SUBMIT_FAILED', 'TASK_FAILED', 'HOST_READ_FAILED']) {
    expect(stepReason({ ...paused, reason }, 'continue')).toBeTruthy();
  }
  expect(stepReason({ ...paused, host_replay: { terminal: true } }, 'step_tick')).toBeTruthy();
});

test('选边核对最新发布对应的精确入口；同拍兄弟、过期、未来和上次调用不能补值', () => {
  const source = { ...publish, tick: 0, emit_id: 7 };
  const sibling = { ...source, seq: 3, call_id: 6, emit_id: 8 };
  const child = { seq: 4, tick: 0, node: 's', kind: 'ENTER', parent_call_id: 4,
    parent_emit_id: 7, parent_publish_seq: 2, inspection: { driver: { port: 'in' } } };
  const route = { node: source.node, port: 'out', receiver: child.node, pick: { inlet: 'in' } };
  expect(parentPublication([source, sibling], child)).toBe(source);
  expect(parentPublication([sibling], child)).toBeNull();
  expect(parentPublication([source], { ...child, parent_publish_seq: 1 })).toBeNull();
  expect(evidenceForPick([source, child], child, route).edge).toMatchObject({ publication: source, receiver: child });
  expect(evidenceForPick([source, sibling, child], child, route).edge).toMatchObject({ publication: sibling, receiver: null });
  expect(evidenceForPick([source], { ...child, tick: 1 }, route)).toBeNull();
  expect(evidenceForPick([{ ...source, seq: 5 }], child, { node: source.node })).toBeNull();
  const latest = { ...sibling, kind: 'RETURN' };
  expect(evidenceForPick([source, latest], child, { node: source.node }).event).toBe(latest);
});

test('FIFO 仅以同次调用确认水位和读写；读位置不是当前存帧数', () => {
  const node = { component: 'orpheus.builtin.audio_reblock_fifo' };
  const point = (port, kind, level, head) => ({ kind, rc: 0,
    inspection: { driver: { port }, settings: { capacity_frames: 64 }, state: { head, level } } });
  const enter = point('in', 'ENTER', 0, 0);
  const saved = point('in', 'RETURN', 32, 0);
  expect(fifoReadout(node, enter, saved)).toMatchObject({ transfer: '写入 32 帧', tail: 32, before: 0, level: 32 });
  expect(fifoReadout(node, point('tick', 'ENTER', 32, 0), point('tick', 'PUBLISH', 0, 32)))
    .toMatchObject({ transfer: '读出 32 帧', head: 32, tail: 32, level: 0 });
  expect(fifoReadout(node, enter, { ...saved, rc: -1 }).transfer).toBe('');
  expect(fifoReadout({ component: 'orpheus.builtin.delay_line' }, enter, saved)).toBeNull();
});

describe('独立调试工作台', () => {
  let el, root;
  const render = async (props = {}) => act(async () => {
    root.render(<DebugWorkspace project="Test/Nested" canEdit onClose={() => {}} {...props} />);
  });
  const button = (text) => [...el.querySelectorAll('button')].find((b) => (b.getAttribute('aria-label') || b.textContent) === text);
  const click = (text) => act(async () => button(text).click());
  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    jest.useFakeTimers();
    jest.resetAllMocks();
    api.debugStatus.mockResolvedValue(paused);
    api.debugCommand.mockResolvedValue(paused);
    el = document.createElement('div');
    document.body.appendChild(el);
    root = createRoot(el);
  });
  afterEach(() => {
    act(() => root.unmount());
    el.remove();
    jest.useRealTimers();
  });

  test('原输入直接准备；只有确认后才发送设备启动命令', async () => {
    api.debugStatus.mockResolvedValue({ ...closed, input_options: {
      device: { max_capture_seconds: 5 }, synthetic: { max_capture_seconds: 5 },
    } });
    const ready = { ...paused, source: 'device', state: 'READY_PAUSED', paused: false };
    api.debugOpen.mockResolvedValue(ready);
    api.debugCommand.mockResolvedValue({ ...ready, state: 'RUNNING' });
    await render();
    expect(el.querySelector('select')).toBeNull();
    expect(button('调试原输入').disabled).toBe(false);
    expect(button('建立合成调试会话').closest('details').open).toBe(false);
    expect(api.debugOpen).not.toHaveBeenCalled();
    await click('调试原输入');
    expect(api.debugOpen).toHaveBeenCalledWith('Test/Nested', { source: 'device', capture_seconds: 5 });
    const confirm = jest.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
    try {
      await click('启动设备调试');
      expect(api.debugCommand).not.toHaveBeenCalled();
      await click('启动设备调试');
      expect(api.debugCommand).toHaveBeenCalledWith('Test/Nested', expect.objectContaining({ op: 'start' }));
    } finally { confirm.mockRestore(); }
  });

  test('不支持原输入时显示禁用原因；双路演示是独立入口，段末仍可看波形', async () => {
    api.debugStatus.mockResolvedValue({ ...closed, input_options: {
      device: { reason: '当前任务时钟入口没有原输入调试适配器' },
      host_replay: { max_capture_seconds: 10 },
    } });
    const ready = {
      ...paused, source: 'host_replay', paused: false, state: 'READY_PAUSED',
      capabilities: { ...paused.capabilities, return_live: false, replay: true },
      nodes: [{ id: 'select_ch0', inputs: ['a'], outputs: ['out'] }],
      host_replay: { task_id: 'default', inputs: [{ node: 'vehicle', channels: 2 }, { node: 'audio_in', channels: 30 }] },
      capture: { start_frame: 0, end_frame: 48000, frozen: true, sealed: true }, block_size: 32,
      next_source_frame: 0, current: null, events: [],
    };
    api.debugOpen.mockResolvedValue(ready);
    await render({ hostDemo: true });
    expect(button('调试原输入').disabled).toBe(true);
    expect(el.querySelector('#debug-input-device').textContent).toContain('没有原输入调试适配器');
    expect(button('建立双路合成演示').closest('details').open).toBe(false);
    await click('调试原输入');
    expect(api.debugOpen).not.toHaveBeenCalled();
    await act(async () => el.querySelector('summary').click());
    await click('建立双路合成演示');
    expect(api.debugOpen).toHaveBeenCalledWith('Test/Nested', { source: 'host_replay', capture_seconds: 1 });
    expect(api.debugCommand).not.toHaveBeenCalled();
    expect(el.textContent).toContain('待提交 1500 个完整块');
    expect(button('回到现场')).toBeUndefined();
    api.debugCommand.mockResolvedValue({ ...ready, paused: true, state: 'PAUSED', reason: 'END', next_source_frame: 48000 });
    await click('启动宿主调试');
    expect(el.textContent).toContain('合成记录已读完');
    expect(button('逐拍').disabled).toBe(true);
    expect(button('继续调试').disabled).toBe(true);
    expect(button('读取录波').disabled).toBe(false);
    expect(el.textContent).not.toContain('回到现场');
  });

  test('历史查看不推进，不把旧轮询覆盖到新停点，失去租约隐藏记录', async () => {
    await render({ target: { node: 'right__gain', port: 'out' } });
    await click('设置断点');
    expect(api.debugCommand).toHaveBeenCalledWith('Test/Nested', expect.objectContaining({
      node: 'right__gain', port: 'out', op: 'breakpoint', kind: 'PUBLISH',
    }));
    await click('上一事件');
    expect(button('逐拍').disabled).toBe(true);
    expect(api.debugCommand).toHaveBeenCalledTimes(1);
    await click('回到执行点');
    let resolve;
    api.debugStatus.mockReturnValueOnce(new Promise((done) => { resolve = done; }));
    await click('刷新状态');
    api.debugCommand.mockResolvedValue({ ...paused, pause_id: 3, current: { kind: 'TICK_END', seq: 3 } });
    await click('逐拍');
    await act(async () => resolve(paused));
    expect(el.textContent).toContain('停点 3');
    expect(button('下一次发布').disabled).toBe(true);
    await render({ canEdit: false });
    expect(el.textContent).not.toContain('right__gain');
    expect(el.textContent).toContain('编辑权已失效');
  });

  test('原图只在已保存版本吻合时跟随真停点，历史独立，磁盘变化或失去租约立即撤去标记', async () => {
    const graph = {
      revision: '"A"', views: { main: { nodes: ['left__gain', 'right__gain'].map((id) =>
        ({ id, data: { component: 'gain' } })) } },
      pathKnown: true, publish: jest.fn(), locate: jest.fn(), quick: { current: null },
    };
    const state = { ...paused, project_revision: '"A"', nodes: paused.nodes.map((n) => ({ ...n, source_path: [n.id] })),
      events: [{ seq: 1, node: 'left__gain', kind: 'ENTER' }, publish] };
    api.debugStatus.mockResolvedValue(state);
    const last = () => graph.publish.mock.calls.at(-1)?.[0];
    await render({ graph });
    expect(last().stop.path).toEqual(['right__gain']);
    expect(graph.locate).toHaveBeenCalledTimes(1);
    await click('刷新状态');
    expect(graph.locate).toHaveBeenCalledTimes(1);
    await click('上一事件');
    expect(last().history.path).toEqual(['left__gain']);
    expect(last().stop.path).toEqual(['right__gain']);
    expect(graph.locate).toHaveBeenCalledTimes(1);
    await render({ graph: { ...graph, changed: true } });
    expect(last()).toBeNull();
    expect(el.textContent).toContain('保存版本不一致');
    expect(button('设置断点').disabled).toBe(true);
    await render({ graph: { ...graph, revision: 'A' } });
    expect(last()).toBeNull();
    await render({ graph, canEdit: false });
    expect(last()).toBeNull();
  });

  test('回看时可改后续入口断点，但不推进。只认 ACK，不把同一实例的发布断点当入口', async () => {
    const graph = { revision: 'A', pathKnown: true, views: { main: {
      nodes: paused.nodes.map((n) => ({ id: n.id, data: { component: 'gain' } })),
    } }, publish: jest.fn(), locate: jest.fn(), quick: { current: null } };
    const wire = { ...paused, capabilities: { ...paused.capabilities, next_call: true }, project_revision: 'A',
      nodes: paused.nodes.map((n) => ({ ...n, source_path: [n.id] })), events: [
        { seq: 1, node: 'left__gain', kind: 'ENTER', tick: 0 }, { ...publish, tick: 0 },
      ], breakpoint: { node: 'left__gain', kind: 'PUBLISH', port: 'out' } };
    const marker = () => graph.publish.mock.calls.at(-1)[0];
    api.debugStatus.mockResolvedValue(wire);
    await render({ graph });
    await click('上一事件');
    expect(marker().history.id).toBe('left__gain');
    expect(marker().stop.id).toBe('right__gain');
    expect(marker().disabled).toBe(false);
    expect(button('到下一节点')).toBeUndefined();
    let ack;
    api.debugCommand.mockReturnValueOnce(new Promise((done) => { ack = done; }));
    await act(async () => { graph.quick.current('left__gain'); graph.quick.current('left__gain'); });
    expect(api.debugCommand).toHaveBeenCalledTimes(1);
    expect(api.debugCommand).toHaveBeenCalledWith('Test/Nested', expect.objectContaining({
      op: 'breakpoint', node: 'left__gain', kind: 'ENTER', port: '', run_id: 8, pause_id: 2,
    }));
    expect(marker().breakpoint.kind).toBe('PUBLISH');
    expect(marker().disabled).toBe(true);
    await act(async () => ack({ ...wire, breakpoint: { node: 'left__gain', kind: 'ENTER', port: '' } }));
    expect(marker().breakpoint.kind).toBe('ENTER');
    expect(marker().history.id).toBe('left__gain');
    expect(button('到下一节点')).toBeUndefined();
    await click('收起调试');
    api.debugCommand.mockRejectedValueOnce(new Error('拒绝清除'));
    await act(async () => graph.quick.current('left__gain'));
    expect(api.debugCommand).toHaveBeenLastCalledWith('Test/Nested', expect.objectContaining({
      op: 'breakpoint', node: '', kind: '', port: '', pause_id: 2,
    }));
    expect(el.querySelector('.dbg-mini').textContent).toContain('指令失败');
    expect(marker()).toBeNull();
    expect(button('停止调试').disabled).toBe(false);
    await render({ graph, canEdit: false });
    expect(el.querySelector('.dbg-mini').textContent).toContain('编辑权已失效');
    expect(el.querySelector('[role="toolbar"]')).toBeNull();
  });

  test('浮动条收起侧栏后仍能用；设备返回仍需确认，拒绝后不下发', async () => {
    const device = { ...paused, source: 'device', muted: true, mute_confirmed: true,
      capabilities: { ...paused.capabilities, next_call: true, return_live: true } };
    api.debugStatus.mockResolvedValue(device);
    const confirm = jest.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
    try {
      await render();
      await click('收起调试');
      const tools = el.querySelector('[role="toolbar"]');
      expect(tools.closest('[hidden]')).toBeNull();
      const all = [...tools.querySelectorAll('button')];
      expect(all.length).toBeLessThanOrEqual(6);
      all.forEach((b) => {
        expect(b.querySelector('svg')).not.toBeNull();
        expect(b.title).toContain(b.getAttribute('aria-label'));
      });
      await click('回到现场');
      expect(confirm).toHaveBeenCalledTimes(1);
      expect(api.debugCommand).not.toHaveBeenCalled();
      await click('回到现场');
      expect(api.debugCommand).toHaveBeenCalledWith('Test/Nested', expect.objectContaining({
        op: 'return_live', run_id: 8, pause_id: 2,
      }));
    } finally { confirm.mockRestore(); }
  });

  test('先完成并发读，只同步同一停点的版本；其他停点禁止补发，读失败仍能停止', async () => {
    await render();
    let resolve;
    api.debugStatus.mockReturnValueOnce(new Promise((done) => { resolve = done; }));
    await click('刷新状态');
    await click('逐拍');
    expect(api.debugCommand).not.toHaveBeenCalled();
    await act(async () => resolve({ ...paused, state_revision: 6, watch_generation: 8 }));
    expect(api.debugCommand).toHaveBeenCalledWith('Test/Nested', expect.objectContaining({
      op: 'step_tick', expected_state_revision: 6, pause_id: 2, run_id: 8,
    }));
    api.debugStatus.mockReturnValueOnce(new Promise((done) => { resolve = done; }));
    await click('刷新状态');
    await click('继续调试');
    await act(async () => resolve({ ...paused, state_revision: 7, pause_id: 3 }));
    expect(api.debugCommand).toHaveBeenCalledTimes(1);
    expect(el.textContent).toContain('本次操作未发送');
    api.debugStatus.mockRejectedValueOnce(new Error('读取超时'));
    await click('刷新状态');
    expect(button('逐拍').disabled).toBe(true);
    await click('停止调试');
    expect(api.debugCommand).toHaveBeenLastCalledWith('Test/Nested', expect.objectContaining({ op: 'stop' }));
  });

  test('按调用和查看时刻归组；入口不显示将来的发布，返回码不是音频，允许多次发布', async () => {
    const base = { node: 'right__gain', tick: 4, frame_index: 128, call_id: 5 };
    const port = (x) => ({ status: 'captured', port: 'out', channels: 1, samples: [x], valid_frames: 1, frame_index: 128 });
    const entry = { ...base, kind: 'ENTER', seq: 101, inspection: {
      inputs: [{ ...port(-0.75), port: 'in' }], state: { cursor: 0 }, published_count: 0,
    } };
    const output = (seq, value) => ({ ...base, kind: 'PUBLISH', seq, emit_id: seq - 100, inspection: {
      outputs: [port(value)], state: { cursor: seq - 100 }, settings: { gain_db: -6 }, published_count: seq - 100,
    } });
    const done = { ...base, seq: 104, kind: 'RETURN', raw_rc: 0, rc: 0, inspection: {
      state: { cursor: 2 }, state_reason: 'captured', published_count: 2,
    } };
    const events = [output(98, 99), { ...entry, seq: 99, tick: 3 }, { ...entry, seq: 100, call_id: 4 },
      entry, output(102, 0.25), output(103, 0.5), done];
    events[0].node = 'left__gain';
    const data = { ...paused, events, current: done,
      nodes: [{ ...paused.nodes[1], config: [{ name: 'volume', value: -10 }], state_info: { cursor: { label: '写指针' } } }] };
    api.debugStatus.mockResolvedValue(data);
    await render();
    const block = (name) => el.querySelector('[aria-label="' + name + '"]').textContent;
    expect(block('调用输入')).toContain('-0.75');
    expect(block('本次输出')).toContain('帧 128 · 0.5');
    expect(block('内部状态')).toContain('0 → 2');
    expect(block('内部状态')).toContain('写指针');
    expect(block('内部状态')).toContain('volume');
    const select = el.querySelector('[aria-label="切换发布"]');
    expect(select.options).toHaveLength(2);
    act(() => { select.value = '102'; select.dispatchEvent(new Event('change', { bubbles: true })); });
    expect(block('本次输出')).toContain('帧 128 · 0.25');
    await click('上一事件');
    await click('上一事件');
    expect(block('本次输出')).toContain('帧 128 · 0.25');
    expect(block('内部状态')).toContain('设置槽读回');
    expect(el.querySelector('[aria-label="切换发布"]')).toBeNull();
    const [selected] = events[4].inspection.outputs;
    selected.samples[0] = 0.95;
    entry.inspection.inputs[0].samples[0] = 0.2;
    api.debugStatus.mockResolvedValue({ ...data, current: { kind: 'TICK_END', seq: 580 },
      events: Array.from({ length: 128 }, (_, i) => ({ kind: 'TICK_BEGIN', seq: 440 + i })) });
    await click('刷新状态');
    expect(block('调用输入')).toContain('-0.75');
    expect(block('本次输出')).toContain('帧 128 · 0.25');
    await click('回到执行点');
    expect(el.querySelector('[aria-label="本次输出"]')).toBeNull();
  });

  test('只按确证记录说明空白、无发布、未观察、预算截断和旧宿主槽位', async () => {
    const base = { node: 'right__gain', tick: 5, call_id: 8 };
    const events = [
      { ...base, kind: 'ENTER', seq: 1, inspection: { published_count: 0, inputs: [
        { port: 'tick', source: 'trigger', status: 'no_payload' }, { port: 'in', status: 'not_watched' },
      ] } },
      { ...base, kind: 'RETURN', seq: 2, inspection: { published_count: 0, state_reason: 'not_watched' } },
      { ...base, kind: 'RETURN', seq: 6, call_id: 9, inspection: { published_count: 1 } },
      { ...base, kind: 'PUBLISH', seq: 7, call_id: 10, inspection: {
        outputs: [{ port: 'out', status: 'budget' }], state_reason: 'no_readable_state',
      } },
      { ...base, kind: 'PUBLISH', seq: 8, call_id: 11, values: { gain: 0.5 } },
    ];
    api.debugStatus.mockResolvedValue({ ...paused, current: events.at(-1), events });
    await render();
    const point = () => el.querySelector('[aria-label="调试快照"]').textContent;
    expect(point()).toContain('旧版注册槽读值');
    expect(point()).toContain('已发布，未记录输出负载');
    await click('上一事件');
    expect(point()).toContain('超过本次快照容量');
    expect(point()).toContain('没有开放可读的状态');
    await click('上一事件');
    expect(point()).toContain('入口不在保留记录中');
    expect(point()).toContain('发布记录已缺失');
    await click('上一事件');
    expect(point()).toContain('本次调用已返回，没有发布');
    expect(point()).toContain('未观察此口');
    expect(point()).toContain('不含样本');
    await click('上一事件');
    expect(point()).toContain('尚未发布');
    expect(el.querySelector('[aria-label="事件样本游标"]')).toBeNull();
  });

  test('标量 control 不画波形；合法零帧与触发分开，不当作静音', async () => {
    const set = (type, seq, output) => {
      const current = { ...publish, seq, inspection: { outputs: [{ port: 'out', status: 'captured',
        format: 'f32', channels: 1, ...output }] } };
      const node = { ...paused.nodes[1], signatures: { out: { type } } };
      api.debugStatus.mockResolvedValue({ ...paused, nodes: [node], current, events: [current] });
    };
    set('control', 2, { valid_frames: 1, samples: [0.125] });
    await render();
    const output = () => el.querySelector('[aria-label="本次输出"]');
    expect(output().textContent).toContain('标量：0.125');
    expect(output().querySelector('svg')).toBeNull();
    set('audio', 3, { snapshot_status: 'empty', valid_frames: 0, samples: [] });
    await click('刷新状态');
    expect(output().textContent).toContain('本次交付 0 个有效帧');
    expect(output().textContent).not.toContain('静音');
    expect(output().querySelector('svg')).toBeNull();
    set('trigger', 4, { snapshot_status: 'no_payload', status: 'no_payload' });
    await click('刷新状态');
    expect(output().textContent).toContain('不含样本');
    expect(output().textContent).not.toContain('0 个有效帧');
    set('audio', 5, { valid_frames: 2, samples: [0, 0.25] });
    await click('刷新状态');
    expect(output().textContent).toContain('±1');
    set('audio', 6, { valid_frames: 2, samples: [0, 1.5] });
    await click('刷新状态');
    expect(output().textContent).toContain('已扩至 ±1.5');
  });

  test('能力显式开启跟块单步；旧宿主不把其他单步冒充下一节点', async () => {
    const active = { ...paused, capabilities: { ...paused.capabilities, next_call: true } };
    expect(stepReason(paused, 'next_call')).toBeTruthy();
    expect(stepReason(active, 'next_call')).toBe('');
    expect(stepReason({ ...active, current: { seq: 4, kind: 'TICK_END' } }, 'next_call')).toBeTruthy();
    api.debugStatus.mockResolvedValue(active);
    api.debugCommand.mockResolvedValue(active);
    await render();
    expect(button('越过')).toBeUndefined();
    expect(el.querySelector('.dbg-follow').textContent).toContain('观察范围与断点设置');
    expect(el.querySelector('.dbg-follow').textContent).toContain('源输入录波');
    await click('下一次发布');
    expect(api.debugCommand).toHaveBeenLastCalledWith('Test/Nested', expect.objectContaining({ op: 'step_delivery' }));
    await click('到下一节点');
    expect(api.debugCommand).toHaveBeenCalledWith('Test/Nested', expect.objectContaining({
      op: 'next_call', session_id: 'test-session', run_id: 8, pause_id: 2, expected_state_revision: 5,
    }));
    const toolbar = el.querySelector('[role="toolbar"]');
    const common = ['到下一节点', '下一次发布', '继续调试', '停止调试'];
    const glyphs = () => common.map((name) => button(name).querySelector('path').getAttribute('d'));
    const before = glyphs();
    expect(button('高级调试').getAttribute('aria-expanded')).toBe('false');
    await click('高级调试');
    expect(glyphs()).toEqual(before);
    expect(button('跟块单步').getAttribute('aria-expanded')).toBe('true');
    expect(button('越过')).toBeDefined();
    for (const control of toolbar.querySelectorAll('button')) {
      expect(control.textContent).toBe('');
      expect(control.title).toContain(control.getAttribute('aria-label'));
    }
  });

  test('默认界面点连线自动展开，分开显示本次发布与实收，回看不推进', async () => {
    const port = (id, value) => ({ status: 'captured', port: id, samples: [value], channels: 1, valid_frames: 1 });
    const source = { ...publish, tick: 0, emit_id: 7, inspection: { outputs: [port('out', 0.25)] } };
    const receiver = { seq: 4, tick: 0, node: 'left__gain', kind: 'ENTER', parent_call_id: 4,
      parent_emit_id: 7, parent_publish_seq: 2, inspection: { driver: { port: 'in' }, inputs: [port('in', 0.5)] } };
    const nodes = paused.nodes.map((n) => ({ ...n, source_path: [n.id] }));
    const state = { ...paused, capabilities: { ...paused.capabilities, next_call: true }, project_revision: 'A',
      nodes, events: [source, receiver], current: receiver };
    const graph = { revision: 'A', pathKnown: true, views: { main: {
      nodes: nodes.map((n) => ({ id: n.id, data: { component: n.component } })),
    } }, locate: jest.fn() };
    const edge = { type: 'audio', source: source.node, sourceHandle: 'out', target: receiver.node, targetHandle: 'in' };
    api.debugStatus.mockResolvedValue(state);
    await render({ graph });
    await click('收起调试');
    await render({ graph: { ...graph, pick: sourcePick([], null, edge) } });
    expect(el.querySelector('.dbg-compact')).toBeNull();
    const proof = (name) => el.querySelector('[aria-label="' + name + '"]').textContent;
    expect(proof('源端发布')).toContain('0.25');
    expect(proof('下游实收')).toContain('0.5');
    expect(button('到下一节点')).toBeUndefined();
    await click('回到执行点');
    expect(el.querySelector('[aria-label="下游实收"]')).toBeNull();
    expect(button('到下一节点')).toBeDefined();
    expect(api.debugCommand).not.toHaveBeenCalled();
  });

  test('整块读取复用同一份证据；过期、跨段、错口、残块不得替换原前缀或工作台状态', async () => {
    const key = JSON.stringify([44, 2, 'right__gain', 'out', 'output', 2, 2, 'f32']);
    const block = { status: 'ok', run_id: 8, snapshot_id: 44, seq: 2, node: 'right__gain', port: 'out',
      direction: 'output', kind: 'PUBLISH', channels: 2, stride: 2, valid_frames: 2, format: 'f32',
      samples: [0.25, 0.5, 0.75, 1], non_finite: 0 };
    const reply = { ok: true, session_id: 'test-session', run_id: 8, snapshot: block };
    const store = () => snapshotStore('Test/Nested', 'test-session', 8);
    api.debugCommand.mockResolvedValue(reply);
    const read = store();
    expect(read(key)).toBe(read(key));
    expect(await read(key)).toEqual({ block });
    expect(api.debugCommand).toHaveBeenCalledTimes(1);
    expect(api.debugCommand).toHaveBeenCalledWith('Test/Nested', {
      op: 'snapshot', session_id: 'test-session', run_id: 8, snapshot_id: 44, seq: 2, node: 'right__gain',
      port: 'out', direction: 'output',
    });
    api.debugCommand.mockResolvedValueOnce({ ...reply, snapshot: { status: 'expired', run_id: 8, snapshot_id: 44 } });
    expect(await store()(key)).toEqual({ error: '整块快照已过期' });
    for (const patch of [{ run_id: 9 }, { seq: 3 }, { direction: 'input' }, { samples: [1, 2] }]) {
      api.debugCommand.mockResolvedValueOnce({ ...reply, snapshot: { ...block, ...patch } });
      expect(await store()(key)).toMatchObject({ retry: true, error: expect.any(String) });
    }
  });

  test('历史按代次读取，录段未锚定时不能提前读取', async () => {
    const state = {
      ...paused, previous_capture: { ...paused.capture, run_id: 7 },
      capture: { ...paused.capture, frozen: false },
    };
    api.debugStatus.mockResolvedValue(state);
    api.debugCommand.mockResolvedValue({
      ...state, history: { run_id: 7, start_frame: 0, channels: 2, samples: [0.5, 1] },
    });
    await render();
    expect(button('读取录波').disabled).toBe(true);
    const select = el.querySelector('[aria-label="输入录波"] select');
    const change = (value) => act(() => { select.value = value; select.dispatchEvent(new Event('change', { bubbles: true })); });
    change('previous');
    await click('读取录波');
    expect(api.debugCommand).toHaveBeenCalledWith('Test/Nested', expect.objectContaining({
      op: 'history', run_id: 8, capture_run_id: 7, start_frame: 0, count: 64,
    }));
    expect(el.textContent).toContain('帧 0 · 0.5');
    change('current');
    expect(el.textContent).not.toContain('帧 0 · 0.5');
  });

  test('静音请求与回调确认分开显示，重复点击单步仅发一次', async () => {
    const device = { ...paused, source: 'device', muted: true, mute_confirmed: false };
    api.debugStatus.mockResolvedValue(device);
    await render();
    expect(el.textContent).toContain('静音待确认');
    let resolve;
    api.debugCommand.mockReturnValueOnce(new Promise((done) => { resolve = done; }));
    act(() => { button('逐拍').click(); button('逐拍').click(); });
    expect(api.debugCommand).toHaveBeenCalledTimes(1);
    await act(async () => resolve({ ...device, mute_confirmed: true }));
    expect(el.textContent).toContain('回调已送静音');
  });
});
