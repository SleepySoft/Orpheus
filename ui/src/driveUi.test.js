import React from 'react';
import { createRoot } from 'react-dom/client';
import { act } from 'react';
import ProjectSettings from './ProjectSettings';
import OrpheusNode from './OrpheusNode';
import DriveEdge from './DriveEdge';
import SignalLegend from './SignalLegend';
import ParamPanel from './ParamPanel';
import NodeIdentity from './NodeIdentity';
import { NodeActionsContext } from './NodeActionsContext';

jest.mock('./nodeWidgets', () => ({ NODE_WIDGETS: {} }));
jest.mock('reactflow', () => ({
  Handle: ({ id, type, position, className, style, isConnectable }) => <span data-handle={id}
    data-direction={type} data-position={position} data-connectable={String(isConnectable)}
    className={className} style={style} />,
  Position: { Left: 'left', Right: 'right', Top: 'top' },
  NodeResizer: () => null,
  useUpdateNodeInternals: () => jest.fn(),
  BaseEdge: () => null,
  EdgeLabelRenderer: ({ children }) => <foreignObject>{children}</foreignObject>,
  getBezierPath: () => ['', 0, 0],
}));

let container;
let root;
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  container = window.document.createElement('div');
  window.document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

test('执行编排选择器默认兼容模式，主动启用后保存 task_sequence', () => {
  const onSave = jest.fn();
  act(() => root.render(<ProjectSettings doc={{}} onSave={onSave} onClose={() => {}} />));
  const select = container.querySelector('#project-flow-mode');
  expect(select.value).toBe('dataflow');
  act(() => {
    select.value = 'task_sequence';
    select.dispatchEvent(new Event('change', { bubbles: true }));
  });
  const save = Array.from(container.querySelectorAll('button')).find((button) => button.textContent.includes('保存'));
  act(() => save.click());
  expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ flow_mode: 'task_sequence' }));
});

test('旧工程保存设置不强制写入默认模式', () => {
  const onSave = jest.fn();
  act(() => root.render(<ProjectSettings doc={{}} onSave={onSave} onClose={() => {}} />));
  const save = Array.from(container.querySelectorAll('button')).find((button) => button.textContent.includes('保存'));
  act(() => save.click());
  expect(onSave.mock.calls[0][0]).not.toHaveProperty('flow_mode');
});

test('虚拟执行 Handle 随模式切换挂载；时钟源不出现执行输入', () => {
  const render = (flowMode, clockSource = false) => act(() => root.render(
    <NodeActionsContext.Provider value={{ showControlLinks: false }}>
      <OrpheusNode id="test" data={{ component: 'test.atomic', flowMode, clockSource,
        interfaceUi: { exposedPorts: ['in', 'out'] },
        ports: [{ id: 'in', direction: 'input' }, { id: 'out', direction: 'output' }] }} />
    </NodeActionsContext.Provider>
  ));
  render('dataflow');
  expect(container.querySelectorAll('[data-handle^="drv:"]')).toHaveLength(0);
  render('task_sequence');
  expect(container.querySelector('[data-handle="drv:in"]').dataset.direction).toBe('target');
  expect(container.querySelector('[data-handle="drv:out"]').dataset.direction).toBe('source');
  render('task_sequence', true);
  expect(container.querySelector('[data-handle="drv:in"]')).toBeNull();
  expect(container.querySelector('[data-handle="drv:out"]')).not.toBeNull();
  render('dataflow');
  expect(container.querySelectorAll('[data-handle^="drv:"]')).toHaveLength(0);
  expect(container.querySelectorAll('[data-handle]')).toHaveLength(2);
});

test('执行边显式展示非默认节拍与默认相位，默认边保持简洁', () => {
  act(() => root.render(<svg><DriveEdge id="drive" data={{ every: 2 }} /></svg>));
  expect(container.textContent).toContain('每2次·相位1');
  act(() => root.render(<svg><DriveEdge id="drive" data={{ every: 3, phase: 0 }} /></svg>));
  expect(container.textContent).toContain('每3次·相位0');
  act(() => root.render(<svg><DriveEdge id="drive" /></svg>));
  expect(container.textContent).toBe('驱动 →');
});

test('复合组件渲染可调用的执行输入和输出', () => {
  act(() => root.render(
    <NodeActionsContext.Provider value={{ showControlLinks: false }}>
      <OrpheusNode id="chain" data={{ component: 'sub:test.chain', flowMode: 'task_sequence' }} />
    </NodeActionsContext.Provider>
  ));
  expect(container.querySelector('[data-handle="drv:in"]')).not.toBeNull();
  expect(container.querySelector('[data-handle="drv:out"]')).not.toBeNull();
});

test('执行图例仅在任务驱动模式显示，不依赖参数控制开关', () => {
  act(() => root.render(<SignalLegend flowMode="dataflow" showControlLinks={false} />));
  expect(container.textContent).toBe('音频');
  act(() => root.render(<SignalLegend flowMode="task_sequence" showControlLinks={false} />));
  expect(container.querySelector('.legend-drive').textContent).toBe('驱动（连线）');
  expect(container.querySelector('.legend-control')).toBeNull();
  act(() => root.render(<SignalLegend flowMode="task_sequence" showControlLinks />));
  expect(container.textContent).toBe('音频控制驱动（连线）');
  act(() => root.render(<SignalLegend flowMode="dataflow" showControlLinks />));
  expect(container.textContent).toBe('音频控制');
});

test('纯驱动源是无PCM端口的触发标记，不渲染普通算法节点', () => {
  const showResources = jest.fn();
  act(() => root.render(
    <NodeActionsContext.Provider value={{ showControlLinks: false, showResources }}>
      <OrpheusNode id="trigger" data={{ label: '100Hz触发', component: 'orpheus.builtin.task_source',
        declaredInterfaces: true, flowMode: 'task_sequence', clockSource: true,
        params: { frequency_hz: 100 }, ports: [
          { id: 'out', type: 'trigger', direction: 'output', drive_port_no: 1 },
        ] }} />
    </NodeActionsContext.Provider>
  ));
  expect(container.querySelector('.drive-source-marker').textContent).toContain('纯触发 · 100 Hz');
  expect(container.querySelector('.orpheus-node')).toBeNull();
  expect(container.querySelectorAll('[data-handle]')).toHaveLength(1);
  expect(container.querySelector('[data-handle="out"]')).not.toBeNull();
  expect(container.querySelector('[data-handle="drv:out"]')).toBeNull();
  expect(container.textContent).toContain('驱动 1');
  expect(container.textContent).toContain('从 out 触发口连接目标驱动入口');
  expect(container.querySelector('.drive-source-marker').title).not.toContain('锚点');
  act(() => container.querySelector('[aria-label="浏览组件资源"]').click());
  expect(showResources).toHaveBeenCalledWith('orpheus.builtin.task_source', expect.objectContaining({
    id: 'trigger', params: { frequency_hz: 100 },
  }));
});

test('纯驱动源按模式显示接口连线或设置入口，不依赖旧驱动开关', () => {
  const render = (flowMode, driveEditable) => act(() => root.render(
    <NodeActionsContext.Provider value={{ driveEditable }}>
      <OrpheusNode id="trigger" data={{ component: 'orpheus.builtin.task_source',
        declaredInterfaces: true, flowMode, clockSource: true,
        ports: [{ id: 'out', type: 'trigger', direction: 'output', drive_port_no: 1 }] }} />
    </NodeActionsContext.Provider>
  ));
  render('dataflow', false);
  expect(container.textContent).toContain('请在工程设置中启用显式驱动');
  render('task_sequence', true);
  expect(container.textContent).toContain('从 out 触发口连接目标驱动入口');
  expect(container.querySelector('[data-handle="out"]')).not.toBeNull();
  expect(container.querySelector('[data-handle="drv:out"]')).toBeNull();
  render('task_sequence', false);
  expect(container.querySelector('[data-handle="out"]')).not.toBeNull();
});

test('纯宿主Buffer独立于时钟源呈现方向、通道和块长', () => {
  const render = (mode) => act(() => root.render(
    <OrpheusNode id="host" data={{ component: 'orpheus.builtin.host_audio',
      clockSource: false, flowMode: 'task_sequence', blockSize: 32,
      interfaceUi: { exposedPorts: ['in', 'out'] },
      params: { channels: 30, mode }, ports: [
        { id: 'in', type: 'audio', direction: 'input', channels: 'param:channels',
          host_binding: { slot: 'samples', access: 'read', status: 'valid', when: { mode: 1 } } },
        { id: 'out', type: 'audio', direction: 'output', channels: 'param:channels',
          host_binding: { slot: 'samples', access: 'write', status: 'ready', when: { mode: 0 } } },
      ].map((port) => ({ ...port, channels: 30, frames: 32, sample_format: 'f32',
        resolution: { status: 'resolved' } })) }} />
  ));
  render(0);
  expect(container.querySelector('.source-buffer-summary').textContent).toContain('输入 Buffer30ch × 32帧');
  expect(container.textContent).toContain('无上游时可由宿主交付');
  expect(container.textContent).toContain('独立驱动');
  expect(container.textContent).toContain('生成代码含适配 TODO');
  render(1);
  expect(container.querySelector('.source-buffer-summary').textContent).toContain('输出 Buffer30ch × 32帧');
  expect(container.textContent).toContain('宿主读取');
  expect(container.textContent).not.toContain('时钟源');
});

test('旧式驱动使用专用引脚，音频端口及Buffer展示独立', () => {
  const render = (source) => act(() => root.render(
    <NodeActionsContext.Provider value={{ showControlLinks: false }}>
      <OrpheusNode id="audio" data={{ label: '音频源', component: source
        ? 'orpheus.builtin.buffer_source' : 'orpheus.builtin.gain',
        flowMode: 'task_sequence', clockSource: source, blockSize: 32, params: { channels: 2 },
        interfaceUi: { exposedPorts: ['out'] },
        ports: [{ id: 'out', type: 'audio', direction: 'output', channels: 2, frames: 32,
          sample_format: 'f32', resolution: { status: 'resolved' } }] }} />
    </NodeActionsContext.Provider>
  ));
  render(true);
  expect(container.querySelector('.source-buffer-summary').textContent).toContain('2ch × 32帧');
  expect(container.querySelector('[data-handle="out"]').dataset.direction).toBe('source');
  expect(container.querySelector('[data-handle="drv:out"]').dataset.position).toBe('right');
  expect(container.querySelector('[data-handle="drv:out"]').classList.contains('legacy-drive-pin')).toBe(true);
  render(false);
  expect(container.querySelector('[data-handle="drv:in"]').dataset.position).toBe('top');
  expect(container.querySelector('.node-drive')).toBeNull();
  expect(container.querySelector('.node-drive-anchors')).toBeNull();
  expect(container.querySelector('.drive-entry-anchor')).toBeNull();
});

test('圆点标记归属，驱动引脚仅在可编辑时接受连接', () => {
  const render = (driveEditable) => act(() => root.render(
    <NodeActionsContext.Provider value={{ showControlLinks: false, driveEditable }}>
      <OrpheusNode id="gain" data={{ component: 'orpheus.builtin.gain', flowMode: 'task_sequence',
        driveMemberships: [{ id: 'clock:1:0', color: 'red', label: '100Hz入口' }] }} />
    </NodeActionsContext.Provider>
  ));
  render(false);
  expect(container.querySelector('.drive-domain-dot').title).toBe('100Hz入口');
  expect(container.querySelector('.drive-domain-dot').style.backgroundColor).toBe('red');
  expect(container.querySelector('[data-handle="drv:in"]').dataset.connectable).toBe('false');
  render(true);
  expect(container.querySelector('[data-handle="drv:in"]').dataset.connectable).toBe('true');
  expect(container.querySelector('[data-handle="drv:out"]').dataset.connectable).toBe('false');
});

test('驱动箭头编辑分频，拒绝非法相位并提交有效配置', () => {
  const onTimingChange = jest.fn();
  act(() => root.render(<svg><DriveEdge id="drive" data={{ every: 2, phase: 1, onTimingChange }} /></svg>));
  act(() => container.querySelector('.drive-timing-button').click());
  const input = container.querySelector('[aria-label="驱动相位"]');
  const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
  act(() => {
    setValue.call(input, '2');
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
  act(() => container.querySelector('form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })));
  expect(onTimingChange).not.toHaveBeenCalled();
  expect(container.querySelector('[role="alert"]')).not.toBeNull();
  act(() => {
    setValue.call(input, '0');
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
  act(() => container.querySelector('form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })));
  expect(onTimingChange).toHaveBeenCalledWith({ every: 2, phase: 0 });
  expect(container.querySelector('form')).toBeNull();
});

test('显式驱动参数面板不再要求所属Task，纯驱动频率仍可编辑', () => {
  act(() => root.render(<ParamPanel flowMode="task_sequence" viewKey="main" node={{
    id: 'trigger', data: { component: 'orpheus.builtin.task_source', label: '纯驱动源',
      clockSource: true, params: { frequency_hz: 100 }, parameters: [{
        id: 'frequency_hz', name: '驱动频率', type: 'int', default: 100,
        readback: true, persistent: true,
      }],
    },
  }} onParamChange={jest.fn()} />));
  expect(container.textContent).not.toContain('所属 Task');
  expect(container.textContent).toContain('驱动源：宿主推进入口');
  expect(container.querySelector('input[type="number"]').value).toBe('100');
});

test('实例用途与组件标识可选择复制，工程用途的编辑入口单独提供', () => {
  const onParamChange = jest.fn();
  const onRenameNode = jest.fn();
  act(() => root.render(<NodeIdentity viewKey="main" node={{ id: 'test_node', data: {
    component: 'test.component', label: '测试节点', params: {}, parameters: [],
  } }} onRename={onRenameNode} />));
  for (const [name, value] of [
    ['实例 ID', 'test_node'], ['工程用途（label）', '测试节点'], ['组件 ID', 'test.component'],
  ]) {
    const input = container.querySelector(`input[aria-label="${name}"]`);
    expect(input.readOnly).toBe(true);
    expect(input.value).toBe(value);
    act(() => input.focus());
    expect(input.selectionStart).toBe(0);
    expect(input.selectionEnd).toBe(value.length);
  }
  expect(onParamChange).not.toHaveBeenCalled();
  act(() => container.querySelector('.identity-actions button').click());
  expect(onRenameNode).toHaveBeenCalledWith('test_node', window);
});

test('SourceTask 提示随编排模式切换显示，兼容 Task 模板仍保留', () => {
  act(() => root.render(<ProjectSettings doc={{}} onSave={() => {}} onClose={() => {}} />));
  expect(container.textContent).not.toContain('每个源（Source）生成独立的逻辑 Task');
  const select = container.querySelector('#project-flow-mode');
  act(() => {
    select.value = 'task_sequence';
    select.dispatchEvent(new Event('change', { bubbles: true }));
  });
  expect(container.textContent).toContain('每个源（Source）生成独立的逻辑 Task');
  expect(container.textContent).toContain('frequency_hz 覆盖模板块量子');
  expect(container.textContent).toContain('实际 Task 频率以编译后的 plan 为准');
  expect(container.querySelector('[aria-label="default 块长度"]')).not.toBeNull();
});

test('drive order badges preserve paired identifier and let source/target inspect actual edge',()=>{
 const inspectCallOrder=jest.fn();
 act(()=>root.render(<svg><DriveEdge id="wire" sourceX={0} sourceY={0} targetX={100} targetY={20} sourcePosition="right" targetPosition="left" data={{display:'labels',labelNumber:7,sourceSlot:0,targetSlot:0,localOrder:{ordinal:2,verified:true},inspectCallOrder}}/></svg>));
 expect(container.querySelector('.drive-label-source').textContent).toBe('驱动 7#2');
 expect(container.querySelector('.drive-label-target').textContent).toBe('驱动 7#2');
 act(()=>container.querySelector('.drive-label-source button').click());
 expect(inspectCallOrder).toHaveBeenCalledTimes(1);
});
