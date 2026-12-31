import React, { useEffect, useId, useImperativeHandle, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useDebugTrace } from './DebugGraph';
import { useSnapshotReader } from './DebugBlock';
import { compositeAdvanceOps } from './debugCompositeBoundary';
import DebugToolbar from './DebugToolbar';
import DebugWaveforms from './DebugWaveforms';
import DebugRecording from './DebugRecording';
import { boundaries, stateNames, stopPhaseChoices } from './audioDebugModel';
import useDebugSession from './useDebugSession';
import DebugPipeline from './DebugPipeline';
import './DebugWorkspace.css';
import { t as $t } from './i18n';

const isFrameIndex = (value) => Number.isSafeInteger(value) && value >= 0;
const formatFrames = (value) => value.toLocaleString('zh-CN');

export function FileSourceReadout({ status }) {
  const { source, source_kind: kind, decoded_source_frames: decoded, decoded_short_tail_frames: mp3Tail,
    file_source_frames: file, file_short_tail_frames: wavTail,
    source_window_frames: windowFrames, next_source_frame: nextFrame } = status || {};
  // MP3 解码字段和 WAV 文件字段不互相推断，也不从调用停点猜进度。
  const mp3 = isFrameIndex(decoded);
  const total = mp3 ? decoded : file;
  if (source !== 'graph' || kind !== 'file' || !isFrameIndex(total)) return null;
  const codec = mp3 ? 'MP3' : 'WAV';
  const padded = !mp3 && isFrameIndex(wavTail) && wavTail > 0 &&
    isFrameIndex(windowFrames) && windowFrames >= total;
  return <p className="dbg-source-readout" aria-label={codec + $t(' 文件进度')}>
    <strong>{codec}</strong> · {mp3 ? $t('解码共') : $t('文件共')} {formatFrames(total)} {$t("帧")}
    {isFrameIndex(nextFrame) && $t(' · 下一块起始帧 ') + formatFrames(nextFrame)}
    {isFrameIndex(windowFrames) && windowFrames < total && $t(' · 本次单步窗口 ') + formatFrames(windowFrames) + $t(' 帧')}
    {mp3 && isFrameIndex(mp3Tail) && mp3Tail > 0 && $t(' · 文件尾部 ') + formatFrames(mp3Tail) + $t(' 帧不足整块，不参与单步')}
    {padded && $t(' · 文件尾部 ') + formatFrames(wavTail) + $t(' 帧，最后一块补零')}
  </p>;
}

function Setup({ busy, disabled, send, options, component, revision }) {
  const [duration, setDuration] = useState('');
  if (component) return <section className="dbg-card dbg-setup">
    <p>{$t("只运行画布上的临时测试图：正弦测试输入和观测终点都已画出，不会接入原图，也不打开声卡。")}</p>
    <button className="dbg-primary" disabled={disabled} onClick={() => send('open', {
      source: 'graph', component_node: component.node, project_revision: revision, waveforms_only: false,
    })}>{busy ? $t('正在准备…') : $t('建立单组件调试会话')}</button>
  </section>;
  const action = (source, label, defaultSeconds) => {
    const option = options?.[source];
    const graphSource = source === 'graph';
    const seconds = duration === '' ? Math.min(defaultSeconds, option?.max_capture_seconds) : Number(duration);
    const available = option?.available !== false && (graphSource ? option?.available : option?.max_capture_seconds);
    const graphDescriptions = { file: $t('回放工程文件输入，不录制硬件。'),
      native_generator: $t('运行原图信号源，不录制硬件。'),
      synthetic_injection: $t('在原图上注入合成数据，不是录制的真实输入。') };
    const descriptions = { graph: graphDescriptions[option?.kind] || $t('使用工程支持的原图输入。'),
      synthetic: $t('使用合成信号，不录真实设备。'),
      host_replay: $t('使用合成宿主输入，不是实际宿主或硬件录制。'), device: $t('捕获支持的声卡输入，再观察已捕获数据。') };
    const reason = option?.reason || (!available ? $t('尚未确认调试支持情况，请刷新状态。')
      : !graphSource && (!Number.isInteger(seconds) || seconds < 1 || seconds > option.max_capture_seconds)
        ? $t("录波时长须为 1 至 {0} 秒的整数。", [option.max_capture_seconds]) : '');
    const why = 'debug-input-' + source;
    return <div key={source}>
      <button className={source === 'device' || graphSource ? 'dbg-primary' : undefined} aria-describedby={why}
        disabled={disabled || !!reason} onClick={() => send('open', {
          source, ...(!graphSource && { capture_seconds: seconds }), waveforms_only: false,
        })}>{label}</button>
      <p className={reason ? 'dbg-warning' : 'dbg-muted'} id={why}>{reason || descriptions[source]}</p>
    </div>;
  };
  const tests = [
    options?.synthetic?.max_capture_seconds && action('synthetic', $t('建立合成调试会话'), 10),
    (options?.host_replay?.max_capture_seconds || options?.host_replay?.reason) && action('host_replay', $t('用合成宿主输入调试'), 1),
  ].filter(Boolean);
  return <section className="dbg-card dbg-setup">
    {action(options?.original_source === 'graph' ? 'graph' : 'device', busy ? $t('正在准备…') : $t('调试原输入'), 10)}
    {tests.length > 0 && <details>
      <summary>{$t("使用测试输入")}</summary>
      <p className="dbg-muted">{$t("使用合成数据，不打开麦克风或扬声器，不改变工程。")}</p>
      {tests}
    </details>}
    {(tests.length > 0 || options?.device?.max_capture_seconds) && <details>
      <summary>{$t("录波设置")}</summary>
      <label>{$t("录波时长（秒）")} <input type="number" min="1" max="10" step="1" value={duration} placeholder={$t("自动")}
        disabled={disabled} onChange={(e) => setDuration(e.target.value)} /></label>
    </details>}
  </section>;
}

export function ScalarValueEditor({ param, label, initial, disabled, apply, kind, valueLabel, children }) {
  const [value, setValue] = useState(initial);
  const checkbox = typeof initial === 'boolean';
  const integer = kind === 'int';
  const valid = checkbox || (value !== '' && Math.abs(Number(value)) <= 3.4028234663852886e38
    && (!integer || (Number.isInteger(Number(value)) && Number(value) >= -2147483648 && Number(value) <= 2147483647)));
  return <form className="dbg-flex" onSubmit={(event) => {
    event.preventDefault();
    if (!disabled && valid) apply(param, checkbox ? value : Number(value));
  }}>
    <label>{label}{' '}
      {checkbox ? <input type="checkbox" checked={value} disabled={disabled} onChange={(event) => setValue(event.target.checked)} />
        : <input type="number" step={integer ? 1 : 'any'} value={value} disabled={disabled} onChange={(event) => setValue(event.target.value)} />}
    </label>
    <button disabled={disabled || !valid}>{$t("应用")}</button>
    <output>{valueLabel}{$t('：')}{checkbox ? (initial ? $t('开') : $t('关')) : initial}</output>
    {children}
  </form>;
}

function PhaseChoices({ label, value, onChange, disabled }) {
  return <fieldset disabled={disabled}>
    <legend>{label}</legend>
    <div className="dbg-flex">
      {stopPhaseChoices.map(([phase, name]) => <label key={phase}>
        <input type="checkbox" checked={value.includes(phase)}
          disabled={value.length === 1 && value.includes(phase)}
          onChange={({ target }) => onChange(target.checked ? [...value, phase] : value.filter((item) => item !== phase))} />
        {$t(name)}
      </label>)}
    </div>
  </fieldset>;
}

function Execution({ project, compact, s, busy, disabled, send, stale, graph, recordingDock, pipelineDock, onShowResources }) {
  const [advanced, setAdvanced] = useState(false);
  const [dbfs, setDbfs] = useState(false);
  const [stepPhases, setStepPhases] = useState(['PUBLISH']);
  const [breakPhases, setBreakPhases] = useState(['PUBLISH']);
  const [breakPort, setBreakPort] = useState({ node: '', port: '' });
  const [parameterNode, setParameterNode] = useState('');
  const [tab, setTab] = useState('waveform');
  const [recordingOpen, setRecordingOpen] = useState(false);
  const [follow, setFollow] = useState(true);
  const tabsId = useId();
  const concise = (s.capabilities?.next_audio === true || s.capabilities?.next_call === true) && !advanced;
  const device = s.source === 'device';
  const replay = s.source === 'host_replay';
  const liveAvailable = !replay && s.capabilities?.return_live !== false;
  const armed = s.state === 'READY_PAUSED';
  const stopped = s.state === 'STOPPED';
  const paused = s.state === 'PAUSED' && s.paused && !s.draining;
  const ended = s.terminal || (replay && (s.host_replay?.terminal || (boundaries[s.reason] && s.reason !== 'WAIT_INPUT')));
  const locked = disabled || !!ended || !!s.draining || !(armed || paused || s.state === 'RUNNING');
  const { linked, focus, stop, pick, phase, bindings, boundary, pendingAtom, reveal } = useDebugTrace(graph, s, locked, stale, follow);
  const unlinked = graph && !linked;
  const reader = useSnapshotReader(project, s, tab === 'waveform' && !compact && !stale && !unlinked);
  const node = s.nodes?.find((item) => item.id === focus?.id);
  const sourceNode = focus && graph?.views?.[focus.viewKey]?.nodes.find((item) => item.id === focus.leaf);
  const openResources = () => {
    if (!onShowResources || !sourceNode || !node || sourceNode.data.component !== node.component) return;
    const { label, component, params } = sourceNode.data;
    onShowResources(component, { id: sourceNode.id, label, component, params: params || {}, instance_path: focus.path });
  };
  const configurable = s.capabilities?.stop_phases === true;
  const breakpointNode = s.nodes?.find((item) => item.id === s.breakpoint?.node);
  const configuredPort = (id) => breakPhases.includes('PUBLISH') && breakPort.node === id ? breakPort.port : '';
  const applyBreakpoint = (id) => send('breakpoint', { node: id, phases: breakPhases, port: configuredPort(id) });
  useImperativeHandle(graph?.quick || null, () => (id) => {
    if (locked || unlinked || !s.nodes.some((item) => item.id === id)) return;
    const remove = s.breakpoint?.node === id && (configurable || s.breakpoint.kind === 'ENTER');
    if (configurable && !remove) { applyBreakpoint(id); return; }
    send('breakpoint', { node: remove ? '' : id, kind: remove ? '' : 'ENTER', port: '' });
  });
  const end = s.current?.kind === 'TICK_END' || s.reason === 'WAIT_INPUT';
  const run = (op) => {
    if (compositeAdvanceOps.has(op) && reveal()) return;
    if (device && (op === 'start' || op === 'return_live')
      && !window.confirm(op === 'start' ? $t('使用默认麦克风采集和播放？可能出声，暂停调试时会断音。')
        : $t('放弃未处理的缓存，重建算法历史并从新输入恢复设备输出？'))) return;
    send(op, configurable && op === 'next_audio' ? { phases: stepPhases } : undefined);
  };
  const warning = s.complete === false ? $t('调试宿主未完整收尾') : $t(boundaries[s.reason])
    || (['FAULT', 'ENTRY_REJECTED'].includes(s.reason) ? $t('组件处理异常') : '');
  const stopName = stop?.path.join(' › ') || s.current?.node;
  const tick = s.current?.tick;
  const slots = [...(s.graph_parameters || []), ...(s.parameter_links || [])];
  const parameterNodes = s.nodes?.filter((item) =>
    item.config?.length || item.config_unavailable?.length || slots.some((slot) => slot.node === item.id)) || [];
  const selected = parameterNodes.find((item) => item.id === parameterNode)
    || parameterNodes.find((item) => item.id === node?.id) || parameterNodes[0];
  const slotNode = selected?.id;
  const graphSlots = slots.filter((item) => item.node === slotNode);
  const pipeline = <DebugPipeline status={s} stale={stale || unlinked} follow={follow} setFollow={setFollow}
    canLocate={(id) => !!(graph?.locate && bindings && bindings.byId.has(id))}
    locate={(id) => { const address = bindings && bindings.byId.get(id); if (address) graph?.locate?.(address); }} />;
  return <>
    <DebugToolbar {...{ s, concise, busy, disabled, run, armed, paused, stopped, ended, end, liveAvailable }}
      boundary={!!boundary} blocked={disabled || unlinked} toggleMode={() => setAdvanced(!advanced)} configurable={configurable} />
    {pipelineDock ? createPortal(pipeline, pipelineDock) : pipeline}
    {!unlinked && phase && <div className="dbg-stop-summary dbg-flex">
      <p role="status" aria-label={$t("当前停点")}>{$t("停点：")}{stopName ? `${stopName} · ` : ''}{phase}</p>
      {Number.isSafeInteger(tick) && tick >= 0 && <span aria-label={$t("当前音频块")}>{$t("第")} {tick + 1} {$t("块")}</span>}
    </div>}
    {pendingAtom && <p className="dbg-muted">{$t("内部实际停点：")}{pendingAtom.path.join(' → ')}{$t("。再单步可查看当前内部停点，不推进执行。")}</p>}
    {!unlinked && !compact && <FileSourceReadout status={s} />}
    {!unlinked && warning && <p className="dbg-warning" role="status">{warning}</p>}
    {!unlinked && onShowResources && sourceNode && node && sourceNode.data.component === node.component
      && <button type="button" className="dbg-component-detail" title={focus.path.join(' › ')}
        onClick={openResources}>{$t("组件详情")}</button>}
    {!unlinked && recordingDock && s.capabilities?.recording && !recordingOpen && s.state !== 'STOPPED'
      && <button type="button" disabled={disabled} onClick={() => setRecordingOpen(true)}>{$t("波形录制")}</button>}
    {!unlinked && recordingDock && s.capabilities?.recording && recordingOpen && createPortal(
      <DebugRecording key={`${s.run_id}:${s.recording?.id}`} {...{ project, s, send, disabled }}
        close={() => setRecordingOpen(false)} />, recordingDock)}
    {configurable && !unlinked && <details className="dbg-card">
      <summary>{$t("停点设置")}</summary>
      <PhaseChoices label={$t("单步停点")} value={stepPhases} onChange={setStepPhases} disabled={disabled} />
      <PhaseChoices label={$t("节点断点")} value={breakPhases} onChange={setBreakPhases} disabled={locked} />
      {breakPhases.includes('PUBLISH') && (breakpointNode || node) && <label>{$t("发布端口")}{' '}
        <select value={configuredPort((breakpointNode || node).id)} disabled={locked}
          onChange={(event) => setBreakPort({ node: (breakpointNode || node).id, port: event.target.value })}>
          <option value="">{$t("任意输出端口")}</option>
          {(breakpointNode || node).outputs?.map((port) => <option key={port} value={port}>{port}</option>)}
        </select>
      </label>}
      {breakpointNode ? <button type="button" disabled={locked}
        onClick={() => applyBreakpoint(breakpointNode.id)}>{$t("应用到断点 ·")} {breakpointNode.id}</button>
        : <p className="dbg-muted">{$t("点画布上的断点圆，将设置应用到该节点。")}</p>}
    </details>}
    <div className="dbg-tabs" role="tablist" aria-label={$t("调试观测")}>
      {[['waveform', $t('接口数据')], ['parameters', $t('参数')]].map(([id, label]) => (
        <button key={id} type="button" role="tab" id={`${tabsId}-${id}`} aria-selected={tab === id}
          aria-controls={`${tabsId}-${id}-panel`} tabIndex={tab === id ? 0 : -1}
          onClick={() => setTab(id)} onKeyDown={(event) => {
            if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
            event.preventDefault();
            const target = event.key === 'Home' ? 'waveform' : event.key === 'End' ? 'parameters'
              : id === 'waveform' ? 'parameters' : 'waveform';
            setTab(target);
            document.getElementById(`${tabsId}-${target}`)?.focus();
          }}>{label}</button>
      ))}
    </div>
    <div role="tabpanel" id={`${tabsId}-parameters-panel`} aria-labelledby={`${tabsId}-parameters`}
      tabIndex={0} hidden={tab !== 'parameters'}>
    {!unlinked && <section className="dbg-card" aria-label={$t("调试图参数槽")}>
      <strong>{$t("调试图参数槽")}</strong>
      {parameterNodes.length > 1 && <div><label>{$t("参数节点")}{' '}
        <select value={parameterNodes.some((item) => item.id === parameterNode) ? parameterNode : ''}
          onChange={(event) => setParameterNode(event.target.value)}>
          <option value="">{$t("自动 ·")} {slotNode}</option>
          {parameterNodes.map(({ id }) => <option key={id} value={id}>{id}</option>)}
        </select>
      </label></div>}
      {selected && parameterNodes.length === 1 && <p>{$t("节点：")}{slotNode}</p>}
      {graphSlots.length === 0 && <p className="dbg-muted">{paused
        ? $t('此节点没有可查看的图参数槽。下方的工程配置只读。')
        : ended || stopped ? $t('会话已结束，不能再改值。') : $t('启动并暂停后，可在这里查看图参数槽并修改未接线的本地槽。')}</p>}
      {graphSlots.map(({ port, kind, source, value, initial, version, untracked, bound_value: bound, bound_version: boundVersion }) =>
        source ? <div key={port}>
          <strong>{port} ← {source}</strong>
          {untracked ? <p>{$t("上游接线 · 此连接未记录槽快照")}</p> : <>
            <p>{version ? $t("已提交 v{0}：{1}", [version, String(value)]) : $t('上游尚未发布')}</p>
            <small>{boundVersion ? $t("最近绑定 v{0}：{1}", [boundVersion, String(bound)]) : $t('尚未绑定')}</small>
          </>}
        </div> : <ScalarValueEditor key={`${s.run_id}:${slotNode}:${port}:${version}`} param={port} label={port}
          initial={version ? value : initial} kind={kind}
          valueLabel={version ? $t("已提交 v{0}", [version]) : $t('未覆盖 · 参考初值')} disabled={disabled || !paused || !!ended}
          apply={(param, next) => send('set_graph_parameter', { node: slotNode, port: param, value: next })}>
          <small>{boundVersion ? $t("最近绑定 v{0}：{1}", [boundVersion, String(bound)]) : $t('尚未绑定')}</small>
        </ScalarValueEditor>)}
      {graphSlots.length > 0 && <p className="dbg-muted">{$t("仅修改本次会话，不写回工程、不推进执行；已绑定的调用不会重取。")}</p>}
    </section>}
    {!unlinked && selected && <section className="dbg-card" aria-label={$t("工程配置")}>
      <strong>{$t("工程配置（只读）")}</strong>
      <p className="dbg-muted">{$t("显示编译时的配置，不代表组件运行时读回值。")}</p>
      {(selected.config || []).map(({ name, label, value, unit }) =>
        <div key={name}>{label || name}{$t('：')}{Array.isArray(value) ? value.join($t('、')) : String(value)} {unit}</div>)}
      {(selected.config_unavailable || []).map(({ name, label }) => <div key={name}>{label}{$t("：未提供配置值")}</div>)}
      {selected.config_truncated && <p className="dbg-muted">{$t("部分配置值未公开或超出展示范围。")}</p>}
    </section>}
    {unlinked && <p role="alert">{$t("无法核对原图，请刷新或重新打开调试。")}</p>}
    </div>
    <div role="tabpanel" id={`${tabsId}-waveform-panel`} aria-labelledby={`${tabsId}-waveform`}
      tabIndex={0} hidden={tab !== 'waveform'}>
      {!unlinked && node && Object.values(node.signatures || {}).some((sig) => sig.type === 'audio' && !sig.logical_type && !sig.logical_layout)
        && <div role="group" aria-label={$t("波形显示方式")} className="dbg-flex dbg-wave-mode">
        <button type="button" aria-pressed={!dbfs} onClick={() => setDbfs(false)}>{$t("线性波形")}</button>
        <button type="button" aria-pressed={dbfs} onClick={() => setDbfs(true)}>{$t("dBFS 电平")}</button>
      </div>}
      {unlinked ? <p role="alert">{$t("无法核对原图，请刷新或重新打开调试。")}</p>
        : node ? <DebugWaveforms key={node.id} node={node} links={s.audio_links || []}
        events={s.events} stop={s.current} reader={reader} dbfs={dbfs} />
        : <p className="dbg-muted">{pick ? $t('请选择具体组件。') : $t('点击节点查看音频和接口数据。')}</p>}
    </div>
  </>;
}

export default function DebugWorkspace({ onBench, project, canEdit, onClose, graph, recordingDock, pipelineDock, onShowResources }) {
  const [compact, setCompact] = useState(false);
  const { s, active, busy, failure, stale, refresh, send, openingStep } = useDebugSession(project, canEdit, onClose);
  const pick = graph?.pick;
  const lastPick = useRef(pick);
  useEffect(() => {
    if (pick && lastPick.current !== pick) setCompact(false);
    lastPick.current = pick;
  }, [pick]);
  const exit = () => {
    if (busy) return;
    if (!canEdit || !s?.session_id) { onClose(); return; }
    if (!active || window.confirm($t('结束当前调试并释放会话？未保存的波形将不再可用。'))) send('close');
  };
  const disabled = !!busy || !!stale;
  return <aside role="dialog" aria-modal="false" className={'audio-debug' + (compact ? ' dbg-compact' : '')}
    aria-labelledby="debug-title" onKeyDown={(e) => e.stopPropagation()}>
    <div className="dbg-bar">
      <h2 id="debug-title">{$t("音频调试工作台")}</h2>
      {!compact && canEdit && stale && <button disabled={!!busy} onClick={refresh}>{$t("刷新状态")}</button>}
      <button aria-expanded={!compact} onClick={() => setCompact(!compact)}>{compact ? $t('展开调试') : $t('收起调试')}</button>
      <button disabled={!!busy} onClick={exit}>{$t("退出调试")}</button>
    </div>
    {compact && <div className="dbg-mini" role="status">
      {!canEdit ? $t('编辑权已失效') : stale || graph?.changed ? $t('状态待核实') : $t(stateNames[s?.state])}
      {canEdit && failure && <div role="alert" title={failure}>{$t("指令失败，请展开查看")}</div>}
    </div>}
    <div className="dbg-body" hidden={compact && !(s?.session_id && canEdit)}>
      {graph?.changed && !s?.session_id && <div role="alert">{$t("磁盘版本已变化，请退出并重新加载工程。")}</div>}
      {!canEdit ? <p role="alert">{$t("编辑权已失效。")}</p> : <>
        {busy && <div role="status">{openingStep || $t('正在等待调试宿主确认')}</div>}
        {(failure || stale) && <div role="alert">{failure} {stale}</div>}
        {onBench && !s?.session_id && !graph?.component && <section className="dbg-card">
          <button className="dbg-primary" disabled={busy} onClick={onBench}>打开模型工作台</button>
          <p>按活动环境离线录制，再逐拍查看发布波形和任务执行次数。</p>
        </section>}
        {!compact && s?.execution_note && <p className="dbg-execution-note"><strong>{$t("执行说明：")}</strong>{s.execution_note}</p>}
        {!s ? !stale && <p role="status">{$t("正在确认会话…")}</p> : s.session_id ?
          <Execution key={s.session_id} {...{ project, compact, s, disabled, busy, send, stale, graph, recordingDock, pipelineDock, onShowResources }} /> :
          <Setup disabled={disabled || graph?.changed} options={s.input_options}
            component={graph?.component} revision={graph?.revision} {...{ busy, send }} />}
      </>}
    </div>
  </aside>;
}
