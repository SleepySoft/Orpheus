import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import Palette from '../Palette';
import EditorHeader from '../EditorHeader';
import { DEFAULT_LOCALE, setLocale } from './index';

let container;
let root;

beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  setLocale(DEFAULT_LOCALE);
});

afterEach(() => {
  act(() => root.unmount());
  container.remove();
  setLocale(DEFAULT_LOCALE);
  localStorage.clear();
});

test('切换到英文后界面组件渲染英文文案，切回中文恢复原文', () => {
  const render = () => act(() => root.render(
    <Palette components={[]} subsMeta={[]} onCreateSource={() => {}} />
  ));
  render();
  expect(container.textContent).toContain('＋ 新建源码组件');
  expect(container.querySelector('.palette-search').placeholder).toBe('搜索组件（中/英文模糊）');
  act(() => { setLocale('en-US'); });
  render();
  expect(container.textContent).toContain('＋ New source component');
  expect(container.querySelector('.palette-search').placeholder).toBe('Search components (fuzzy, Chinese/English)');
  act(() => { setLocale('zh-CN'); });
  render();
  expect(container.textContent).toContain('＋ 新建源码组件');
});

test('顶栏语言下拉框切换界面语言并触发已打开组件重渲染', () => {
  const actions = Object.fromEntries(['create', 'save', 'run', 'stop', 'compile', 'buildComponents', 'generate', 'runGenerated',
    'openProject', 'autoSave', 'layout', 'parameters', 'tuning', 'clockTree', 'wrap', 'createSub', 'makeAlter', 'clearAlter',
    'delete', 'settings', 'reload', 'takeover', 'palette', 'inspector', 'controlLinks', 'driveDisplay', 'debugMode', 'target',
    'refreshPorts', 'baud', 'pace', 'importExample', 'importModel', 'lesson'].map((name) => [name, () => {}]));
  act(() => root.render(<EditorHeader project="" projects={[]} examples={[]}
    editing={{ canEdit: true, leaseStatus: 'editing', leaseMessage: '', dirty: false, notesDirty: false, saving: false, autoSave: true, externalChange: false }}
    canvas={{ selectedCount: 0, nodeCount: 0, hasAlters: false, ready: false, arranging: false, flowMode: 'audio', driveDisplay: 'wires', showControlLinks: false, componentDebugAvailable: false }}
    execution={{ running: false, buildingComponents: false, target: 'local', ports: [], baud: 921600, pace: false, debugMode: false }}
    hasLesson={false} status="" resolving={false} actions={actions} />));
  const select = container.querySelector('.header-language');
  expect(select).not.toBeNull();
  expect([...select.options].map((item) => item.value)).toEqual(expect.arrayContaining(['zh-CN', 'en-US']));
  act(() => {
    select.value = 'en-US';
    select.dispatchEvent(new Event('change', { bubbles: true }));
  });
  expect([...container.querySelectorAll('.editor-main-menu button')].map((item) => item.textContent))
    .toEqual(['Project⌄', 'Edit⌄', 'View⌄', 'Build & Run⌄', 'Help⌄']);
  expect(select.getAttribute('aria-label')).toBe('Interface language');
});