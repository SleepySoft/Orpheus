import React, { useEffect, useMemo, useState } from 'react';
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

function Wave({ track, label, channel, select, tick, end, seek }) {
  const series = useMemo(() => {
    const points = [];
    let peak = 0;
    for (const [t, rows] of track.samples) {
      const values = [];
      let power = 0;
      for (const row of rows) {
        for (let i = 0; i < row.frames; i++) {
          const v = row.values[track.interleaved ? i * track.channels + channel : channel * row.frames + i];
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
  const audio = track.kind === 'input' || track.kind === 'output';
  const scalar = !audio && track.frame_capacity === 1;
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
        d += (previous === t - 1 ? 'H' + left + 'V' : 'M' + left + ' ') + (36 - scale * a[0]);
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
      {track.channels > 1 && <select aria-label={label + ' 通道'} value={channel} onChange={e => select(Number(e.target.value))}>
        {Array.from({ length: track.channels }, (_, i) => <option key={i} value={i}>CH {i + 1}</option>)}
      </select>}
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
      : scalar ? <strong>{format(current.values[0])}</strong> : <>
        <svg viewBox="0 0 160 72" preserveAspectRatio="none">
          <polyline fill="none" stroke="currentColor" strokeWidth="2" points={current.values.map((v, i, a) =>
            (160 * i / Math.max(1, a.length - 1)) + ',' + y(v)).join(' ')}/>
        </svg>
        <small>RMS {format(current.rms)}</small></>}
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
  if (error) return <p role="alert">{error}</p>;
  if (!data) return <p>正在读取波形…</p>;
  const { tracks, end } = data;
  const move = t => seek(Math.max(0, Math.min(end, t)));
  return <section className="bench-replay" aria-label="逐拍回放">
    <div className="bench-nav">
      <button disabled={!tick} onClick={() => move(tick - 1)}>上一拍</button>
      <b>根拍 {tick} / {end}</b>
      <button disabled={tick === end} onClick={() => move(tick + 1)}>下一拍</button>
      <input aria-label="根拍" type="range" min={0} max={end} value={tick} onChange={e => move(Number(e.target.value))}/>
      <span>{(tick * tickFrames * 1000 / rate).toFixed(3)} ms</span>
    </div>
    {tracks.filter(t => t.kind === 'task').map(t => <div className="bench-nav" key={t.node}>
      <b>{result.selection[tracks.indexOf(t)]?.reference || t.name} · 执行 {t.count ?? 0} 次</b>
      {t.jumps.slice(0, 12).map(n => <button key={n} onClick={() => move(n)}>第 {n} 拍</button>)}
      {t.jumps.length > 12 && <small>显示前 12 次跳转</small>}
    </div>)}
    <small>根拍从 0 计。点击总览定位，右侧显示当前拍。各轨独立缩放，空白表示没有有效记录。</small>
    {tracks.map((t, i) => <Wave key={i} track={t} tick={tick} end={end} seek={move}
      label={result.selection[i]?.label || t.node + ':' + t.name}
      channel={channels[i] ?? result.selection[i]?.channel ?? 0}
      select={n => setChannels(p => ({ ...p, [i]: n }))}/>)}
  </section>;
}
