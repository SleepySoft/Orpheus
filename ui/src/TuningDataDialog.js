import React, { useEffect, useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import * as api from './api';
import './TuningDataDialog.css';
import { t as $t } from './i18n';

const formatLabels = { json: '可读 JSON', binary: '紧凑 Binary (ORPHTUNE)', dump: '快速 Dump (ORPHDUMP)' };
const categories = { tuning: '调音数据（TUNE）', runtime: '运行时参数（RTC）', all: '调音 + 运行时参数' };
const snapshotLabels = { prepare_only: '准备后读取（未执行音频）', cold_start: '冷启动后、执行前', post_run: '执行结束后' };
const stamp = value => value ? String(value) : $t('未知时间');
const showText = value => value == null || value === '' ? '' : typeof value === 'string' ? value : JSON.stringify(value);

function CompatibilityOverview({ match }) {
  if (!match) return null;
  return <div className="tuning-match">
    <small data-testid="tuning-match-counts">{$t("匹配 {0} 项 · 文件独有 {1} 项 · 工程独有 {2} 项 · 不兼容 {3} 项", [match.matched, match.file_only, match.model_only, match.incompatible])}</small>
    {!match.fingerprint_matches && <small className="tuning-warning">{$t("来源模型指纹不同；仍按当前工程的参数标识匹配。")}</small>}
    {match.matched === 0 && <small className="tuning-warning">{$t("没有可载入项")}</small>}
    {match.skipped?.length > 0 && <details><summary>{$t("未匹配或不兼容的参数")}</summary>
      <ul>{match.skipped.map((row, i) => <li key={i}>{(row.instance_path || []).join('/')}.{row.slot}: {row.reason}</li>)}</ul>
      {match.skipped_truncated && <small>{$t("仅显示前 100 项，统计为完整数量。")}</small>}
    </details>}
  </div>;
}

export default function TuningDataDialog({ project, revision, blocked, running = false, sessionId, onClose }) {
  const titleId = useId();
  const panel = useRef(null);
  const mounted = useRef(false);
  const sequence = useRef(0);
  const active = useRef(false);
  const [status, setStatus] = useState(null);
  const [pending, setPending] = useState('');
  const [error, setError] = useState('');
  const [draft, setDraft] = useState([]);
  const [format, setFormat] = useState('json');
  const [category, setCategory] = useState('tuning');
  const [notice, setNotice] = useState('');

  const accept = value => {
    if (value?.project_id && value.project_id !== project) throw new Error($t('服务返回了其他工程的调音状态'));
    if (!value || typeof value !== 'object') throw new Error($t('未收到有效调音状态'));
    setStatus(value);
    setDraft(value.selected_group_ids || []);
    const availableFormats = value.snapshot?.formats || [];
    const availableCategories = value.snapshot?.categories || [];
    setFormat(old => availableFormats.includes(old) ? old : availableFormats[0] || 'json');
    setCategory(old => availableCategories.includes(old) ? old : availableCategories[0] || 'tuning');
  };
  const operation = async (label, action, { refresh = true, onSuccess } = {}) => {
    if (active.current) return;
    active.current = true;
    const id = ++sequence.current;
    setPending(label); setError(''); setNotice('');
    try {
      const result = await action();
      if (!mounted.current || id !== sequence.current) return;
      if (refresh) accept(result);
      else { onSuccess?.(result); setNotice($t('已下载实际快照。')); }
    } catch (e) {
      if (!mounted.current || id !== sequence.current) return;
      let detail = api.errorDetail(e);
      // Axios download error bodies are blobs; do not expose server filesystem paths.
      if (e?.response?.data instanceof Blob) {
        try { const body = JSON.parse(await e.response.data.text()); detail = body.detail || detail; } catch { /* HTTP error fallback */ }
      }
      if (mounted.current && id === sequence.current) setError(showText(detail) || $t('请求失败，请刷新状态再试。'));
    } finally {
      if (mounted.current && id === sequence.current) { active.current = false; setPending(''); }
    }
  };
  const reload = () => operation('读取状态', () => api.tuningStatus(project));
  useEffect(() => {
    mounted.current = true;
    const previous = document.activeElement;
    panel.current?.focus();
    reload();
    return () => { mounted.current = false; ++sequence.current; active.current = false; previous?.focus?.(); };
    // A new project is keyed by its name by App; this effect also covers a saved graph revision change.
  }, [project, revision, running, sessionId]);

  const groups = status?.package?.groups || [];
  const selected = status?.selected_group_ids || [];
  const currentSelection = [...selected].sort().join('\u0000') === [...draft].sort().join('\u0000');
  const live = status?.live;
  const runtimeRunning = running || !!live?.running;
  const liveReady = !!live?.supported && !!live?.session_id && (!sessionId || live.session_id === sessionId);
  const disabled = !!pending || !!blocked || !status || !!status?.busy || (runtimeRunning && !liveReady);
  const snapshot = status?.snapshot;
  const last = status?.last_application;
  const omittedRows = Array.isArray(snapshot?.omitted) ? snapshot.omitted : [];
  const omittedCount = snapshot?.omitted_count ?? omittedRows.length;
  const supported = status?.supported_run || {};
  const modes = [['offline', $t('本机离线动态运行')], ['paced', $t('本机按真实时长推进')], ['device', $t('本机设备动态运行')]].filter(([key]) => supported[key]).map(([,label]) => label);
  const stateLabel = error && !status ? $t('状态未知') : !status ? $t('读取中')
    : status.status === 'invalid' ? $t('不兼容 / 失效')
    : !status.package ? $t('未导入文件') : !selected.length ? $t('已导入，未选组')
    : !status.selected_valid ? $t('选组未通过预检') : $t('已选组，待支持的启动应用');
  const lastLabel = { pending: $t('启动时等待实际应用'), loaded: $t('已在该次启动加载'), failed: $t('该次加载失败') }[last?.status] || $t('暂无实际加载记录');
  const hot = status?.last_hot_application;
  const hotSummary = status?.hot_selection_summary;
  const hotLabel = { pending: $t('宿主正在切换'), applied: $t('宿主已加载并恢复播放'), rejected: $t('宿主已拒绝，未写入'), rolled_back: $t('宿主已恢复原方案'), fault_muted: $t('宿主切换故障，请停止并重启'), unknown: $t('切换结果未确认，请停止并重启') }[hot?.status];
  const hotCurrent = !!hot && hot.session_id === live?.session_id && !!live?.running;
  const hotAllowed = runtimeRunning && liveReady && !disabled && !error && currentSelection && selected.length === 1 && status?.hot_selection_valid;
  const exportAllowed = snapshot?.available && snapshot.formats?.includes(format) && snapshot.categories?.includes(category) && !pending;
  const upload = event => {
    const file = event.target.files?.[0]; event.target.value = '';
    if (!file || disabled) return;
    if (status?.package && !window.confirm($t('替换当前导入文件和选组？已运行过的历史回执不代表新文件。'))) return;
    operation($t('导入并预检'), () => api.tuningImport(project, file, status?.generation));
  };
  const toggle = id => setDraft(old => old.includes(id) ? old.filter(x => x !== id) : [...old, id]);
  const onKeyDown = event => {
    event.stopPropagation();
    if (event.key === 'Escape') { event.preventDefault(); if (!pending || pending === '读取状态') onClose(); }
    if (event.key === 'Tab') {
      const nodes = [...panel.current.querySelectorAll('button:not(:disabled), input:not(:disabled), select:not(:disabled), a[href], summary')];
      if (!nodes.length) return;
      const at = nodes.indexOf(document.activeElement);
      if ((!event.shiftKey && (at === nodes.length - 1 || at < 0)) || (event.shiftKey && at <= 0)) {
        event.preventDefault(); nodes[event.shiftKey ? nodes.length - 1 : 0].focus();
      }
    }
  };
  return createPortal(<div className="tuning-backdrop" onMouseDown={e => e.stopPropagation()}>
    <section className="tuning-dialog" role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1} ref={panel} onKeyDown={onKeyDown}>
      <header><div><h2 id={titleId}>{$t("调音数据")}</h2><p>{project} {$t("· 导入、选组、实际快照导出")}</p></div><button aria-label={$t("关闭调音数据")} disabled={!!pending && pending !== '读取状态'} onClick={onClose}>×</button></header>
      <div className="tuning-content">
        <p className="tuning-note">{$t("调音包不修改工程图。确认选组仅决定下次启动；支持的本机宿主可在运行中显式热切换。导出来自已准备或实际运行的 Runtime 快照，而非图上参数。")}</p>
        {(blocked || (runtimeRunning && !liveReady)) && <p className="tuning-warning">{blocked || live?.reason || $t('当前运行尚无可确认的热切换能力。')} {$t("目前只可查看状态或下载已确认的历史快照。")}</p>}
        <div className="tuning-toolbar"><strong role="status">{stateLabel}</strong><button disabled={!!pending} onClick={reload}>{$t("刷新状态")}</button></div>
        {pending && <p role="status" className="tuning-pending">{$t(pending)}…</p>}
        {error && <p role="alert" className="tuning-error">{error}{$t("（如操作结果待核对，请刷新状态。）")}</p>}
        {notice && <p role="status" className="tuning-note">{notice}</p>}
        <fieldset><legend>{$t("1 · 导入与预检")}</legend>
          <div className="tuning-toolbar"><label className={`tuning-file${disabled ? ' disabled' : ''}`}>{$t("选择调音文件")}<input type="file" aria-label={$t("选择调音文件")} accept=".json,.ophtune,.opdump,.bin,.dump,application/json,application/octet-stream" disabled={disabled} onChange={upload} /></label>
            {status?.package && <button disabled={disabled} onClick={() => { if (window.confirm($t('清除当前导入文件与选组？不会撤销曾经加载的数据。'))) operation($t('清除调音包'), () => api.tuningClear(project, status?.generation)); }}>{$t("清除文件")}</button>}</div>
          <small>{$t("支持 JSON / ORPHTUNE / ORPHDUMP。Dump 必须与本工程的可信数据 ID 映射兼容。")}</small>
          {status?.package && <p className="tuning-file-info">{$t("当前文件：")}{status.package.filename} · {$t(formatLabels[status.package.format]) || status.package.format}</p>}
          {status?.error && <p className="tuning-error">{$t("预检：")}{showText(status.error)}</p>}
          {status?.package?.compatibility && <details><summary>{$t("来源模型指纹（仅参考，原始 Dump 除外）")}</summary><pre>{JSON.stringify(status.package.compatibility, null, 2)}</pre></details>}
        </fieldset>
        <fieldset><legend>{$t("2 · 选择本次启动使用的数据组")}</legend>
          {!groups.length && <p className="tuning-note">{$t("尚无可选数据组。")}</p>}
          {groups.map(group => <div className="tuning-group" key={group.id}><label><input type="checkbox" checked={draft.includes(group.id)} disabled={disabled || (group.match?.matched === 0 && !draft.includes(group.id))} onChange={() => toggle(group.id)} /><strong>{group.name || group.id}</strong><span>{group.entry_count ?? '—'} {$t("项")}</span></label>
            <small>{group.id}</small><CompatibilityOverview match={group.match} />{group.metadata && Object.keys(group.metadata).length > 0 && <details><summary>{$t("组元数据")}</summary><pre>{JSON.stringify(group.metadata, null, 2)}</pre></details>}</div>)}
          {groups.length > 0 && <div className="tuning-toolbar"><button className="tuning-primary" disabled={disabled || currentSelection} onClick={() => operation($t('确认选择并预检'), () => api.tuningSelect(project, draft, status?.generation))}>{$t("确认选择")}</button><button disabled={disabled || !selected.length} onClick={() => operation($t('取消选择'), () => api.tuningSelect(project, [], status?.generation))}>{$t("取消全部选择")}</button></div>}
          <p>{$t("当前已选：")}{selected.join($t('、')) || $t('无')}</p>
          {runtimeRunning && <>
            <p><strong>{$t('最近确认加载的组（参数可能已微调）：')}</strong>{!liveReady || !Array.isArray(live?.active_group_ids) ? $t('未确认') : live.active_group_ids.join($t('、')) || $t('工程默认值')}{liveReady && live?.active_filename ? ` · ${live.active_filename}` : ''}</p>
            <div className="tuning-toolbar"><button className="tuning-primary" disabled={!hotAllowed} onClick={() => operation($t('宿主静音并切换参数'), () => api.tuningHotApply(project, status.generation, live.session_id))}>{$t('应用到当前运行')}</button></div>
            <small>{$t('一次整组切换由宿主协调渐弱、加载和渐强；只支持已确认的在线数值槽。结构、重启或未获在线写入授权的数据不支持热切换。')}</small>
            {liveReady && <p className="tuning-note">{live.bulk_supported ? (live.bulk_inventory_verified ? $t('宿主能力：标量与已验证注册的连续内存批量事务。') : $t('宿主支持批量事务，但未确认连续内存注册；暂仅允许在线标量。')) : $t('宿主能力：仅标量热切换。包含 BULK 的组需升级宿主或冷启动。')}</p>}
            {hotSummary && <small>{$t('选组预检：{0} 个标量槽，{1} 个连续内存槽，共 {2} 字节目标值。', [hotSummary.scalar_slots, hotSummary.bulk_slots, hotSummary.numeric_bytes])}</small>}
            {!!hotSummary?.flat_layouts?.length && <details><summary>{$t('多轴连续内存布局（按行展开）')}</summary><pre>{JSON.stringify(hotSummary.flat_layouts,null,2)}</pre></details>}
            {status?.hot_selection_error && <p className="tuning-warning">{$t('不能热切换：')}{showText(status.hot_selection_error)}</p>}
          </>}
          {hot?.match && <CompatibilityOverview match={hot.match} />}{hot && <p className={['rejected','rolled_back','fault_muted','unknown'].includes(hot.status) ? 'tuning-warning' : 'tuning-note'} role="status">{$t(hotCurrent ? '当前会话切换结果：' : '历史切换记录：')}{hotLabel || hot.status} · {hot.group_id} {hot.timestamp && `· ${stamp(hot.timestamp)}`}{hot.error && ` · ${showText(hot.error)}`}{hot.written != null && hot.verified != null && <small> · {$t('已写入 {0} 槽，已核验 {1} 槽', [hot.written, hot.verified])}</small>}</p>}
          {!currentSelection && <p className="tuning-warning">{$t("勾选尚未确认，不会改变下一次启动使用的组。")}</p>}
          <p className="tuning-note">{$t("本工程支持：")}{modes.join($t('、')) || $t('暂无可确认运行模式')}{$t("。生成代码运行、串口和独立调试暂不支持；要执行不支持的模式，请先取消选择。实际可用性以服务预检和启动回执为准。")}</p>
        </fieldset>
        <fieldset><legend>{$t("3 · 实际加载与快照")}</legend>
          <p><strong>{$t("最近加载：")}</strong>{lastLabel} {last?.timestamp && `· ${stamp(last.timestamp)}`}</p>
          {last?.match && <><small>{$t("上次载入的预检匹配情况")}</small><CompatibilityOverview match={last.match} /></>}{last?.verified != null && <small>{$t("实际回读验证 {0} 项", [last.verified])}</small>}{last?.report && <details><summary>{$t("实际宿主回执")}</summary><pre>{last.report}</pre></details>}{last?.run_id && <small>{$t("运行 ID：")}{last.run_id}</small>}{last?.selected_group_ids?.length > 0 && <small>{$t("该次使用：")}{last.selected_group_ids.join($t('、'))}</small>}{last?.error && <p className="tuning-error">{showText(last.error)}</p>}
          <div className="tuning-toolbar"><button className="tuning-primary" disabled={runtimeRunning || disabled || (selected.length > 0 && !status?.selected_valid)} onClick={() => operation($t('准备并读取实际数据'), () => api.tuningPrepare(project, status?.generation))}>{$t("准备并读取调音数据")}</button></div>
          <small>{$t("从已保存工程临时准备 Runtime，应用已确认组（无选组则用工程默认值），不播放、不推进音频。它不代表正式运行已经加载。")}</small>
          <p><strong>{$t("快照：")}</strong>{snapshot?.available ? `${$t(snapshotLabels[snapshot.kind]) || $t('实际 Runtime 快照')} · ${stamp(snapshot.captured_at)}` : $t('暂无实际快照')}</p>
          {snapshot?.run_id && <small>{$t("快照来源 ID：")}{snapshot.run_id}</small>}
          {snapshot?.stale && <p className="tuning-warning">{$t("历史快照：工程或选组已变化，不代表当前配置。")}</p>}
          {snapshot?.entry_count != null && <p>{$t("记录数：")}{snapshot.entry_count}</p>}
          {omittedCount > 0 && <p className="tuning-warning">{$t("另有")} {omittedCount} {$t("项未纳入可回放快照。不将只读、结构或准备期设置冒充可回放数据。")}</p>}
          {(omittedRows.length > 0 || snapshot?.omitted_reason_counts) && <details><summary>{$t("未纳入快照的原因")}</summary><pre>{JSON.stringify(snapshot.omitted_reason_counts || {},null,2)}</pre><pre>{JSON.stringify(omittedRows,null,2)}</pre>{snapshot.omitted_truncated && <small>{$t("仅展示前 100 项；总数以上方统计为准。")}</small>}</details>}
          {(snapshot?.target_reads != null || snapshot?.effective_reads != null) && <p>{$t("目标值读取：")}{snapshot.target_reads ?? '—'}{$t("；有效值读取：")}{snapshot.effective_reads ?? '—'}</p>}
          {snapshot?.value_semantics && <small>{$t("数据含义：")}{showText(snapshot.value_semantics)}</small>}
          {snapshot?.selected_group_ids?.length > 0 && <small>{$t("快照对应组：")}{snapshot.selected_group_ids.join($t('、'))}</small>}
          {snapshot?.error && <p className="tuning-error">{showText(snapshot.error)}</p>}
          {snapshot?.available && <div className="tuning-export">
            <label>{$t("格式")}<select aria-label={$t("调音导出格式")} value={format} disabled={!!pending} onChange={e => setFormat(e.target.value)}>{Object.entries(formatLabels).map(([id,label]) => <option key={id} value={id} disabled={!snapshot.formats?.includes(id)}>{$t(label)}</option>)}</select></label>
            <label>{$t("数据类别")}<select aria-label={$t("调音导出类别")} value={category} disabled={!!pending} onChange={e => setCategory(e.target.value)}>{Object.entries(categories).map(([id,label]) => <option key={id} value={id} disabled={!snapshot.categories?.includes(id)}>{$t(label)}</option>)}</select></label>
            <button disabled={!exportAllowed} onClick={() => operation($t('下载快照'), () => api.tuningDownload(project, format, category), { refresh: false, onSuccess: data => api.saveTuningSnapshot(data, format, category) })}>{$t("导出实际快照")}</button></div>}
          {!snapshot?.available && <small>{$t("先准备并读取，或完成一次支持的本机运行，再导出。")}</small>}
        </fieldset>
      </div><footer><button disabled={!!pending && pending !== '读取状态'} onClick={onClose}>{$t("完成")}</button></footer>
    </section>
  </div>, document.body);
}
