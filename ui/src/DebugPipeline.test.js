import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import DebugPipeline from './DebugPipeline';
import { activeTraceEdge, executionTrace } from './debugExecutionTrace';

const call = (seq, kind, node, rest = {}) => ({ seq, kind, node, tick: 4, ...rest });
const pub = call(2, 'PUBLISH', 'beat', { call_id: 31, emit_id: 101, port: 'out' });
const child = call(3, 'ENTER', 'sample', { call_id: 32, parent_call_id: 31, parent_emit_id: 101,
  parent_publish_seq: 2, inspection: { driver: { kind: 'delivery', port: 'in' } } });
const ret = { ...child, seq: 4, kind: 'RETURN' };
const resume = call(5, 'RESUME', 'beat', { call_id: 31, emit_id: 101 });
const tick = call(6, 'PUBLISH', 'beat', { call_id: 31, emit_id: 102, port: 'tick' });
const child2 = { ...child, seq: 7, call_id: 33, parent_emit_id: 102, parent_publish_seq: 6,
  inspection: { driver: { kind: 'trigger', port: 'tick' } } };
const events = [call(1, 'TICK_BEGIN'), pub, child, ret, resume, tick, child2];
const state = (current, overrides = {}) => ({
  session_id: 'debug', run_id: 1, state: 'PAUSED', paused: true, current, events,
  nodes: [{ id: 'beat', source_path: ['bus', 'beat'] }],
  execution_plan: { execution_order: ['beat', 'sample', 'not-run'] },
  ...overrides,
});

test('限制为真实前缀，保留同一拍重复调用并标明缺口', () => {
  const prior = call(1, 'RETURN', 'old', { tick: 3 });
  const terminal = call(8, 'TICK_END');
  const frame = executionTrace(state(terminal, { events: [prior, child2, pub, resume, tick, child, terminal] }));
  expect(frame.items.map(({ event, gap }) => gap ? 'gap' : event.seq)).toEqual(['gap', 2, 3, 'gap', 5, 6, 7, 8]);
  expect(frame.items.filter(({ active }) => active).map(({ event }) => event.kind)).toEqual(['TICK_END']);
  expect(frame.items.filter(({ event }) => event?.kind === 'ENTER').map(({ event }) => event.call_id)).toEqual([32, 33]);
  expect(executionTrace(state(ret)).items.at(-1).event).toBe(ret);
});

test('只能根据同一父调用和发布标识建立高亮；续调缺失不能猜最近出口', () => {
  expect(activeTraceEdge(events, child)).toEqual({ pub, node: 'sample', inlet: 'in', kind: 'delivery' });
  expect(activeTraceEdge(events, child2)).toEqual({ pub: tick, node: 'sample', inlet: 'tick', kind: 'trigger' });
  expect(activeTraceEdge(events, ret)).toMatchObject({ pub, returning: true });
  expect(activeTraceEdge(events, resume)).toMatchObject({ pub, returning: true });
  expect(activeTraceEdge([pub, child], resume)).toBeNull();
  expect(activeTraceEdge([pub], child2)).toBeNull();
  expect(activeTraceEdge([pub], { ...child, inspection: { driver: { kind: 'legacy', port: 'in' } } })).toBeNull();
});

test('一条实际轨迹，定位与停点独立，静态顺序可切换但不混入实际记录', async () => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  const el = document.createElement('div');
  document.body.appendChild(el);
  const root = createRoot(el);
  const locate = jest.fn(), setFollow = jest.fn(), scrollTo = jest.fn();
  const matchMedia = jest.fn(() => ({ matches: false }));
  const saved = [window.matchMedia, HTMLElement.prototype.scrollTo];
  window.matchMedia = matchMedia;
  HTMLElement.prototype.scrollTo = scrollTo;
  const view = (status, stale = '') => act(async () => root.render(
    <DebugPipeline status={status} stale={stale} locate={locate} canLocate={() => true} follow setFollow={setFollow} />));
  const current = () => el.querySelector('[aria-current="step"]');
  const button = (text) => [...el.querySelectorAll('button')].find((b) => b.textContent === text);
  try {
    await view(state(child));
    expect(el.querySelectorAll('ol')).toHaveLength(1);
    expect(el.querySelector('[aria-label="本拍实际调用轨迹"]')).not.toBeNull();
    expect(current().textContent).toBe('beat.out → sample.in · 带数据');
    expect(current().title).toContain('bus › beat.out');
    expect(el.textContent).not.toContain('not-run');
    expect(scrollTo).toHaveBeenLastCalledWith(expect.objectContaining({ behavior: 'auto' }));
    await act(async () => button('发布 beat.out').click());
    expect(locate).toHaveBeenCalledWith('beat');
    expect(current().textContent).toContain('sample.in');
    await act(async () => el.querySelector('input').click());
    expect(setFollow).toHaveBeenCalledWith(false);
    await view(state(ret));
    expect(current().textContent).toBe('↩ sample → beat');
    expect(scrollTo).toHaveBeenLastCalledWith(expect.objectContaining({ behavior: 'smooth' }));
    matchMedia.mockReturnValue({ matches: true });
    await view(state(child2));
    expect(current().textContent).toBe('beat.tick → sample.tick · 纯触发');
    expect(scrollTo).toHaveBeenLastCalledWith(expect.objectContaining({ behavior: 'auto' }));

    await act(async () => button('看编译顺序').click());
    expect(el.querySelectorAll('ol')).toHaveLength(1);
    expect(el.textContent).toContain('not-run');
    expect(el.textContent).not.toContain('带数据');
    await act(async () => button('看实际调用').click());
    expect(el.textContent).not.toContain('not-run');
    await view(state(child2, { state: 'RUNNING' }));
    expect(current()).toBeNull();
    await view(state(child2), 'offline');
    expect(el.querySelector('ol')).toBeNull();
    expect(el.textContent).toContain('状态待核实');
  } finally {
    await act(async () => root.unmount());
    [window.matchMedia, HTMLElement.prototype.scrollTo] = saved;
    el.remove();
    delete global.IS_REACT_ACT_ENVIRONMENT;
  }
});
