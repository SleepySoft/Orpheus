import React, { useEffect, useId, useImperativeHandle, useRef, useState } from 'react';
import { useDebugTrace } from './DebugGraph';
import { useSnapshotReader } from './DebugBlock';
import DebugToolbar from './DebugToolbar';
import DebugWaveforms from './DebugWaveforms';
import { boundaries, stateNames, stopPhaseChoices } from './audioDebugModel';
import useDebugSession from './useDebugSession';
import './DebugWorkspace.css';

function Setup({ busy, disabled, send, options, component, revision }) {
  const [duration, setDuration] = useState('');
  if (component) return <section className="dbg-card dbg-setup">
    <p>只运行画布上的临时测试图：正弦测试输入和观测终点都已画出，不会接入原图，也不打开声卡。</p>
    <button className="dbg-primary" disabled={disabled} onClick={() => send('open', {
      source: 'graph', component_node: component.node, project_revision: revision, waveforms_only: true,
    })}>{busy ? '正在准备…' : '建立单组件调试会话'}</button>
  </section>;
  const action = (source, label, defaultSeconds) => {
    const option = options?.[source];
    const graphSource = source === 'graph';
    const seconds = duration === '' ? Math.min(defaultSeconds, option?.max_capture_seconds) : Number(duration);
    const available = graphSource ? option?.available : option?.max_capture_seconds;
    const reason = option?.reason || (!available ? '尚未确认调试支持情况，请刷新状态。'
      : !graphSource && (!Number.isInteger(seconds) || seconds < 1 || seconds > option.max_capture_seconds)
        ? `录波时长须为 1 至 ${option.max_capture_seconds} 秒的整数。` : '');
    const why = 'debug-input-' + source;
    return <div key={source}>
      <button className={source === 'device' || graphSource ? 'dbg-primary' : undefined} aria-describedby={reason ? why : undefined}
        disabled={disabled || !!reason} onClick={() => send('open', {
          source, ...(!graphSource && { capture_seconds: seconds }), waveforms_only: true,
        })}>{label}</button>
      {reason && <p className="dbg-warning" id={why}>{reason}</p>}
    </div>;
  };
  const tests = [
    options?.synthetic?.max_capture_seconds && action('synthetic', '建立合成调试会话', 10),
    options?.host_replay?.max_capture_seconds && action('host_replay', '用合成宿主输入调试', 1),
  ].filter(Boolean);
  return <section className="dbg-card dbg-setup">
    {action(options?.original_source === 'graph' ? 'graph' : 'device', busy ? '正在准备…' : '调试原输入', 10)}
    {tests.length > 0 && <details>
      <summary>使用测试输入</summary>
      <p className="dbg-muted">使用合成数据，不打开麦克风或扬声器，不改变工程。</p>
      {tests}
    </details>}
    {(tests.length > 0 || options?.device?.max_capture_seconds) && <details>
      <summary>录波设置</summary>
      <label>录波时长（秒） <input type="number" min="1" max="10" step="1" value={duration} placeholder="自动"
        disabled={disabled} onChange={(e) => setDuration(e.target.value)} /></label>
    </details>}
  </section>;
}

export function ScalarValueEditor({ param, label, initial, disabled, apply, kind, valueLabel = '当前夹具值', children }) {
  const [value, setValue] = useState(initial);
  const checkbox = typeof initial === 'boolean';
  const integer = kind === 'int' || param === 'int_value';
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
    <button disabled={disabled || !valid}>应用</button>
    <output>{valueLabel}：{checkbox ? (initial ? '开' : '关') : initial}</output>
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
        {name}
      </label>)}
    </div>
  </fieldset>;
}

function Execution({ project, compact, s, busy, disabled, send, stale, graph, onCloseFixture }) {
  const [advanced, setAdvanced] = useState(false);
  const [dbfs, setDbfs] = useState(false);
  const [stepPhases, setStepPhases] = useState(['PUBLISH']);
  const [breakPhases, setBreakPhases] = useState(['PUBLISH']);
  const [breakPort, setBreakPort] = useState({ node: '', port: '' });
  const [parameterNode, setParameterNode] = useState('');
  const [tab, setTab] = useState('waveform');
  const tabsId = useId();
  const fixtureEdit = graph?.fixtureEdit;
  useEffect(() => {
    if (fixtureEdit) setTab('parameters');
  }, [fixtureEdit]);
  const concise = (s.capabilities?.next_audio === true || s.capabilities?.next_call === true) && !advanced;
  const device = s.source === 'device';
  const replay = s.source === 'host_replay';
  const liveAvailable = !replay && s.capabilities?.return_live !== false;
  const armed = s.state === 'READY_PAUSED';
  const stopped = s.state === 'STOPPED';
  const paused = s.state === 'PAUSED' && s.paused && !s.draining;
  const ended = s.terminal || (replay && (s.host_replay?.terminal || (boundaries[s.reason] && s.reason !== 'WAIT_INPUT')));
  const locked = disabled || !!ended || !!s.draining || !(armed || paused || s.state === 'RUNNING');
  const { linked, focus, stop, pick, phase, fixtureFields } = useDebugTrace(graph, s, locked, stale);
  const unlinked = graph && !linked;
  const reader = useSnapshotReader(project, s, tab === 'waveform' && !compact && !stale && !unlinked);
  const node = s.nodes?.find((item) => item.id === focus?.id);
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
    if (device && (op === 'start' || op === 'return_live')
      && !window.confirm(op === 'start' ? '使用默认麦克风采集和播放？可能出声，暂停调试时会断音。'
        : '放弃未处理的缓存，重建算法历史并从新输入恢复设备输出？')) return;
    send(op, configurable && op === 'next_audio' ? { phases: stepPhases } : undefined);
  };
  const warning = s.complete === false ? '调试宿主未完整收尾' : boundaries[s.reason]
    || (['FAULT', 'ENTRY_REJECTED'].includes(s.reason) ? '组件处理异常' : '');
  const stopName = stop?.path.join(' › ') || s.current?.node;
  const tick = s.current?.tick;
  const availableFields = fixtureFields.flatMap((field) => {
    const entry = s.nodes?.find((item) => item.id === field.node)?.config?.find(({ name }) => name === field.param);
    return entry ? [{ ...field, value: s.fixture_values?.[field.node]?.[field.param] ?? entry.value }] : [];
  });
  const slots = [...(s.graph_parameters || []), ...(s.parameter_links || [])];
  const parameterNodes = s.nodes?.filter((item) =>
    item.config?.length || item.config_unavailable?.length || slots.some((slot) => slot.node === item.id)) || [];
  const selected = parameterNodes.find((item) => item.id === parameterNode)
    || parameterNodes.find((item) => item.id === node?.id) || parameterNodes[0];
  const slotNode = selected?.id;
  const graphSlots = slots.filter((item) => item.node === slotNode);
  return <>
    <DebugToolbar {...{ s, concise, busy, disabled, run, armed, paused, stopped, ended, end, liveAvailable }}
      blocked={disabled || unlinked} toggleMode={() => setAdvanced(!advanced)} configurable={configurable} />
    {!unlinked && phase && <div className="dbg-stop-summary dbg-flex">
      <p role="status" aria-label="当前停点">停点：{stopName ? `${stopName} · ` : ''}{phase}</p>
      {Number.isSafeInteger(tick) && tick >= 0 && <span aria-label="当前音频块">第 {tick + 1} 块</span>}
    </div>}
    {!unlinked && warning && <p className="dbg-warning" role="status">{warning}</p>}
    {configurable && !unlinked && <details className="dbg-card">
      <summary>停点设置</summary>
      <PhaseChoices label="单步停点" value={stepPhases} onChange={setStepPhases} disabled={disabled} />
      <PhaseChoices label="节点断点" value={breakPhases} onChange={setBreakPhases} disabled={locked} />
      {breakPhases.includes('PUBLISH') && (breakpointNode || node) && <label>发布端口{' '}
        <select value={configuredPort((breakpointNode || node).id)} disabled={locked}
          onChange={(event) => setBreakPort({ node: (breakpointNode || node).id, port: event.target.value })}>
          <option value="">任意输出端口</option>
          {(breakpointNode || node).outputs?.map((port) => <option key={port} value={port}>{port}</option>)}
        </select>
      </label>}
      {breakpointNode ? <button type="button" disabled={locked}
        onClick={() => applyBreakpoint(breakpointNode.id)}>应用到断点 · {breakpointNode.id}</button>
        : <p className="dbg-muted">点画布上的断点圆，将设置应用到该节点。</p>}
    </details>}
    <div className="dbg-tabs" role="tablist" aria-label="调试观测">
      {[['waveform', '波形'], ['parameters', '参数']].map(([id, label]) => (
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
      {!unlinked && availableFields.length > 0 && <section className="dbg-card" aria-label="参数测试夹具">
      <div className="dbg-flex"><strong>参数测试夹具</strong><button onClick={onCloseFixture}>关闭</button></div>
      <p className="dbg-muted">{paused && !ended ? '只写夹具，目标下次取值时读取。' : '暂停后才能写入夹具。'}</p>
      {availableFields.map(({ id, node, param, label, value }) => <ScalarValueEditor key={`${node}:${s.run_id}:${id}`}
        param={param} label={label} initial={value}
        disabled={disabled || !paused || !!ended}
        apply={(param, value) => send('set_fixture_value', { node, param, value })} />)}
    </section>}
    {!unlinked && <section className="dbg-card" aria-label="调试图参数槽">
      <strong>调试图参数槽</strong>
      {parameterNodes.length > 1 && <div><label>参数节点{' '}
        <select value={parameterNodes.some((item) => item.id === parameterNode) ? parameterNode : ''}
          onChange={(event) => setParameterNode(event.target.value)}>
          <option value="">自动 · {slotNode}</option>
          {parameterNodes.map(({ id }) => <option key={id} value={id}>{id}</option>)}
        </select>
      </label></div>}
      {selected && parameterNodes.length === 1 && <p>节点：{slotNode}</p>}
      {graphSlots.length === 0 && <p className="dbg-muted">{paused
        ? '此节点没有可查看的图参数槽。下方的工程配置只读。'
        : ended || stopped ? '会话已结束，不能再改值。' : '启动并暂停后，可在这里查看图参数槽并修改未接线的本地槽。'}</p>}
      {graphSlots.map(({ port, kind, source, value, initial, version, untracked, bound_value: bound, bound_version: boundVersion }) =>
        source ? <div key={port}>
          <strong>{port} ← {source}</strong>
          {untracked ? <p>上游接线 · 此连接未记录槽快照</p> : <>
            <p>{version ? `已提交 v${version}：${String(value)}` : '上游尚未发布'}</p>
            <small>{boundVersion ? `最近绑定 v${boundVersion}：${String(bound)}` : '尚未绑定'}</small>
          </>}
        </div> : <ScalarValueEditor key={`${s.run_id}:${slotNode}:${port}:${version}`} param={port} label={port}
          initial={version ? value : initial} kind={kind}
          valueLabel={version ? `已提交 v${version}` : '未覆盖 · 参考初值'} disabled={disabled || !paused || !!ended}
          apply={(param, next) => send('set_graph_parameter', { node: slotNode, port: param, value: next })}>
          <small>{boundVersion ? `最近绑定 v${boundVersion}：${String(bound)}` : '尚未绑定'}</small>
        </ScalarValueEditor>)}
      {graphSlots.length > 0 && <p className="dbg-muted">仅修改本次会话，不写回工程、不推进执行；已绑定的调用不会重取。</p>}
    </section>}
    {!unlinked && selected && <section className="dbg-card" aria-label="工程配置">
      <strong>工程配置（只读）</strong>
      <p className="dbg-muted">显示编译时的配置，不代表组件运行时读回值。</p>
      {(selected.config || []).map(({ name, label, value, unit }) =>
        <div key={name}>{label || name}：{Array.isArray(value) ? value.join('、') : String(value)} {unit}</div>)}
      {(selected.config_unavailable || []).map(({ name, label }) => <div key={name}>{label}：未提供配置值</div>)}
      {selected.config_truncated && <p className="dbg-muted">部分配置值未公开或超出展示范围。</p>}
    </section>}
    {unlinked && <p role="alert">无法核对原图，请刷新或重新打开调试。</p>}
    </div>
    <div role="tabpanel" id={`${tabsId}-waveform-panel`} aria-labelledby={`${tabsId}-waveform`}
      tabIndex={0} hidden={tab !== 'waveform'}>
      {!unlinked && <div role="group" aria-label="波形显示方式" className="dbg-flex dbg-wave-mode">
        <button type="button" aria-pressed={!dbfs} onClick={() => setDbfs(false)}>线性波形</button>
        <button type="button" aria-pressed={dbfs} onClick={() => setDbfs(true)}>dBFS 电平</button>
      </div>}
      {unlinked ? <p role="alert">无法核对原图，请刷新或重新打开调试。</p>
        : node ? <DebugWaveforms key={node.id} node={node} links={s.audio_links || []}
        events={s.events} stop={s.current} reader={reader} dbfs={dbfs} />
        : <p className="dbg-muted">{pick ? '请选择具体组件。' : '点击节点查看波形。'}</p>}
    </div>
  </>;
}

export default function DebugWorkspace({ project, canEdit, onClose, graph, onCloseFixture }) {
  const [compact, setCompact] = useState(false);
  const { s, active, busy, failure, stale, refresh, send } = useDebugSession(project, canEdit, onClose);
  const pick = graph?.fixtureEdit || graph?.pick;
  const lastPick = useRef(pick);
  useEffect(() => {
    if (pick && lastPick.current !== pick) setCompact(false);
    lastPick.current = pick;
  }, [pick]);
  const exit = () => {
    if (busy) return;
    if (!canEdit || !s?.session_id) { onClose(); return; }
    if (!active || window.confirm('结束当前调试并释放会话？未保存的波形将不再可用。')) send('close');
  };
  const disabled = !!busy || !!stale;
  return <aside role="dialog" aria-modal="false" className={'audio-debug' + (compact ? ' dbg-compact' : '')}
    aria-labelledby="debug-title" onKeyDown={(e) => e.stopPropagation()}>
    <div className="dbg-bar">
      <h2 id="debug-title">音频调试工作台</h2>
      {!compact && canEdit && stale && <button disabled={!!busy} onClick={refresh}>刷新状态</button>}
      <button aria-expanded={!compact} onClick={() => setCompact(!compact)}>{compact ? '展开调试' : '收起调试'}</button>
      <button disabled={!!busy} onClick={exit}>退出调试</button>
    </div>
    {compact && <div className="dbg-mini" role="status">
      {!canEdit ? '编辑权已失效' : stale || graph?.changed ? '状态待核实' : stateNames[s?.state]}
      {canEdit && failure && <div role="alert" title={failure}>指令失败，请展开查看</div>}
    </div>}
    <div className="dbg-body" hidden={compact && !(s?.session_id && canEdit)}>
      {graph?.changed && !s?.session_id && <div role="alert">磁盘版本已变化，请退出并重新加载工程。</div>}
      {!canEdit ? <p role="alert">编辑权已失效。</p> : <>
        {busy && <div role="status">正在等待调试宿主确认</div>}
        {(failure || stale) && <div role="alert">{failure} {stale}</div>}
        {!s ? !stale && <p role="status">正在确认会话…</p> : s.session_id ?
          <Execution key={s.session_id} {...{ project, compact, s, disabled, busy, send, stale, graph, onCloseFixture }} /> :
          <Setup disabled={disabled || graph?.changed} options={s.input_options}
            component={graph?.component} revision={graph?.revision} {...{ busy, send }} />}
      </>}
    </div>
  </aside>;
}
