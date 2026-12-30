import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import Palette from './Palette';

const components = [
  { id: 'test.shared', name: '测试通用', category: '基础/测试' },
  { id: 'test.local', name: '测试定制', category: '基础/测试', project_local: true, user_owned: true },
  { id: 'test.owned', name: '测试私有', category: '音效/测试', user_owned: true },
  { id: 'test.imported', name: '重复定义', category: '工程/模型' },
  { id: 'test.hidden', name: '测试隐藏', ui_hidden: true, project_local: true },
];
const subsMeta = [
  { id: 'test.imported', name: '测试导入子组件', read_only: true },
  { id: 'test.editable', name: '测试自建子组件' },
];
let container;
let root;
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

const ids = () => Array.from(container.querySelectorAll('.palette-item-id'), (node) => node.textContent);
const section = (name) => container.querySelector(`button[aria-label="${name}"]`);
const render = (props = {}) => act(() => root.render(
  <Palette components={components} subsMeta={subsMeta} {...props} />
));

test('组件库提供源码组件创建入口，只读时禁用', () => {
  const onCreateSource = jest.fn();
  render({ onCreateSource });
  const create = container.querySelector('.palette-heading > button');
  expect(create.textContent).toContain('新建源码组件');
  act(() => create.click());
  expect(onCreateSource).toHaveBeenCalledTimes(1);
  render({ onCreateSource, readOnly: true });
  expect(container.querySelector('.palette-heading > button').disabled).toBe(true);
});

test('工程分组置顶且默认收起，展开去重并保留只读和全局管理规则', () => {
  const onDeleteSub = jest.fn();
  const onPromoteComponent = jest.fn();
  render({ onDeleteSub, onPromoteComponent });
  const headers = container.querySelectorAll('.palette-list > .palette-category > .palette-category-header');
  expect(headers[0]).toBe(section('工程子组件'));
  expect(headers[1]).toBe(section('工程定制组件'));
  expect(section('工程子组件').getAttribute('aria-expanded')).toBe('false');
  expect(ids()).toEqual(['test.shared']);
  act(() => section('工程子组件').click());
  act(() => section('工程定制组件').click());
  expect(ids()).toEqual(['sub:test.imported', 'sub:test.editable', 'test.local', 'test.owned', 'test.shared']);
  expect(section('工程子组件').parentElement.textContent).toContain('test.editable');
  expect(section('工程定制组件').parentElement.textContent).toContain('test.local');
  expect(section('基础').parentElement.contains(section('测试'))).toBe(true);
  const imported = container.querySelector('.palette-item');
  expect(imported.querySelector('.palette-item-del')).toBeNull();
  const editable = container.querySelectorAll('.palette-item')[1];
  act(() => editable.querySelector('.palette-item-del').click());
  expect(onDeleteSub).toHaveBeenCalledWith('sub:test.editable');
  const local = container.querySelectorAll('.palette-item')[2];
  expect(local.querySelector('.palette-manage')).toBeNull();
  const owned = container.querySelectorAll('.palette-item')[3];
  act(() => owned.querySelector('.palette-manage button').click());
  expect(onPromoteComponent).toHaveBeenCalledWith('test.owned');
  act(() => section('工程子组件').click());
  expect(ids()).not.toContain('sub:test.imported');
});

test('搜索包含收起的工程分组，过滤重复和隐藏项，拖拽ID不变', () => {
  render();
  const input = container.querySelector('input');
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, '测试');
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
  expect(ids()).toEqual(['sub:test.imported', 'sub:test.editable', 'test.local', 'test.owned', 'test.shared']);
  for (const [index, id] of [[0, 'sub:test.imported'], [2, 'test.local']]) {
    const transfer = { setData: jest.fn(), effectAllowed: '' };
    const event = new Event('dragstart', { bubbles: true });
    Object.defineProperty(event, 'dataTransfer', { value: transfer });
    act(() => container.querySelectorAll('.palette-item')[index].dispatchEvent(event));
    expect(transfer.setData).toHaveBeenCalledWith('application/orpheus-component', id);
    expect(transfer.effectAllowed).toBe('move');
  }
});

test('只有子组件时不误报后端无组件', () => {
  render({ components: [] });
  expect(section('工程子组件')).not.toBeNull();
  expect(container.textContent).not.toContain('后端未连接');
});

test('通用组件按功能顺序排列，未知分类仍可显示在末尾', () => {
  const categories = [
    '输入与输出', '路由与混音', '增益与动态', '滤波与均衡', '延迟与重采样',
    '频域处理', '测量与观测', '数学与数组', '控制与平滑', '驱动与缓冲',
    '自适应与降噪', '工程与平台',
  ];
  const items = [...categories].reverse().map((category, index) => ({
    id: `test.category${index}`, name: category, category,
  }));
  render({ components: [{ id: 'test.unknown', name: '外部', category: '外部扩展' }, ...items], subsMeta: [] });
  const headers = Array.from(
    container.querySelectorAll('.palette-list > .palette-category > .palette-category-header'),
    (node) => Array.from(node.childNodes).filter((child) => child.nodeType === Node.TEXT_NODE)
      .map((child) => child.textContent).join('').trim()
  );
  expect(headers).toEqual([...categories, '外部扩展']);
});

test('默认显示常用组件，展开高级，搜索仍覆盖全部并沿用分类与order', () => {
  const items = [
    { id: 'orpheus.builtin.host_audio', name: '测试高级', category: '输入与输出', order: 30, palette_level: 'advanced' },
    { id: 'late', name: '测试甲', category: '路由与混音', order: 20 },
    { id: 'first', name: '测试乙', category: '路由与混音', order: 10 },
    { id: 'only-advanced', name: '测试独立高级', category: '工程与平台', order: 10, palette_level: 'advanced' },
  ];
  render({ components: items, subsMeta: [] });
  expect(ids()).toEqual(['first', 'late']);
  expect(section('工程与平台')).toBeNull();
  const toggle = container.querySelector('input[type="checkbox"]');
  act(() => toggle.click());
  expect(ids()).toEqual(['orpheus.builtin.host_audio', 'first', 'late', 'only-advanced']);
  act(() => toggle.click());
  act(() => section('路由与混音').click());
  const input = container.querySelector('.palette-search');
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, '测试');
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
  expect(ids()).toEqual(['orpheus.builtin.host_audio', 'first', 'late', 'only-advanced']);
  expect(section('宿主数据入口').parentElement.textContent).toContain('orpheus.builtin.host_audio');
  expect(section('路由与混音').parentElement.textContent).toContain('first');
  expect(container.querySelectorAll('.palette-level')).toHaveLength(2);
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, '');
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
  expect(section('输入与输出')).toBeNull();
  expect(section('路由与混音').getAttribute('aria-expanded')).toBe('false');
});

test('工程私有高级组件不受公共库筛选影响', () => {
  render({ components: [{ id: 'local', name: '本工程', project_local: true, palette_level: 'advanced' }], subsMeta: [] });
  act(() => section('工程定制组件').click());
  expect(ids()).toEqual(['local']);
});


test('模型组件库把空的调试能力放在提示里，已声明的输入仍直接可见', () => {
  render({ graphKind: 'model', subsMeta: [], components: [
    { id: 'orpheus.builtin.timer', name: '定时器', source_capabilities: { debug_inputs: [] } },
    { id: 'orpheus.builtin.signal_gen', name: '信号源', source_capabilities: { debug_inputs: ['graph'] } },
  ] });
  expect(container.querySelector('.palette-item').title).toContain('当前无已声明调试输入');
  expect(container.textContent).not.toContain('当前无已声明调试输入');
  expect(container.textContent).toContain('调试输入：原图输入');
});

test('按源家族分类，但不凭组件类别推断调试能力', () => {
  render({ subsMeta: [], components: [
    { id: 'orpheus.builtin.trigger_divider', name: '分频器', category: '原分组' },
    { id: 'orpheus.builtin.sweep_gen', name: '扫频', source_family: 'test_signal', source_capabilities: { debug_inputs: ['graph'] } },
    { id: 'orpheus.builtin.wav_in', name: 'WAV', source_family: 'file_replay' },
    { id: 'orpheus.builtin.host_audio', name: '外部宿主', source_family: 'host_data', source_capabilities: { debug_inputs: ['host_replay'] } },
    { id: 'orpheus.builtin.buffer_source', name: '缓冲输入', source_capabilities: { debug_inputs: ['graph'], graph_input_kind: 'synthetic_injection' } },
    { id: 'orpheus.builtin.embed_in', name: '嵌入音频', source_capabilities: { generated_capture_replay: true } },
    { id: 'orpheus.builtin.sport_tdm_in', name: 'SPORT', source_family: 'hardware_audio', source_capabilities: { debug_inputs: [] } },
  ] });
  expect(section('节拍与触发').parentElement.textContent).toContain('分频器');
  expect(section('测试信号').parentElement.textContent).toContain('调试输入：原图输入');
  expect(section('文件回放').parentElement.textContent).not.toContain('调试输入');
  expect(section('宿主数据入口').parentElement.textContent).toContain('合成宿主输入');
  expect(section('宿主数据入口').parentElement.textContent).toContain('原图模式（合成注入）');
  expect(section('硬件音频入口').parentElement.textContent).toContain('当前无已声明调试输入');
  expect(section('硬件音频入口').parentElement.textContent).toContain('嵌入音频');
  expect(section('硬件音频入口').parentElement.textContent).toContain('生成宿主录制回放');
});


test('环境与平台组件置顶，模型实例和普通复合分组独立，通用分类排序不变', () => {
  render({ graphKind: 'environment', modelIds: new Set(['amp']), subsMeta: [
    { id: 'amp', name: '模型' }, { id: 'shared', name: '复用组件' },
  ], components: [
    { id: 'filt', category: '滤波与均衡', name: '滤波', graph_role: 'algorithm' },
    { id: 'gain', category: '增益与动态', name: '增益', graph_role: 'algorithm' },
    { id: 'device', category: '输入与输出', name: '设备', graph_role: 'environment', order: 1 },
    { id: 'bridge', category: '工程与平台', name: '访问桥', graph_role: 'environment', palette_level: 'advanced' },
    { id: 'local', category: '输入与输出', name: '环境定制', graph_role: 'environment', project_local: true, order: 2 },
  ] });
  const headers = container.querySelectorAll('.palette-list > .palette-category > .palette-category-header');
  expect(headers[0]).toBe(section('环境与平台组件'));
  expect(headers[1]).toBe(section('模型实例'));
  expect(headers[2]).toBe(section('工程子组件'));
  expect(ids()).toEqual(['device', 'local', 'gain', 'filt']);
  act(() => section('模型实例').click());
  act(() => section('工程子组件').click());
  expect(ids()).toEqual(['device', 'local', 'sub:amp', 'sub:shared', 'gain', 'filt']);
  act(() => container.querySelector('input[type="checkbox"]').click());
  expect(ids()).toEqual(['device', 'local', 'bridge', 'sub:amp', 'sub:shared', 'gain', 'filt']);
  expect(ids().filter(id => id === 'local')).toHaveLength(1);
});
