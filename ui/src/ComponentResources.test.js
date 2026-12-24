import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import ComponentResources, { codeLines } from './ComponentResources';
import * as api from './api';
import { DEFAULT_LOCALE, setLocale } from './i18n';

jest.mock('./ComponentLifecycle', () => () => null);
jest.mock('react-markdown', () => ({ children }) => children);
jest.mock('remark-gfm', () => () => {});
jest.mock('./api', () => ({ getComponentResources: jest.fn(), errorDetail: (error) => error.message }));

const files = [
  { path: 'component.yaml', group: '声明', language: 'yaml', readable: true },
  { path: 'user/algorithm.c', group: '源码', language: 'c', readable: true },
  { path: 'README.md', group: '说明', language: 'markdown', readable: true },
];
let root; let container; let onClose;
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  jest.clearAllMocks();
  container = document.createElement('div'); document.body.appendChild(container);
  root = createRoot(container); onClose = jest.fn();
  api.getComponentResources.mockImplementation((id, project, path) => Promise.resolve(path
    ? { ...files.find((file) => file.path === path), content: path === 'user/algorithm.c' ? '// 算法\nfloat gain = 1;\ngain *= 2;' : `原文 ${path}` }
    : { name: '测试增益', origin: '工程组件', files }));
});
afterEach(() => { act(() => root.unmount()); container.remove(); setLocale(DEFAULT_LOCALE); localStorage.clear(); });
const render = async (props = {}) => act(async () => root.render(<ComponentResources componentId="demo.gain" project="team/demo" onClose={onClose} {...props} />));
const click = async (text) => act(async () => [...container.querySelectorAll('button')].find((button) => button.textContent === text || button.title === text).click());
const input = async (label, value) => act(async () => {
  const element = container.querySelector(`[aria-label="${label}"]`);
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(element, value);
  element.dispatchEvent(new Event('input', { bubbles: true }));
});

test('完整文件解析保留跨行注释并转义原代码', () => {
  const lines = codeLines('/* 第一行\n第二行 */\nconst char *s = "<script>";', 'c');
  expect(lines[0][0].classes).toContain('comment');
  expect(lines[1][0].classes).toContain('comment');
  expect(lines[2].map((part) => part.text).join('')).toContain('<script>');
});

test('默认打开算法、按需读取声明，显示行号和语法颜色', async () => {
  await render();
  expect(api.getComponentResources).toHaveBeenCalledWith('demo.gain', 'team/demo', 'user/algorithm.c');
  expect(container.querySelector('.token.keyword').textContent).toBe('float');
  expect(container.querySelectorAll('.resource-line-number')).toHaveLength(3);
  await click('component.yaml');
  expect(container.querySelector('.resource-toolbar strong').textContent).toBe('component.yaml');
  expect(container.textContent).toContain('原文 component.yaml');
});

test('筛选资源与查找匹配行互不混淆', async () => {
  await render();
  await input('筛选文件', 'yaml');
  expect(container.querySelectorAll('.resource-group button')).toHaveLength(1);
  await input('查找文件内容', 'gain');
  expect(container.querySelectorAll('.resource-code-line.matched')).toHaveLength(2);
  expect(container.textContent).toContain('1 / 2 匹配行');
  await act(async () => container.querySelector('[aria-label="下一个匹配"]').click());
  expect(container.textContent).toContain('2 / 2 匹配行');
});

test('实例参数来自当前画布，无需读取或修改服务端文件', async () => {
  await render({ instance: { id: 'gain_2', params: { gain_db: -6 } } });
  await click('实例');
  expect(container.querySelector('[aria-label="文件代码"]').textContent).toContain('gain_db');
  expect(container.querySelector('[aria-label="文件代码"]').textContent).toContain('-6');
  expect(api.getComponentResources).not.toHaveBeenCalledWith('demo.gain', 'team/demo', '实例参数.json');
});

test('未保存的内嵌子组件在缺少磁盘文件时显示当前声明', async () => {
  api.getComponentResources.mockRejectedValue({ response: { status: 404 } });
  await render({ componentId: 'sub:demo', inlineDeclaration: { id: 'demo', graph: { nodes: [] } } });
  expect(container.textContent).toContain('当前画布 · 内嵌声明');
  expect(container.querySelector('[aria-label="文件代码"]').textContent).toContain('nodes');
});

test('文件失败显示错误，Escape 关闭，Ctrl+F 聚焦文件搜索', async () => {
  await render();
  await act(async () => document.dispatchEvent(new KeyboardEvent('keydown', { key: 'f', ctrlKey: true, bubbles: true })));
  expect(document.activeElement).toBe(container.querySelector('[aria-label="查找文件内容"]'));
  api.getComponentResources.mockRejectedValue(new Error('文件超过限制'));
  await click('component.yaml');
  expect(container.querySelector('[role="alert"]').textContent).toBe('文件超过限制');
  await act(async () => document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })));
  expect(onClose).toHaveBeenCalledTimes(1);
});

test('后完成的旧文件请求不会覆盖新选择', async () => {
  let completeOld;
  api.getComponentResources.mockImplementation((id, project, path) => {
    if (!path) return Promise.resolve({ files, name: '测试' });
    if (path.endsWith('.c')) return new Promise((resolve) => { completeOld = resolve; });
    return Promise.resolve({ content: '新声明', language: 'yaml' });
  });
  await render();
  await click('component.yaml');
  await act(async () => completeOld({ content: '旧内容', language: 'c' }));
  expect(container.textContent).toContain('新声明');
  expect(container.textContent).not.toContain('旧内容');
});

test('英文界面下虚拟实例参数文件保持逻辑分组并可打开', async () => {
  setLocale('en-US');
  await render({ instance: { id: 'gain_2', params: { gain_db: -6 } } });
  await click('Instance');
  expect(container.querySelector('[aria-label="File code"]').textContent).toContain('gain_db');
  expect(container.querySelector('[aria-label="File code"]').textContent).toContain('-6');
  expect(api.getComponentResources).not.toHaveBeenCalledWith('demo.gain', 'team/demo', '实例参数.json');
});

test('存在多语言文件时初始与分组切换优先打开默认声明和说明', async () => {
  const multilingual = [
    { path: 'component.en.yaml', group: '声明', language: 'yaml', readable: true },
    { path: 'component.yaml', group: '声明', language: 'yaml', readable: true },
    { path: 'README.en.md', group: '说明', language: 'markdown', readable: true },
    { path: 'README.md', group: '说明', language: 'markdown', readable: true },
  ];
  api.getComponentResources.mockImplementation((id, project, path) => Promise.resolve(path
    ? { ...multilingual.find((entry) => entry.path === path), content: `原文 ${path}` }
    : { name: '测试增益', origin: '组件库', files: multilingual }));
  await render();
  expect(container.querySelector('.resource-toolbar strong').textContent).toBe('component.yaml');
  await click('说明');
  expect(container.querySelector('.resource-toolbar strong').textContent).toBe('README.md');
});
