import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { t as $t } from './i18n';
import RuntimeFaultPanel from './RuntimeFaultPanel';
import { consoleRows } from './runtimeConsoleState';
import './RuntimeConsole.css';

function elapsed(value) {
  return Number.isFinite(value) && value >= 0 ? value.toFixed(1) + ' s' : null;
}

function modeText(mode) {
  return { 'dynamic-paced': $t('实时推进'), 'dynamic-device': $t('设备实时'),
    offline_live: $t('实时推进'), paced: $t('实时推进'), realtime: $t('设备实时'), serial: $t('串口') }[mode] || mode;
}

const environmentText = (execution, requested) => execution?.environment
  ? $t('实际运行环境：{0}', [execution.environment])
  : requested ? $t('本次请求环境：{0}（宿主未确认）', [requested]) : null;

function sessionText(row) {
  const e = row.execution || {};
  if (row.kind === 'start') {
    const mode = modeText(e.mode);
    return [$t('会话开始'), environmentText(e,row.requestedEnvironment), mode, elapsed(e.planned_seconds) ? $t('计划') + ' ' + elapsed(e.planned_seconds) : null].filter(Boolean).join(' · ');
  }
  if (row.kind === 'gap') return $t('有 {0} 行已超出宿主日志缓存', [row.count]);
  const reason = { process_exit: $t('进程正常退出'), time_cap: $t('达到计划时限，宿主停止'), user_stop: $t('手动停止'),
    process_error: $t('异常结束'), server_shutdown: $t('服务关闭'), internal_stop: $t('内部停止'), cleanup: $t('回收会话'), replaced: $t('会话已替换') }[e.stop_reason] || e.stop_reason;
  return [row.exitCode == null && !reason ? $t('会话已断开，退出状态未确认') : $t('会话结束'), environmentText(e,row.requestedEnvironment), reason, elapsed(e.elapsed_seconds),
    row.exitCode == null ? null : 'exit ' + row.exitCode].filter(Boolean).join(' · ');
}

// The diagnostics panel reports current/history state, whereas the scrolling
// area below is a single timeline of actual messages, not another fault copy.
export default function RuntimeConsole({ entries, runtime, rt, height, onClear, faultProps, hostStatus }) {
  const rows = consoleRows(entries, runtime);
  const [follow, setFollow] = useState(true);
  const [diagnostics, setDiagnostics] = useState(null);
  const scroll = useRef(null);
  const faultCount = (rt.faults || []).filter(f => f.flags).length;
  const history = (rt.faults || []).some(f => f.count);
  const serious = faultCount > 0 || !!rt.endpointFaulted || (!rt.running && rt.faultFinalComplete === false) || !!rt.faultError;
  const diagnose = rt.running || history || serious || rt.faultSupported;
  const openDiagnostics = diagnostics === null ? serious || history : diagnostics;
  const latestError = useRef(false);
  useEffect(() => {
    if (serious && !latestError.current) setDiagnostics(true);
    latestError.current = serious;
  }, [serious]);
  const execution = rt.execution;
  const environment = environmentText(execution, rt.requestedEnvironment);
  const planned = elapsed(execution?.planned_seconds);
  const observed = elapsed(execution?.elapsed_seconds);
  const newest = rows.at(-1)?.key;
  useLayoutEffect(() => {
    if (follow && scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [follow, newest, rows.length, height]);
  const onScroll = () => {
    const el = scroll.current;
    if (el && el.scrollHeight - el.clientHeight - el.scrollTop > 20) setFollow(false);
  };
  return <div className="runtime-console" style={{ height }} aria-label={$t('运行控制台')}>
    <div className="runtime-console-toolbar">
      {diagnose && <button type="button" className={'runtime-console-diagnosis' + (serious?' has-fault':'')}
        aria-expanded={openDiagnostics} onClick={()=>setDiagnostics(!openDiagnostics)}>
        {$t('组件故障')} · {rt.faultSupported && rt.faultReady || faultCount ? faultCount : '—'} {openDiagnostics ? '▾' : '▸'}
      </button>}
      {execution && <span className="runtime-console-execution" aria-label={$t('运行时长')}
        title={$t('会话耗时含启动与停止收尾；计划时长不表示已处理帧数，实际文件输入长度可能覆盖计划')}>
        {environment ? environment + ' · ' : ''}{modeText(execution.mode) ? modeText(execution.mode) + ' · ' : ''}{rt.running ? $t('运行中') : $t('已停止')}{observed ? ' · ' + observed : ''}{planned ? ' / ' + $t('计划') + ' ' + planned : ''}
      </span>}
      {hostStatus}
      <span className="runtime-console-spacer"/>
      <button type="button" aria-pressed={follow} onClick={()=>setFollow(!follow)}>{$t('跟随最新')}</button>
      <button type="button" title={$t('仅清空显示；保留故障记录和日志文件')} onClick={onClear} disabled={!rows.length}>{$t('清空显示')}</button>
    </div>
    {diagnose && openDiagnostics && <RuntimeFaultPanel {...faultProps} finalComplete={rt.running ? undefined : faultProps.finalComplete} />}
    <div ref={scroll} className="runtime-console-scroll" role="log" aria-label={$t('控制台时间线')} onScroll={onScroll} onWheel={event => { if (event.deltaY < 0) setFollow(false); }}>
      {rows.length === 0 && <div className="runtime-console-empty">{$t('（等待日志…）')}</div>}
      {rows.map(row => <div key={row.key} data-log-key={row.key} className={'runtime-console-row runtime-console-' + row.kind + (row.faulted ? ' runtime-console-error' : '')}>
        <time>{new Date(row.time).toLocaleTimeString()}</time>
        <div className="runtime-console-message">
          {row.kind === 'job' ? <><strong>{row.title}</strong>{(row.lines || []).filter(x=>x != null && x !== '').map((x,i)=><div className="runtime-console-text" key={i}>{String(x)}</div>)}</>
            : row.kind === 'line' ? <div className="runtime-console-text">{row.text}</div>
              : <strong>{sessionText(row)}</strong>}
        </div>
      </div>)}
    </div>
  </div>;
}
