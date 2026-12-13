import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import * as api from './api';
import DebugWorkspace from './DebugWorkspace';
import { channelSamples, commandFields, sourceBindings, sourcePick, historyChannel, isHostReplayDemo, mergeTrace, stepReason } from './audioDebugModel';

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

describe('独立调试工作台', () => {
  let el, root;
  const render = async (props = {}) => act(async () => {
    root.render(<DebugWorkspace project="Test/Nested" canEdit onClose={() => {}} {...props} />);
  });
  const button = (text) => [...el.querySelectorAll('button')].find((b) => b.textContent === text);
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

  test('默认合成；设备必须显式选择和授权；运行失败不降级为普通播放', async () => {
    api.debugStatus.mockResolvedValue(closed);
    api.debugOpen.mockRejectedValue(new Error('不支持该图'));
    await render();
    expect(button('建立合成调试会话')).toBeDefined();
    const source = el.querySelector('select');
    act(() => { source.value = 'device'; source.dispatchEvent(new Event('change', { bubbles: true })); });
    expect(button('建立设备调试会话').disabled).toBe(true);
    expect(api.debugOpen).not.toHaveBeenCalled();
    act(() => el.querySelector('[type=checkbox]').click());
    await click('建立设备调试会话');
    expect(api.debugOpen).toHaveBeenCalledWith('Test/Nested', { source: 'device', capture_seconds: 10 });
    expect(el.textContent).toContain('不支持该图');
    expect(api.debugCommand).not.toHaveBeenCalled();
  });

  test('双路演示仅推荐，不自动启动；真实段末保留波形读取，不能单步或回到现场', async () => {
    api.debugStatus.mockResolvedValue(closed);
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
    expect(el.querySelector('select').value).toBe('host_replay');
    expect(api.debugOpen).not.toHaveBeenCalled();
    await click('建立宿主调试会话');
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
    expect(button('下一交付').disabled).toBe(true);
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
    await render({ graph: { ...graph, changed: true } });
    expect(last()).toBeNull();
    expect(el.textContent).toContain('保存版本不一致');
    expect(button('设置断点').disabled).toBe(true);
    await render({ graph: { ...graph, revision: 'A' } });
    expect(last()).toBeNull();
    await render({ graph, canEdit: false });
    expect(last()).toBeNull();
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
