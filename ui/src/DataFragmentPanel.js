import React, { useEffect, useId, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import * as api from './api';
import { t as $t } from './i18n';
import './DataFragmentPanel.css';

const PAGE_SIZE = 50;
const identity = row => JSON.stringify([row.instance_path, row.slot]);
const hexId = n => '0x' + n.toString(16).toUpperCase().padStart(8, '0');
const sourceLabels = { current: '最近实际快照', default: '模型默认值快照' };
const labels = { prepare_defaults: '独立默认值准备（未加载调音包）', prepare_only: '准备后读取（未推进音频）',
  cold_start: '启动后、执行前', post_run: '执行结束后' };

function displayValue(row) {
  const fmt = v => typeof v === 'number' ? String(Number(v.toPrecision(7))) : String(v);
  if (!row.shape?.length) return fmt(row.preview);
  return '[' + row.preview.map(fmt).join(', ') + (row.count > row.preview.length ? ', …' : '') + ']';
}

/** Selection is based on the actual captured Runtime inventory, never the
 * guessed flattened node ID or value in the graph editor. Export sends only
 * identities, not values: the trusted captured plan/dump is read by the server. */
export default function DataFragmentPanel({ project, running = false, blocked = false, onClose, onOpenTuning }) {
  const titleId = useId();
  const panel = useRef(null);
  const mounted = useRef(false);
  const active = useRef(false);
  const seq = useRef(0);
  const [source, setSource] = useState('current');
  const [status, setStatus] = useState(null);
  const [catalog, setCatalog] = useState(null);
  const [entries, setEntries] = useState(new Set());
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('all');
  const [shape, setShape] = useState('all');
  const [page, setPage] = useState(0);
  const [format, setFormat] = useState('json');
  const [pending, setPending] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const checkProject = value => {
    if (value?.project_id !== project) throw new Error($t('服务返回了其他工程的数据'));
    return value;
  };
  const snapshotOf = value => source === 'default' ? value?.default_snapshot : value?.snapshot;
  const fetchCatalog = async value => {
    checkProject(value);
    const snapshot = snapshotOf(value);
    if (!snapshot?.available) return null;
    const result = checkProject(await api.tuningFragmentCatalog(project, source));
    if (result.source !== source || result.snapshot?.run_id !== snapshot.run_id)
      throw new Error($t('快照已变化，请刷新数据片段列表。'));
    return result;
  };
  const run = async (label, action) => {
    if (active.current) return;
    active.current = true;
    const request = ++seq.current;
    const alive = () => mounted.current && seq.current === request;
    setPending(label); setError(''); setNotice('');
    try {
      await action(alive);
    } catch (e) {
      let detail = api.errorDetail(e);
      if (e?.response?.data instanceof Blob) {
        try { detail = JSON.parse(await e.response.data.text()).detail || detail; } catch { /* fallback */ }
      }
      if (alive()) setError(typeof detail === 'string' ? detail : JSON.stringify(detail));
    } finally {
      if (alive()) { setPending(''); active.current = false; }
    }
  };
  const accept = (value, captured) => {
    setStatus(value);
    setCatalog(captured);
    setEntries(new Set());
    setPage(0);
  };
  const reload = () => run($t('读取数据目录'), async alive => {
    const value = checkProject(await api.tuningStatus(project));
    if (!alive()) return;
    const captured = await fetchCatalog(value);
    if (alive()) accept(value, captured);
  });
  const prepare = () => run($t('准备并读取实际数据'), async alive => {
    const value = checkProject(await api.tuningPrepare(project, status.generation, source === 'default'));
    if (!alive()) return;
    const captured = await fetchCatalog(value);
    if (!captured) throw new Error($t('未获取实际 Runtime 数值快照。'));
    if (alive()) accept(value, captured);
  });
  useEffect(() => {
    mounted.current = true;
    const previous = document.activeElement;
    panel.current?.focus();
    return () => { mounted.current = false; ++seq.current; active.current = false; previous?.focus?.(); };
  }, []);
  useEffect(() => {
    setStatus(null); setCatalog(null); setEntries(new Set()); setPage(0);
    reload();
    return () => { ++seq.current; active.current = false; };
    // new source has its own captured values and identity; never mix selections.
  }, [project, source, running]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (catalog?.rows || []).filter(row =>
      (category === 'all' || row.category === category) &&
      (shape === 'all' || (shape === 'bulk' ? row.shape.length > 0 : row.shape.length === 0)) &&
      (!q || [row.instance_path.join('/'), row.slot, row.component, hexId(row.data_id)].some(x => String(x).toLowerCase().includes(q))));
  }, [catalog, query, category, shape]);
  const choose = row => setEntries(old => {
    const next = new Set(old), id = identity(row);
    next.has(id) ? next.delete(id) : next.add(id);
    return next;
  });
  const chooseFiltered = () => setEntries(old => new Set([...old, ...filtered.filter(row => row.selectable).map(identity)]));
  const download = () => run($t('导出所选数据'), async alive => {
    // All keys originate from this catalog. Server rechecks each against
    // snapshot identity, availability, range and duplicate constraints.
    const keys = catalog.rows.filter(row => entries.has(identity(row))).map(({ instance_path, slot }) => ({ instance_path, slot }));
    const bytes = await api.tuningFragmentDownload(project, source, catalog.snapshot.run_id, keys, format);
    if (alive()) {
      api.saveTuningSnapshot(bytes, format, 'fragment');
      setNotice($t('已导出 {0} 个完整的数据槽；其他ID未纳入文件。', [keys.length]));
    }
  });
  const busy = !!pending;
  const snapshot = catalog?.snapshot;
  const historic = snapshot?.stale || snapshotOf(status)?.stale;
  const canPrepare = !busy && !!status && !blocked && !running && !status.live?.running && !status.busy;
  const pages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const safePage = Math.min(page, pages - 1);
  const visibleRows = filtered.slice(safePage * PAGE_SIZE, (safePage + 1) * PAGE_SIZE);
  const onKeyDown = event => {
    event.stopPropagation();
    if (event.key === 'Escape') { event.preventDefault(); if (!busy) onClose(); }
    if (event.key === 'Tab') {
      const focusable = [...panel.current.querySelectorAll('button:not(:disabled), select:not(:disabled), input:not(:disabled)')];
      const at = focusable.indexOf(document.activeElement);
      if (focusable.length && ((!event.shiftKey && (at === focusable.length - 1 || at < 0)) || (event.shiftKey && at <= 0))) {
        event.preventDefault(); focusable[event.shiftKey ? focusable.length - 1 : 0].focus();
      }
    }
  };
  return createPortal(
    <div className="fragment-backdrop" onMouseDown={e => e.stopPropagation()} onClick={e => e.stopPropagation()}>
      <section className="fragment-dialog" role="dialog" aria-modal="true" aria-labelledby={titleId}
        ref={panel} tabIndex={-1} onKeyDown={onKeyDown}>
        <header><div><h2 id={titleId}>{$t('数据片段')}</h2><small>{project} · {$t('按实际注册数据ID选择导出')}</small></div>
          <button disabled={busy} aria-label={$t('关闭数据片段')} onClick={onClose}>×</button></header>
        <div className="fragment-body">
          <p className="fragment-note">{$t('片段和完整数据使用同一种调音包格式。只包含勾选的完整数值槽，导入后仅写入合法匹配项，不会补零或重置其他ID。')}</p>
          <div className="fragment-toolbar">
            <label>{$t('快照来源')} <select aria-label={$t('数据片段快照来源')} value={source} disabled={busy}
              onChange={e => setSource(e.target.value)}>{Object.entries(sourceLabels).map(([id,label]) => <option key={id} value={id}>{$t(label)}</option>)}</select></label>
            <button disabled={!canPrepare || (source === 'current' && status?.selected_group_ids?.length > 0 && !status?.selected_valid)} onClick={prepare}>
              {$t(source === 'default' ? '准备模型默认值' : '准备并读取当前配置')}</button>
            <button disabled={busy} onClick={reload}>{$t('刷新数据目录')}</button>
            {onOpenTuning && <button disabled={busy} onClick={onOpenTuning}>{$t('导入 / 应用数据片段')}</button>}
          </div>
          <small>{$t('准备读取使用已保存的工程，在独立 Runtime 中完成，不播放声音；默认值读取不加载导入包、不改变当前选组。最新实际快照不是实时内存读数。')}</small>
          {pending && <p role="status" className="fragment-note">{pending}…</p>}
          {error && <p role="alert" className="fragment-error">{error}</p>}
          {notice && <p role="status">{notice}</p>}
          {!snapshot && !pending && <p className="fragment-note">{$t('暂无此来源的实际快照。先准备读取或运行工程；未实际读取的数值不会被导出。')}</p>}
          {snapshot && <>
            <p className="fragment-note"><strong>{$t(labels[snapshot.kind] || '实际 Runtime 快照')}</strong> · {snapshot.captured_at} · {$t('可选 {0} / 实际读取 {1} 项', [catalog.eligible_count, catalog.rows.length])}</p>
            {historic && <p className="fragment-warning">{$t('历史快照，可能与当前工程或数据选组不同；导出的仍是这份快照记录的真实值和身份。')}</p>}
            {!!snapshot.omitted_count && <p className="fragment-note">{$t('另外 {0} 项未进入可重放快照；不支持从图上显示值伪造导出。', [snapshot.omitted_count])}</p>}
            <div className="fragment-toolbar fragment-filters">
              <input type="search" aria-label={$t('搜索数据ID')} placeholder={$t('搜索实例路径 / 数据槽 / ID')}
                value={query} onChange={e => { setQuery(e.target.value); setPage(0); }} />
              <select aria-label={$t('按数据类别筛选')} value={category} onChange={e => { setCategory(e.target.value); setPage(0); }}>
                <option value="all">{$t('全部类别')}</option><option value="tuning">TUNE</option><option value="runtime">RTC</option></select>
              <select aria-label={$t('按数据形态筛选')} value={shape} onChange={e => { setShape(e.target.value); setPage(0); }}>
                <option value="all">{$t('全部形态')}</option><option value="scalar">{$t('标量')}</option><option value="bulk">BULK</option></select>
              <button disabled={busy || !filtered.some(r => r.selectable)} onClick={chooseFiltered}>{$t('勾选筛选结果')}</button>
              <button disabled={busy || !entries.size} onClick={() => setEntries(new Set())}>{$t('清除勾选')}</button>
            </div>
            <div className="fragment-table-wrap"><table className="fragment-table"><thead><tr>
              <th>{$t('选')}</th><th>{$t('稳定实例路径 / 数据槽')}</th><th>{$t('快照ID / 类型')}</th><th>{$t('快照值（预览）')}</th>
            </tr></thead><tbody>{visibleRows.map(row => <tr key={identity(row)}>
              <td><input type="checkbox" aria-label={row.instance_path.join('/') + '.' + row.slot}
                disabled={busy || !row.selectable} checked={entries.has(identity(row))} onChange={() => choose(row)} /></td>
              <td><strong>{row.slot}</strong><small>{row.instance_path.join('/')}</small></td>
              <td><code>{hexId(row.data_id)}</code><small>{row.category.toUpperCase()} · {row.dtype}{row.shape.length ? '[' + row.shape.join('×') + ']' : ''}</small></td>
              <td><code>{displayValue(row)}</code>{row.reason && <small className="fragment-warning">{row.reason}</small>}</td>
            </tr>)}</tbody></table></div>
            {!filtered.length && <p>{$t('没有符合筛选条件的数据槽。')}</p>}
            <div className="fragment-toolbar"><button disabled={safePage === 0 || busy} onClick={() => setPage(safePage - 1)}>{$t('上一页')}</button>
              <small>{$t('第 {0} / {1} 页 · 筛选 {2} 项', [safePage + 1, pages, filtered.length])}</small>
              <button disabled={safePage >= pages - 1 || busy} onClick={() => setPage(safePage + 1)}>{$t('下一页')}</button></div>
          </>}
        </div>
        <footer>
          <strong role="status">{$t('已勾选 {0} 个数据ID', [entries.size])}</strong>
          <label>{$t('格式')} <select aria-label={$t('数据片段导出格式')} value={format} disabled={busy} onChange={e => setFormat(e.target.value)}>
            <option value="json">JSON</option><option value="binary">ORPHTUNE</option></select></label>
          <button className="fragment-primary" disabled={!snapshot || !entries.size || busy} onClick={download}>{$t('导出所选数据片段')}</button>
        </footer>
      </section>
    </div>, document.body);
}
