import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import * as api from './api';
import { t as $t } from './i18n';
import './TuningDataDialog.css';
import './ObservationDialog.css';
import { bulkDescriptor, hasLogicalPort } from './interfaceModel';
import BenchReplay from './BenchReplay';
import LiveRecordingViewer from './LiveRecordingViewer';
import { defaultLiveTracks, liveEligible } from './liveRecordingModel';

export const targetKey = target => JSON.stringify([target.node, target.kind, target.name]);
const kindLabel = kind => ({ input: '输入端口', output: '输出端口', slot: '数据 ID', task: '任务' }[kind] || kind);
export const observationSignalText = target => target.signal_type === 'audio'
  ? (hasLogicalPort(target) ? bulkDescriptor({ ...target, type:'audio' }).text : [target.signal_type, target.dtype, target.channels + 'ch × ' + target.frames + ' 帧'].join(' · '))
  : target.signal_type === 'counter' ? '执行次数 · ' + target.dtype
    : bulkDescriptor({ ...target, type: 'bulk', semantic: target.semantic || (target.signal_type === 'scalar' ? 'scalar' : undefined) }).text;
const modeLabel = mode => mode === 'publication' ? '每次实际发布' : '主块末快照';
const details = error => {
  const message = api.errorDetail(error);
  return typeof message === 'string' ? message : JSON.stringify(message);
};

export default function ObservationDialog({ project, revision, blocked, run, onClose, environment, saveProfile, recording, recordingRunning, runtimeRunning, stopRecording }) {
  const [catalog, setCatalog] = useState(null);
  const [mode,setMode] = useState(recording?.run_id ? 'live' : 'offline');
  const liveMode=mode==='live';
  const [offlineChosen, setOfflineChosen] = useState([]);
  const [liveChosen, setLiveChosen] = useState([]);
  const chosen=liveMode?liveChosen:offlineChosen;
  const setChosen=liveMode?setLiveChosen:setOfflineChosen;
  const [search, setSearch] = useState('');
  const [kind, setKind] = useState('all');
  const [offlineDuration,setOfflineDuration] = useState('');
  const [liveDuration,setLiveDuration] = useState('60');
  const duration=liveMode?liveDuration:offlineDuration;
  const setDuration=liveMode?setLiveDuration:setOfflineDuration;
  const [offlineBudget,setOfflineBudget]=useState(128);
  const [liveBudget,setLiveBudget]=useState(64);
  const budget=liveMode?liveBudget:offlineBudget;
  const setBudget=liveMode?setLiveBudget:setOfflineBudget;
  const [pending, setPending] = useState('');
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);
  const active = useRef(false);
  const panel = useRef(null);
  const mounted = useRef(false);

  const refresh = async () => {
    if (active.current) return;
    active.current = true; setPending('targets'); setError(''); setCatalog(null); setResult(null);
    try {
      const info = await api.getObservationTargets(project);
      if (!mounted.current) return;
      if (info.revision !== revision) throw new Error($t('工程版本已经变化，请保存后重开。'));
      setCatalog(info);
      setLiveChosen(defaultLiveTracks(info));
      if (info.workbench?.tracks) {
        setOfflineChosen(info.workbench.tracks);
        setOfflineDuration(String(info.workbench.duration_seconds));
        return;
      }
      // A new compiled catalog must explicitly revalidate every selector.
      setOfflineChosen(previous => previous.filter(item => info.targets.some(t =>
        targetKey(t) === targetKey(item) && t.modes.includes(item.mode))));
    } catch (e) { if (mounted.current) setError(details(e)); }
    finally { if (mounted.current) setPending(''); active.current = false; }
  };
  useEffect(() => {
    mounted.current = true;
    const previous = document.activeElement;
    panel.current?.focus();
    if (!blocked) refresh();
    return () => { mounted.current = false; previous?.focus?.(); };
    // Dialog is keyed by project; changed revision is an explicit stale state.
  }, [project]);

  const stale = catalog && catalog.revision !== revision;
  const busy = !!pending;
  const locked = !!blocked || busy || !!stale || !catalog;
  const matching = useMemo(() => {
    const words = search.toLowerCase().trim().split(/\s+/).filter(Boolean);
    return (catalog?.targets || []).filter(target => (!liveMode || liveEligible(target)) && (kind === 'all' || target.kind === kind)
      && words.every(part => [target.node, target.name, target.component, target.label]
        .filter(Boolean).join(' ').toLowerCase().includes(part)));
  }, [catalog, search, kind, liveMode]);
  // Don't render thousands of hidden composite ports at once. Search full catalog.
  const visible = matching.slice(0, 300);
  const selectedSet = new Set(chosen.map(targetKey));
  const add = target => {
    if (!locked && !selectedSet.has(targetKey(target)) && chosen.length < 32)
      setChosen(previous => [...previous, { ...target, mode: target.modes[0], every: 1 }]);
  };
  const change = (target, fields) => setChosen(previous => previous.map(item =>
    targetKey(item) === targetKey(target) ? { ...item, ...fields } : item));
  const durationNumber = duration === '' ? null : Number(duration);
  const validDuration = (!liveMode && durationNumber === null) || (Number.isFinite(durationNumber) && durationNumber > 0 && durationNumber <= 600);
  const validTracks = chosen.length > 0 && chosen.every(item => (!liveMode || liveEligible(item)) &&
    Number.isInteger(Number(item.every)) && Number(item.every) >= 1 && Number(item.every) <= 1000000);

  const start = async () => {
    if (locked || !validDuration || !validTracks || active.current) return;
    active.current = true; setPending('run'); setError(''); setResult(null);
    try {
      const request = { schema: 1, revision, plan_identity: catalog.plan_identity,
        duration_seconds: durationNumber, max_bytes: budget * 1024 * 1024,
        tracks: chosen.map(({ node, name, kind: selectorKind, mode, every }) =>
          ({ node, name, kind: selectorKind, mode: liveMode?'publication':mode, every: liveMode?1:Number(every) })) };
      const response=await (liveMode?run(request,true):run(request));
      if (!mounted.current) return;
      if (!response.observation) throw new Error($t('运行未返回连续观测记录'));
      setResult({ ...response.observation, run_status: response.status, selection: chosen, selection_scope: 'capture_request' });
      panel.current?.querySelector('.tuning-content')?.scrollTo?.(0, 0);
    } catch (e) { if (mounted.current) setError(details(e)); }
    finally { if (mounted.current) setPending(''); active.current = false; }
  };
  const bench = catalog?.workbench;
  const blocks = catalog?.tick && durationNumber ? Math.round(durationNumber * catalog.sample_rate / catalog.tick) : 0;
  const save = () => {
    const point = t => ({ name: t.label || t.node + ':' + t.name,
      port: t.reference || t.node + ':' + t.name, kind: t.kind, channel: t.signal_type === 'audio' ? t.channel || 0 : 0,
      mode: t.mode, every: Number(t.every) });
    saveProfile({ blocks, tracks: chosen.filter(t => ['input', 'output'].includes(t.kind)).map(point),
      tasks: chosen.filter(t => t.kind === 'task').map(t => t.reference),
      probes: chosen.filter(t => t.kind === 'slot').map(point) });
  };
  const close = () => { if (!busy) onClose(); };
  const liveRecord = recording?.run_id ? recording : liveMode && result?.run_id ? result : null;
  const showingLive=liveMode && !!liveRecord;
  const knownRates=chosen.every(t=>Number(t.rate || t.sample_rate)>0&&Number(t.frames)>0);
  const estimateBytes=liveMode && durationNumber && knownRates ? chosen.reduce((sum,t)=>{
    const rate=Number(t.rate || t.sample_rate);
    const frames=Number(t.frames);
    return rate>0&&frames>0 ? sum + durationNumber*rate*(4*(t.channels||1)+72/frames) : sum;
  },0) : 0;
  const selectMode=next=>{
    setMode(next);setKind('all');setSearch('');setError('');
    if(!catalog&&!blocked&&!busy)refresh();
  };

  return createPortal(<div className={'tuning-backdrop'+(showingLive?' live-recording-backdrop':'')}>
    <section className={'tuning-dialog observation-dialog' + (environment ? ' has-bench' : '')} role="dialog" aria-modal={!showingLive}
      aria-label={$t('连续观测')} tabIndex={-1} ref={panel}
      onKeyDown={event => { if (event.key === 'Escape') { event.stopPropagation(); close(); } }}>
      <header><div><h2>{environment ? '模型工作台 · ' + environment : $t('连续观测')}</h2><p>{project}</p></div>
        <button type="button" disabled={busy} onClick={close} aria-label={$t('关闭')}>×</button></header>
      <div className="tuning-content">
        <div className="observation-modes">
          <button aria-pressed={!liveMode} disabled={busy} onClick={()=>selectMode('offline')}>{$t('离线连续观测')}</button>
          <button aria-pressed={liveMode} disabled={busy} onClick={()=>selectMode('live')}>{$t('实时记录与示波')}</button>
        </div>
        {liveMode && catalog && !(catalog.targets||[]).some(liveEligible) && <p role="alert">{$t('当前宿主未声明支持实时录波的音频输出端口；离线观测仍可使用。')}</p>}
        {liveMode && <p>{$t('选择真实输出发布端口，按现实时间运行。录制限制只影响记录，不缩短模型运行；默认60秒有界记录，只有明确启动录制才写磁盘。')}</p>}
        {showingLive&&<LiveRecordingViewer key={liveRecord.run_id} project={project} recording={liveRecord}
          runtimeRunning={recordingRunning} onStop={recordingRunning?stopRecording:null} selection={liveChosen}/>}
        {liveMode && runtimeRunning && !showingLive && <p className="tuning-warning">{$t('当前普通会话未启用录波，停止后重新选择实时录制。')}</p>}
        {(!showingLive || !runtimeRunning) && <>

        {!liveMode&&<p>{$t('仅本机全速离线单时钟运行；从已编译图精确选择内部端口和数据ID。录制不会改变算法或添加测试节点。')}</p>}
        {blocked && !busy && <p className="tuning-warning">{$t('请先保存工程、停止其他运行或切换本机。')}</p>}
        {stale && <p className="tuning-warning">{$t('工程版本变化；请刷新端口并确认选择。')}</p>}
        {error && <div role="alert" className="tuning-error">{error}</div>}
        {pending && <div role="status" className="tuning-pending">{pending === 'targets' ? $t('编译并读取目标…') : $t('离线运行与记录中…')}</div>}
        {bench?.error && <p role="alert">{bench.error}</p>}
        {!liveMode && environment && catalog && <div className="bench-intro">
          <b>{catalog.sample_rate} Hz · 每根拍 {catalog.tick} 帧 · {chosen.length} 条轨道</b>
          <div className="bench-nav"><label>录制根拍数 <input type="number" min="1" max="100000" disabled={locked}
            value={blocks || ''} onChange={e => setDuration(e.target.value ? String(Number(e.target.value) * catalog.tick / catalog.sample_rate) : '')}/></label>
            {bench?.tracks && <button type="button" disabled={locked} onClick={() => {
              setChosen(bench.tracks); setDuration(String(bench.duration_seconds));
            }}>恢复环境预设</button>}
            {saveProfile && <button type="button" disabled={locked || !validTracks || !validDuration || !blocks || blocks > 100000}
              onClick={save}>写入环境预设</button>}
          </div>
          {catalog.releases?.map(r => <div key={r.sink}>{r.instance} · {r.source} → {r.steps.map(s =>
            s.pattern || ('÷' + s.every + ' 相位 ' + s.phase)).join(' → ')} → {r.target} · 直接调用
            {r.snapshots?.request && ' · 仅在新快照就绪后交付'}</div>)}
          {chosen.map(t => t.label || t.node + ':' + t.name).join('  ·  ')}
        </div>}
        {!liveMode && environment && result?.artifact && result.status === 'complete' &&
          <BenchReplay result={result} project={project} tickFrames={catalog.tick} rate={catalog.sample_rate}/>}
        <fieldset><legend>{$t('选择观测目标')}</legend>
          <div className="tuning-toolbar">
            <button type="button" disabled={!!blocked || busy} onClick={refresh}>{$t('刷新已编译目标')}</button>
            <input type="search" aria-label={$t('搜索目标')} placeholder={$t('实例路径、端口、数据ID')} value={search} onChange={e => setSearch(e.target.value)} />
            <select aria-label={$t('目标类型')} value={kind} onChange={e => setKind(e.target.value)}>
              {(liveMode?['all','output']:['all','output','input','slot','task']).map(k => <option key={k} value={k}>{$t(k === 'all' ? '全部' : kindLabel(k))}</option>)}
            </select>
            <small>{matching.length} {$t('个目标')}</small>
          </div>
          <div className="observation-targets">
            {visible.map(target => <div className="observation-target" key={targetKey(target)}>
              <div><b>{target.node}:{target.name}</b>
                <small>{$t(kindLabel(target.kind))} · {observationSignalText(target)}</small>
              </div>
              <button type="button" disabled={locked || selectedSet.has(targetKey(target)) || chosen.length >= 32}
                aria-label={$t('加入 {0}', [target.node + ':' + target.name])} onClick={() => add(target)}>
                {selectedSet.has(targetKey(target)) ? $t('已选择') : $t('加入')}</button>
            </div>)}
            {matching.length > visible.length && <p>{$t('只展示前300项；搜索可匹配完整目标列表。')}</p>}
          </div>
        </fieldset>
        <fieldset><legend>{$t('已选观测点')} ({chosen.length}/32)</legend>
          <small>{$t('发布：记录真实交付前的缓冲与发布序号。快照：主块执行完成后读取，可能仍是历史值，不表示新发布。')}</small>
          {chosen.map(item => <div className="observation-selected" key={targetKey(item)}>
            <b>{item.node}:{item.name}</b>
            {environment && item.signal_type === 'audio' && item.channels > 1 && <label>默认通道 <input type="number" min="1" max={item.channels}
              disabled={locked} value={(item.channel || 0) + 1} onChange={e => change(item, {
                channel: Math.max(0, Math.min(item.channels - 1, Number(e.target.value) - 1)),
              })}/></label>}
            <div>
              <select disabled={locked || liveMode} aria-label={$t('采样边界 {0}', [item.name])} value={item.mode}
                onChange={e => change(item, { mode: e.target.value })}>
                {item.modes.map(mode => <option key={mode} value={mode}>{$t(modeLabel(mode))}</option>)}</select>
              <label>{$t('每 N 次')} <input type="number" min="1" max="1000000" step="1"
                aria-label={$t('采样间隔 {0}', [item.name])} disabled={locked || liveMode || item.kind === 'task'} value={item.every}
                onChange={e => change(item, { every: e.target.value })} /></label>
              <button type="button" disabled={locked} onClick={() => setChosen(prev => prev.filter(t => targetKey(t) !== targetKey(item)))}>{$t('移除')}</button>
            </div>
          </div>)}
        </fieldset>
        <fieldset><legend>{$t('运行条件')}</legend><div className="tuning-export">
          <label>{$t('时长（秒）')} <input type="number" min="0.001" max="600" step="any"
            placeholder={String(catalog?.duration_seconds ?? '') || $t('工程自动时长')} value={duration}
            disabled={locked} onChange={e => setDuration(e.target.value)} /></label>
          <label>{$t('记录上限')} <select value={budget} disabled={locked} onChange={e => setBudget(Number(e.target.value))}>
            {[16,32,64,128].map(size => <option key={size} value={size}>{size} MiB</option>)}</select></label>
        </div>{liveMode&&<small>{knownRates?$t('预计记录约 {0} MiB（包含每次发布记录头，不含附加信息）；达到时长或容量停止录制。',[(estimateBytes/1024/1024).toFixed(1)]):$t('宿主未提供全部轨道的实际速率，容量只能以设定上限为准。')}</small>}<small>{$t('文件输入的实际EOF可能早于请求时长；达到记录容量后保留已采集数据并明确标记截断。')}</small></fieldset>
        {!liveMode && result && <fieldset><legend>{$t('录制结果')}</legend>
          <p role="status" className={result.status === 'complete' && result.run_status === 'ok' ? '' : 'tuning-warning'}>
            {$t('状态')}: {result.status} · {$t('运行')}: {result.run_status} · {result.rows ?? 0} {$t('条记录')}
            {' · '}{(result.bytes / 1024 / 1024).toFixed(2)} MiB
            {result.processed_frames != null && <> · {result.processed_frames} {$t('帧')}</>}
          </p>
          {result.track_summary?.map((summary, i) => <p key={i}>
            <b>{result.tracks[i]?.node}:{result.tracks[i]?.name}</b>
            {' · '}{summary.rows} {$t('记录')} / {summary.invalid} {$t('无效')}
            {summary.rows === 0 && <span className="tuning-warning"> {$t('未观察到目标事件')}</span>}
          </p>)}
          <div className="observation-links">
            {result.artifact && <a href={api.projectFileUrl(project, result.artifact)} download>{$t('下载时序记录 JSONL')}</a>}
            {result.request && <a href={api.projectFileUrl(project, result.request)} download>{$t('下载本次观测配置')}</a>}
          </div>
        </fieldset>}
        </>}
      </div>
      <footer><button type="button" disabled={busy} onClick={close}>{$t('关闭')}</button>
        <button type="button" className="tuning-primary" disabled={locked || !validTracks || !validDuration}
          onClick={start}>{liveMode?$t('实时运行并录波'):$t('运行并记录')}</button></footer>
    </section>
  </div>, document.body);
}
