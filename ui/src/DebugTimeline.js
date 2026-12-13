import React, { useState } from 'react';
import { channelSamples, eventNames, historyChannel, sampleText } from './audioDebugModel';

function Samples({ record, title, inputs }) {
  const [channel, setChannel] = useState(0);
  const [index, setIndex] = useState(0);
  if (!record?.samples?.length) return <p className="dbg-muted">未记录样本。无样本不等于静音。</p>;
  const channels = record.channels || 1;
  const ch = channel < Math.min(channels, record.samples.length) ? channel : 0;
  const samples = channelSamples(record.samples, channels, ch);
  const cursor = Math.min(index, samples.length - 1);
  const peak = samples.reduce((v, n) => Number.isFinite(n) ? Math.max(v, Math.abs(n)) : v, 0);
  const x = (i) => 4 + i / Math.max(samples.length - 1, 1) * 592;
  const y = (v) => 40 - 35 * v / (peak || 1);
  const start = record.start_frame ?? record.frame_index;
  return <div className="dbg-scope">
    <div className="dbg-flex">
      <strong>{title}</strong>
      <select aria-label={title + '声道'} value={ch} onChange={(e) => setChannel(+e.target.value)}>
        {Array.from({ length: Math.min(channels, record.samples.length) }, (_, i) =>
          <option key={i} value={i}>{historyChannel(inputs, i)}</option>)}
      </select>
      <span>{samples.length} 帧 · 自适应 ±{sampleText(peak || 1)}</span>
      {record.truncated && <span className="dbg-warning">仅样本前缀</span>}
      {record.non_finite > 0 && <span className="dbg-warning">非有限 {record.non_finite}</span>}
    </div>
    <svg role="img" aria-label={title + '波形'} viewBox="0 0 600 80" preserveAspectRatio="none">
      <path stroke="#36556c" d="M0 40H600" />
      <path fill="none" stroke="#63dfd0" strokeWidth="1.7" strokeLinecap="round"
        d={samples.map((v, i) => Number.isFinite(v)
          ? ((i && Number.isFinite(samples[i - 1])) ? 'L' : 'M') + x(i) + ' ' + y(v) + 'l0 0' : '').join(' ')} />
      <line x1={x(cursor)} x2={x(cursor)} y1="0" y2="80" stroke="#ffd493" />
    </svg>
    <div className="dbg-flex">
      <input type="range" min="0" max={samples.length - 1} value={cursor} aria-label={title + '游标'}
        onChange={(e) => setIndex(+e.target.value)} />
      <output>帧 {start == null ? '+' + cursor : start + cursor} · {sampleText(samples[cursor])}</output>
    </div>
  </div>;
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

export default function DebugTimeline({ s, selected, onSelect }) {
  const trace = s.events;
  const item = selected || (s.current?.kind ? s.current : trace[trace.length - 1]);
  const trigger = s.nodes?.find((n) => n.id === item?.node)?.inputs?.[item?.trigger_input];
  const current = selected ? trace.findIndex((e) => e.seq === selected.seq) : trace.length - 1;
  return <div className="dbg-columns">
    <section className="dbg-card" aria-label="调用与交付记录">
      <div className="dbg-flex"><h3>事件记录</h3><small>最近 {trace.length} 条 · 记录丢弃 {s.dropped ?? '—'}</small></div>
      <p className="dbg-muted">新 → 旧。点击只查看快照，不重执行。未记录不等于未交付。</p>
      <div className="dbg-events">
        {!trace.length && <p>暂无事件</p>}
        {trace.slice().reverse().map((e) => <button key={e.seq} className="dbg-event"
          aria-pressed={item?.seq === e.seq} onClick={() => onSelect(e)}>
          <span>#{e.seq}</span><span>{eventNames[e.kind] || e.kind}</span>
          <b title={e.node}>{e.node || '任务'}{e.port ? ':' + e.port : ''}</b>
          <span>{e.frame_index ?? '—'}</span>
        </button>)}
      </div>
    </section>
    <section className="dbg-card" aria-label="调试快照">
      <div className="dbg-flex">
        <h3>{selected ? '历史查看' : s.state === 'PAUSED' ? '执行停点' : '最近事件'}</h3>
        <button disabled={current <= 0} onClick={() => onSelect(trace[current - 1])}>上一事件</button>
        <button disabled={current < 0 || current >= trace.length - 1} onClick={() => onSelect(trace[current + 1])}>下一事件</button>
        <button disabled={!selected} onClick={() => onSelect(null)}>回到执行点</button>
      </div>
      {!item ? <p className="dbg-muted">启动并停在已设置的断点，或选择一条事件。</p> : <>
        <p><strong>#{item.seq} {item.kind}　{item.node || '任务'}{item.port && ':' + item.port}</strong></p>
        <div className="dbg-metrics">
          <span>拍 {item.tick} · 帧 {item.frame_index}</span>
          <span>轮次 {item.epoch} · {item.sample_rate} Hz</span>
          {trigger && <span>触发输入 {trigger}</span>}
          <span>有效 {item.valid_frames} / {item.frames} 帧</span>
          <span>调用 {item.call_id} · 父 {item.parent_call_id}</span>
          <span>发布 {item.emit_id} · 深度 {item.depth}</span>
          <span>返回 {item.rc} · 原始 {item.raw_rc}</span>
          <span>父发布 {item.parent_emit_id} · 观察代次 {item.watch_generation}</span>
          <span>{item.format || '—'} · 故障代次 {item.fault_generation}</span>
        </div>
        <Samples record={item} title="事件样本" />
        <h4>已声明的标量 · 注册槽读值</h4>
        {Object.keys(item.values || {}).length ? <dl className="dbg-values">
          {Object.entries(item.values).map(([name, value]) => <React.Fragment key={name}>
            <dt>{name}</dt><dd>{sampleText(value)}</dd>
          </React.Fragment>)}
        </dl> : <span className="dbg-muted">此事件没有可读标量</span>}
      </>}
    </section>
  </div>;
}
