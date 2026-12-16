import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import * as api from './api';
import { snapshotStore } from './DebugBlock';
import { nodeWaveforms, sampleDbfs } from './DebugWaveforms';
import DebugWorkspace from './DebugWorkspace';
import { commandFields, mergeTrace, sourceBindings, sourcePick, stepReason, stopPhase } from './audioDebugModel';

jest.mock('./api', () => ({
  debugStatus: jest.fn(), debugOpen: jest.fn(), debugCommand: jest.fn(), debugClose: jest.fn(),
  // 打开调试走后台任务（startProjectJob + getJob 轮询）；实现在 beforeEach 里挂，
  // 并委托给 debugOpen，以便既有断言仍校验打开调试收到的字段。
  startProjectJob: jest.fn(), getJob: jest.fn(),
  errorDetail: (error) => error.message,
}));

const audio = { type: 'audio' };
const gain = { id: 'gain', source_path: ['gain'], component: 'gain', inputs: ['in', 'b', 'base', 'tick'], outputs: ['out'],
  signatures: { out: audio, in: audio, b: audio, base: audio, tick: { type: 'trigger' } } };
const src = { ...gain, id: 'src', source_path: ['src'], inputs: [] };
const nodes = [src, gain];
const links = [{ source: 'src', outlet: 'out', target: 'gain', inlet: 'in' }];
const publication = (node, seq, samples, tick = 2) => ({
  node, kind: 'PUBLISH', port: 'out', tick, seq, emit_id: seq, call_id: seq,
  inspection: { outputs: [{ port: 'out', format: 'f32', status: 'captured', channels: 4, valid_frames: 2, samples }] },
});
const upstream = publication('src', 1, [0.125, 0.25, 0.5, 0.75, 0, 0.5, 0.25, 0.25]);
const entry = { node: 'gain', kind: 'ENTER', tick: 2, seq: 2, parent_emit_id: 1, parent_call_id: 1, parent_publish_seq: 1,
  inspection: { driver: { port: 'in' } } };
const output = publication('gain', 3, [-0.5, -0.75, 0.125, 0.25, 0, 0, 0, 0]);
const closed = { ok: true, session_id: null, state: 'closed' };
const paused = { ok: true, session_id: 'test-session', project_revision: 'A', run_id: 8, pause_id: 2, state_revision: 5,
  state: 'PAUSED', paused: true, source: 'synthetic', capabilities: {
    stepping: true, next_call: true, next_audio: true, next_audio_across_ticks: true, snapshot: true,
  },
  nodes, audio_links: links, current: output, events: [upstream, entry, output] };
const graph = { revision: 'A', views: { main: { nodes: nodes.map((n) => ({ id: n.id, data: { component: n.component } })) } },
  pick: sourcePick([], { id: 'gain' }), publish: jest.fn(), locate: jest.fn(), quick: { current: null } };

test('以精确父发布画输入，不借用同拍较新的发布、以前的拍或错误实例', () => {
  const newer = publication('src', 4, [1]);
  const read = (events, stop = newer, routes = links) => nodeWaveforms(gain, routes, events, stop);
  expect(read([upstream, entry, output, newer]).inputs[0].event).toBe(upstream);
  expect(read([upstream, entry, output, newer]).outputs[0].event).toBe(output);
  expect(read([entry, output, newer]).inputs[0].event).toBeUndefined();
  expect(read([upstream, entry, output], { ...newer, tick: 3 }).outputs[0].event).toBeUndefined();
  expect(read([upstream, output], entry).outputs[0].event).toBeUndefined();
  expect(read([upstream, output]).inputs[0].event).toBe(upstream);
  expect(read([upstream, entry], entry, [{ ...links[0], source: 'other' }]).inputs[0].event).toBeUndefined();
  expect(read([upstream, entry]).inputs).toHaveLength(1);
});

test('通过已核对的复合实例路径匹配，重复挂载不能共用不同实例的波形', () => {
  const views = { main: { nodes: ['left', 'right'].map((id) => ({ id, data: { component: 'sub:box' } })) },
    'sub:box': { nodes: [{ id: 'gain', data: { component: 'gain' } }] } };
  const mapped = sourceBindings(views, ['left', 'right'].map((id) => ({ ...gain, id, source_path: [id, 'gain'] })));
  expect(mapped.byPath.get(JSON.stringify(sourcePick(['right'], gain).path)).id).toBe('right');
  expect(mapped.byPath.get(JSON.stringify(sourcePick(null, gain).path))).toBeUndefined();
});

test('轮询不会覆盖旧记录，推进命令仍绑定停点', () => {
  const retained = mergeTrace([], paused);
  expect(mergeTrace(retained, { ...paused, current: { ...output, port: 'future' } }).at(-1).port).toBe('out');
  expect(commandFields(paused, 'next_call', { run_id: -1 }, 4)).toMatchObject({
    op: 'next_call', run_id: 8, pause_id: 2, expected_state_revision: 5, command_id: 4,
  });
  expect(stepReason(paused, 'next_call')).toBe('');
  expect(stepReason({ ...paused, reason: 'GAP' }, 'step_tick')).not.toBe('');
});

test('停点区分真实的输出端口、纯触发和空块', () => {
  expect(stopPhase({ kind: 'PUBLISH', port: 'left', valid_frames: 32 }, '', 'audio')).toBe('输出 left');
  expect(stopPhase({ kind: 'PUBLISH', port: 'right', valid_frames: 32 }, '', 'audio')).toBe('输出 right');
  expect(stopPhase({ kind: 'PUBLISH', port: 'tick', valid_frames: 0 }, '', 'trigger')).toBe('触发 tick');
  expect(stopPhase({ kind: 'PUBLISH', port: 'left', valid_frames: 0 }, '', 'audio')).toBe('空块 left');
});

test('dBFS 用满幅归一化，保留过幅，静音绘在下限而无效样本不补零', () => {
  expect(sampleDbfs(-0.5, 'f32')).toBeCloseTo(-6.0206, 4);
  expect(sampleDbfs(2, 'f32')).toBeCloseTo(6.0206, 4);
  expect(sampleDbfs(-(2 ** 31), 'i32')).toBe(0);
  expect(sampleDbfs(2 ** 30, 'i32')).toBeCloseTo(-6.0206, 4);
  expect(sampleDbfs(0, 'f32')).toBe(-120);
  expect(sampleDbfs(null, 'f32')).toBeNaN();
});

describe('波形工作台', () => {
  let el, root;
  const render = (props = {}) => act(async () => root.render(
    <DebugWorkspace project="Test/Nested" canEdit graph={graph} onClose={() => {}} {...props} />));
  const button = (text) => [...el.querySelectorAll('button')].find((b) => (b.getAttribute('aria-label') || b.textContent) === text);
  const click = (text) => act(async () => button(text).click());
  const pickSource = () => render({ graph: { ...graph, pick: {
    ...sourcePick([], src), stopKey: graph.publish.mock.lastCall[0].stopKey,
  } } });
  const region = (name) => el.querySelector(`section[aria-label="${name}"]`);
  const stop = () => el.querySelector('[aria-label="当前停点"]').textContent;
  const wave = (name) => [...region(name).querySelectorAll('svg .dbg-signal')].map((path) => path.getAttribute('d'));
  let openPromise = null;
  beforeEach(() => {
    global.IS_REACT_ACT_ENVIRONMENT = true;
    jest.useFakeTimers();
    jest.resetAllMocks();
    api.debugStatus.mockResolvedValue(paused);
    api.debugCommand.mockResolvedValue(paused);
    // 打开调试的 job 桩：任务立即完成，结果即 debugOpen 的返回值。
    api.startProjectJob.mockImplementation((name, _operation, fields = {}) => {
      openPromise = api.debugOpen(name, fields);
      return openPromise.then(() => ({ job_id: 'job-test', title: '打开调试' }));
    });
    api.getJob.mockImplementation(async () => ({ id: 'job-test', state: 'done', steps: [],
      progress: null, error: null, result: await openPromise }));
    el = document.createElement('div');
    document.body.appendChild(el);
    root = createRoot(el);
  });
  afterEach(() => {
    act(() => root.unmount());
    el.remove();
    jest.useRealTimers();
  });

  test('默认两路、展开全部；输入输出各用自己的交错样本，选点不锁单步', async () => {
    await render();
    const [tab, parameters] = el.querySelectorAll('[role="tab"]');
    expect(parameters.textContent).toBe('参数');
    expect(tab.textContent).toBe('波形');
    expect(tab.getAttribute('aria-selected')).toBe('true');
    const panel = document.getElementById(tab.getAttribute('aria-controls'));
    expect(panel.getAttribute('aria-labelledby')).toBe(tab.id);
    expect(panel.contains(region('输入')) && panel.contains(region('输出'))).toBe(true);
    expect(panel.contains(el.querySelector('[aria-label="当前停点"]'))).toBe(false);
    expect(region('输入').textContent).toContain('src:out');
    expect(wave('输入')).toHaveLength(2);
    expect(wave('输出')).toHaveLength(2);
    const ticks = [...region('输入').querySelectorAll('svg:first-of-type text')].map((tick) => tick.textContent);
    expect(ticks).toEqual(expect.arrayContaining(['1', '2', '采样点', '0', '-1', 'PCM（线性）']));
    const firstY = (path) => Number(path.match(/^M54 ([\d.]+)h0/)[1]);
    expect(firstY(wave('输入')[0])).toBeLessThan(61);
    expect(firstY(wave('输出')[0])).toBeGreaterThan(61);
    expect(wave('输出')[0]).toMatch(/L403 61$/);
    await click('显示全部声道');
    expect(wave('输入')).toHaveLength(4);
    expect(wave('输出')).toHaveLength(4);
    expect(firstY(wave('输入')[3])).toBeCloseTo(22.75, 3);
    expect(el.querySelectorAll('[role="tabpanel"]:not([hidden]) section')).toHaveLength(2);
    expect(api.debugCommand).not.toHaveBeenCalled();
    expect(button('下一处音频结果').disabled).toBe(false);
    await click('下一处音频结果');
    expect(api.debugCommand).toHaveBeenLastCalledWith('Test/Nested', expect.objectContaining({ op: 'next_audio' }));
  });

  test('切换 dBFS 时正负等幅重合，回到线性波形时保留极性', async () => {
    const level = publication('gain', 3, [-0.5, 0.5, 0.5, 0.5, 0, 0.5, 0.5, 0.5]);
    api.debugStatus.mockResolvedValue({ ...paused, current: level, events: [upstream, entry, level] });
    await render();
    const linear = wave('输出')[0];
    expect(button('线性波形').getAttribute('aria-pressed')).toBe('true');
    await click('dBFS 电平');
    expect(region('输出').textContent).toContain('幅值（dBFS）');
    const trace = wave('输出')[0];
    const firstY = Number(trace.match(/^M54 ([\d.]+)h0/)[1]);
    expect(Number(wave('输出')[1].match(/^M54 ([\d.]+)h0/)[1])).toBe(firstY);
    expect(firstY).toBeGreaterThan(40);
    expect(firstY).toBeLessThan(75);
    expect(trace).toMatch(/L403 112$/);
    await click('线性波形');
    expect(wave('输出')[0]).toBe(linear);
  });

  test('切换节点使面板重新展开，且无记录不画零线；失去租约即移除波形', async () => {
    await render();
    await click('显示全部声道');
    await click('收起调试');
    await pickSource();
    expect(el.querySelector('.dbg-compact')).toBeNull();
    expect(stop()).toBe('停点：gain · 输出 out');
    expect(region('输入').textContent).toContain('无已连接的音频输入');
    expect(wave('输出')).toHaveLength(2);
    await render({ canEdit: false });
    expect(region('输出')).toBeNull();
    expect(graph.publish).toHaveBeenLastCalledWith(null);
  });

  test('真实入口和返回停点独立于波形选点，且新标签不会误报已有输出', async () => {
    api.debugStatus.mockResolvedValue({ ...paused, current: { ...entry, port: 'in' } });
    await render({ graph: { ...graph, pick: null } });
    expect(stop()).toBe('停点：gain · 入口 in');
    expect(region('输出').textContent).toContain('本拍无发布记录');
    api.debugStatus.mockResolvedValue({ ...paused, current: { ...entry, kind: 'RETURN', seq: 4 } });
    await act(async () => jest.advanceTimersByTime(500));
    expect(stop()).toBe('停点：gain · 调用完成');
    api.debugCommand.mockResolvedValue({ ...paused, state: 'STOPPED', paused: false });
    await click('停止调试');
    expect(el.querySelector('[aria-label="当前停点"]')).toBeNull();
    expect(button('退出调试').disabled).toBe(false);
  });

  test('单步后波形自动跟到下一节点，手动选点只在当前停点有效', async () => {
    api.debugStatus.mockResolvedValue({ ...paused, current: upstream });
    await render({ graph: { ...graph, pick: null } });
    const heading = () => el.querySelector('.dbg-wave-title h3').textContent;
    expect(heading()).toBe('src');
    await pickSource();
    const next = { ...paused, pause_id: 3 };
    api.debugCommand.mockResolvedValue(next);
    api.debugStatus.mockResolvedValue(next);
    await click('下一处音频结果');
    expect(heading()).toBe('gain');
    await pickSource();
    await act(async () => jest.advanceTimersByTime(500));
    expect(heading()).toBe('src');
    expect(stop()).toBe('停点：gain · 输出 out');
  });

  test('可选停点默认发布，单步与节点断点阶段独立且最后一项不能清除', async () => {
    const state = { ...paused, capabilities: { ...paused.capabilities, stop_phases: true } };
    api.debugStatus.mockResolvedValue(state);
    api.debugCommand.mockResolvedValue(state);
    await render();
    const [step, point] = el.querySelectorAll('fieldset');
    const [stepBefore, , stepOutput] = step.querySelectorAll('input');
    const [, pointEnter, pointOutput] = point.querySelectorAll('input');
    expect(stepOutput.checked && pointOutput.checked).toBe(true);
    expect(stepOutput.disabled && pointOutput.disabled).toBe(true);
    await act(async () => { stepBefore.click(); pointEnter.click(); });
    await click('下一停点');
    expect(api.debugCommand).toHaveBeenLastCalledWith('Test/Nested', expect.objectContaining({
      op: 'next_audio', phases: ['PUBLISH', 'BEFORE_BIND'],
    }));
    await act(async () => graph.quick.current('gain'));
    expect(api.debugCommand).toHaveBeenLastCalledWith('Test/Nested', expect.objectContaining({
      op: 'breakpoint', node: 'gain', phases: ['PUBLISH', 'ENTER'],
    }));
  });

  test('拍末仍用音频单步，旧宿主保留逐拍后备且输入缺口禁止推进', async () => {
    const end = { ...paused, current: { kind: 'TICK_END', tick: 2, seq: 4 } };
    api.debugStatus.mockResolvedValue(end);
    await render();
    expect(el.querySelector('[aria-label="当前音频块"]').textContent).toBe('第 3 块');
    expect(button('下一处音频结果').disabled).toBe(false);
    expect(button('执行下一拍')).toBeUndefined();
    expect(stepReason({ ...end, reason: 'WAIT_INPUT' }, 'next_audio')).toBe('');
    expect(stepReason({ ...end, reason: 'GAP' }, 'next_audio')).not.toBe('');
    api.debugStatus.mockResolvedValue({ ...end, capabilities: { ...end.capabilities, next_audio_across_ticks: false } });
    await act(async () => jest.advanceTimersByTime(500));
    expect(button('下一处音频结果')).toBeUndefined();
    expect(button('执行下一拍').disabled).toBe(false);
  });

  test('不列出未接线的 b 和 base，已接线但没有波形的输入仍保留提示', async () => {
    api.debugStatus.mockResolvedValue({ ...paused, current: { kind: 'TICK_BEGIN', tick: 3, seq: 4 } });
    await render();
    expect([...region('输入').querySelectorAll('strong')].map((port) => port.textContent)).toEqual(['in']);
    expect(region('输入').textContent).toContain('本拍无发布记录');
  });

  test('两端共用发布整块快照，不向宿主读取入口副本', async () => {
    const saved = { ...upstream.inspection.outputs[0], samples: [0.125, 0.25], snapshot_id: 44, snapshot_status: 'saved' };
    api.debugStatus.mockResolvedValue({ ...paused, events: [{ ...upstream, inspection: { outputs: [saved] } }, entry, output] });
    api.debugCommand.mockResolvedValue({
      ok: true, session_id: paused.session_id, run_id: 8, snapshot: {
        ...saved, status: 'ok', run_id: 8, seq: 1, node: 'src', direction: 'output', kind: 'PUBLISH', stride: 4,
        samples: upstream.inspection.outputs[0].samples,
      },
    });
    await render();
    expect(api.debugCommand).toHaveBeenCalledTimes(1);
    expect(api.debugCommand).toHaveBeenCalledWith('Test/Nested', expect.objectContaining({
      op: 'snapshot', node: 'src', direction: 'output', seq: 1, port: 'out',
    }));
    await pickSource();
    expect(api.debugCommand).toHaveBeenCalledTimes(1);
    await click('显示全部声道');
    expect(wave('输出')).toHaveLength(4);
  });

  test('悬浮图标在展开前后保持一致，不改画布停点和断点命令', async () => {
    await render();
    const basic = ['下一处音频结果', '继续调试', '停止调试'];
    const glyphs = () => basic.map((name) => button(name).querySelector('path').getAttribute('d'));
    const before = glyphs();
    await click('高级调试');
    expect(glyphs()).toEqual(before);
    expect(button('到下一节点')).toBeDefined();
    expect(button('越过')).toBeDefined();
    expect(button('跟块单步').getAttribute('aria-expanded')).toBe('true');
    await act(async () => graph.quick.current('src'));
    expect(api.debugCommand).toHaveBeenLastCalledWith('Test/Nested', expect.objectContaining({
      op: 'breakpoint', kind: 'ENTER', node: 'src',
    }));
    expect(graph.publish).toHaveBeenLastCalledWith(expect.objectContaining({ stop: expect.objectContaining({ id: 'gain' }) }));
  });

  test('原输入仍需确认启动，合成演示不会被自动选用', async () => {
    api.debugStatus.mockResolvedValue({ ...closed, input_options: {
      device: { max_capture_seconds: 5 }, synthetic: { max_capture_seconds: 5 },
    } });
    const ready = { ...paused, state: 'READY_PAUSED', paused: false, source: 'device' };
    api.debugOpen.mockResolvedValue(ready);
    api.debugCommand.mockResolvedValue({ ...ready, state: 'RUNNING' });
    await render();
    expect(button('建立合成调试会话').closest('details').open).toBe(false);
    await click('调试原输入');
    expect(api.debugOpen).toHaveBeenCalledWith('Test/Nested', { source: 'device', capture_seconds: 5, waveforms_only: true });
    // job 轮询有 500ms 间隔（假时钟需手动推进），推进后会话状态才被接受
    await act(async () => { jest.advanceTimersByTime(600); });
    const confirm = jest.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
    try {
      await click('启动设备调试');
      expect(api.debugCommand).not.toHaveBeenCalled();
      await click('启动设备调试');
      expect(api.debugCommand).toHaveBeenCalledWith('Test/Nested', expect.objectContaining({ op: 'start' }));
    } finally { confirm.mockRestore(); }
  });

  test('单组件调试使用夹具里的正弦源，并锁定预览对应的节点和工程版本', async () => {
    api.debugStatus.mockResolvedValue(closed);
    api.debugOpen.mockResolvedValue({ ...paused, source: 'graph', component_node: 'gain',
      state: 'READY_PAUSED', paused: false });
    await render({ graph: { ...graph, component: { node: 'gain' } } });
    expect(button('调试原输入')).toBeUndefined();
    await click('建立单组件调试会话');
    expect(api.debugOpen).toHaveBeenCalledWith('Test/Nested', {
      source: 'graph', component_node: 'gain', project_revision: 'A', waveforms_only: true,
    });
    await act(async () => { jest.advanceTimersByTime(600); });

    expect(button('启动原输入调试')).toBeDefined();
    expect(api.debugCommand).not.toHaveBeenCalled();
  });

  test('用合成宿主输入显式建立原图回放会话', async () => {
    api.debugStatus.mockResolvedValue({ ...closed, input_options: {
      device: { reason: '当前任务时钟入口没有原输入调试适配器' },
      host_replay: { max_capture_seconds: 10 },
    } });
    api.debugOpen.mockResolvedValue({ ...paused, source: 'host_replay', state: 'READY_PAUSED', paused: false });
    await render();
    expect(button('调试原输入').disabled).toBe(true);
    const replay = button('用合成宿主输入调试');
    expect(replay.closest('details').open).toBe(false);
    await act(async () => replay.closest('details').querySelector('summary').click());
    await click('用合成宿主输入调试');
    expect(api.debugOpen).toHaveBeenCalledWith('Test/Nested', {
      source: 'host_replay', capture_seconds: 1, waveforms_only: true,
    });
    expect(api.debugCommand).not.toHaveBeenCalled();
  });

  test('原图已接正弦源时直接调试，不发送录波或替换源参数', async () => {
    api.debugStatus.mockResolvedValue({ ...closed, input_options: {
      original_source: 'graph', graph: { available: true }, device: { reason: '没有声卡输入' },
    } });
    api.debugOpen.mockResolvedValue({ ...paused, source: 'graph', state: 'READY_PAUSED', paused: false });
    await render();
    expect(el.textContent).not.toContain('录波设置');
    await click('调试原输入');
    expect(api.debugOpen).toHaveBeenCalledWith('Test/Nested', { source: 'graph', waveforms_only: true });
    await act(async () => { jest.advanceTimersByTime(600); });
    await click('启动原输入调试');
    expect(api.debugCommand).toHaveBeenCalledWith('Test/Nested', expect.objectContaining({ op: 'start' }));
  });

  test('图参数提交后显示新版本，同时保留本次已绑定的旧值', async () => {
    const slot = { node: 'gain', port: 'invert', kind: 'bool', value: false, version: 1,
      bound_value: false, bound_version: 1 };
    const atSource = { ...paused, current: upstream };
    api.debugStatus.mockResolvedValue({ ...atSource, graph_parameters: [slot] });
    api.debugCommand.mockResolvedValue({ ...atSource, graph_parameters: [{ ...slot, value: true, version: 2 }] });
    await render();
    expect(el.querySelector('[aria-selected="true"]').textContent).toBe('波形');
    await click('参数');
    const editor = region('调试图参数槽');
    expect(stop()).toContain('src');
    expect(editor.textContent).toContain('节点：gain');
    await act(async () => editor.querySelector('input').click());
    await click('应用');
    expect(api.debugCommand).toHaveBeenCalledTimes(1);
    expect(api.debugCommand).toHaveBeenCalledWith('Test/Nested', expect.objectContaining({
      op: 'set_graph_parameter', node: 'gain', port: 'invert', value: true, pause_id: 2,
    }));
    expect(editor.textContent).toContain('已提交 v2：开');
    expect(editor.textContent).toContain('最近绑定 v1：false');
  });

  test('已接线的图参数显示来源与未发布状态，不开放目标端写入', async () => {
    api.debugStatus.mockResolvedValue({ ...paused, graph_parameters: [
      { node: 'gain', port: 'gain', kind: 'float', source: 'upstream:value', version: 0 },
    ] });
    await render();
    await click('参数');
    const editor = region('调试图参数槽');
    expect(editor.textContent).toContain('upstream:value');
    expect(editor.textContent).toContain('上游尚未发布');
    expect(editor.querySelector('input, button')).toBeNull();
  });

  test('参数标签展示工程配置，但不冒充运行读回值', async () => {
    api.debugStatus.mockResolvedValue({ ...paused, nodes: [src, {
      ...gain, config: [{ name: 'channels', label: '通道数', value: 2 }],
    }] });
    await render();
    await click('参数');
    const editor = region('调试图参数槽');
    expect(editor.textContent).toContain('此节点没有可查看的图参数槽');
    expect(editor.querySelector('input, button')).toBeNull();
    expect(region('工程配置').textContent).toContain('通道数：2');
    expect(region('工程配置').textContent).toContain('只读');
  });

  test('可独立选择要改值的节点，不切换波形停点', async () => {
    api.debugStatus.mockResolvedValue({ ...paused, graph_parameters: [
      { node: 'gain', port: 'gain_db_slot', kind: 'float', value: -6, version: 1 },
      { node: 'src', port: 'value', kind: 'bool', initial: false, version: 0 },
    ] });
    await render();
    await click('参数');
    const editor = region('调试图参数槽');
    const select = editor.querySelector('select');
    await act(async () => {
      select.value = 'src';
      select.dispatchEvent(new Event('change', { bubbles: true }));
    });
    expect(stop()).toContain('gain');
    expect(editor.textContent).toContain('未覆盖 · 参考初值');
    await act(async () => editor.querySelector('input[type="checkbox"]').click());
    await click('应用');
    expect(api.debugCommand).toHaveBeenCalledWith('Test/Nested', expect.objectContaining({
      op: 'set_graph_parameter', node: 'src', port: 'value', value: true,
    }));
  });

  test('底部录制区对齐显示不同输出和多声道，收起保留数据，关闭清除', async () => {
      const dock = document.createElement('div');
      const tracks = [{ node: 'src', port: 'out' }, { node: 'gain', port: 'out' }];
      const capture = { ...paused, sample_rate: 48000,
        capabilities: { ...paused.capabilities, recording: true },
        recording: { id: 1, tracks, count: 3 } };
      api.debugStatus.mockResolvedValue(capture);
      api.debugCommand.mockImplementation(async (_project, args) => args.op === 'record_read' ? {
        ok: true, session_id: capture.session_id, run_id: capture.run_id,
        recording_page: { id: 1, offset: 0, blocks: [[0, 0], [1, 0], [0, 4]].map(([track, frame], i) => ({
          track, frame, epoch: 0, seq: i + 1, frames: 2, channels: 2, rate: 48000,
          samples: [0.5, 0.25, -0.5, -0.25],
        })) },
      } : { ...capture, recording: { id: 2, tracks: [], count: 0 } });
      await render({ recordingDock: dock });
      el.appendChild(dock);
      await click('波形录制');
      const recording = region('波形录制');
      expect(dock.contains(recording)).toBe(true);
      expect(recording.querySelectorAll('[aria-label="共用时间轴"]')).toHaveLength(1);
      expect(recording.querySelectorAll('svg')).toHaveLength(2);
      const first = region('src:out 录制轨');
      expect(first.textContent).toContain('缺口 1');
      await act(async () => first.querySelectorAll('input')[1].click());
      expect(recording.querySelectorAll('svg')).toHaveLength(3);
      await click('收起录制');
      expect(recording.querySelector('.dbg-record-body').hidden).toBe(true);
      await click('展开录制');
      expect(recording.querySelectorAll('svg')).toHaveLength(3);
      await click('关闭并清除录制');
      expect(region('波形录制')).toBeNull();
      expect(api.debugCommand).toHaveBeenLastCalledWith('Test/Nested', expect.objectContaining({ op: 'record_clear' }));
  });

  test('拒收错口、截断或过期的整块快照', async () => {
    const key = JSON.stringify([44, 1, 'src', 'out', 'output', 4, 2, 'f32']);
    const reply = (patch) => ({ ok: true, session_id: paused.session_id, run_id: 8, snapshot: {
      status: 'ok', run_id: 8, snapshot_id: 44, seq: 1, node: 'src', port: 'out', direction: 'output',
      kind: 'PUBLISH', channels: 4, stride: 4, valid_frames: 2, format: 'f32', samples: new Array(8).fill(0), ...patch,
    } });
    const store = () => snapshotStore('Test/Nested', paused.session_id, 8)(key);
    api.debugCommand.mockResolvedValueOnce(reply({ status: 'expired' }));
    expect(await store()).toEqual({ error: '整块快照已过期' });
    for (const patch of [{ port: 'other' }, { samples: [1, 2] }]) {
      api.debugCommand.mockResolvedValueOnce(reply(patch));
      expect(await store()).toMatchObject({ retry: true });
    }
  });
});
