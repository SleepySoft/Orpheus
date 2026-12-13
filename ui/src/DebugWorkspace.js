import React, { useEffect, useImperativeHandle, useRef, useState } from 'react';
import { useDebugTrace } from './DebugGraph';
import { useSnapshotReader } from './DebugBlock';
import { boundaries, eventForPick, eventNames, stateNames, stepReason, steps } from './audioDebugModel';
import DebugTimeline, { Capture } from './DebugTimeline';
import useDebugSession from './useDebugSession';
import './DebugWorkspace.css';

function Setup({ busy, disabled, send, consent, setConsent, hostDemo }) {
  const [source, setSource] = useState(hostDemo ? 'host_replay' : 'synthetic');
  const [seconds, setSeconds] = useState(hostDemo ? '1' : '10');
  const device = source === 'device';
  const replay = source === 'host_replay';
  return <section className="dbg-card dbg-setup">
    <h3>准备独立调试会话</h3>
    <p>Windows 本机 · 单任务 · 使用已保存的工程。{replay
      ? '宿主先为各路输入提交同一帧起点的完整块，再推动任务一拍。不会打开麦克风或扬声器。'
      : '工程需要唯一的默认设备输入。选择合成输入不会打开麦克风或扬声器。'}</p>
    <div className="dbg-flex">
      <label>输入来源 <select value={source} disabled={disabled}
        onChange={(e) => { setSource(e.target.value); setConsent(false); }}>
        <option value="synthetic">合成输入 · 不接设备</option>
        <option value="host_replay">宿主同步输入（演示）</option>
        <option value="device">设备调试 · 默认音频设备</option>
      </select></label>
      <label>{replay ? '记录时长（秒）' : '录波总窗（秒）'} <input type="number" min="1" max="10" step="1" value={seconds}
        disabled={disabled} onChange={(e) => setSeconds(e.target.value)} /></label>
    </div>
    {replay ? <p className="dbg-muted">
      {hostDemo ? '检测到双路宿主演示图，已预选此模式。' : '适用于宿主提供输入、由任务时钟推进的图。'}
      合成记录长 1 至 10 秒，按拍读取，段末停住。示例的 vehicle 和 audio_in 同拍供数，不是真实车况或麦克风录音。
    </p> : <p className="dbg-muted">1 至 10 秒，含断点前后输入。暂停后按缓存顺序逐拍执行，缺块时停住。实际容量以会话回复为准。</p>}
    {device && <label className="dbg-warning">
      <input type="checkbox" checked={consent} disabled={disabled} onChange={(e) => setConsent(e.target.checked)} />
      我允许使用默认麦克风和播放设备，了解会采集音频、可能出声，暂停会断音并丢弃窗外输入。
    </label>}
    <p><button className="dbg-primary" disabled={disabled || (device && !consent) || !Number.isInteger(+seconds)
      || +seconds < 1 || +seconds > 10} onClick={() => send('open', { source, capture_seconds: +seconds })}>
      {busy ? '正在准备…' : replay ? '建立宿主调试会话' : device ? '建立设备调试会话' : '建立合成调试会话'}
    </button></p>
  </section>;
}

function Selection({ nodes = [], target, send, disabled, recommend, quick, breakpoint, watch }) {
  const match = nodes.find((n) => n.id === target?.node);
  const preselected = match && (!target.port || match.outputs.includes(target.port));
  const suggest = recommend && !target && nodes.some((n) => n.id === 'select_ch0' && n.outputs.includes('out'));
  const [node, setNode] = useState(preselected ? match.id : suggest ? 'select_ch0' : '');
  const [port, setPort] = useState(preselected ? target.port : suggest ? 'out' : '');
  const [kind, setKind] = useState(port ? 'PUBLISH' : 'ENTER');
  const picked = target?.pick;
  const pane = useRef(null);
  const previous = useRef(picked);
  useEffect(() => {
    if (picked && previous.current !== picked) pane.current?.scrollIntoView?.({ block: 'nearest' });
    previous.current = picked;
  }, [picked]);
  const pickedNode = preselected ? target.node : '';
  const pickedPort = preselected ? target.port : '';
  // 重复轮询不能冲掉手选端口；只有原图再次点击时才带入新目标。
  useEffect(() => {
    if (!picked) return;
    setNode(pickedNode); setPort(pickedPort); setKind(pickedPort ? 'PUBLISH' : 'ENTER');
  }, [picked, pickedNode, pickedPort]);
  const active = nodes.find((n) => n.id === node);
  const global = kind === 'TICK_BEGIN' || kind === 'TICK_END';
  const watchName = watch && ([watch.node, watch.port].filter(Boolean).join(':') || '全部实例');
  const pointName = breakpoint && [breakpoint.node, breakpoint.port, eventNames[breakpoint.kind]].filter(Boolean).join(' · ');
  const output = !!active && active.outputs.includes(port);
  const valid = !!active && (!port || output || active.inputs?.includes(port));
  const changeNode = (id) => { setNode(id); setPort(''); };
  const setBreak = (value, id = node) => send('breakpoint', {
    kind: value, node: value && !['TICK_BEGIN', 'TICK_END'].includes(value) ? id : '',
    port: value === 'PUBLISH' ? port : '',
  });
  const observe = (all) => send('watch', all ? { node: '', port: '' } : { node, port });
  useImperativeHandle(quick || null, () => (id) => {
    if (disabled || !nodes.some((item) => item.id === id)) return;
    changeNode(id);
    setKind('ENTER');
    setBreak(breakpoint?.node === id ? '' : 'ENTER', id);
  });
  return <section className="dbg-card dbg-selection" aria-label="实例与断点" ref={pane}>
    <div className="dbg-flex">
      <h3>观察点与断点</h3>
      <button disabled={disabled || !preselected} onClick={() => {
        setNode(target.node); setPort(target.port); setKind(target.port ? 'PUBLISH' : 'ENTER');
      }}>从画布选择带入</button>
      {target && !preselected && <small>无唯一运行实例。复合组件请双击进入，或从实例列表选择。</small>}
    </div>
    <div className="dbg-flex dbg-fields">
      <label>运行实例<select value={node} disabled={disabled} onChange={(e) => changeNode(e.target.value)}>
        <option value="">请选择实例…</option>
        {nodes.map((n) => <option key={n.id} value={n.id}>{n.id} · {n.component}</option>)}
      </select></label>
      <label>观察端口<select disabled={disabled || !active} value={port}
        onChange={(e) => { setPort(e.target.value); if (e.target.value) setKind(active.outputs.includes(e.target.value) ? 'PUBLISH' : 'ENTER'); }}>
        <option value="">整个实例</option>
        {active?.outputs.map((key) => <option key={key} value={key}>输出 · {key}</option>)}
        {active?.inputs?.filter((key) => !active.outputs.includes(key)).map((key) =>
          <option key={key} value={key}>输入 · {key}</option>)}
      </select></label>
      <button disabled={disabled || !valid} onClick={() => observe(false)}>应用观察</button>
      <button disabled={disabled} onClick={() => observe(true)}>观察全部</button>
      <label>断点位置<select value={kind} disabled={disabled} onChange={(e) => setKind(e.target.value)}>
        {Object.entries(eventNames).filter(([k]) => k !== 'RESUME').map(([k, v]) =>
          <option key={k} value={k}>{v} · {k}</option>)}
      </select></label>
      <button disabled={disabled || (!global && !valid) || (kind === 'PUBLISH' && !!port && !output)} onClick={() => setBreak(kind)}>设置断点</button>
      <button disabled={disabled} onClick={() => setBreak('')}>清除断点</button>
    </div>
    <p className="dbg-muted">已下发 · 观察：{watchName || '默认全部'}　断点：{pointName || '—'}。观察下拍生效，同类设置会替换。
      {global ? '拍首和拍末针对整个任务。' : '断点不改变观察范围。对照输入与输出，请观察整个实例或全部。'}</p>
  </section>;
}

function HostFeed({ s }) {
  const { task_id: taskId, inputs = [] } = s.host_replay || {};
  const remaining = s.capture?.end_frame - s.next_source_frame;
  return <p className="dbg-muted">
    宿主时钟 {taskId || ''} · 同拍供数：{inputs.map((i) => i.node + '（' + i.channels + ' 路）').join(' + ') || '未确认'}
    {remaining >= 0 && s.block_size > 0 && ' · 待提交 ' + Math.floor(remaining / s.block_size) + ' 个完整块'}
    。下一源帧指尚未提交的输入起点，不是当前组件的执行帧。
  </p>;
}

function Execution({ project, compact, s, target, busy, disabled, send, stale, consent, hostDemo, graph }) {
  const [advanced, setAdvanced] = useState(false);
  const concise = s.capabilities?.next_call === true && !advanced;
  const [cursor, setCursor] = useState(null);
  const viewing = cursor?.run === s.run_id ? cursor : null;
  const selected = viewing?.event;
  const emptyPick = concise && viewing?.emptyPick;
  const select = (event) => setCursor(event ? { run: s.run_id, event, trace: s.events } : null);
  const history = !!(selected || emptyPick);
  const device = s.source === 'device';
  const replay = s.source === 'host_replay';
  const liveAvailable = !replay && s.capabilities?.return_live !== false;
  const armed = s.state === 'READY_PAUSED';
  const stopped = s.state === 'STOPPED';
  const paused = s.state === 'PAUSED' && s.paused && !s.draining;
  const ended = replay && (s.host_replay?.terminal || (boundaries[s.reason] && s.reason !== 'WAIT_INPUT'));
  const locked = disabled || stopped || !!ended || !!s.draining || history;
  const trace = useDebugTrace(graph, s, selected, locked, stale);
  const unlinked = graph && !trace.linked;
  const pick = trace.target?.pick;
  const previousPick = useRef(pick);
  useEffect(() => {
    const fresh = pick && previousPick.current !== pick;
    previousPick.current = pick;
    if (!fresh || !concise || !paused || unlinked) return;
    const event = eventForPick(s.events, s.current, trace.target);
    if (event) {
      setCursor(event.seq === s.current.seq ? null : { run: s.run_id, event, trace: s.events });
    } else {
      const where = pick.path?.join(' › ') || '当前选择';
      setCursor({ run: s.run_id, emptyPick: where + (trace.target.node
        ? '：本拍未找到对应的调用记录。' : '：无唯一运行实例，请进入复合组件。') });
    }
  }, [pick, trace.target, s.events, s.current, s.run_id, concise, paused, unlinked]);
  const reader = useSnapshotReader(project, s, concise && !compact && !stale && !unlinked);
  const end = s.current?.kind === 'TICK_END' || s.reason === 'WAIT_INPUT';
  const primary = end ? 'step_tick' : 'next_call';
  const place = s.current?.node || (end ? '拍末' : s.current?.kind === 'TICK_BEGIN' ? '拍首' : '任务');
  const category = eventNames[s.current?.kind] || s.current?.kind;
  const run = (op) => {
    if (device && ((op === 'start' && !consent) || op === 'return_live')
      && !window.confirm(op === 'start' ? '启动默认设备采集和播放？'
        : '放弃未处理的缓存，重建算法历史并从新输入恢复设备输出？')) return;
    send(op);
  };
  const audio = stale ? '输入状态未确认' : replay ? '宿主同步输入（演示） · 未连接声卡'
    : s.source === 'synthetic' ? '合成 · 未连接声卡'
    : stopped ? '设备会话已停止' : armed ? '设备未启动'
      : s.muted === true ? (s.mute_confirmed ? '设备 · 回调已送静音' : '设备 · 静音待确认')
        : s.muted === false ? '设备 · 未静音' : '设备状态未知';
  return <div className={concise ? 'dbg-follow' : 'dbg-advanced'}>
    <section className={'dbg-card dbg-control' + (paused && !ended && !stale ? ' dbg-paused' : '')} aria-label="执行控制">
      {s.capabilities?.next_call === true && <div className="dbg-flex dbg-mode">
        <strong>{concise ? '跟块单步' : '高级调试'}</strong>
        <button onClick={() => { if (emptyPick) setCursor(null); setAdvanced(!advanced); }}>
          {concise ? '高级调试' : '跟块单步'}
        </button>
      </div>}
      {concise && <div className="dbg-flex dbg-focus-line">
        <strong role="status">{stale ? '上次状态 · ' : ''}{stateNames[s.state] || s.state}</strong>
        <span className="dbg-badge">{audio}</span>
        {paused && !stale && <b className="dbg-trace-stop">停点 · {place}{s.current?.node && ' · ' + category}
          {s.current?.port && ':' + s.current.port}
        </b>}
        <span className="dbg-warning">{boundaries[s.reason] || (['FAULT', 'ENTRY_REJECTED'].includes(s.reason)
          ? '组件处理异常 · ' + s.reason : '')}</span>
      </div>}
      {concise && paused && !ended && !history && <div className="dbg-flex dbg-buttons">
        <button className="dbg-primary" disabled={disabled || unlinked || !!stepReason(s, primary)}
          title={end ? '取下一完整缓存块，执行至拍末或更早的停点' : '本拍下一个实际入口，遇断点、故障或拍末会先停下'}
          onClick={() => run(primary)}>{end ? '执行下一拍' : '到下一节点'}</button>
        <button disabled={disabled || unlinked || !!stepReason(s, 'continue')} onClick={() => run('continue')}>继续调试</button>
        <small>{end ? '不跨缺口' : '下一站待实际派发'}</small>
      </div>}
      {concise && history && <div className="dbg-flex dbg-actions">
        <button onClick={() => select(null)}>回到执行点</button>
        <b className="dbg-trace-history">{emptyPick ? '图上选择' : '历史'} · 不推进执行</b>
      </div>}
      {graph && <div className="dbg-flex dbg-link">
        {unlinked ? <span role="alert">{stale ? '状态未确认' : '保存版本不一致'}，已停用原图标记与选点。请退出后重新加载。</span> :
          <span className="dbg-linked" title={s.project_revision}>已核对保存版本</span>}
        <label><input type="checkbox" checked={trace.follow} disabled={unlinked}
          onChange={(e) => trace.setFollow(e.target.checked)} />跟随停点</label>
        <button disabled={!trace.here} onClick={() => trace.locate(trace.here)}>{history ? '定位历史' : '定位停点'}</button>
        <button onClick={() => trace.locate(null)}>全图</button>
        {graph.moved && <button onClick={graph.resetPositions}>还原临时布局</button>}
        {trace.here && !concise && <strong className={history ? 'dbg-trace-history' : 'dbg-trace-stop'}>
          {history ? '历史' : '停点'} · {trace.here.path.join(' › ')} · {history ? selected.kind : s.current.kind}
        </strong>}
        {!unlinked && (!graph.pathKnown || trace.unmapped) && <span className="dbg-warning">当前路径不能核实，未标记此事件。</span>}
      </div>}
      <div className="dbg-flex">
        {s.complete === false && <span role="alert">调试宿主未完整收尾</span>}
        {!concise && <><strong role="status">{stale ? '上次状态：' : ''}{stateNames[s.state] || s.state}</strong>
        <span className="dbg-badge">{audio}</span>
        <span>{replay ? '有限合成记录' : armed || stopped ? '未推进' : s.feed === 'retained' ? '同段缓存' : s.feed === 'live' ? '实时输入' : '输入待确认'}</span>
        <span>{s.sample_rate} Hz / {s.block_size} 帧</span>
        <span>本地帧 {s.current?.frame_index ?? '—'}</span><span>下一源帧 {s.next_source_frame ?? '—'}</span>
        <span className="dbg-warning">{boundaries[s.reason] || s.reason}</span></>}
      </div>
      {replay && armed && <HostFeed s={s} />}
      <div className="dbg-flex dbg-buttons">
        {armed && <button disabled={disabled || unlinked} className="dbg-primary" onClick={() => run('start')}>
          {replay ? '启动宿主调试' : device ? '启动设备调试' : '启动合成调试'}</button>}
        {(!concise || s.state === 'RUNNING') && <button disabled={disabled || s.state !== 'RUNNING'} onClick={() => send('pause')}>暂停执行</button>}
        {!concise && steps.map(([op, label, hint]) => {
          const reason = stepReason(s, op);
          return <button key={op} disabled={disabled || unlinked || history || !!reason}
            title={history ? '请先回到执行点' : reason || hint} onClick={() => run(op)}>{label}</button>;
        })}
        {liveAvailable && (!concise || (paused && !history)) && <button disabled={disabled || unlinked || history || !paused} onClick={() => run('return_live')}
          title="停止消费旧缓存，重建运行历史并从新输入恢复">回到现场</button>}
        <button className="dbg-stop" disabled={!!busy || stopped || s.state === 'STOPPING'} onClick={() => send('stop')}>停止调试</button>
      </div>
      {(!concise || stopped || ended || armed || device) &&
      (armed || ended || stopped || history || !paused || device || s.current?.kind === 'TICK_END') &&
      <p className="dbg-muted">{history ? '正在查看历史事件，回到执行点后才可单步。' :
        stopped ? '已停止。仅保留页面已读取的记录，关闭后释放会话。' :
          replay && s.reason === 'END' ? '合成记录已读完，仍可查看输入和事件。再次演示请退出并重建会话。' :
        ended ? '本次宿主调试不能再推进。可查看已有记录，排查后重新建立会话。' :
        replay && armed ? (concise ? '不设断点时先停在拍首；也可点图中节点的圆圈设入口断点。'
          : '可设置发布断点，用“下一交付”查看下一次实际发布。') :
        paused && s.current?.kind === 'TICK_END' ? '已到拍末，只有逐拍和继续调试会取下一缓存块。' :
            !liveAvailable ? '逐拍和继续调试只读取同一段记录，不会恢复播放。' :
        '逐拍与继续调试不恢复播放；回到现场将重建运行历史，仅保留上一段输入供查看。'}</p>}
      <details><summary>运行段 {s.run_id} · 停点 {s.pause_id} · 会话详情</summary>
        <p>会话 {s.session_id}</p>
        {concise && <p>{s.sample_rate} Hz / {s.block_size} 帧 · 下一源帧 {s.next_source_frame ?? '—'} · {s.reason}</p>}
        {replay && !armed && <HostFeed s={s} />}
        <p>计划 {s.plan_hash || '—'} · 版本 {s.project_revision || '—'} · 观察代次 {s.watch_generation ?? '—'}</p>
        {device && s.device && <p>设备统计：回调 {s.device.callbacks} 次，静音起点 {s.mute_frame ?? '—'}，
          输入丢弃 {s.device.input_dropped_frames} 帧，输出丢弃 {s.device.output_dropped_frames} 帧，
          迟到 {s.device.late_frames} 帧，计划播放延迟 {s.device.play_delay_frames} 帧。</p>}
        <p>{s.capabilities?.stepping ? '支持真单步' : '不可单步'} · {s.capabilities?.history ? '支持输入历史' : '无输入历史'} ·
          {replay ? '仅本次合成记录' : s.capabilities?.replay ? '支持回放' : '不支持跨会话回放'}</p>
      </details>
    </section>
    <DebugTimeline s={s} selected={selected ? cursor : null} onSelect={select} stale={stale}
      reader={reader} concise={concise} emptyPick={emptyPick}>
      <div className="dbg-selection-wrap" hidden={concise}>
        <Selection nodes={s.nodes} target={graph ? trace.target : target} recommend={replay && hostDemo}
          send={send} disabled={locked || unlinked} quick={graph?.quick} breakpoint={s.breakpoint} watch={s.watch} />
      </div>
    </DebugTimeline>
    {!concise && <Capture key={'capture-' + s.run_id} s={s} disabled={disabled} send={send} />}
  </div>;
}

export default function DebugWorkspace({ project, target, canEdit, onClose, hostDemo, graph }) {
  const [compact, setCompact] = useState(false);
  const [consent, setConsent] = useState(false);
  const { s, active, busy, failure, stale, refresh, send } = useDebugSession(project, canEdit, onClose);
  const exit = () => {
    if (busy) return;
    if (!canEdit || !s?.session_id) { onClose(); return; }
    if (!active || window.confirm('结束当前调试并释放会话？未保存的录波和执行历史将不再可用。')) send('close');
  };
  const disabled = !!busy || !!stale;
  return <aside role="dialog" aria-modal="false" className={'audio-debug' + (compact ? ' dbg-compact' : '')}
    aria-labelledby="debug-title" onKeyDown={(e) => e.stopPropagation()}>
    <div className="dbg-bar">
      <h2 id="debug-title">音频调试工作台</h2>
      {!compact && canEdit && <button disabled={!!busy} onClick={refresh}>刷新状态</button>}
      <button aria-expanded={!compact} onClick={() => setCompact(!compact)}>{compact ? '展开调试' : '收起调试'}</button>
      <button disabled={!!busy} onClick={exit}>退出调试</button>
      {compact && active && canEdit && <button className="dbg-stop" disabled={!!busy} onClick={() => send('stop')}>停止调试</button>}
    </div>
    {compact && <div className="dbg-mini">
      {!canEdit ? '编辑权已失效' : stale || graph?.changed ? '状态待核实' :
        <>{s?.source === 'device' && <b>设备调试 · </b>}{stateNames[s?.state]} {s?.current?.node}</>}
    </div>}
    <div className="dbg-body" hidden={compact}>
      <div className="dbg-tip"><strong title={project}>{project}</strong> · 可拖动节点，临时布局退出即还原，连线与参数锁定。
        {active && '点节点或边查看，圆圈设入口断点。'}
        {!s?.session_id && graph?.moved && <button onClick={graph.resetPositions}>还原临时布局</button>}
      </div>
      {graph?.changed && !s?.session_id && <div role="alert">磁盘版本已变化，请退出并重新加载工程。</div>}
      {!canEdit ? <p role="alert">编辑权已失效，不能再读取音频或发送调试指令。请重新接管后检查会话。</p> : <>
        {busy && <div role="status">正在等待调试宿主确认：{busy}</div>}
        {(failure || stale) && <div role="alert">{failure} {stale}</div>}
        {!s ? !stale && <p role="status">正在确认会话…</p> : s.session_id ?
          <Execution key={s.session_id} {...{ project, compact, s, target, disabled, busy, send, stale, consent, hostDemo, graph }} /> :
          <Setup disabled={disabled || graph?.changed} {...{ busy, send, consent, setConsent, hostDemo }} />}
      </>}
    </div>
  </aside>;
}
