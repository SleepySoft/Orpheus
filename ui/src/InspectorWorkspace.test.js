import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import InspectorWorkspace from './InspectorWorkspace';

let container; let root;
const moduleInfo = { id: 'module.mix', name: '混音模块' };
const node = { id: 'gain_a', data: { label: '输入增益' } };
const base = { contextKey: 'project/sub:mix', module: moduleInfo, open: true,
  onOpenChange: jest.fn(), modulePanel: <input aria-label="模块端口草稿" defaultValue="out" />,
  selectionPanel: <input aria-label="实例增益" defaultValue="-6" /> };
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement('div'); document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => { act(() => root.unmount()); container.remove(); });
const render = (props = {}) => act(() => root.render(<InspectorWorkspace {...base} {...props} />));
const tab = (kind) => container.querySelector(`[role="tab"][id$="-${kind}"]`);
const pane = (kind) => container.querySelector(`[id$="-pane-${kind}"]`);
const click = (kind) => act(() => tab(kind).click());

test('子模块空白处默认模块定义，选中组件后只显示实例属性', () => {
  render();
  expect(tab('module').getAttribute('aria-selected')).toBe('true');
  expect(pane('selection').hidden).toBe(true);
  render({ node, selectionKey: node.id });
  expect(tab('selection').getAttribute('aria-selected')).toBe('true');
  expect(pane('module').hidden).toBe(true);
  expect(container.querySelector('.selection-context').textContent).toContain('输入增益');
  expect(container.querySelector('.selection-context').textContent).toContain('混音模块');
});

test('手动切换不清空选择或表单草稿，探针刷新不夺走模块页', () => {
  render({ node, selectionKey: node.id });
  const draft = container.querySelector('[aria-label="模块端口草稿"]');
  draft.value = 'new_output';
  click('module');
  render({ node: { ...node, data: { ...node.data, probe: { level: 0.5 } } }, selectionKey: node.id });
  expect(pane('module').hidden).toBe(false);
  click('selection'); click('module');
  expect(container.querySelector('[aria-label="模块端口草稿"]').value).toBe('new_output');
  render({ node: { id: 'gain_b', data: {} }, selectionKey: 'gain_b' });
  expect(pane('selection').hidden).toBe(false);
  expect(container.querySelector('.selection-context').textContent).toContain('gain_b');
});

test('定位公开接口强制打开模块页，下一次选中组件恢复实例页', () => {
  render({ node, selectionKey: node.id });
  render({ node, selectionKey: node.id, focusModuleKey: 10 });
  expect(pane('module').hidden).toBe(false);
  render({ node: { id: 'next', data: {} }, selectionKey: 'next', focusModuleKey: 10 });
  expect(pane('module').hidden).toBe(false);
  render({ node: { id: 'next', data: {} }, selectionKey: 'next', focusModuleKey: null });
  expect(pane('selection').hidden).toBe(false);
});

test('切换视图重置范围，主图不提供无关的模块页', () => {
  render({ node, selectionKey: node.id }); click('module');
  render({ contextKey: 'project/sub:other', node, selectionKey: node.id });
  expect(pane('selection').hidden).toBe(false);
  render({ contextKey: 'project/main', module: null, node, selectionKey: node.id });
  expect(container.querySelector('[role="tablist"]')).toBeNull();
  expect(pane('selection').hidden).toBe(false);
});

test('只读时仍可切换范围，模块共享定义的只读不禁用页签', () => {
  render({ readOnly: true, node, selectionKey: node.id });
  expect(tab('module').matches(':disabled')).toBe(false);
  click('module');
  expect(pane('module').hidden).toBe(false);
  expect(container.querySelector('[aria-label="模块端口草稿"]').matches(':disabled')).toBe(true);
  render({ readOnly: false, module: { ...moduleInfo, read_only: true }, node, selectionKey: node.id });
  expect(container.querySelector('[aria-label="模块端口草稿"]').matches(':disabled')).toBe(true);
  expect(container.querySelector('[aria-label="实例增益"]').matches(':disabled')).toBe(false);
});

test('左右键切换页签并移动焦点，连线属性与模块定义同样分离', () => {
  render({ edge: { id: 'edge_1', source: 'a', target: 'b' }, selectionKey: 'edge:edge_1' });
  expect(tab('selection').textContent).toContain('连线属性');
  act(() => tab('selection').dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true })));
  expect(document.activeElement).toBe(tab('module'));
  expect(pane('selection').hidden).toBe(true);
});

test('模块内容接收实际可见性，便于定位公开接口后滚动', () => {
  const modulePanel = jest.fn((visible) => <span>{visible ? '可见' : '隐藏'}</span>);
  render({ node, selectionKey: node.id, modulePanel });
  expect(modulePanel).toHaveBeenLastCalledWith(false);
  click('module');
  expect(modulePanel).toHaveBeenLastCalledWith(true);
});
