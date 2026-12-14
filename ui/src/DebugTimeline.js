import React, { useLayoutEffect, useRef, useState } from 'react';
import { channelSamples, eventNames, historyChannel, inspectCall, inspectPorts, parentPublication, sampleText } from './audioDebugModel';
import { BlockPayload, BufferState } from './DebugBlock';

const statusMessages = {
  not_watched: '当时未观察此口。回到执行点，在「观察范围与断点设置」选择整个实例或观察全部；从下一拍记录。',
  no_payload: '仅触发，不含样本。',
  unbound: '此口未绑定数据。',
  unsupported: '暂不支持此数据格式。',
  budget: '超过本次快照容量，未保留数据。',
  unavailable: '没有可读取的样本快照。',
};
const sourceNames = {
  delivery: '交付', host: '宿主供数', bound: '绑定槽', trigger: '触发', unbound: '未绑定',
};
const driverNames = { delivery: '数据交付', trigger: '触发', root: '任务驱动', legacy: '传统调用' };

function Samples({ record, title, inputs }) {
  const [channel, setChannel] = useState(0);
  const [index, setIndex] = useState(0);
  const channels = record.channels;
  if (!record.samples?.length || !(channels > 0)) return <p className="dbg-muted">未记录样本，不代表静音。</p>;
  const available = Math.min(channels, record.samples.length);
  const ch = channel < available ? channel : 0;
  const samples = channelSamples(record.samples, channels, ch);
  const cursor = Math.min(index, samples.length - 1);
  const finite = samples.filter(Number.isFinite);
  const peak = finite.reduce((v, n) => Math.max(v, Math.abs(n)), 0);
  const width = Math.max(samples.length, record.valid_frames || 0);
  const x = (i) => 4 + i / Math.max(width - 1, 1) * 592;
  const audio = record.format === 'f32';
  const scale = audio ? Math.max(1, peak) : peak || 1;
  const y = (v) => 40 - 35 * v / scale;
  const start = record.start_frame ?? record.frame_index;
  const short = record.truncated || record.valid_frames > samples.length || available < channels;
  const scalar = ['control', 'scalar'].includes(record.dataType);
  if (scalar || record.dataType === 'bulk' || record.dataType === 'trigger') {
    return <p className="dbg-data">{scalar ? '标量' : record.dataType === 'trigger' ? '触发' : '数据向量'}：
      <code>{record.samples.map(sampleText).join('，')}</code>{short && '（仅前缀）'}</p>;
  }
  return <div className="dbg-scope">
    <div className="dbg-flex">
      <strong>{title}</strong>
      {record.full && <b className="dbg-full">整块</b>}
      <select aria-label={title + '声道'} value={ch} onChange={(e) => setChannel(+e.target.value)}>
        {Array.from({ length: available }, (_, i) =>
          <option key={i} value={i}>{historyChannel(inputs, i)}</option>)}
      </select>
      <span>{samples.length} 帧 · 峰值 {finite.length ? sampleText(peak) : '—'}</span>
      {short && <small className="dbg-warning">仅前缀 {samples.length}/{record.valid_frames || '—'} 帧
        {available < channels && ' · 只含前 ' + available + ' 路'}</small>}
      {record.non_finite > 0 && <span className="dbg-warning">非有限 {record.non_finite}</span>}
    </div>
    <svg role="img" aria-label={title + '波形'} viewBox="0 0 600 80" preserveAspectRatio="none">
      <title>横轴为本声道保留帧，纵轴 ±{sampleText(scale)}。断线表示非有限值。</title>
      <path stroke="#36556c" d="M0 40H600" />
      <path fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round"
        d={samples.map((v, i) => Number.isFinite(v)
          ? ((i && Number.isFinite(samples[i - 1])) ? 'L' : 'M') + x(i) + ' ' + y(v) + 'l0 0' : '').join(' ')} />
      <line x1={x(cursor)} x2={x(cursor)} y1="0" y2="80" stroke="#ffd493" />
    </svg>
    <div className="dbg-flex">
      <input type="range" min="0" max={samples.length - 1} value={cursor} aria-label={title + '游标'}
        onChange={(e) => setIndex(+e.target.value)} />
      <output title={'块内 +' + cursor + ' · ' + (samples[cursor] ?? '非有限')}>
        帧 {start == null ? '+' + cursor : start + cursor} · {sampleText(samples[cursor])}
      </output>
      <small className={audio && scale > 1 ? 'dbg-warning' : ''}>{audio ? (scale > 1 ? '已扩至 ' : '') : '独立缩放 '}±{sampleText(scale)}</small>
    </div>
  </div>;
}

function PortGroup({ event, node, reader, output = false, audioPort }) {
  const ports = inspectPorts(event, output ? 'outputs' : 'inputs').filter((p) => !audioPort || p.port === audioPort);
  const [choice, setChoice] = useState(null);
  const empty = (p) => p.snapshot_status === 'empty' || (p.valid_frames === 0 && p.status === 'captured' && p.channels > 0);
  const sampled = ports.filter((p) => !empty(p) && (p.status === 'captured' || (reader && p.snapshot_status === 'saved')));
  const current = sampled.find((p) => p.port === choice) || sampled[0];
  return <>
    {!ports.length && <p className="dbg-muted">{audioPort ? '该端口没有保留样本快照。' : output ? '已发布，未记录输出负载。'
      : event.inspection?.driver?.kind === 'root' ? '由任务直接调用，无输入快照。' : '入口没有保留端口数据。'}</p>}
    {ports.map((p, i) => <div key={i} className="dbg-port">
      <b>{p.port || '无端口名'}</b>
      {sourceNames[p.source] && <span>{sourceNames[p.source]}</span>}
      {p.snapshot_status === 'no_payload' ? <span>{statusMessages.no_payload}</span>
        : empty(p) ? <span>本次交付 0 个有效帧</span>
        : p.status === 'captured' || (reader && p.snapshot_status === 'saved') ? <span>{p.format || '—'} · {p.channels} 路 × {p.valid_frames ?? '—'} 帧
        {p.frame_index != null && ' · 起点 ' + p.frame_index}
        {p.status === 'not_watched' && <span> · 预览未观察</span>}
        {p.truncated && !reader && <strong className="dbg-warning"> · 预览已截断</strong>}</span>
        : <span className="dbg-muted">{statusMessages[p.status] || '未记录此口的样本。'}</span>}
    </div>)}
    {ports.some((p) => p.source === 'bound') && <small>绑定槽只表示入口时可见，不能据此认定本拍有新数据或算法读过它。</small>}
    {sampled.length > 1 && <label>查看端口 <select aria-label={output ? '输出数据端口' : '输入数据端口'}
      value={current.port} onChange={(e) => setChoice(e.target.value)}>
      {sampled.map((p) => <option key={p.port}>{p.port}</option>)}
    </select></label>}
    {current && <BlockPayload key={current.port} event={event} output={output} port={current} reader={reader}
      type={audioPort ? 'audio' : node?.signatures?.[current.port]?.type}>
      {(record) => <Samples record={record} title={audioPort
        ? (output ? '源端发布样本' : '下游实收样本') : (output ? '事件样本' : '输入样本')} />}
    </BlockPayload>}
    {event.inspection?.truncated && !ports.some((p) => p.truncated) && <small className="dbg-warning">事件快照不完整。</small>}
  </>;
}

function EdgeSnapshot({ edge, reader }) {
  const { publication, receiver, target } = edge;
  const inlet = target.pick.inlet;
  const name = (path, port) => (path?.join(' › ') || '未知端点') + (port ? ':' + port : '');
  return <>
    <p className="dbg-stamp">拍 {publication.tick} · {name(target.pick.path, target.port)} → {name(target.pick.receiver, inlet)}</p>
    <section className="dbg-evidence dbg-output" aria-label="源端发布">
      <h4>源端发布 · #{publication.seq}</h4>
      <PortGroup event={publication} reader={reader} audioPort={target.port} output />
    </section>
    <section className="dbg-evidence dbg-input" aria-label="下游实收">
      <h4>下游实收{receiver && ' · 入口 #' + receiver.seq}</h4>
      {receiver ? <>
        <p className="dbg-muted">已核对为同一次发布触发的入口，不代表下游处理已完成。</p>
        <PortGroup event={receiver} reader={reader} audioPort={inlet} />
      </> : <p className="dbg-muted">{target.receiver
        ? '截至停点，未保留与这次发布对应的下游入口。不等于未交付；发布断点可能先于下游执行。'
        : '无法把画布上的接收端映射到唯一运行实例，不能核对交付。'}</p>}
    </section>
  </>;
}

function Output({ item, call, node, reader }) {
  const { outputs, published, missing } = call;
  const [seq, setSeq] = useState(null);
  const event = outputs.find((p) => p.seq === seq) || outputs[outputs.length - 1];
  const message = item.kind === 'ENTRY_REJECTED' ? '入口被拒绝，未进入处理。'
    : item.kind === 'ENTER' ? '刚进入，尚未发布。用「下一次发布」查找本拍后续的发布，可能来自其他组件。'
      : missing ? '发布记录已缺失，无法查看样本。'
        : published === 0 ? (item.kind === 'RETURN' ? '本次调用已返回，没有发布。' : '截至此处尚未发布。')
          : '没有可核对的发布记录，不能推断为零输出。';
  return <section aria-label="本次输出" className="dbg-evidence dbg-output">
    <div className="dbg-flex"><h4>本次输出</h4>
      {event && <span>发布 #{event.emit_id ?? '—'} · 事件 #{event.seq}</span>}
      {outputs.length > 1 && <label>切换发布 <select aria-label="切换发布" value={event.seq}
        onChange={(e) => setSeq(+e.target.value)}>
        {outputs.map((out) => <option key={out.seq} value={out.seq}>#{out.emit_id} · {out.port || '未命名'}</option>)}
      </select></label>}
    </div>
    {event ? <PortGroup key={event.seq} event={event} output node={node} reader={reader} /> : <p className="dbg-muted">{message}</p>}
    {missing && <p className="dbg-warning">此调用已发布 {published} 次，当前只保留 {outputs.length} 次。</p>}
  </section>;
}

const showValue = (v) => {
  if (Array.isArray(v)) return '[' + v.map(showValue).join(', ') + ']';
  if (typeof v === 'boolean') return v ? 'true' : 'false';
  return sampleText(v);
};

function Readings({ rows, before, info = {} }) {
  return <dl className="dbg-values">{rows.map(({ name, value, label, unit }) => {
    const meta = info[name];
    const previous = before?.[name];
    return <React.Fragment key={name}>
      <dt>{(label || meta?.label) && <span>{label || meta.label} </span>}<code>{name}</code></dt>
      <dd>{previous !== undefined && <span>{showValue(previous)} → </span>}
        <strong>{showValue(value)}</strong> {unit || meta?.unit}</dd>
    </React.Fragment>;
  })}</dl>;
}

const readings = (items) => Object.entries(items || {}).map(([name, value]) => ({ name, value }));

function State({ item, entry, node }) {
  const data = item.inspection;
  const now = readings(data?.state);
  const settings = readings(data?.settings);
  const legacy = !data && readings(item.values);
  const before = entry && entry.seq !== item.seq ? entry.inspection?.state : null;
  const config = node?.config || [];
  const hint = !data ? '旧宿主没有区分内部状态和设置。'
    : data.state_reason === 'not_watched' ? '此事件未观察内部值。请观察整个实例，从下一拍记录。'
      : data.state_reason === 'no_readable_state' ? '组件没有开放可读的状态标量或探针，不能查看私有缓冲。'
        : data.state_reason === 'not_applicable' ? '此事件没有组件状态。' : '此事件未记录状态值。';
  return <section className="dbg-evidence dbg-state" aria-label="内部状态">
    <div className="dbg-flex"><h4>内部状态</h4><small>{now.length && before && Object.keys(before).length
      ? '入口 → 所选事件' : '所选事件'} · 已公开的状态与探针</small></div>
    <BufferState node={node} item={item} entry={entry} />
    {now.length ? <Readings rows={now} before={before} info={node?.state_info} /> : <p className="dbg-muted">{hint}</p>}
    {data?.state_reason === 'budget' && <small className="dbg-warning">状态记录超过预算。</small>}
    {!!legacy?.length && <><b>旧版注册槽读值（类型未区分）</b><Readings rows={legacy} /></>}
    {!!settings.length && <details><summary>设置槽读回 · {settings.length} 项（可能尚未生效）</summary>
      <Readings rows={settings} info={node?.state_info} /></details>}
    <details><summary>编译配置 · {config.length} 项{node?.config_truncated && '，部分省略'}（含默认值，不是运行状态）</summary>
      {config.length ? <Readings rows={config} /> : <p>未提供可显示的配置项。</p>}
    </details>
  </section>;
}

function CallSnapshot({ item, trace, node, reader, concise, onSelect }) {
  const call = inspectCall(trace, item);
  const { entry } = call;
  const driver = entry?.inspection?.driver || item.inspection?.driver;
  const port = driver?.port || entry?.port || node?.inputs?.[item.trigger_input];
  const parent = parentPublication(trace, entry || item);
  const activeState = concise && Object.keys(item.inspection?.state || {}).length > 0;
  return <>
    <div className="dbg-flex dbg-stamp">
      <span>拍 {item.tick} · 帧 {item.frame_index}</span>
      <span>调用 #{item.call_id}</span>
      {item.sample_rate > 0 && <span>{item.sample_rate} Hz</span>}
      {['RETURN', 'RESUME', 'ENTRY_REJECTED'].includes(item.kind) && <strong className={item.rc ? 'dbg-warning' : ''}>
        {item.kind === 'RESUME' ? '续调' : '调用'}返回码 {item.rc}
      </strong>}
    </div>
    {activeState && <State item={item} entry={entry} node={node} />}
    <section className="dbg-evidence dbg-input" aria-label="调用输入">
      <div className="dbg-flex"><h4>调用输入</h4>
        <span>{driverNames[driver?.kind] || '入口'}{port && ' · ' + port}{entry && ' · 事件 #' + entry.seq}</span>
      </div>
      {concise && parent && <button className="dbg-parent" onClick={() => onSelect(parent)}>
        看上游 · {parent.node}{parent.port && ':' + parent.port}　#{parent.seq}
      </button>}
      {concise && !parent && !!item.parent_emit_id && <small>未保留可核对的父发布。</small>}
      {entry ? <PortGroup event={entry} node={node} reader={reader} /> : <p className="dbg-muted">{item.kind === 'ENTRY_REJECTED'
        ? '组件未执行。' : '本次入口不在保留记录中，不沿用其他调用的输入。'}</p>}
    </section>
    <Output item={item} call={call} node={node} reader={reader} />
    {!activeState && <State item={item} entry={entry} node={node} />}
    <details><summary>调用关系与时间轴</summary>
      <div className="dbg-metrics">
        <span>轮次 {item.epoch} · 帧标志 {item.timeline_flags}</span>
        <span>有效 {item.valid_frames} / {item.frames} 帧</span>
        <span>父调用 {item.parent_call_id || '无'} · 深度 {item.depth}</span>
        <span>父发布 {item.parent_emit_id || '无'}</span>
        <span>观察代次 {item.watch_generation ?? '—'}</span>
        <span>故障代次 {item.fault_generation ?? '—'}</span>
        {['RETURN', 'ENTRY_REJECTED'].includes(item.kind) && <span>原始返回码 {item.raw_rc}</span>}
      </div>
      <small>帧号按各接口的时间轴。浮点音频默认 ±1，超过时单独标记扩展；其他刻度分别标注。发布是交给下游，不代表已从扬声器播放。</small>
    </details>
  </>;
}

export function Capture({ s, disabled, send }) {
  const [previous, setPrevious] = useState(false);
  const old = previous && !!s.previous_capture;
  const replay = s.source === 'host_replay';
  const cap = old ? s.previous_capture : s.capture || {};
  const run = old ? cap.run_id : s.run_id;
  const readable = cap.frozen || cap.sealed;
  const [start, setStart] = useState('');
  const first = start === '' ? cap.start_frame : Number(start);
  const count = Math.min(1024, cap.end_frame - first);
  const ready = !disabled && s.state !== 'STOPPED' && s.capabilities?.history && readable
    && Number.isSafeInteger(first) && first >= cap.start_frame && count > 0;
  return <section className="dbg-card" aria-label="输入录波">
    <div className="dbg-flex"><h3>{replay ? '宿主合成输入' : '输入录波'}</h3>
      {s.previous_capture && <label>查看录段<select value={old ? 'previous' : 'current'}
        onChange={(e) => { setPrevious(e.target.value === 'previous'); setStart(''); }}>
        <option value="current">本段 #{s.run_id}</option>
        <option value="previous">上一段 #{s.previous_capture.run_id}</option>
      </select></label>}
      <span>{cap.sealed ? '已封存' : cap.frozen ? '已锚定 · 后窗采集中' : '未锚定'}</span>
    </div>
    {old && <p className="dbg-muted">仅查看上一段的输入，不恢复旧调用栈和算法状态。</p>}
    <p className="dbg-muted">源帧 [{cap.start_frame ?? '—'}, {cap.end_frame ?? '—'}) · 容量 {cap.capacity_frames ?? '—'} 帧
      · {cap.channels ?? '—'} 路 · 未保留 {cap.dropped_frames ?? '—'} 帧
      {cap.gap_frame != null && <span className="dbg-warning"> · 缺口始于 {cap.gap_frame}</span>}</p>
    <div className="dbg-flex">
      <label>起始帧 <input type="number" min={cap.start_frame} max={cap.end_frame ? cap.end_frame - 1 : undefined} step="1"
        value={start} placeholder={String(cap.start_frame ?? '')} onChange={(e) => setStart(e.target.value)} /></label>
      <button disabled={!ready} onClick={() => send('history', {
        start_frame: first, count, ...(old ? { capture_run_id: run } : {}),
      })}>读取录波</button>
      <small>每次最多 1,024 帧，不推进执行</small>
    </div>
    {!readable && <p className="dbg-muted">{replay ? '尚无可读记录。' : '需先命中停点并留有输入记录。'}</p>}
    {s.history && (s.history.run_id ?? s.run_id) === run && <Samples key={run} record={s.history} title="历史输入" inputs={s.host_replay?.inputs} />}
  </section>;
}

export default function DebugTimeline({ s, selected, onSelect, stale, children, concise, reader, emptyPick }) {
  const trace = s.events;
  const item = emptyPick ? null : selected?.event || (s.current?.kind ? s.current : trace[trace.length - 1]);
  const edge = selected?.edge;
  const current = trace.findIndex((e) => e.seq === item?.seq);
  const node = s.nodes?.find((n) => n.id === item?.node);
  const snapshot = useRef(null);
  const paused = s.paused && s.state === 'PAUSED' && !s.draining && !stale;
  const focus = !!selected || !!paused;
  const focusId = focus && item?.seq && s.run_id + ':' + item.seq;
  // 用户主动换事件或真实停点变化时才回到本次证据；轮询、拖动、查看配置均不抢滚动。
  useLayoutEffect(() => {
    const body = snapshot.current?.closest('.dbg-body');
    if (body && focusId) body.scrollTop = 0;
  }, [focusId, concise]);
  const name = item?.kind === 'ENTRY_REJECTED' ? '入口被拒绝' : eventNames[item?.kind] || item?.kind;
  const list = <section className="dbg-card" aria-label="调用与交付记录">
    <div className="dbg-flex"><h3>事件记录</h3><small>最近 {trace.length} 条 · 记录丢弃 {s.dropped ?? '—'}</small></div>
    <p className="dbg-muted">新 → 旧。只看记录，不重执行。未记录不等于未交付。</p>
    <div className="dbg-events">
      {!trace.length && <p>暂无事件</p>}
      {trace.slice().reverse().map((e) => <button key={e.seq} className="dbg-event"
        aria-pressed={item?.seq === e.seq} onClick={() => onSelect(e)}>
        <span>#{e.seq}</span><span>{eventNames[e.kind] || e.kind}</span>
        <b title={e.node}>{e.node || '任务'}{e.port ? ':' + e.port : ''}</b>
        <span>{e.frame_index ?? '—'}</span>
      </button>)}
    </div>
  </section>;
  return <div className={'dbg-columns' + (focus ? ' dbg-focused' : '')}>
    <section className="dbg-card dbg-snapshot" aria-label="调试快照" ref={snapshot}
      hidden={concise && !selected && !emptyPick && !paused}>
      <div className="dbg-flex">
        <h3>{edge ? '音频连线' : emptyPick ? '图上选择' : selected ? '历史查看' : stale ? '上次记录 · 状态待确认' : paused ? '执行停点' : '最近事件'}</h3>
        <button disabled={current <= 0} onClick={() => onSelect(trace[current - 1])}>上一事件</button>
        <button disabled={current < 0 || current >= trace.length - 1} onClick={() => onSelect(trace[current + 1])}>下一事件</button>
      </div>
      {emptyPick && <p className="dbg-muted">{emptyPick}</p>}
      {!item && !emptyPick && <p className="dbg-muted">设置输出端口的发布断点，启动后可对照本次输入、输出和内部状态。</p>}
      {edge ? <EdgeSnapshot key={s.run_id + ':' + edge.publication.seq + ':' + edge.receiver?.seq} edge={edge} reader={reader} /> : item && <>
        <p className={selected ? 'dbg-trace-history' : 'dbg-trace-stop'}><strong>
          {name} · #{item.seq} {item.kind}　{item.node || '任务'}{item.port && ':' + item.port}
        </strong></p>
        {item.node ? <CallSnapshot key={s.run_id + ':' + item.seq} item={item} trace={selected?.trace || trace}
          node={node} reader={reader} concise={concise} onSelect={onSelect} /> :
          <p className="dbg-muted">拍 {item.tick} · 帧 {item.frame_index}。这是任务边界，不是组件输出。
            {item.kind === 'TICK_BEGIN' ? (concise ? '点“到下一节点”看第一个实际调用。' : '可点“进入”查看第一个调用。')
              : '点击刚执行过的节点或边，回看本拍数据。'}</p>}
      </>}
    </section>
    {children}
    {concise ? <details className="dbg-card"><summary>调用顺序 · {trace.length} 条</summary>{list}</details> : list}
  </div>;
}
