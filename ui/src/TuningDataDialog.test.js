import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import TuningDataDialog from './TuningDataDialog';
import * as api from './api';

jest.mock('./api', () => ({ tuningStatus: jest.fn(), tuningImport: jest.fn(), tuningSelect: jest.fn(),
  tuningClear: jest.fn(), tuningPrepare: jest.fn(), tuningHotApply: jest.fn(), tuningDownload: jest.fn(), saveTuningSnapshot: jest.fn(), errorDetail: error => error.message }));
const initial = project => ({ project_id: project, status: 'empty', selected_group_ids: [], selected_valid: false,
  package: null, snapshot: { available: false }, last_application: null });
const imported = project => ({ ...initial(project), status: 'ready', package: { filename: 'candidate.json', format: 'json',
  groups: [{ id: 'gentle', name: '轻柔', metadata: { author: 'demo' }, entry_count: 2 }] } });
let root, container, close;
const dialog = () => document.querySelector('.tuning-dialog');
const button = text => [...dialog().querySelectorAll('button')].find(b => b.textContent === text || b.getAttribute('aria-label') === text);
const click = async text => { await act(async () => { button(text).click(); }); };
const render = async (project = 'one', blocked = '', props = {}) => {
  await act(async () => root.render(<TuningDataDialog key={project} project={project} blocked={blocked} revision="v1" onClose={close} {...props} />));
};
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  container = document.createElement('div'); document.body.appendChild(container); root = createRoot(container);
  close = jest.fn(); jest.clearAllMocks(); api.tuningStatus.mockImplementation(async p => initial(p)); window.confirm = jest.fn(() => true);
});
afterEach(() => { act(() => root.unmount()); container.remove(); });

test('勾选与确认分离；准备快照不冒充实际运行加载', async () => {
  api.tuningStatus.mockResolvedValue(imported('one')); await render();
  expect(dialog().textContent).toContain('已导入，未选组');
  await act(async () => dialog().querySelector('.tuning-group input').click());
  expect(api.tuningSelect).not.toHaveBeenCalled(); expect(dialog().textContent).toContain('勾选尚未确认');
  const selected={...imported('one'),selected_group_ids:['gentle'],selected_valid:true};
  api.tuningSelect.mockResolvedValue(selected); await click('确认选择');
  expect(api.tuningSelect).toHaveBeenCalledWith('one',['gentle'],undefined);
  expect(dialog().textContent).toContain('已选组，待支持的启动应用');
  api.tuningPrepare.mockResolvedValue({...selected,snapshot:{available:true,kind:'prepare_only',captured_at:'now',run_id:'prepare',categories:['tuning'],formats:['json','binary','dump']}});
  await click('准备并读取调音数据'); expect(api.tuningPrepare).toHaveBeenCalledWith('one',undefined);
  expect(dialog().textContent).toContain('准备后读取（未执行音频）'); expect(dialog().textContent).toContain('暂无实际加载记录');
  api.tuningDownload.mockResolvedValue(); await click('导出实际快照'); expect(api.tuningDownload).toHaveBeenCalledWith('one','json','tuning');
});

test('未保存或运行中禁止变更，真实历史快照仍可导出并展示错误', async () => {
  api.tuningStatus.mockResolvedValue({...imported('one'),selected_group_ids:['gentle'],selected_valid:true,
    last_application:{status:'loaded',run_id:'run1'},snapshot:{available:true,kind:'post_run',formats:['dump'],categories:['all']}});
  await render('one','请先保存工程');
  expect(dialog().textContent).toContain('已在该次启动加载');
  expect(dialog().querySelector('input[type=file]').disabled).toBe(true); expect(button('准备并读取调音数据').disabled).toBe(true);
  expect(button('导出实际快照').disabled).toBe(false);
  api.tuningDownload.mockRejectedValue(new Error('快照已失效')); await click('导出实际快照');
  expect(dialog().querySelector('[role=alert]').textContent).toContain('快照已失效');
});

test('项目切换不会接受旧项目延迟状态', async () => {
  let resolve; api.tuningStatus.mockImplementation(p => p==='one' ? new Promise(r=>{resolve=r;}) : Promise.resolve(initial(p)));
  await render('one'); await render('two'); await act(async () => resolve(imported('one')));
  expect(dialog().textContent).toContain('two'); expect(dialog().textContent).not.toContain('candidate.json');
});

test('运行中选组不直接生效，显式热切换绑定会话和选组代次', async () => {
  const live={running:true,supported:true,session_id:'live1',active_group_ids:[]};
  api.tuningStatus.mockResolvedValue({...imported('one'),live,generation:'a'});
  await render('one','',{running:true,sessionId:'live1'});
  expect(dialog().querySelector('input[type=file]').disabled).toBe(false);
  expect(button('准备并读取调音数据').disabled).toBe(true);
  expect(button('应用到当前运行').disabled).toBe(true);
  await act(async () => dialog().querySelector('.tuning-group input').click());
  const selected={...imported('one'),live,generation:'b',selected_group_ids:['gentle'],selected_valid:true,hot_selection_valid:true};
  api.tuningSelect.mockResolvedValue(selected); await click('确认选择');
  expect(api.tuningHotApply).not.toHaveBeenCalled();
  expect(button('应用到当前运行').disabled).toBe(false);
  api.tuningHotApply.mockResolvedValue({...selected,live:{...live,active_group_ids:['gentle']},
    last_hot_application:{status:'applied',session_id:'live1',group_id:'gentle',written:2,verified:2}});
  await click('应用到当前运行');
  expect(api.tuningHotApply).toHaveBeenCalledWith('one','b','live1');
  expect(dialog().textContent).toContain('宿主已加载并恢复播放');
  expect(dialog().textContent).toContain('暂无实际加载记录');
});

test('旧宿主与不确定的热切换状态禁止继续写入', async () => {
  const selected={...imported('one'),generation:'a',selected_group_ids:['gentle'],selected_valid:true,hot_selection_valid:true};
  api.tuningStatus.mockResolvedValue({...selected,live:{running:true,supported:false,session_id:'old'}});
  await render('one','',{running:true,sessionId:'old'});
  expect(dialog().querySelector('input[type=file]').disabled).toBe(true);
  expect(button('应用到当前运行').disabled).toBe(true);
  api.tuningStatus.mockResolvedValue({...selected,live:{running:true,supported:true,session_id:'new'}});
  await render('one','',{running:true,sessionId:'new'});
  api.tuningHotApply.mockResolvedValue({...selected,live:{running:true,supported:false,session_id:'new'},
    last_hot_application:{status:'unknown',session_id:'new',group_id:'gentle'}});
  await click('应用到当前运行');
  expect(dialog().textContent).toContain('切换结果未确认，请停止并重启');
  expect(button('应用到当前运行').disabled).toBe(true);
});

test('混合组只在实际宿主协商连续内存批量事务时可应用，回执按槽计数', async () => {
  const live={running:true,supported:true,bulk_supported:true,bulk_inventory_verified:true,session_id:'mixed',active_group_ids:[]};
  const summary={slots:2,scalar_slots:1,bulk_slots:1,numeric_bytes:12,transaction_bytes:44};
  const selected={...imported('one'),live,generation:'x',selected_group_ids:['gentle'],
    selected_valid:true,hot_selection_valid:true,hot_selection_summary:summary};
  api.tuningStatus.mockResolvedValue(selected);
  await render('one','',{running:true,sessionId:'mixed'});
  expect(dialog().textContent).toContain('标量与已验证注册的连续内存批量事务');
  expect(dialog().textContent).toContain('1 个标量槽，1 个连续内存槽，共 12 字节目标值');
  expect(button('应用到当前运行').disabled).toBe(false);
  api.tuningHotApply.mockResolvedValue({...selected,live:{...live,active_group_ids:['gentle']},
    last_hot_application:{status:'applied',session_id:'mixed',group_id:'gentle',written:2,verified:2,bulk_slots:1}});
  await click('应用到当前运行');
  expect(api.tuningHotApply).toHaveBeenCalledTimes(1);
  expect(api.tuningHotApply).toHaveBeenCalledWith('one','x','mixed');
  expect(dialog().textContent).toContain('已写入 2 槽，已核验 2 槽');
});

test('仅标量宿主或缺失运行态注册证明的宿主不会提交包含 BULK 的整组', async () => {
  const selected={...imported('one'),generation:'y',selected_group_ids:['gentle'],selected_valid:true,
    hot_selection_valid:false,hot_selection_error:'包含 BULK 的组未通过预检'};
  api.tuningStatus.mockResolvedValue({...selected,live:{running:true,supported:true,bulk_supported:false,session_id:'old'}});
  await render('one','',{running:true,sessionId:'old'});
  expect(dialog().textContent).toContain('仅标量热切换');
  expect(button('应用到当前运行').disabled).toBe(true);
  expect(dialog().textContent).toContain('包含 BULK 的组未通过预检');
  api.tuningStatus.mockResolvedValue({...selected,live:{running:true,supported:true,bulk_supported:true,bulk_inventory_verified:false,session_id:'new'}});
  await render('one','',{running:true,sessionId:'new'});
  expect(dialog().textContent).toContain('未确认连续内存注册');
  expect(button('应用到当前运行').disabled).toBe(true);
  expect(api.tuningHotApply).not.toHaveBeenCalled();
});

test('portable tuning overlap details and zero-match group cannot be selected', async () => {
  const state=imported('one');
  const match={fingerprint_matches:false,matched:1,file_only:1,model_only:3,incompatible:1,
    skipped:[{instance_path:['old'],slot:'gain_db',reason:'unknown instance/slot'}]};
  state.package.groups=[{...state.package.groups[0],match},{id:'missing',name:'Missing',entry_count:1,match:{...match,matched:0}}];
  api.tuningStatus.mockResolvedValue(state);
  await render('one');
  const rows=[...dialog().querySelectorAll('.tuning-group')];
  expect(rows[0].querySelector('[data-testid=tuning-match-counts]')).not.toBeNull();
  expect(rows[0].textContent).toContain('old.gain_db: unknown instance/slot');
  expect(rows[0].querySelector('input').disabled).toBe(false);
  expect(rows[1].querySelector('input').disabled).toBe(true);
});
