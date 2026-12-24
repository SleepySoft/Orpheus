import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import DataFragmentPanel from './DataFragmentPanel';
import ParamBrowser from './ParamBrowser';
import * as api from './api';

jest.mock('./api', () => ({
  tuningStatus: jest.fn(), tuningFragmentCatalog: jest.fn(), tuningPrepare: jest.fn(),
  tuningFragmentDownload: jest.fn(), saveTuningSnapshot: jest.fn(), errorDetail: e => e.message,
}));
const snapshot = (run_id, kind = 'prepare_only') => ({ run_id, kind, available: true, captured_at: '2026-12-23T13:00:00Z' });
const row = (i, options = {}) => ({
  instance_path: ['core', 'node' + i], slot: 'gain' + i, data_id: i,
  dtype: 'f32', shape: [], preview: i * 0.25, count: 1, category: 'tuning',
  component: 'orpheus.builtin.gain', selectable: true, ...options,
});
const rows = [row(1), row(2, { category: 'runtime', shape: [3], count: 3, preview: [1, 2, 3] }),
  row(3), row(4, { selectable: false, reason: 'value outside declared range' })];
const value = project => ({
  project_id: project, generation: 'gen1', snapshot: snapshot('r1'),
  default_snapshot: { available: false }, live: { running: false }, selected_group_ids: ['current'],
  selected_valid: true,
});
let container, root;
const dialog = () => document.querySelector('.fragment-dialog');
const button = label => [...dialog().querySelectorAll('button')].find(x => x.textContent === label || x.getAttribute('aria-label') === label);
const click = async label => { await act(async () => button(label).click()); };
const check = async path => {
  await act(async () => [...dialog().querySelectorAll('input[type=checkbox]')].find(x => x.getAttribute('aria-label') === path).click());
};
const choose = async (label, value) => {
  const select = [...dialog().querySelectorAll('select')].find(el => el.getAttribute('aria-label') === label);
  await act(async () => { select.value = value; select.dispatchEvent(new Event('change', { bubbles: true })); });
};
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement('div'); document.body.append(container);
  root = createRoot(container); jest.clearAllMocks();
  api.tuningStatus.mockImplementation(async p => value(p));
  api.tuningFragmentCatalog.mockImplementation(async (project, source) => ({
    project_id: project, source, snapshot: snapshot(source === 'default' ? 'd1' : 'r1'),
    rows, eligible_count: 3,
  }));
});
afterEach(() => { act(() => root.unmount()); container.remove(); });

test('参数总览进入数据片段，跨类别选择完整数据槽，不允许不可用值', async () => {
  await act(async () => root.render(<ParamBrowser projectName="one" views={{main: {nodes: []}}}
    catalogById={{}} rt={{ running: false }} presets={[]} onClose={jest.fn()} />));
  const opener = [...container.querySelectorAll('button')].find(b => b.textContent === '数据片段…');
  expect(opener).toBeDefined();
  await act(async () => opener.click());
  expect(dialog().textContent).toContain('可选 3 / 实际读取 4 项');
  expect(dialog().querySelector('input[aria-label="core/node4.gain4"]').disabled).toBe(true);
  expect(button('导出所选数据片段').disabled).toBe(true);
  await check('core/node1.gain1');
  await check('core/node3.gain3');
  await choose('按数据类别筛选', 'runtime');
  expect(dialog().querySelector('input[aria-label="core/node1.gain1"]')).toBeNull();
  await check('core/node2.gain2');
  expect(dialog().textContent).toContain('已勾选 3 个数据ID');
  await choose('数据片段导出格式','binary');
  api.tuningFragmentDownload.mockResolvedValue(new Blob(['ORPHTUNE']));
  await click('导出所选数据片段');
  expect(api.tuningFragmentDownload).toHaveBeenCalledWith('one','current','r1', rows.slice(0,3).map(({instance_path,slot}) => ({instance_path,slot})), 'binary');
  expect(api.saveTuningSnapshot).toHaveBeenCalledWith(expect.any(Blob),'binary','fragment');
  expect(dialog().textContent).toContain('已导出 3 个完整的数据槽');
});

test('模型默认值准备和导出与当前选组独立，切换快照清除原选择', async () => {
  await act(async () => root.render(<DataFragmentPanel project="one" onClose={jest.fn()} />));
  await check('core/node1.gain1');
  await choose('数据片段快照来源','default');
  expect(dialog().textContent).toContain('暂无此来源的实际快照');
  expect(dialog().textContent).toContain('已勾选 0 个数据ID');
  const def = {...value('one'),default_snapshot:snapshot('d1','prepare_defaults')};
  api.tuningPrepare.mockResolvedValue(def);
  api.tuningFragmentCatalog.mockResolvedValue({project_id:'one',source:'default',
    snapshot:snapshot('d1','prepare_defaults'),rows,eligible_count:3});
  await click('准备模型默认值');
  expect(api.tuningPrepare).toHaveBeenCalledWith('one','gen1',true);
  expect(dialog().textContent).toContain('独立默认值准备（未加载调音包）');
  await check('core/node3.gain3');
  api.tuningFragmentDownload.mockResolvedValue(new Blob(['{}']));
  await click('导出所选数据片段');
  expect(api.tuningFragmentDownload).toHaveBeenCalledWith('one','default','d1',
    [{instance_path:rows[2].instance_path,slot:rows[2].slot}],'json');
});

test('只读或运行中仍可浏览历史快照；不发起准备；快照变更拒绝导出', async () => {
  await act(async () => root.render(<DataFragmentPanel project="one" blocked running onClose={jest.fn()} />));
  expect(button('准备并读取当前配置').disabled).toBe(true);
  await check('core/node1.gain1');
  api.tuningFragmentDownload.mockRejectedValue(new Error('快照已更新'));
  await click('导出所选数据片段');
  expect(dialog().querySelector('[role=alert]').textContent).toContain('快照已更新');
  expect(api.saveTuningSnapshot).not.toHaveBeenCalled();
});

test('切换工程后不接受旧工程的异步目录', async () => {
  let resolve;
  api.tuningStatus.mockImplementation(id => id === 'one' ? new Promise(r => { resolve = r; }) : Promise.resolve(value(id)));
  await act(async () => root.render(<DataFragmentPanel key="one" project="one" onClose={jest.fn()} />));
  await act(async () => root.render(<DataFragmentPanel key="two" project="two" onClose={jest.fn()} />));
  await act(async () => resolve(value('one')));
  expect(dialog().textContent).toContain('two');
  expect(dialog().textContent).not.toContain('one ·');
  expect(api.tuningFragmentCatalog).not.toHaveBeenCalledWith('one','current');
});
