import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import ComponentLifecycle from './ComponentLifecycle';
import * as api from './api';

jest.mock('./api', () => ({ getComponentLifecycle: jest.fn(), runComponentAction: jest.fn(), errorDetail: (error) => error.message }));
const state = (extra = {}) => ({ hash: 'a'.repeat(64), validation: { ok: true, message: '通过' },
  generation: { supported: true, current: true, message: '最新' },
  build: { supported: true, current: false, message: '尚未构建' }, can_generate: true, can_build: true, ...extra });
let container; let root;
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  jest.clearAllMocks();
  container = document.createElement('div'); document.body.appendChild(container); root = createRoot(container);
  api.getComponentLifecycle.mockResolvedValue(state());
  api.runComponentAction.mockResolvedValue({ status: state() });
});
afterEach(() => { act(() => root.unmount()); container.remove(); jest.useRealTimers(); });
const render = async (props = {}) => act(async () => root.render(<ComponentLifecycle componentId="private.gain" project="team/demo" {...props} />));
const button = (text) => [...container.querySelectorAll('button')].find((element) => element.textContent === text);
const click = async (text) => act(async () => button(text).click());

test('显示生成和构建状态，操作提交用户看到的哈希', async () => {
  await render();
  expect(container.textContent).toContain('生成：最新');
  expect(container.textContent).toContain('构建：待构建');
  await click('构建组件');
  expect(api.runComponentAction).toHaveBeenCalledWith('private.gain', 'team/demo', 'build', 'a'.repeat(64));
  expect(container.textContent).toContain('产物已与当前内容哈希绑定');
});

test('只读仍可刷新，但不可生成或构建', async () => {
  await render({ readOnly: true });
  expect(button('校验声明').disabled).toBe(true);
  expect(button('生成组件代码').disabled).toBe(true);
  expect(button('构建组件').disabled).toBe(true);
  expect(button('刷新状态').disabled).toBe(false);
});

test('生成过期时构建禁用，生成成功通知资源目录刷新', async () => {
  const onGenerated = jest.fn();
  api.getComponentLifecycle.mockResolvedValue(state({ generation: { supported: true, current: false, message: '配置已变化' }, can_build: false }));
  await render({ onGenerated });
  expect(button('构建组件').disabled).toBe(true);
  expect(container.textContent).toContain('待生成');
  await click('生成组件代码');
  expect(onGenerated).toHaveBeenCalledTimes(1);
});

test('哈希冲突提示并刷新状态，不自动重试操作', async () => {
  api.runComponentAction.mockRejectedValue(new Error('组件文件已变化，请刷新'));
  await render(); await click('生成组件代码');
  expect(container.textContent).toContain('组件文件已变化');
  expect(api.getComponentLifecycle).toHaveBeenCalledTimes(2);
  expect(api.runComponentAction).toHaveBeenCalledTimes(1);
});

test('运行期间阻止重复点击和自动刷新竞争', async () => {
  let complete;
  api.runComponentAction.mockImplementation(() => new Promise((resolve) => { complete = resolve; }));
  await render(); await click('构建组件');
  expect(button('构建组件').disabled).toBe(true);
  expect(button('生成组件代码').disabled).toBe(true);
  expect(button('刷新状态').disabled).toBe(true);
  expect(container.textContent).toContain('正在构建组件');
  await act(async () => complete({ status: state() }));
  expect(button('刷新状态').disabled).toBe(false);
});

test('窗口获得焦点时重新检测外部编辑', async () => {
  await render();
  api.getComponentLifecycle.mockResolvedValue(state({ hash: 'b'.repeat(64) }));
  await act(async () => window.dispatchEvent(new Event('focus')));
  await click('构建组件');
  expect(api.runComponentAction).toHaveBeenCalledWith('private.gain', 'team/demo', 'build', 'b'.repeat(64));
});
