import React, { useEffect, useMemo, useState } from 'react';
import { bulkDescriptor, hasLogicalPort, physicalElementLabel, hasWholeBlockPort } from './interfaceModel';
import { projectFileUrl } from './api';
import './BenchReplay.css';

const format = n => Number.isFinite(n) ? Number(n.toPrecision(5)).toString() : '—';

// 保留原始根拍编号，未发布时不把历史值或静音补成新数据。
export function parseRecording(text, tickFrames) {
  const lines = text.trim().split('\n');
  const header = JSON.parse(lines[0]);
  const tracks = header.tracks.map(t => ({ ...t, samples: new Map(), jumps: [] }));
  let end = 0;
  for (let i = 1; i < lines.length; i++) {
    const e = JSON.parse(lines[i]);
    // 文件可能提前结束，末尾也可能没有发布。按实际处理帧数包含最后一个非整拍。
    if (e.record === 'footer' && Number.isSafeInteger(e.processed_frames) && e.processed_frames >= 0
        && Number.isSafeInteger(tickFrames) && tickFrames > 0) {
      end = Math.max(0, Math.ceil(e.processed_frames / tickFrames) - 1);
      break;
    }
    if (e.record !== 'sample' || !e.valid) continue;
    const t = tracks[e.track];
    if (!t || !Number.isSafeInteger(e.graph_tick)) continue;
    const tick = e.graph_tick;
    end = Math.max(tick, end);
    if (t.kind === 'task' && e.values[0] > (t.count || 0)) t.jumps.push(tick);
    t.count = e.values[0];
    if (!t.samples.has(tick)) t.samples.set(tick, []);
    t.samples.get(tick).push(e);
  }
  return { tracks, end };
}

// The header and verified server capture-time metadata describe the same
// artifact. UI selection is normally label/channel preference only; older
// servers can use the explicitly frozen same-run request selection fallback.
// A newly edited graph cannot retroactively reinterpret an old capture.
export function mergeRecordedTrack(track, selection = [], trackMetadata, frozenSelection = false) {
  const match = item => item.node === track.node && item.kind === track.kind && item.name === track.name;
  const target = selection.find(match);
  const captured = Array.isArray(trackMetadata) ? trackMetadata.find(match) : trackMetadata === undefined && frozenSelection ? target : undefined;
  const semantic = track.semantic ?? captured?.semantic;
  const shape = track.shape ?? captured?.shape;
  const unit = track.unit ?? captured?.unit;
  const logical_type = track.logical_type ?? captured?.logical_type;
  const logical_layout = track.logical_layout ?? captured?.logical_layout;
  const axes = track.axes ?? captured?.axes;
  const signal_type = track.signal_type || captured?.signal_type || (semantic || shape || unit || logical_type ? 'bulk'
    : ['input', 'output'].includes(track.kind) ? 'audio' : track.kind === 'task' ? 'counter' : 'bulk');
  return { ...track, signal_type, semantic, shape, unit, ...(logical_type ? {logical_type} : {}), ...(logical_layout ? {logical_layout} : {}), ...(axes ? {axes} : {}), selection: target };
}

export function recordingTrackDescriptor(track,result) {
  // A new server's explicit failure is not equivalent to an older server.
  return mergeRecordedTrack(track,result.selection,result.metadata_status==='unverified'?[]:result.track_metadata,
    result.metadata_status==null && result.selection_scope==='capture_request');
}

// Interpret non-audio payload as a collection of elements at publication
// time, never as PCM channels/frames or a time series within one publication.
export function replayValues(track, row, index) {
  if (track.signal_type !== 'audio') return [row.values[index]];
  if (hasWholeBlockPort(track)) {
    return [row.values[track.interleaved ? index : (index%track.channels)*row.frames+Math.floor(index/track.channels)]];
  }
  return Array.from({ length: row.frames }, (_, i) =>
    row.values[track.interleaved ? i * track.channels + index : index * row.frames + i]);
}
function Wave({ track, label, channel, select, tick, end, seek }) {
  const series = useMemo(() => {
    const points = [];
    let peak = 0;
    for (const [t, rows] of track.samples) {
      const values = [];
      let power = 0;
      for (const row of rows) {
        for (const v of replayValues(track, row, channel)) {
          if (!Number.isFinite(v)) continue;
          values.push(v);
          power += v * v;
          peak = Math.max(peak, Math.abs(v));
        }
      }
      if (values.length) points.push([t, { values, rms: Math.sqrt(power / values.length) }]);
    }
    return { byTick: new Map(points), peak };
  }, [track, channel]);
  const current = series.byTick.get(tick);
  const audio = track.signal_type === 'audio' && !hasWholeBlockPort(track);
  const scalar = !audio;
  const count = audio ? track.channels : track.channels * track.frame_capacity;
  const descriptor = (!audio || hasLogicalPort(track)) && bulkDescriptor({ ...track, frames: track.frame_capacity });
  const indexLabel = i => physicalElementLabel(i, descriptor);
  const max = series.peak || 1;
  const y = v => 36 - 32 * v / max;
  const x = i => 720 * (i + 0.5) / (end + 1);
  const path = useMemo(() => {
    let d = '';
    let previous = -2;
    const scale = 32 / (series.peak || 1);
    for (const [t, item] of series.byTick) {
      const a = item.values;
      const left = t * 720 / (end + 1);
      if (scalar) {
        d += (previous === t - 1 ? 'H' + left + 'V' : 'M' + left + ' ') + (36 - scale * a[a.length - 1]);
        d += 'H' + (left + 720 / (end + 1));
      } else {
        let lo = Infinity, hi = -Infinity;
        for (const v of a) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
        d += 'M' + (left + 360 / (end + 1)) + ' ' + (36 - scale * hi) + 'v' + Math.max(0.6, scale * (hi - lo));
      }
      previous = t;
    }
    return d;
  }, [series, end, scalar]);
  return <div className={'bench-row' + (scalar ? ' bench-counter' : '')}>
    <div title={track.node + ':' + track.name}><b>{label}</b>
      {count > 1 && (audio ? <select aria-label={label + ' 通道'} value={channel} onChange={e => select(Number(e.target.value))}>
        {Array.from({ length: track.channels }, (_, i) => <option key={i} value={i}>{descriptor ? indexLabel(i) : 'CH ' + (i + 1)}</option>)}
      </select> : <label>元素 {indexLabel(channel)} <input aria-label={label + ' 元素索引'} type="number" min="0" max={count - 1}
        value={channel} onChange={e => select(Math.max(0, Math.min(count - 1, Math.floor(Number(e.target.value)) || 0)))}/></label>)}
      {descriptor && track.kind !== 'task' && <small>{descriptor.text}</small>}
      <small>{track.mode === 'publication' ? '发布' : '快照'} · {track.samples.size} 拍</small>
    </div>
    <svg className="bench-wave" viewBox="0 0 720 72" preserveAspectRatio="none" onClick={e => {
      const box = e.currentTarget.getBoundingClientRect();
      seek(Math.floor((e.clientX - box.left) * (end + 1) / box.width));
    }}>
      <path d="M0 36H720" stroke="#ccd9e4"/>
      <path d={path} fill="none" stroke="currentColor" strokeWidth={scalar ? 2 : 1.65}/>
      <path d={'M' + x(tick) + ' 0v72'} stroke="#cb4d2a" strokeWidth="2"/>
    </svg>
    <div>{!current ? <small>{track.mode === 'publication' ? '本拍未发布' : '无采样'}</small>
      : scalar ? <strong>{format(current.values[current.values.length - 1])}{track.unit ? ' ' + track.unit : ''}</strong> : <>
        <svg viewBox="0 0 160 72" preserveAspectRatio="none">
          <polyline fill="none" stroke="currentColor" strokeWidth="2" points={current.values.map((v, i, a) =>
            (160 * i / Math.max(1, a.length - 1)) + ',' + y(v)).join(' ')}/>
        </svg>
        <small>{descriptor?.complex?'分量 RMS':'RMS'} {format(current.rms)}</small></>}
      {!scalar && <small>全程峰值 {format(series.peak)}</small>}
    </div>
  </div>;
}

export default function BenchReplay({ result, project, tickFrames, rate }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [tick, seek] = useState(0);
  const [channels, setChannels] = useState({});
  useEffect(() => {
    setData(null);
    setError('');
    setChannels({});
    const controller = new AbortController();
    if (result.bytes > 32 * 1024 * 1024) {
      setError('记录大于 32 MiB，请下载完整记录或缩短时长后回放。');
      return;
    }
    fetch(projectFileUrl(project, result.artifact), { signal: controller.signal })
      .then(r => { if (!r.ok) throw new Error('读取记录失败'); return r.text(); })
      .then(text => {
        const parsed = parseRecording(text, tickFrames);
        setData(parsed);
        seek(parsed.tracks.find(t => t.jumps.length)?.jumps[0] ?? parsed.end);
      }).catch(e => { if (!controller.signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [project, result, tickFrames]);
  const tracks = useMemo(() => (data?.tracks || []).map(t => recordingTrackDescriptor(t,result)),
    [data, result]);
  if (error) return <p role="alert">{error}</p>;
  if (!data) return <p>正在读取记录…</p>;
  const { end } = data;
  const move = t => seek(Math.max(0, Math.min(end, t)));
  return <section className="bench-replay" aria-label="逐拍回放">
    <p hidden={result.metadata_status!=='unverified'} role="alert">无法验证录制的逻辑类型元数据；仅显示原始存储数据。{result.metadata_error}</p>
    <div className="bench-nav">
      <button disabled={!tick} onClick={() => move(tick - 1)}>上一拍</button>
      <b>根拍 {tick} / {end}</b>
      <button disabled={tick === end} onClick={() => move(tick + 1)}>下一拍</button>
      <input aria-label="根拍" type="range" min={0} max={end} value={tick} onChange={e => move(Number(e.target.value))}/>
      <span>{(tick * tickFrames * 1000 / rate).toFixed(3)} ms</span>
    </div>
    {tracks.filter(t => t.kind === 'task').map(t => <div className="bench-nav" key={t.node}>
      <b>{t.selection?.reference || t.name} · 执行 {t.count ?? 0} 次</b>
      {t.jumps.slice(0, 12).map(n => <button key={n} onClick={() => move(n)}>第 {n} 拍</button>)}
      {t.jumps.length > 12 && <small>显示前 12 次跳转</small>}
    </div>)}
    <small>根拍从 0 计。点击总览定位，右侧显示当前拍。各轨独立缩放；非音频按元素显示每拍最后一次有效值，空白表示没有有效记录。</small>
    {tracks.map((t, i) => <Wave key={i} track={t} tick={tick} end={end} seek={move}
      label={t.selection?.label || t.node + ':' + t.name}
      channel={channels[i] ?? (t.signal_type === 'audio' ? t.selection?.channel || 0 : 0)}
      select={n => setChannels(p => ({ ...p, [i]: n }))}/>)}
  </section>;
}
