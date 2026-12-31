import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import EditorHeader from './EditorHeader';

let container; let root; let actions;
const base = {
  project: '学习工程', projects: [{ name: '学习工程' }], examples: ['gain_demo'],
  editing: { canEdit: true, leaseStatus: 'editing', leaseMessage: '已有编辑权', dirty: true, saving: false, autoSave: true, externalChange: false },
  canvas: { selectedCount: 0, nodeCount: 2, hasAlters: false, ready: true, arranging: false, flowMode: 'audio', driveDisplay: 'wires', showControlLinks: false },
  execution: { running: false, buildingComponents: false, target: 'local', ports: [{ device: 'COM3' }], baud: 921600, pace: false, debugMode: false },
  hasLesson: false, status: '已打开工程', resolving: false, diagnostics: [], downloadUrl: '/download',
};
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement('div'); document.body.appendChild(container); root = createRoot(container);
  actions = Object.fromEntries(['create', 'save', 'run', 'stop', 'compile', 'buildComponents', 'generate', 'runGenerated', 'openProject',
    'autoSave', 'layout', 'parameters', 'tuning', 'clockTree', 'wrap', 'createSub', 'makeAlter', 'clearAlter', 'delete', 'settings', 'reload', 'takeover',
    'palette', 'inspector', 'controlLinks', 'driveDisplay', 'debugMode', 'target', 'refreshPorts', 'baud', 'pace', 'importExample', 'importModel', 'lesson']
    .map((name) => [name, jest.fn()]));
});
afterEach(() => { act(() => root.unmount()); container.remove(); });
const render = (props = {}) => act(() => root.render(<EditorHeader {...base} {...props} actions={actions} />));
const button = (name) => [...document.querySelectorAll('button')].find((item) => item.getAttribute('aria-label') === name || item.textContent === name || item.textContent === `${name}⌄`);
const click = (name) => act(() => button(name).click());

test('按工程、编辑、视图、构建与运行、帮助分组，禁止无选择删除并说明原因', () => {
  render();
  expect([...container.querySelectorAll('nav button')].map((item) => item.textContent)).toEqual(['工程⌄', '编辑⌄', '视图⌄', '构建与运行⌄', '帮助⌄']);
  click('编辑');
  expect(button('删除选中').disabled).toBe(true);
  expect(button('删除选中').textContent).toContain('先选择要删除的节点');
  expect(button('设为替代组').textContent).toContain('至少两个节点');
  click('视图');
  expect(document.querySelector('[aria-label="控制链路"]').disabled).toBe(false);
  expect(document.querySelector('[aria-label="驱动连线显示"]').disabled).toBe(true);
  expect(actions.delete).not.toHaveBeenCalled();
});

test('只读仍能浏览菜单和视图，但构建和工程写操作禁用', () => {
  render({ editing: { ...base.editing, canEdit: false, leaseStatus: 'readonly' } });
  click('工程');
  expect(button('新建工程').disabled).toBe(true);
  expect(button('新建工程').textContent).toContain('接管编辑权');
  click('构建与运行');
  expect(button('构建所用组件').disabled).toBe(true);
  expect(button('▶ 运行').disabled).toBe(true);
  expect(button('接管并刷新').disabled).toBe(false);
  click('视图');
  act(() => document.querySelector('[aria-label="控制链路"]').click());
  expect(actions.controlLinks).toHaveBeenCalledWith(true);
});

test('不同状态保留相同快捷控件及状态槽位，不把进度文案塞进按钮', () => {
  render();
  const controls = [...container.querySelectorAll('.editor-commandbar button')];
  const labels = controls.map((item) => item.textContent);
  const stop = button('■ 停止');
  expect(stop.disabled).toBe(true);
  render({ editing: { ...base.editing, saving: true, leaseMessage: '很长的权限描述'.repeat(30) },
    execution: { ...base.execution, running: true, target: 'serial:COM3' },
    canvas: { ...base.canvas, selectedCount: 12345, arranging: true }, status: '很长的状态信息'.repeat(50),
    resolving: true, diagnostics: [{ message: '很长的接口提示'.repeat(20) }] });
  expect([...container.querySelectorAll('.editor-commandbar button')]).toEqual(controls);
  expect(controls.map((item) => item.textContent)).toEqual(labels);
  expect(button('■ 停止')).toBe(stop);
  expect(stop.disabled).toBe(false);
  expect(container.querySelectorAll('.editor-statusbar > *')).toHaveLength(5);
  expect(container.querySelector('.status').title).toBe('很长的状态信息'.repeat(50));
});

test('Esc 返回触发按钮，方向键切换菜单，点击外部关闭', () => {
  render(); click('工程');
  act(() => document.querySelector('.header-menu-panel').dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowUp', bubbles: true })));
  expect(document.activeElement).toBe(document.querySelector('.header-menu-panel [aria-label="重新加载磁盘版本"]'));
  act(() => document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })));
  expect(document.querySelector('.header-menu-panel')).toBeNull();
  expect(document.activeElement).toBe(button('工程'));
  act(() => button('工程').dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true })));
  expect(document.activeElement).toBe(button('编辑'));
  click('编辑');
  act(() => document.body.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true })));
  expect(document.querySelector('.header-menu-panel')).toBeNull();
});

test('节点笔记尚未保存时保留独立提示，工程图无修改不误启用保存', () => {
  render({ editing: { ...base.editing, dirty: false, notesDirty: true } });
  expect(container.querySelector('.header-save-state').textContent).toContain('笔记待保存');
  expect(button('保存').disabled).toBe(true);
  render({ editing: { ...base.editing, dirty: false, notesDirty: false } });
  expect(container.querySelector('.header-save-state').textContent).toContain('已保存');
});

test('区分图检查、动态组件构建和独立代码生成；运行时禁止重建', () => {
  render(); click('构建与运行');
  expect(button('检查图').textContent).toContain('不编译组件');
  expect(button('构建所用组件').textContent).toContain('内容哈希');
  expect(button('生成独立 C 工程').textContent).toContain('整张图');
  render({ execution: { ...base.execution, running: true } });
  expect(button('构建所用组件').disabled).toBe(true);
  expect(button('构建所用组件').textContent).toContain('先停止');
  expect(button('■ 停止').disabled).toBe(false);
});

test('异步操作未结束时防止重复触发，完成后恢复', async () => {
  let finish;
  actions.compile.mockReturnValue(new Promise((resolve) => { finish = resolve; }));
  render(); click('构建与运行'); click('检查图');
  expect(actions.compile).toHaveBeenCalledTimes(1);
  expect(button('▶ 运行').disabled).toBe(true);
  expect(button('保存').disabled).toBe(true);
  expect(container.querySelector('.header-run-state').textContent).toContain('处理中');
  await act(async () => { finish(); });
  expect(button('▶ 运行').disabled).toBe(false);
});

test('初始化失败仅在线时显示诊断连接，批处理结束后不冒充在线', () => {
  render({execution:{...base.execution,running:true,faulted:true}});
  expect(container.querySelector('.header-run-state').textContent).toContain('诊断连接');
  render({execution:{...base.execution,running:false,faulted:true}});
  expect(container.querySelector('.header-run-state').textContent).toContain('待机');
});


test('时钟树在常用操作紧跟参数总览，只读也可查看', async () => {
  render({ editing: { ...base.editing, canEdit: false, leaseStatus: 'readonly' } });
  const parameters = button('参数总览');
  const clock = button('时钟树');
  expect(parameters.nextElementSibling).toBe(clock);
  expect(clock.disabled).toBe(false);
  await act(async () => clock.click());
  expect(actions.clockTree).toHaveBeenCalledTimes(1);
  render({ project: '' });
  expect(button('时钟树').disabled).toBe(true);
});


test('实时开关紧邻运行，只有一个，生成验证不受影响', async () => {
  render({ execution: { ...base.execution, pace: true } });
  const checkbox = () => container.querySelector('[aria-label="实时"]');
  expect(container.querySelectorAll('[aria-label="实时"]')).toHaveLength(1);
  expect(checkbox().checked).toBe(true);
  expect(checkbox().closest('label').nextElementSibling).toBe(button('▶ 运行'));
  expect(checkbox().closest('label').title).toContain('独立 C 工程仍离线验证');
  expect(button('▶ 运行').title).toContain('按现实时间执行');
  act(() => checkbox().click());
  expect(actions.pace).toHaveBeenCalledWith(false);
  click('构建与运行');
  expect(container.querySelectorAll('[aria-label="实时"]')).toHaveLength(1);
  const generated = button('生成并编译运行（离线验证）');
  expect(generated.textContent).toContain('不受实时推进选项控制');
  await act(async () => generated.click());
  expect(actions.runGenerated).toHaveBeenCalledTimes(1);
  expect(actions.run).not.toHaveBeenCalled();
  render({ execution: { ...base.execution, pace: false } });
  expect(checkbox().checked).toBe(false);
  act(() => checkbox().click());
  expect(actions.pace).toHaveBeenLastCalledWith(true);
  render({ execution: { ...base.execution, pace: true, running: true } });
  expect(checkbox().disabled).toBe(true);
  render({ execution: { ...base.execution, pace: true, starting: true } });
  expect(checkbox().disabled).toBe(true);
  render({ execution: { ...base.execution, pace: true, target:'serial:COM3' } });
  expect(checkbox().checked).toBe(false);
  expect(checkbox().disabled).toBe(true);
  expect(checkbox().closest('label').title).toContain('设备时钟');
  render({ execution: { ...base.execution, pace: true, target:'local' } });
  expect(checkbox().checked).toBe(true);
  expect(checkbox().disabled).toBe(false);
});
