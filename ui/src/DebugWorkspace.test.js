import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import * as api from './api';
import DebugWorkspace from './DebugWorkspace';
import { channelSamples, commandFields, debugTarget, mergeTrace, stepReason } from './audioDebugModel';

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

test('从实际进入路径选中复用实例；定义不是一个运行实例', () => {
  const path = [{ viewKey: 'main' }, { viewKey: 'sub:eq', nodeId: 'right' }];
  const edge = { type: 'audio', source: 'gain', sourceHandle: 'out' };
  expect(debugTarget('sub:eq', path, null, edge)).toEqual({ node: 'right__gain', port: 'out' });
  expect(debugTarget('sub:eq', [], { id: 'gain' })).toBeNull();
  expect(debugTarget('main', [], { id: 'top' })).toEqual({ node: 'top', port: '' });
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
    const proto = Object.getPrototypeOf(document.createElement('dialog'));
    proto.showModal = function open() { this.setAttribute('open', ''); };
    proto.close = function close() { this.removeAttribute('open'); };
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
