import React from 'react';
import { createRoot } from 'react-dom/client';
import { act } from 'react';
import ParamPanel from './ParamPanel';
import OrpheusNode from './OrpheusNode';
import SubPortsPanel from './SubPortsPanel';
import ParamBrowser from './ParamBrowser';
import { bulkDescriptor, physicalElementLabel, interfaceState, initialInterfaceUi, updateInterfaceUi, portSignature, bindingStatus, canEditParameter, canEditDesignParameter, isInitializationParameter, validateTriggerConnection, componentDataPoints } from './interfaceModel';
import { docToViews, docToViewsAsync, viewsToDoc, subCatalogEntry, copyFlowSelection, pasteFlowSelection, resolvePorts } from './graphUtils';

jest.mock('./nodeWidgets', () => ({ NODE_WIDGETS: {} }));
jest.mock('reactflow', () => ({
  Handle: ({ id, type, isConnectable }) => <span data-handle={id} data-type={type} data-connectable={String(isConnectable)} />,
  Position: { Left: 'left', Right: 'right', Top: 'top' },
  NodeResizer: () => null, useUpdateNodeInternals: () => jest.fn(),
}));

const ports = [
  { id: 'samples', direction: 'input', type: 'audio', format: 'f32', channels: 2,
    block_size: 8, host_binding: { slot: 'samples', access: 'write', status: 'ready', when: { mode: 0 } } },
  { id: 'out', direction: 'output', type: 'audio', format: 's16', channels: 6, block_size: 'param:frames' },
  { id: 'other', direction: 'output', type: 'audio', format: 'f32', channels: 1, block_size: 'param:frames*2' },
].map((port, index) => ({
  ...port, sample_format: port.format, frames: [8, 16, 32][index], sample_rate: 48000,
  resolution: { status: 'resolved', endpoint: `host:${port.id}`, component: 'test.host' },
}));
const parameters = [
  { id: 'samples', name: '普通配置', type: 'float', default: 2, access: 'write' },
  { id: 'ready', type: 'bool', default: false, access: 'read_write', readback: true },
  { id: 'valid', type: 'bool', default: false, access: 'read' },
  { id: 'missing_blocks', type: 'int', access: 'read' },
  { id: 'legacy', type: 'float', default: 3, readback: true },
  { id: 'level', type: 'float', access: 'read', control_source: true },
];
const catalog = [{ id: 'test.host', ports, parameters, bulk_slots: [{ id: 'samples', type: 'float', access: 'read_write' }] }];
const node = { id: 'host', data: { component: 'test.host', ports, parameters,
  bulkSlots: catalog[0].bulk_slots, params: { mode: 0, frames: 16 }, blockSize: 32 } };

test.each([{}, { every: 4, phase: 3 }])('声明式Task驱动连接锁定真实接口并无损往返 %j', (timing) => {
  const taskCatalog = [
    { id: 'orpheus.builtin.task_source', declared_interfaces: true, clock_source: true,
      ports: [{ id: 'out', type: 'trigger', direction: 'output', drive_port_no: 1 }] },
    { id: 'test.consumer', declared_interfaces: true,
      ports: [{ id: 'tick', type: 'trigger', direction: 'input', process: true }] },
  ];
  const connection = { from: 'timer:out', to: 'consumer:tick', ...timing };
  const doc = { flow_mode: 'task_sequence', graph: { nodes: [
    { id: 'timer', component: 'orpheus.builtin.task_source' },
    { id: 'consumer', component: 'test.consumer' },
  ], connections: [] }, drive_connections: [connection] };
  const { views, subsMeta } = docToViews(doc, taskCatalog);
  const [edge] = views.main.edges;
  expect(edge.sourceHandle).toBe('out');
  expect(edge.targetHandle).toBe('tick');
  const consumer = views.main.nodes.find((item) => item.id === 'consumer');
  expect(interfaceState(consumer, views.main.edges).lockedPorts).toEqual(['tick']);
  expect(interfaceState(views.main.nodes[0], views.main.edges).exposedPorts).toEqual(['out']);
  const saved = viewsToDoc(views, subsMeta, doc);
  expect(saved.drive_connections).toEqual([connection]);
  expect(saved.graph.connections).toEqual([]);
});

let root;
let container;
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => { act(() => root.unmount()); container.remove(); });

test('纯触发接口显示触发与驱动编号，不显示PCM规格、不使用虚拟执行引脚', () => {
  const triggerPorts = [
    { id: 'tick', direction: 'input', type: 'trigger', process: true },
    { id: 'next', direction: 'output', type: 'trigger', drive_port_no: 2 },
  ];
  const data = { component: 'test.trigger', ports: triggerPorts, parameters: [], declaredInterfaces: true,
    interfaceUi: { exposedPorts: ['tick', 'next'] }, flowMode: 'task_sequence' };
  act(() => root.render(<OrpheusNode id="trigger" data={data} />));
  expect(container.querySelectorAll('.ch-badge')[0].textContent).toBe('触发（无 PCM）');
  expect(container.textContent).toContain('驱动 2');
  expect(container.textContent).not.toMatch(/ch|Hz|格式解析中|通道解析中/);
  expect(container.querySelector('[data-handle="tick"]')).not.toBeNull();
  expect(container.querySelector('[data-handle="next"]')).not.toBeNull();
  expect(container.querySelector('[data-handle="drv:out"]')).toBeNull();
  expect(portSignature(triggerPorts[0], { portResolution: { status: 'error' } })).toBe('触发（无 PCM） · 解析失败');
});

test('普通触发连接只接受同类型，跨到audio不伪造音频连接', () => {
  const nodes = [
    { id: 'a', data: { ports: [{ id: 'next', type: 'trigger' }] } },
    { id: 'b', data: { ports: [{ id: 'tick', type: 'trigger' }, { id: 'audio', type: 'audio' }] } },
  ];
  const connection = { source: 'a', sourceHandle: 'next', target: 'b', targetHandle: 'tick' };
  expect(validateTriggerConnection(nodes, connection)).toBeNull();
  expect(validateTriggerConnection(nodes, { ...connection, targetHandle: 'audio' })).toContain('只支持触发 → 触发');
  expect(validateTriggerConnection(nodes, { ...connection, targetHandle: 'audio' })).toContain('不传输 PCM');
});

test('完整声明参数包含 readback/未知旧权限，读权限只读而非隐藏', () => {
  act(() => root.render(<ParamPanel node={node} viewKey="main" onParamChange={jest.fn()} />));
  expect(container.querySelectorAll('[data-interface^="parameter:"]')).toHaveLength(parameters.length);
  for (const id of ['valid', 'missing_blocks', 'level', 'ready']) {
    expect(container.querySelector(`[data-interface="parameter:${id}"] .param-field input`).disabled).toBe(true);
  }
  for (const id of ['samples', 'legacy']) {
    expect(container.querySelector(`[data-interface="parameter:${id}"] .param-field input`).disabled).toBe(false);
  }
  expect(container.querySelector('[data-interface="parameter:legacy"] code').getAttribute('title')).toContain('权限未显式声明');
  expect(container.querySelectorAll('[data-interface^="bulk:"]')).toHaveLength(1);
  expect(container.querySelectorAll('[data-interface^="port:"]')).toHaveLength(3);
  expect(container.textContent).toContain('f32 · 2ch · 8帧');
  expect(container.textContent).toContain('s16 · 6ch · 16帧');
  expect(container.textContent).toContain('f32 · 1ch · 32帧');
  expect(container.textContent).toContain('引用来源：host:other');
  expect(container.querySelector('[data-interface="parameter:ready"] small').getAttribute('title')).toContain('由完整 PCM 提交原子更新');
});

test('默认不画接口；同名配置、数据、Buffer 分开显露，不提升配置连接权限', () => {
  act(() => root.render(<OrpheusNode id={node.id} data={node.data} />));
  expect(container.querySelectorAll('[data-handle]')).toHaveLength(3);
  expect(container.querySelector('[data-handle="samples"]')).not.toBeNull();
  const data = { ...node.data, interfaceUi: { exposedParameters: ['samples'], exposedPorts: ['samples'], exposedBulkSlots: ['samples'] } };
  act(() => root.render(<OrpheusNode id={node.id} data={data} />));
  expect(container.querySelector('[data-handle="samples"]')).not.toBeNull();
  expect(container.querySelector('[data-handle="ctl:samples"]')).toBeNull();
  expect(container.querySelectorAll('.ctl-row')).toHaveLength(1);
  expect(container.querySelectorAll('.bulk-interface-row')).toHaveLength(1);
  expect(canEditParameter(parameters[1])).toBe(true);
});

test('实际参数连线和公开音频端口强制显露，公开参数不锁定显示', () => {
  const decorated = { ...node, data: { ...node.data, exportedAudioPorts: { out: { id: 'export' } },
    exportedControlParameters: { ready: { id: 'ready' } } } };
  decorated.data.interfaces = interfaceState(decorated, [
    { source: 'upstream', target: 'host', sourceHandle: 'out', targetHandle: 'samples' },
    { source: 'host', target: 'target', sourceHandle: 'ctl:level', targetHandle: 'ctl:gain', type: 'control' },
  ]);
  act(() => root.render(<><OrpheusNode id="host" data={decorated.data} />
    <ParamPanel node={decorated} viewKey="main" /></>));
  expect(container.querySelector('[data-handle="samples"]')).not.toBeNull();
  expect(container.querySelector('[data-handle="out"]')).not.toBeNull();
  expect(container.querySelector('[data-handle="ctl:level"]')).not.toBeNull();
  expect(container.querySelector('[aria-label="显露 exposedPorts:samples"]').disabled).toBe(true);
  expect(container.querySelector('[aria-label="显露 exposedParameters:level"]').disabled).toBe(true);
  expect(container.querySelector('[aria-label="显露 exposedParameters:ready"]').disabled).toBe(false);
  expect(container.querySelector('[aria-label="显露 exposedParameters:ready"]').checked).toBe(false);
  expect(container.textContent).toContain('上游供数，禁止宿主写入');
});

test('公开参数默认不铺到画布，保留映射及完整审查', () => {
  const data = { ...node.data, exportedControlParameters: {
    samples: { id: 'public_samples', direction: 'input' }, legacy: { id: 'public_legacy', direction: 'input' },
  } };
  const state = interfaceState({ id: node.id, data });
  expect(state.exposedParameters).toEqual([]);
  expect(state.lockedParameters).toEqual([]);
  act(() => root.render(<><OrpheusNode id={node.id} data={data} /><ParamPanel node={{ ...node, data }} viewKey="main" /></>));
  expect(container.querySelectorAll('.node-controls')).toHaveLength(0);
  expect(container.querySelectorAll('[data-interface^="parameter:"]')).toHaveLength(parameters.length);
  expect(container.querySelector('[data-interface="parameter:samples"]').textContent).toContain('外层公开：public_samples');
  expect(container.querySelector('[aria-label="显露 exposedParameters:samples"]').disabled).toBe(false);
  expect(data.exportedControlParameters.samples.id).toBe('public_samples');
});

test('只读定义的显露属于工程布局，公开参数仍可选择显示', () => {
  const onInterfaceChange = jest.fn();
  const data = { ...node.data, exportedControlParameters: { legacy: { id: 'public_legacy', direction: 'input' } } };
  act(() => root.render(<ParamPanel node={{ ...node, data }} viewKey="sub:readonly" todosReadOnly
    onInterfaceChange={onInterfaceChange} />));
  const toggle = container.querySelector('[aria-label="显露 exposedParameters:legacy"]');
  expect(toggle.disabled).toBe(false);
  act(() => toggle.click());
  expect(onInterfaceChange).toHaveBeenCalledWith('exposedParameters', 'legacy', true);
  expect(container.querySelector('[aria-label="显露 exposedBulkSlots:samples"]').disabled).toBe(false);
});

test('初始化配置独立审查，显露后不出现运行期方块或橙色引线', () => {
  const schemas = [
    { id: 'select', name: '选择映射', type: 'string', update_policy: 'restart_required', bindable: true, control_source: true },
    { id: 'channels', type: 'int', affects_signature: true },
    { id: 'override', type: 'string', update_policy: 'block_boundary' },
    { id: 'level', type: 'float', access: 'read', control_source: true },
  ];
  const data = { component: 'test.router', parameters: schemas, params: { select: '1,2' },
    interfaceUi: { exposedParameters: ['select', 'channels', 'override', 'level'] },
    exportedControlParameters: { select: { id: 'base_select', direction: 'input' } } };
  act(() => root.render(<><OrpheusNode id="router" data={data} />
    <ParamPanel node={{ id: 'router', data }} viewKey="main" /></>));
  expect(schemas.map(isInitializationParameter)).toEqual([true, true, false, false]);
  expect(container.querySelectorAll('.initial-config-row')).toHaveLength(2);
  expect(container.querySelectorAll('.ctl-row')).toHaveLength(2);
  expect(container.querySelector('.export-config-pin')).not.toBeNull();
  expect(container.querySelector('.export-control-pin')).toBeNull();
  expect(container.querySelector('[data-handle="ctl:select"]')).toBeNull();
  expect(container.querySelector('[data-handle="ctl:channels"]')).toBeNull();
  expect(container.querySelector('[data-handle="ctl:override"]')).toBeNull();
  expect(container.querySelector('[data-handle="ctl:level"]')).not.toBeNull();
  const groups = [...container.querySelectorAll('.interface-section > summary')].map((element) => element.textContent);
  expect(groups).toContain('初始化配置（2）');
  expect(groups).toContain('运行期参数（1）');
  expect(groups).toContain('观测 / 交付状态（1）');
  expect(container.querySelector('.interface-section-hint').textContent).toContain('启动前注入');
});

test('显露 Buffer 独立于参数显示，不因多参数重复绘制', () => {
  const data = { ...node.data, interfaceUi: { exposedBulkSlots: ['samples'] } };
  act(() => root.render(<OrpheusNode id={node.id} data={data} />));
  expect(container.querySelectorAll('.bulk-interface-row')).toHaveLength(1);
  expect(container.querySelectorAll('.ctl-row')).toHaveLength(0);
  act(() => root.render(<OrpheusNode id={node.id} data={{ ...data, interfaceUi: {
    ...data.interfaceUi, exposedParameters: ['samples', 'legacy'],
  } }} />));
  expect(container.querySelectorAll('.bulk-interface-row')).toHaveLength(1);
  expect(container.querySelectorAll('.ctl-row')).toHaveLength(2);
});

test('宿主条件和交付观测准确，不伪造 ready/valid 或触发', () => {
  expect(bindingStatus(ports[0], node.data)).toContain('无上游时可由宿主交付');
  expect(bindingStatus(ports[0], node.data)).toContain('未观测交付状态');
  expect(bindingStatus(ports[0], node.data)).toContain('写入不触发 Task');
  expect(bindingStatus(ports[0], { ...node.data, params: { mode: 1 } })).toContain('不生效');
  expect(bindingStatus(ports[0], { ...node.data, probe: { ready: true } })).toContain('ready=true');
  const outputBinding = { ...ports[0], id: 'delivery', direction: 'output' };
  expect(bindingStatus(outputBinding, { ...node.data, interfaces: { upstreamPorts: ['samples'] } }))
    .toContain('上游供数，禁止宿主写入');
  expect(portSignature({ channels: 2 }, node.data)).toContain('解析中');
  expect(portSignature(ports[0], { portResolution: { status: 'pending' } })).toContain('连线校验中');
  expect(portSignature(ports[0], { portResolution: { status: 'error', message: '循环引用' } }))
    .toBe('解析失败：循环引用');
});

test('已配置字段直接显示，只对未知字段等待后端，不在前端求值或修改配置', () => {
  const data = { params: { channels: '6', frames: 96 },
    parameters: [{ id: 'channels', default: 2 }],
    portResolution: { status: 'pending' } };
  const port = { type: 'audio', sample_format: 'f32', channels: 'param:channels',
    block_size: 'param:frames', sample_rate: 48000 };
  const before = JSON.stringify({ port, data });
  expect(portSignature(port, data)).toBe('配置：audio · f32 · 6ch · 96帧 · 48000Hz · 连线校验中');
  expect(JSON.stringify({ port, data })).toBe(before);
  expect(portSignature({ ...port, block_size: 'in:block_size*param:factor' }, data))
    .toContain('块长解析中');
  expect(portSignature({ ...port, channels: 'param:channels*2' }, data)).toContain('通道解析中');
  expect(portSignature({ ...port, channels: -1, block_size: 0 }, data)).toContain('-1ch · 0帧');
  expect(portSignature({ ...port, sample_format: undefined, format: 'i16' }, data)).toContain('i16');
});

test('旧控制连线保留禁连接锚点，不授予普通配置 bindable', () => {
  const data = { ...node.data };
  data.interfaces = interfaceState({ id: 'host', data }, [
    { source: 'source', target: 'host', sourceHandle: 'ctl:level', targetHandle: 'ctl:samples', type: 'control' },
  ]);
  act(() => root.render(<OrpheusNode id="host" data={data} />));
  expect(container.querySelector('[data-handle="ctl:samples"]').dataset.connectable).toBe('false');
  expect(data.parameters[0].bindable).toBeUndefined();
});

test('保存重载布局显露，不混入算法参数；复制粘贴保留节点 UI', async () => {
  const ui = { exposedParameters: ['ready'], exposedPorts: ['out'], exposedBulkSlots: ['samples'] };
  const doc = { graph: { nodes: [{ id: 'host', component: 'test.host', params: { mode: 0 }, position: { x: 10, y: 20 } }], connections: [] },
    layout: { viewport: { zoom: 1 }, node_ui: { main: { host: ui } } } };
  const { views } = docToViews(doc, catalog);
  expect(views.main.nodes[0].data.interfaceUi).toEqual(ui);
  expect(views.main.nodes[0].data.bulkSlots).toHaveLength(1);
  const saved = viewsToDoc(views, [], doc);
  expect(saved.graph.nodes[0].params).toEqual({ mode: 0 });
  expect(saved.layout.viewport).toEqual({ zoom: 1 });
  expect(saved.layout.node_ui.main.host).toEqual(ui);
  expect((await docToViewsAsync(saved, catalog)).views.main.nodes[0].data.interfaceUi).toEqual(ui);
  const pasted = pasteFlowSelection(views.main, copyFlowSelection(views.main, ['host']));
  expect(pasted.nodes[1].data.interfaceUi).toEqual(ui);
});

test('普通公开配置 input 不自动提升 bindable，显式能力保留', () => {
  const sub = subCatalogEntry({ id: 'test', public_parameters: [
    { id: 'config', direction: 'input' }, { id: 'control', direction: 'input', bindable: true },
    { id: 'meter', direction: 'output', control_source: true },
  ] });
  expect(sub.parameters[0].bindable).toBeUndefined();
  expect(sub.parameters[1].bindable).toBe(true);
  expect(sub.parameters[2]).toMatchObject({ access: 'read', readback: true, control_source: true });
  expect(canEditParameter(sub.parameters[2])).toBe(false);
});

test('普通可写配置可导出，不要求 bindable，不包含只读输入', () => {
  const onAddParameter = jest.fn();
  act(() => root.render(<SubPortsPanel sub={{ id: 'sub', name: '子图', ports: [] }}
    viewNodes={[node]} catalogById={{ 'test.host': catalog[0] }} onAddParameter={onAddParameter} />));
  const select = container.querySelectorAll('select')[3];
  expect(select.querySelector('[value="host:legacy"]')).not.toBeNull();
  expect(select.querySelector('[value="host:valid"]')).toBeNull();
  act(() => {
    select.value = 'host:legacy';
    select.dispatchEvent(new Event('change', { bubbles: true }));
  });

  act(() => [...container.querySelectorAll('button')].at(-1).click());
  expect(onAddParameter).toHaveBeenCalledWith('input', 'host:legacy', parameters[4]);
  expect(onAddParameter.mock.calls[0][2].bindable).toBeUndefined();
});

test('公开音频候选复用后端展开端口，允许递归引用且不使用过期选择', () => {
  const onAddPort = jest.fn();
  const nested = { id: 'nested', data: { component: 'sub:inner', ports: [
    { id: 'in5', direction: 'input', resolution: { status: 'resolved' } },
  ] } };
  const render = (viewNodes) => act(() => root.render(<SubPortsPanel
    sub={{ id: 'outer', name: '外层', ports: [] }} viewNodes={viewNodes} onAddPort={onAddPort} />));
  render([nested]);
  const select = container.querySelectorAll('select')[1];
  expect(select.querySelector('[value="nested:in5"]')).not.toBeNull();
  act(() => { select.value = 'nested:in5'; select.dispatchEvent(new Event('change', { bubbles: true })); });
  expect(container.querySelector('.subport-add button').disabled).toBe(false);
  render([{ ...nested, data: { ...nested.data, ports: [] } }]);
  expect(container.querySelector('.subport-add button').disabled).toBe(true);
  act(() => container.querySelector('.subport-add button').click());
  expect(onAddPort).not.toHaveBeenCalled();
});

test.each(['setting', 'probe', undefined])('全局参数页宿主 ready 保留读写声明，但不直接编辑交付状态（kind=%s）', (kind) => {
  const onNodeParamChange = jest.fn();
  const component = { ...catalog[0], parameters: [
    { ...parameters[1], kind }, { ...parameters[2], kind: 'probe' },
    { ...parameters[3], kind: 'probe' },
  ] };
  act(() => root.render(<ParamBrowser projectName="mock" views={{ main: { nodes: [node], edges: [] } }}
    catalogById={{ 'test.host': component }} rt={{ running: false, probes: {} }} presets={[]}
    onNodeParamChange={onNodeParamChange} />));
  const readyField = container.querySelector('.pb-delivery-status');
  expect(readyField.textContent).toContain('ready');
  expect(readyField.textContent).toContain('可读写');
  expect(readyField.textContent).toContain('此面板不直接写入');
  expect(readyField.querySelector('input')).toBeNull();
  expect(onNodeParamChange).not.toHaveBeenCalled();
  for (const id of ['valid', 'missing_blocks']) {
    const row = [...container.querySelectorAll('.pb-probe')].find((element) => element.textContent.includes(id));
    expect(row.textContent).toContain('只读');
    expect(row.querySelector('input')).toBeNull();
  }
});

test('普通 readback 可读写配置仍能编辑，只有声明的宿主握手被隔离', () => {
  const component = { ...catalog[0], ports: [], bulk_slots: [], parameters: [parameters[1]] };
  const onNodeParamChange = jest.fn();
  act(() => root.render(<ParamBrowser projectName="mock" views={{ main: { nodes: [node], edges: [] } }}
    catalogById={{ 'test.host': component }} rt={{ running: false, probes: {} }} presets={[]}
    onNodeParamChange={onNodeParamChange} />));
  const checkbox = container.querySelector('.param-field input[type="checkbox"]');
  expect(checkbox.disabled).toBe(false);
  act(() => checkbox.click());
  expect(onNodeParamChange).toHaveBeenCalledWith('main', 'host', 'ready', true, 'host');
});

test('私有BULK只有真实槽身份，保留设计初值编辑与预设键', () => {
  const initialization = { id: 'coefs_init', name: '系数', type: 'string',
    kind: 'bulk', access: 'read_write', default: '1, 0',
    bulk: { slot_key: 'coefs' } };
  const component = { id: 'test.resource', parameters: [initialization], bulk_slots: [
    { id: 'coefs', name: '系数', type: 'float', count: 2, access: 'read_write' },
  ] };
  const onNodeParamChange = jest.fn();
  const onSavePreset = jest.fn();
  act(() => root.render(<ParamBrowser projectName="mock"
    views={{ main: { nodes: [{ id: 'resource', data: { component: component.id, params: {} } }] } }}
    catalogById={{ [component.id]: component }} rt={{ running: false, probes: {} }} presets={[]}
    onNodeParamChange={onNodeParamChange} onSavePreset={onSavePreset} />));
  expect(componentDataPoints(component)).toEqual([
    { ...component.bulk_slots[0], runtime: true, initialization },
  ]);
  expect(container.querySelectorAll('.pb-row')).toHaveLength(1);
  const input = container.querySelector('.pb-bulk-initialization input[type="text"]');
  expect(input.value).toBe('1, 0');
  expect(input.disabled).toBe(false);
  const prompt = jest.spyOn(window, 'prompt').mockReturnValue('初值');
  try {
    act(() => [...container.querySelectorAll('button')]
      .find((button) => button.textContent === '保存当前为预设').click());
    expect(onSavePreset.mock.calls[0][1].nodes[0].bulk).toEqual({ coefs_init: [1, 0] });
  } finally {
    prompt.mockRestore();
  }
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
  act(() => {
    setter.call(input, '0.5, 0.25');
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
  expect(onNodeParamChange).toHaveBeenCalledWith(
    'main', 'resource', 'coefs_init', '0.5, 0.25', 'resource');
});

test('普通同名配置与BULK不是初始化别名，不按名字误合并', () => {
  expect(componentDataPoints(catalog[0]).filter((point) => point.id === 'samples'))
    .toHaveLength(2);
  expect(componentDataPoints()).toEqual([]);
});

test('实际 ready=true 仅作为观测显示，旧设计值保存时归一为初始化 false', () => {
  const data = { ...node.data, params: { mode: 0, ready: true }, probe: { ready: true } };
  const onParamChange = jest.fn();
  act(() => root.render(<ParamPanel node={{ ...node, data }} viewKey="main" onParamChange={onParamChange} />));
  const checkbox = container.querySelector('[data-interface="parameter:ready"] .param-field input');
  expect(checkbox.checked).toBe(true);
  expect(checkbox.disabled).toBe(true);
  expect(container.querySelector('[data-interface="parameter:ready"]').textContent).toContain('宿主交付：true');
  act(() => checkbox.click());
  expect(onParamChange).not.toHaveBeenCalled();
  expect(canEditParameter(parameters[1])).toBe(true);
  expect(canEditDesignParameter(parameters[1], data)).toBe(false);
  const views = { main: { nodes: [{ ...node, position: { x: 10, y: 20 }, data }], edges: [] } };
  const saved = viewsToDoc(views, [], {});
  expect(saved.graph.nodes[0].params.ready).toBe(false);
  expect(data.params.ready).toBe(true);
  expect(docToViews(saved, catalog).views.main.nodes[0].data.params.ready).toBe(false);
});

test('布局引用输入经显露保存转为独立内嵌布局，不混合 file/node_ui', () => {
  const document = { graph: { nodes: [
    { id: 'host', component: 'test.host', params: { mode: 0 } },
  ], connections: [] }, layout: { file: 'custom.layout.yaml' } };
  const { views } = docToViews(document, catalog);
  expect(views.main.nodes[0].data.interfaceUi).toBeUndefined();
  views.main.nodes[0].data.interfaceUi = { exposedPorts: ['samples'] };
  const saved = viewsToDoc(views, [], document);
  expect(saved.layout).not.toHaveProperty('file');
  expect(document.layout).toEqual({ file: 'custom.layout.yaml' });
  expect(docToViews(saved, catalog).views.main.nodes[0].data.interfaceUi.exposedPorts).toEqual(['samples']);
});

test('全局参数页即使实时会话运行且数量正确，也不能提交宿主绑定 PCM 槽', () => {
  const component = { ...catalog[0], bulk_slots: [{ ...catalog[0].bulk_slots[0], count: 16 }] };
  const onWriteBulk = jest.fn();
  act(() => root.render(<ParamBrowser projectName="mock" views={{ main: { nodes: [node], edges: [] } }}
    catalogById={{ 'test.host': component }} rt={{ running: true, probes: {} }} presets={[]}
    onWriteBulk={onWriteBulk} />));
  const write = container.querySelector('.pb-write');
  const input = write.closest('.pb-bulk').querySelector('input[type="text"]');
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
  act(() => {
    setter.call(input, Array(16).fill(0).join(', '));
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
  expect(write.disabled).toBe(true);
  expect(write.closest('.pb-bulk').textContent).toContain('此面板不提交音频');
  act(() => write.click());
  expect(onWriteBulk).not.toHaveBeenCalled();
});

test('new device input exposes an unconnected output while legacy hidden choices stay intact', () => {
  const out = { id: 'out', direction: 'output', type: 'audio', sample_format: 'f32', channels: 2, drive_port_no: 1 };
  const data = { component: 'orpheus.builtin.device_in', clockSource: true, ports: [out], parameters: [],
    declaredInterfaces: true, flowMode: 'task_sequence' };
  const source = { id: 'input', data };
  expect(initialInterfaceUi(data.ports)).toEqual({ exposedPorts: [] });
  expect(interfaceState(source).exposedPorts).toEqual(['out']);
  act(() => root.render(<OrpheusNode id={source.id} data={data} />));
  expect(container.querySelector('[data-handle="out"]')).not.toBeNull();
  const hidden = { ...source, data: { ...data, interfaceUi: { exposedPorts: [] } } };
  expect(interfaceState(hidden).requiredPorts).toEqual(['out']);
  expect(interfaceState(hidden).exposedPorts).toEqual(['out']);
  expect(updateInterfaceUi(hidden, [], 'exposedPorts', 'out', false)).toEqual({ exposedPorts: [] });
  expect(interfaceState(hidden, [{ source: 'input', sourceHandle: 'out', target: 'sink', targetHandle: 'in' }]).exposedPorts).toEqual(['out']);
  act(() => root.render(<ParamPanel node={hidden} viewKey="main" />));
  const checkbox = container.querySelector('[data-interface="port:out"] input[type="checkbox"]');
  expect(checkbox.checked).toBe(true);
  expect(checkbox.disabled).toBe(true);
});

test('primary pins are always visible; explicit auxiliary choices survive layout without wire locks', () => {
  const ports = [{ id: 'a', type: 'audio', direction: 'output' },
    { id: 'b', type: 'trigger', direction: 'output' },
    { id: 'adjust', type: 'bulk', direction: 'input', ui_role: 'auxiliary' },
    { id: 'data', type: 'bulk', direction: 'input', timing: 'latest', optional: true }];
  const source = { id: 'source', data: { ports, clockSource: true } };
  expect(initialInterfaceUi(ports)).toEqual({ exposedPorts: [] });
  expect(interfaceState(source).exposedPorts).toEqual(['a', 'b', 'data']);
  expect(updateInterfaceUi(source, [], 'exposedPorts', 'a', false)).toEqual({});
  const connected = [{ source: 'upstream', sourceHandle: 'out', target: 'source', targetHandle: 'adjust' }];
  expect(interfaceState(source, connected).exposedPorts).toEqual(['a', 'b', 'data', 'adjust']);
  expect(updateInterfaceUi(source, connected, 'exposedPorts', 'adjust', false)).toEqual({});
  const explicit = { ...source, data: { ...source.data, interfaceUi: { exposedPorts: [] } } };
  expect(interfaceState(explicit).exposedPorts).toEqual(['a', 'b', 'data']);
  const saved = updateInterfaceUi(explicit, [], 'exposedPorts', 'adjust', true);
  expect(saved).toEqual({ exposedPorts: ['adjust'] });
  expect(interfaceState({ ...explicit, data: { ...explicit.data, interfaceUi: saved } }).exposedPorts)
    .toEqual(['a', 'b', 'data', 'adjust']);
  expect(interfaceState({ ...explicit, data: { ...explicit.data, highlightedEndpoint: { kind: 'audio', id: 'adjust' } } }).exposedPorts)
    .toContain('adjust');
  expect(interfaceState({ ...explicit, data: { ...explicit.data, exportedAudioPorts: { adjust: {} } } }).exposedPorts)
    .toContain('adjust');
  expect(interfaceState({ ...explicit, data: { ...explicit.data, stepCandidatePorts: ['adjust'] } }).exposedPorts)
    .toContain('adjust');
  expect(interfaceState(explicit).exposedPorts).not.toContain('adjust');
});

test('dynamic ports inherit declared presentation and old empty layouts never hide primary pins', () => {
  const component = { ports: [
    { id: 'out', type: 'audio', direction: 'output', count: 'param:n', optional: true },
    { id: 'aux', type: 'bulk', direction: 'input', count: 'param:n', optional: true, ui_role: 'auxiliary' },
  ] };
  const source = { id: 'node', data: { ports: resolvePorts(component, { n: 2 }), interfaceUi: { exposedPorts: ['aux1'] } } };
  expect(interfaceState(source).exposedPorts).toEqual(['out0', 'out1', 'aux1']);
  const next = { ...source, data: { ...source.data, ports: resolvePorts(component, { n: 3 }) } };
  expect(interfaceState(next).exposedPorts).toEqual(['out0', 'out1', 'out2', 'aux1']);
  expect(resolvePorts(component, { n: 0 })).toEqual([]);
});

test('disconnecting the final wire from a single input composite never hides its handle', () => {
  const ports = [{ id: 'in', direction: 'input', type: 'audio', maps_to: 'inner:in' },
    { id: 'out1', direction: 'output', type: 'audio' }, { id: 'out2', direction: 'output', type: 'audio' }];
  const sub = { id: 'sub', data: { component: 'sub:example', ports, parameters: [], interfaceUi: { exposedPorts: [] } } };
  const before = interfaceState(sub, [{ source: 'source', sourceHandle: 'out', target: 'sub', targetHandle: 'in' }]);
  expect(before.lockedPorts).toEqual(['in']);
  expect(before.exposedPorts).toEqual(['in', 'out1', 'out2']);
  const after = interfaceState(sub, []);
  expect(after.lockedPorts).toEqual([]);
  expect(after.exposedPorts).toEqual(['in', 'out1', 'out2']);
  act(() => root.render(<OrpheusNode id={sub.id} data={{ ...sub.data, interfaces: after }} />));
  expect(container.querySelector('[data-handle="in"]')).not.toBeNull();
  expect(container.querySelector('[data-handle="out1"]')).not.toBeNull();
});


test('bulk signatures show declared logical shape and unit instead of PCM storage', () => {
  const rpm = { id: 'rpm', type: 'bulk', channels: 1, block_size: 1, semantic: 'scalar',
    shape: [], sample_format: 'f32', unit: 'rpm' };
  const matrix = { id: 'w', type: 'bulk', channels: 3, frames: 2, semantic: 'matrix',
    shape: [2,3], sample_format: 'f32', resolution: { status: 'resolved' } };
  expect(portSignature(rpm, {})).toBe('标量 · f32 · rpm');
  expect(portSignature(rpm, {}, true)).toBe('标量 · rpm');
  expect(portSignature(matrix, {})).toBe('矩阵 · [2×3] · f32');
  expect(portSignature({ ...matrix, semantic: undefined, shape: undefined }, {})).toBe('数据数组 · 6 项 · f32');
  expect(portSignature({ ...matrix, shape: ['param:r', 3] }, { params: { r: 2 } })).toBe('矩阵 · [2×3] · f32');
  expect(portSignature({ ...matrix, shape: ['2*param:r', 3] }, { params: { r: 1 } })).toBe('矩阵 · [2×3] · f32');
  expect(portSignature({ ...matrix, shape: ['2*param:r', 3] }, {})).toBe('矩阵 · 6 项 · f32');
});


test('explicit logical complex stream shape excludes the time axis; unlabeled stereo stays PCM', () => {
  const stream={type:'audio',logical_type:'complex<f32>',semantic:'scalar',shape:[],channels:2,frames:24,
    sample_rate:48000,sample_format:'f32',resolution:{status:'resolved'}};
  const text=portSignature(stream,{});
  expect(text).toContain('complex<f32>');expect(text).toContain('复数流');expect(text).toContain('24帧');
  expect(portSignature(stream,{},true)).toBe('复数流 · 24帧');
  expect(text).toContain('48000Hz');expect(text).toContain('每帧 2 个 f32 存储字');expect(text).not.toContain('2ch');
  const old={...stream};delete old.logical_type;delete old.semantic;delete old.shape;
  expect(portSignature(old,{})).toBe('audio · f32 · 2ch · 24帧 · 48000Hz');
  const weights={type:'bulk',logical_type:'complex<f32>',semantic:'matrix',shape:[2,3],channels:6,frames:2,sample_format:'f32'};
  expect(portSignature(weights,{})).toContain('[2×3] · complex<f32> · 12 个 f32 存储字');
  expect(portSignature(weights,{})).not.toContain('帧');
  expect(portSignature(weights,{},true)).toBe('复数矩阵 · 2×3');
  expect(portSignature({...weights,semantic:'scalar',shape:[],channels:1,frames:2},{},true)).toBe('复数标量');
  expect(portSignature({...weights,semantic:'vector',shape:[3],channels:2,frames:3},{},true)).toBe('复数向量 · 3');
  expect(portSignature({...stream,semantic:'vector',shape:[2],channels:4},{},true)).toBe('复数向量流 · 2 · 24帧');
  expect(portSignature({...weights,logical_type:'f32',shape:[2,3],channels:3,frames:2},{},true)).toBe('矩阵 · 2×3');
  expect(portSignature({...stream,semantic:'matrix',shape:[2,3],channels:12},{},true)).toBe('复数矩阵流 · 2×3 · 24帧');
});

test('connection checks explicit logical contracts without rejecting an untyped compatible peer',()=>{
 const complex={id:'out',type:'audio',logical_type:'complex<f32>',sample_format:'f32',semantic:'scalar',shape:[],channels:2};
 const real={id:'in',type:'audio',logical_type:'f32',sample_format:'f32',semantic:'vector',shape:[2],channels:2};
 const connection={source:'a',sourceHandle:'out',target:'b',targetHandle:'in'};
 const check=(a,b)=>validateTriggerConnection([{id:'a',data:{ports:[a]}},{id:'b',data:{ports:[b]}}],connection);
 expect(check(complex,real)).toContain('逻辑类型不匹配');
 expect(check(complex,{id:'in',type:'audio',sample_format:'f32',channels:2})).toBeNull();
 expect(check(complex,{...complex,id:'in'})).toBeNull();
 expect(check({...complex,unit:'V'},{...complex,id:'in',unit:'A'})).toContain('逻辑数据声明不匹配');
});


test('fixed spectral blocks preserve logical dimensions and physical RI indexing',()=>{
 const hc={type:'audio',sample_format:'f32',channels:3,frames:16,logical_type:'complex<f32>',
    semantic:'tensor',shape:[2,5,3],logical_layout:'halfcomplex',axes:['batch','bin','channel']};
 const desc=bulkDescriptor(hc,{});
 expect(desc).toMatchObject({shape:[2,5,3],storageCount:48,count:30,logicalComplex:true,complex:false,wholeBlock:true});
 expect(desc.summary).toContain('2\u00d75\u00d73');
 expect(desc.summary).not.toContain('16');
 expect(physicalElementLabel(0,desc)).toBe('[0,0,0] Re');
 expect(physicalElementLabel(3,desc)).toBe('[0,1,0] Re');
 expect(physicalElementLabel(21,desc)).toBe('[0,1,0] Im');
 expect(physicalElementLabel(24,desc)).toBe('[1,0,0] Re');
 const ri=bulkDescriptor({...hc,type:'bulk',logical_layout:'ri_split_channels',frames:20},{});
 expect(physicalElementLabel(3,ri)).toBe('[0,0,0] Im');
 expect(physicalElementLabel(6,ri)).toBe('[0,1,0] Re');
 expect(bulkDescriptor({...hc,shape:[2,'rfft_bins:param:fft_size',3]}, {params:{fft_size:8}}).shape).toEqual([2,5,3]);
 expect(bulkDescriptor({type:'bulk',logical_type:'bool',semantic:'scalar',shape:[],channels:1,frames:1},{}).summary).toContain('\u5e03\u5c14');
});
