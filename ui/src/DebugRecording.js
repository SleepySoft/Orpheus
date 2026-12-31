import { bulkDescriptor, isComplexPort, physicalElementLabel, hasWholeBlockPort } from './interfaceModel';
import React, { memo, useEffect, useMemo, useState } from 'react';
import * as api from './api';
import './DebugRecording.css';
import { t as $t, useLocale } from './i18n';

const WIDTH = 1000;
const MAX_SAMPLES = 2 * 1024 * 1024;
const MAX_BLOCKS = 32768;
const endpoint = (node, port) => JSON.stringify([node, port]);

function recordingPage(reply, { sessionId, runId, recordingId, tracksCount, rate, offset }) {
  const page = reply.recording_page;
  if (!reply.ok || reply.session_id !== sessionId || reply.run_id !== runId
    || page?.id !== recordingId || page.offset !== offset || !Array.isArray(page.blocks)
    || !page.blocks.length || page.blocks.length > 128 || offset + page.blocks.length > MAX_BLOCKS
    || !page.blocks.every((b) => Number.isInteger(b.track) && b.track >= 0 && b.track < tracksCount
      && Number.isSafeInteger(b.seq) && b.seq > 0 && Number.isSafeInteger(b.frame) && b.frame >= 0
      && Number.isSafeInteger(b.epoch) && b.epoch >= 0 && Number.isSafeInteger(b.frames) && b.frames > 0
      && Number.isSafeInteger(b.frame + b.frames) && b.rate === rate
      && Number.isInteger(b.channels) && b.channels > 0 && Array.isArray(b.samples)
      && b.samples.length === b.frames * b.channels && b.samples.length <= 32768
      && b.samples.every((x) => x === null || Number.isFinite(x)))) {
    throw new Error($t('录制页的代次、块形状或时间戳不符'));
  }
  if (page.blocks.reduce((sum, block) => sum + block.samples.length, 0) > 32768) {
    throw new Error($t('录制页超过样本预算'));
  }
  return page.blocks;
}

export function trackTimeline(blocks) {
  const sorted = [...blocks].sort((a, b) => a.frame - b.frame || a.seq - b.seq);
  const gaps = [];
  const overlaps = [];
  let end = sorted[0]?.frame;
  for (const block of sorted) {
    const stop = block.frame + block.frames;
    if (block.frame > end) gaps.push([end, block.frame]);
    if (block.frame < end) overlaps.push([block.frame, Math.min(end, stop)]);
    end = Math.max(end, stop);
  }
  return { sorted, gaps, overlaps };
}

const Wave = memo(function Wave({ timeline, channel, start, end, label }) {
  useLocale();
  const lo = Array(WIDTH).fill(Infinity);
  const hi = Array(WIDTH).fill(-Infinity);
  const x = (frame) => (frame - start) * WIDTH / (end - start);
  for (const block of timeline.sorted) {
    for (let frame = Math.max(start, block.frame); frame < Math.min(end, block.frame + block.frames); frame += 1) {
      const value = block.samples[(frame - block.frame) * block.channels + channel];
      if (!Number.isFinite(value)) continue;
      const index = Math.floor(x(frame));
      lo[index] = Math.min(lo[index], value);
      hi[index] = Math.max(hi[index], value);
    }
  }
  const peak = Math.max(1, ...hi.filter(Number.isFinite), ...lo.filter(Number.isFinite).map(Math.abs));
  const y = (v) => (48 - v / peak * 43).toFixed(2);
  const step = Math.max(1, Math.ceil(WIDTH / (end - start)));
  let prior = -Infinity;
  const wave = hi.map((value, i) => {
    if (!Number.isFinite(value)) return '';
    const command = i - prior <= step ? 'L' : 'M';
    prior = i;
    return `${command}${i} ${y(value)}L${i} ${y(lo[i])}`;
  }).join('');
  const starts = [...new Set(timeline.sorted.map((b) => Math.round(x(b.frame))))].filter((v) => v >= 0 && v < WIDTH);
  const regions = (ranges, className) => ranges.map(([left, right], i) => {
    const a = Math.max(0, x(left));
    const b = Math.min(WIDTH, x(right));
    return b > a ? <rect key={i} x={a} width={Math.max(1, b - a)} height={96} className={className} /> : null;
  });
  return <svg className="dbg-record-wave" role="img" aria-label={label} viewBox={`0 0 ${WIDTH} 96`} preserveAspectRatio="none">
    <path d={`M0 48H${WIDTH}`} className="dbg-record-zero" />
    {regions(timeline.gaps, 'dbg-record-gap')}
    {regions(timeline.overlaps, 'dbg-record-overlap')}
    <path d={starts.map((v) => `M${v} 0v96`).join('')} className="dbg-record-edges" />
    <path d={wave} className="dbg-record-signal" />
  </svg>;
});

export default function DebugRecording({ project, s, send, disabled, close }) {
  const [collapsed, setCollapsed] = useState(false);
  const [choice, setChoice] = useState('');
  const [channels, setChannels] = useState({});
  const [epoch, setEpoch] = useState(null);
  const [zoom, setZoom] = useState(1);
  const [position, setPosition] = useState(0);
  const [read, setRead] = useState({ blocks: [], samples: 0, error: '' });
  const rec = s.recording;
  const tracks = rec?.tracks || [];
  const count = rec?.count || 0;
  const offset = read.blocks.length;
  const stopped = s.state === 'STOPPED';
  const pending = offset < count;
  const collecting = !stopped && !s.terminal && !s.host_replay?.terminal && !rec?.ended;
  const canAdd = collecting && !disabled && !s.draining
    && (s.state === 'READY_PAUSED' || (s.state === 'PAUSED' && s.paused));
  const { session_id: sessionId, run_id: runId, sample_rate: rate } = s;
  const recordingId = rec?.id;
  const tracksCount = tracks.length;

  useEffect(() => {
    if (disabled || !pending || read.error || stopped) return undefined;
    let active = true;
    api.debugCommand(project, { op: 'record_read', session_id: sessionId, run_id: runId,
      recording_id: recordingId, offset }).then((reply) => {
      if (!active) return;
      const blocks = recordingPage(reply, { sessionId, runId, recordingId, tracksCount, rate, offset });
      const total = read.samples + blocks.reduce((sum, block) => sum + block.samples.length, 0);
      if (total > MAX_SAMPLES) throw new Error($t('录制超出样本预算'));
      setRead((previous) => ({ blocks: previous.blocks.concat(blocks), samples: total, error: '' }));
    }).catch((error) => {
      if (active) setRead((previous) => ({ ...previous, error: error.message || $t('录制读取失败') }));
    });
    return () => { active = false; };
  }, [project, sessionId, runId, rate, recordingId, tracksCount, offset, pending, read.error, read.samples,
    disabled, stopped]);

  const options = (s.nodes || []).flatMap(({ id, signatures, outputs }) => (outputs || []).filter((port) => {
    const sig = signatures?.[port];
    return sig?.type === 'audio' && !hasWholeBlockPort(sig) && sig.sample_format === 'f32' && sig.channels * sig.frames <= 32768
      && !tracks.some((track) => track.node === id && track.port === port);
  }).map((port) => ({ key: endpoint(id, port), label: `${id}:${port}`+(isComplexPort(signatures?.[port])?' · '+bulkDescriptor(signatures[port]).text:'') })));
  const selected = options.some((item) => item.key === choice) ? choice : options[0]?.key;
  const epochs = useMemo(() => [...new Set(read.blocks.map((b) => b.epoch))].sort((a, b) => a - b), [read.blocks]);
  const selectedEpoch = epochs.includes(epoch) ? epoch : epochs[0];
  const timeline = useMemo(() => {
    const groups = new Map();
    let first = Infinity;
    let last = 0;
    for (const block of read.blocks) {
      if (block.epoch !== selectedEpoch) continue;
      if (!groups.has(block.track)) groups.set(block.track, []);
      groups.get(block.track).push(block);
      first = Math.min(first, block.frame);
      last = Math.max(last, block.frame + block.frames);
    }
    return { first, last, groups: new Map([...groups].map(([track, blocks]) => [track, trackTimeline(blocks)])) };
  }, [read.blocks, selectedEpoch]);
  const span = Math.max(1, Math.ceil((timeline.last - timeline.first) / zoom));
  const start = timeline.first + Math.floor(Math.max(0, timeline.last - timeline.first - span) * position / 100);
  const end = start + span;
  const add = () => {
    const [node, port] = JSON.parse(selected);
    send('record_add', { node, port });
  };
  const dismiss = async () => {
    if (!tracks.length || s.state === 'STOPPED' || await send('record_clear')) close();
  };

  return <section className={`dbg-recording${collapsed ? ' is-collapsed' : ''}`} aria-label={$t("波形录制")}>
    <header>
      <strong>{$t("波形录制")}</strong>
      <span>{tracks.length} {$t("轨 ·")} {offset} / {Math.max(offset, count)} {$t("块")}</span>
      {rec?.ended && <span role="status">{rec.ended}</span>}
      <button type="button" aria-expanded={!collapsed} onClick={() => setCollapsed(!collapsed)}>
        {collapsed ? $t('展开录制') : $t('收起录制')}</button>
      <button type="button" disabled={disabled} onClick={dismiss}>{$t("关闭并清除录制")}</button>
    </header>
    <div className="dbg-record-body" hidden={collapsed}>
      <div className="dbg-record-controls">
        <label>{$t("发布端口")} <select value={selected || ''} disabled={!canAdd}
          onChange={(event) => setChoice(event.target.value)}>
          {!options.length && <option value="">{$t("无可添加端口")}</option>}
          {options.map((item) => <option key={item.key} value={item.key}>{item.label}</option>)}
        </select></label>
        <button type="button" disabled={!canAdd || !selected} onClick={add}>{$t("添加录制轨")}</button>
        <button type="button" disabled={disabled || !tracks.length || !!rec?.ended || s.state === 'STOPPED'}
          onClick={() => send('record_finish')}>{$t("结束录制")}</button>
        {!canAdd && collecting && <span>{$t("暂停后可添加轨道")}</span>}
        {epochs.length > 1 && <label>{$t("时间段")} <select value={selectedEpoch} onChange={(e) => setEpoch(Number(e.target.value))}>
          {epochs.map((id) => <option key={id} value={id}>{$t("时间段")} {id}</option>)}
        </select></label>}
        {read.blocks.length > 0 && <><label>{$t("缩放")} <select value={zoom} onChange={(e) => setZoom(Number(e.target.value))}>
          {[1, 4, 16, 64].map((n) => <option key={n} value={n}>{n === 1 ? $t('整段') : $t("{0} 倍", [n])}</option>)}
        </select></label>
        <label>{$t("时间位置")} <input type="range" min="0" max="100" value={position} disabled={zoom === 1}
          onChange={(e) => setPosition(Number(e.target.value))} /></label></>}
      </div>
      {read.error && <p role="alert">{read.error} <button type="button" disabled={stopped || disabled}
        onClick={() => setRead((previous) => ({ ...previous, error: '' }))}>{$t("重试读取")}</button></p>}
      {s.state === 'STOPPED' && offset < count && <p role="alert">{$t("调试宿主已退出，仅保留已读回的块。")}</p>}
      {Number.isFinite(start) && <div className="dbg-record-axis" aria-label={$t("共用时间轴")}>
        {[0, 1, 2, 3, 4].map((i) => <span key={i}>{((start + span * i / 4) * 1000 / rate).toFixed(2)} ms</span>)}
      </div>}
      {tracks.map(({ node, port }, index) => {
        const key = endpoint(node, port);
        const path = timeline.groups.get(index);
        const signature=s.nodes.find((item)=>item.id===node)?.signatures?.[port];
        const available = path?.sorted[0]?.channels || signature?.channels || 0;
        const descriptor=isComplexPort(signature)?bulkDescriptor(signature):null;
        const componentLabel=ch=>descriptor?physicalElementLabel(ch,descriptor):$t('声道')+' '+(ch+1);
        const visible = channels[key] || [0];
        return <section key={key} className="dbg-record-track" aria-label={$t("{0}:{1} 录制轨", [node, port])}>
          <strong>{node}:{port}</strong>
          {path && <span> · {path.sorted.length} {$t("块 · 缺口")} {path.gaps.length} {$t("· 重叠")} {path.overlaps.length}</span>}
          <div className="dbg-record-channels">{Array.from({ length: available }, (_, ch) => <label key={ch}>
            <input type="checkbox" checked={visible.includes(ch)} onChange={(e) => setChannels({
              ...channels, [key]: e.target.checked ? [...visible, ch].sort((a, b) => a - b) : visible.filter((v) => v !== ch),
            })} />{componentLabel(ch)}
          </label>)}</div>
          {path ? visible.map((ch) => <div key={ch}><small>{componentLabel(ch)}</small>
            <Wave timeline={path} channel={ch} start={start} end={end} label={descriptor?node+':'+port+' '+componentLabel(ch)+' '+$t('累积波形'):$t('{0}:{1} 声道 {2} 累积波形',[node,port,ch+1])} />
          </div>) : <p>{$t("此时间段暂无发布块。")}</p>}
        </section>;
      })}
      {!tracks.length && <p>{$t("添加一个或多个输出端口，从下一次实际发布开始录制。")}</p>}
    </div>
  </section>;
}
