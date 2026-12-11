import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import NodeIdentity from './NodeIdentity';

let root; let container; let writeText;
const node = { id: 'ref_delay', data: { label: '参考信号时间对齐', component: 'orpheus.builtin.delay', componentName: '延迟线' } };
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement('div'); document.body.appendChild(container); root = createRoot(container);
  writeText = jest.fn().mockResolvedValue();
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
});
afterEach(() => { act(() => root.unmount()); container.remove(); delete navigator.clipboard; });

test('默认只显示用途与组件名称，四字段与定位信息可展开', () => {
  act(() => root.render(<NodeIdentity node={node} project="工程" />));
  expect(container.querySelector('.identity-purpose').textContent).toBe('工程用途参考信号时间对齐');
  expect(container.querySelector('.identity-component').textContent).toBe('组件名称延迟线');
  expect(container.querySelector('details').open).toBe(false);
  expect(container.querySelector('[aria-label="组件 ID"]').value).toBe('orpheus.builtin.delay');
});

test('只读仍可复制完整讨论引用，编辑用途保持禁用', async () => {
  act(() => root.render(<NodeIdentity node={node} project="工程" readOnly onRename={jest.fn()}
    viewKey="sub:align" path={[{ viewKey: 'main' }, { viewKey: 'sub:align', nodeId: 'left' }]} />));
  const buttons = container.querySelectorAll('button');
  expect(buttons[0].disabled).toBe(true);
  expect(buttons[1].disabled).toBe(false);
  await act(async () => buttons[1].click());
  expect(writeText).toHaveBeenCalledWith(expect.stringContaining('实例路径：main/left/ref_delay'));
  expect(writeText).toHaveBeenCalledWith(expect.stringContaining('组件名称（name）：延迟线'));
  expect(container.querySelector('[role="status"]').textContent).toContain('已复制');
  expect(container.querySelector('[aria-label="实例 ID"]').matches(':disabled')).toBe(false);
});
