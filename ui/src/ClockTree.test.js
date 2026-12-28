import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { renderToStaticMarkup } from 'react-dom/server';
import ModelDriveTree from './ModelDriveTree';
import ClockTree, { clockReleaseTargets, makeClockRelease, clampClockWindow, clockBranches, clockNames, patternCadence, resolveClockAddress } from './ClockTree';

const link = (node, from_port, to_port, ordinal = 1) => ({ node, source_path: [node], from_port, to_port, kind: 'sync_emit', ordinal });
const project = {
  task: 'run', root: { node: 'root', source_path: ['root'] }, sample_rate: 48000, tick_frames: 32,
  root_clock_hint: 'file', clock_domain: 'default',
  nodes: [
    { id: 'root', role: 'root', source_path: ['root'], incoming: [] },
    { id: 'direct', role: 'member', source_path: ['direct'], incoming: [link('root', 'out', 'in'), link('root', 'tick', 'tick')] },
    { id: 'unity', role: 'divider', source_path: ['unity'], incoming: [link('direct', 'out', 'in')],
      divider: { every: 1, phase: 0 } },
    { id: 'ordinary', role: 'member', source_path: ['ordinary'], incoming: [link('unity', 'out', 'in')] },
    { id: 'right__worker', role: 'divider', source_path: ['right', 'worker'], incoming: [
      link('ordinary', 'out', 'tick'),
    ], divider: { every: 8, phase: 0, basis: 'received_trigger' } },
    { id: 'right__leaf', role: 'member', source_path: ['right', 'leaf'], incoming: [
      { ...link('right__worker', 'out', 'tick'), source_path: ['right', 'worker'] },
    ] },
    { id: 'unrelated', role: 'member', source_path: ['unrelated'], incoming: [] },
  ],
};

test('keep root outlet branches and every parallel port while retaining unity distributors and hiding ordinary links', () => {
  const model = clockBranches(project);
  expect(model.root.node.id).toBe('root');
  expect(model.root.children.map((item) => item.branch.edge.from_port)).toEqual(['out', 'tick']);
  const [direct, extra] = model.root.children;
  expect(direct.node.id).toBe('direct');
  expect(direct.incomingCount).toBe(2);
  expect(extra).toMatchObject({ node: { id: 'direct' }, reference: true, children: [] });
  expect(direct.children[0].node.id).toBe('unity');
  expect(direct.children[0].children[0]).toMatchObject({
    node: { id: 'right__worker' }, branch: { skipped: 1, inlet: 'tick' },
    children: [{ node: { id: 'right__leaf' } }],
  });
  expect(model.folded).toBe(1);
});

test('an unexpanded root branch still names its endpoint, and gates do not lose real downstream branches', () => {
  const more = { ...project, nodes: project.nodes.concat({
    id: 'output', role: 'member', source_path: ['output'], incoming: [link('root', 'out', 'in', 2)],
  }) };
  const root = clockBranches(more).root;
  expect(root.children.map(({ node }) => node.id)).toEqual(['direct', 'output', 'direct']);
});

test('navigation and labels distinguish reused nested instances', () => {
  const views = {
    main: { nodes: ['left', 'right'].map((id) => ({ id, data: { component: 'sub:repeat' } })) },
    'sub:repeat': { nodes: [{ id: 'worker', data: { component: 'signal' } }] },
  };
  const first = resolveClockAddress(views, ['left', 'worker']);
  const second = resolveClockAddress(views, ['right', 'worker']);
  expect(first.viewKey).toBe(second.viewKey);
  expect(first.leaf).toBe(second.leaf);
  expect(second.trail.at(-1).nodeId).toBe('right');
  expect(resolveClockAddress(views, ['missing', 'worker'])).toBeNull();
  expect([...clockNames([
    { id: 'l', source_path: ['left', 'repeat', 'worker'] },
    { id: 'r', source_path: ['right', 'repeat', 'worker'] },
    { id: 's', source_path: ['very', 'long', 'path', 'gate'] },
  ]).values()]).toEqual(['left › repeat › worker', 'right › repeat › worker', 'path › gate']);
});

test('selector patterns are shown as compact local cadence rather than a long raw bitmask', () => {
  expect(patternCadence('0'.repeat(63) + '1')).toBe('÷64 · 相位 63');
  expect(patternCadence('10010')).toBe('每 5 次放行 2 次');
  expect(patternCadence('0000')).toBe('不放行');
  expect(patternCadence('broken')).toBe('选拍未知');
});

test('默认时钟树只显示外部根及真实释放的公开 Task 入口', () => {
  const markup = renderToStaticMarkup(<ClockTree timing={{
    clock_trees: [project],
    task_release_routes: [{ id: 'hf', source_task: 'run', source_node: 'root', target_task: 'hf',
      target_node: 'hf_driver', target_path: ['hf_task', 'internal'], target_instance_path: ['hf_task'],
      entry: 'estimate', every: 64, phase: 14, sample_rate: 48000, target_frames: 2048 }],
    unattached_sources: [{ node: 'solo', source_path: ['solo'], reason: 'isolated_root' },
      { node: 'pending', source_path: ['wait', 'internal'], instance_path: ['wait'],
        entry: 'calculate', source_kind: 'task_entry', reason: 'manual_task_entry' }],
  }} canLocate={() => true} />);
  expect(markup).toContain('2 个 Task');
  expect(markup).toContain('hf_task.estimate');
  expect(markup).toContain('÷64 · 相位 14');
  expect(markup).toContain('0.667 ms/拍');
  expect(markup).toContain('clock-children');
  expect(markup).toContain('未接入时钟树的源');
  expect(markup).toContain('无驱动下游');
  expect(markup).toContain('未绑定的 Task 入口');
  expect(markup).toContain('wait.calculate');
  expect(markup.indexOf('clock-forest')).toBeLessThan(markup.indexOf('clock-unattached'));
  expect(markup).not.toMatch(/÷8|2 路汇入|普通节点|分发源/);
  const old = renderToStaticMarkup(<ClockTree timing={{ clock_trees: [project] }} canLocate={() => false} />);
  expect(old).toContain('1 个 Task');
  expect(old).not.toContain('÷8');
});

test('分发源即使没有后续分频也保留，普通处理只在展开时加入原树', () => {
  const dispatchTree = {
    ...project, nodes: [
      { id: 'root', role: 'root', source_path: ['root'], incoming: [], dispatch_style: 'port_fanout' },
      { id: 'entry', role: 'member', source_path: ['entry'], incoming: [link('root', 'out', 'in')] },
      { id: 'middle', role: 'member', source_path: ['middle'], incoming: [link('entry', 'out', 'in')] },
      { id: 'unity', role: 'divider', source_path: ['unity'], incoming: [link('middle', 'out', 'tick')],
        divider: { every: 1, phase: 0 }, timing_distribution: true },
      { id: 'ordinary1', role: 'member', source_path: ['ordinary1'], incoming: [link('unity', 'out', 'in')] },
      { id: 'ordinary2', role: 'member', source_path: ['ordinary2'], incoming: [link('unity', 'out', 'in', 2)] },
    ],
  };
  const compact = clockBranches(dispatchTree);
  expect(compact.dispatchers).toBe(1);
  expect(compact.folded).toBe(3);
  expect(compact.root.children[0].children[0].node.id).toBe('unity');
  expect(compact.root.children[0].children[0].children).toEqual([]);
  const all = clockBranches(dispatchTree, undefined, true);
  expect(all.dispatchers).toBe(1);
  expect(all.folded).toBe(0);
  expect(all.root.children[0].children[0].node.id).toBe('middle');
  const container = document.createElement('div');
  const root = createRoot(container);
  global.IS_REACT_ACT_ENVIRONMENT = true;
  try {
    act(() => root.render(<ClockTree timing={{ clock_trees: [dispatchTree] }} canLocate={() => true} />));
    expect(container.querySelector('.clock-dispatch-badge')).toBeNull();
    act(() => container.querySelector('.clock-execution-toggle').click());
    const execution = container.querySelector('.clock-inline-execution');
    expect(execution.hidden).toBe(false);
    expect(execution.querySelector('.clock-root, .clock-root-info')).toBeNull();
    expect(execution.querySelector('.clock-execution-branches > li .clock-wire-label').textContent).toBe('root.out → entry.in');
    expect(execution.querySelectorAll('.clock-dispatch-badge')).toHaveLength(1);
    expect(execution.textContent).toContain('展开普通节点（3）');
    expect(execution.textContent).toContain('÷1 · 相位 0');
  } finally {
    act(() => root.unmount());
    delete global.IS_REACT_ACT_ENVIRONMENT;
  }
});


test('窗口位置和自定义大小限制在视口内，小屏保留最大化及还原能力', () => {
  const bounds = { width: 1200, height: 700, left: 130, top: 60 };
  expect(clampClockWindow(bounds, { width: 360, height: 600 })).toEqual({
    width: 340, height: 580, left: 10, top: 10,
  });
  expect(clampClockWindow(bounds, { width: 1440, height: 900 })).toEqual(bounds);
  expect(clampClockWindow({ width: 330, height: 210, left: 98, top: 500 }, { width: 360, height: 620 }, false, true))
    .toEqual({ width: 330, height: 210, left: 20, top: 400 });
  expect(clampClockWindow(null, { width: 1440, height: 900 }, true)).toEqual({
    width: 1420, height: 880, left: 10, top: 10,
  });
  expect(clampClockWindow({ width: 0, height: -5, left: -10, top: -10 }, { width: 650, height: 500 }))
    .toEqual({ width: 380, height: 240, left: 10, top: 10 });
});


test('Task 释放仅选择明确公开且未绑定的具体实例入口', () => {
  const left = { instance_path: ['left'], entry: 'slow', task: 'L' };
  const right = { instance_path: ['right'], entry: 'slow', task: 'R' };
  const timing = { clock_tree_capabilities: { instance_task_release: true }, clock_trees: [project],
    task_release_targets: [left, right, { ...right, task: project.task }] };
  const binding = makeClockRelease([], ['root'], left, '8', '7');
  expect(binding).toEqual({ id: 'release_1', from: { root_source_path: ['root'], branch_path: [] },
    to: { instance_path: ['left'], entry: 'slow' }, cadence: { every: 8, phase: 7 } });
  expect(clockReleaseTargets(timing, ['root'], [binding])).toEqual([right]);
  expect(clockReleaseTargets({}, ['root'], [])).toEqual([]);
  expect(makeClockRelease([binding], ['root'], left, '8', '7')).toBeNull();
  expect(makeClockRelease([], ['root'], right, '8', '8')).toBeNull();
  expect(makeClockRelease([], ['root'], right, '0', '0')).toBeNull();
  expect(makeClockRelease([], ['root'], right, '1e3', '0')).toBeNull();
});

test('reports the audio input host requirement without labeling ordinary timer releases', () => {
  const render = (kind) => renderToStaticMarkup(<ClockTree timing={{
    task_release_routes: [{ source_release_contract: { kind } }],
  }} />);
  for (const kind of ['wav_delivery', 'mp3_delivery', 'device_capture', 'embed_callback',
    'sport_tdm_event', 'sweep_delivery', 'constant_delivery']) {
    expect(render(kind)).toContain('本机默认运行不会自动派发');
  }
  expect(render('host_task')).not.toContain('本机默认运行不会自动派发');
});

test('模型定义中的驱动直接显示内部分频并按定义路径定位', () => {
  const html = renderToStaticMarkup(<ClockTree canLocate={() => true} modelOnly timing={{ clock_trees: [project] }} />);
  expect(html).toContain('÷8');
  expect(html).toContain('收起执行树');
  expect(html).not.toContain('未接入时钟树的源');
  const views = {
    'sub:model': { nodes: [{ id: 'right', data: { component: 'sub:r' } }] },
    'sub:r': { nodes: [{ id: 'worker' }] },
  };
  expect(resolveClockAddress(views, ['right', 'worker'], 'sub:model')).toEqual({
    viewKey: 'sub:r', leaf: 'worker', trail: [{ viewKey: 'sub:model' }, { viewKey: 'sub:r', nodeId: 'right' }],
  });
});

test('模型声明关系优先展示独立编译确认的多段分频，而不是单节点猜测', () => {
  const drive = (id, mode) => ({ id, type: 'trigger', direction: 'input', maps_to: id + ':in',
    model_port: { drive: { mode, kind: 'periodic', reference_rate: 48000, period_frames: 32 } } });
  const sub = { id: 'model.def', name: '模型', ports: [drive('A', 'active'), drive('B', 'triggered'),
    { id: 'release_B', type: 'trigger', direction: 'output', maps_to: 'gate:out',
      model_port: { release: { source: 'A', target: 'B' } } }] };
  const timing = { model_releases: [
    { instance: 'unrelated', release: 'release_B', steps: [{ every: 99, phase: 0 }] },
    { instance: 'model', release: 'release_B', steps: [{ every: 2, phase: 1 }, { every: 4, phase: 3 }] },
  ] };
  const html = renderToStaticMarkup(<ModelDriveTree sub={sub} views={{}} catalog={{}}
    timing={timing} edit={() => {}} />);
  expect(html).toContain('÷2 相位 1 → ÷4 相位 3');
  expect(html).not.toContain('÷99');
  expect(html).not.toContain('外部调度');
});
