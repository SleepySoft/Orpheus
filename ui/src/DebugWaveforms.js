import React, { useState } from 'react';
import { BlockPayload } from './DebugBlock';
import { inspectPorts, parentPublication } from './audioDebugModel';
import { axisTicks, projectValue } from './plot/plotScales';

const DB_FLOOR = -120;
const PLOT = { left: 54, right: 403, top: 10, bottom: 112 };

const fullScaleFor = (format) => format === 'i32' ? 2 ** 31 : 1;

export function sampleDbfs(sample, format) {
  if (!Number.isFinite(sample)) return NaN;
  return Math.max(DB_FLOOR, 20 * Math.log10(Math.abs(sample) / fullScaleFor(format)));
}

function dbViewport(samples, format) {
  let minimum = Infinity;
  let activeMinimum = Infinity;
  let peak = -Infinity;
  for (const sample of samples) {
    const level = sampleDbfs(sample, format);
    if (!Number.isFinite(level)) continue;
    minimum = Math.min(minimum, level);
    peak = Math.max(peak, level);
    if (level > DB_FLOOR) activeMinimum = Math.min(activeMinimum, level);
  }
  if (peak <= DB_FLOOR) return { domain: [DB_FLOOR, DB_FLOOR + 24], clipped: false };
  // 静音和极小的样本不拉低整个视野，否则有效波形会重新挤到顶部。
  const low = Math.max(activeMinimum, peak - 36);
  const center = (low + peak) / 2;
  const half = Math.max(12, (peak - low) / 2 + 6);
  const floor = Math.max(DB_FLOOR, Math.floor((center - half) / 6) * 6);
  return { domain: [floor, Math.ceil((center + half) / 6) * 6], clipped: minimum < floor };
}

export function nodeWaveforms(node, links, events, stop) {
  const recent = Number.isSafeInteger(stop?.tick)
    ? events.filter((event) => event.tick === stop.tick && event.seq <= stop.seq).reverse() : [];
  const latest = (id, port, before = stop?.seq) => recent.find((event) =>
    event.kind === 'PUBLISH' && event.node === id && event.port === port && event.seq <= before);
  const row = (name, event, port, source) => ({
    name, event, source, port: inspectPorts(event, 'outputs').find((data) => data.port === port),
  });
  const audio = (ports) => ports.filter((name) => node.signatures?.[name]?.type === 'audio');
  const inputs = audio(node.inputs).flatMap((name) => {
    const incoming = links.filter((link) => link.target === node.id && link.inlet === name);
    if (!incoming.length) return [];
    const entry = recent.find((event) => event.kind === 'ENTER' && event.node === node.id
      && event.inspection?.driver?.port === name);
    if (entry?.parent_emit_id) {
      const event = parentPublication(recent, entry);
      if (event && incoming.some((link) => link.source === event.node && link.outlet === event.port)) {
        return [row(name, event, event.port, `${event.node}:${event.port}`)];
      }
      return [row(name)];
    }
    if (incoming.length !== 1) return [row(name)];
    const { source, outlet } = incoming[0];
    return [row(name, latest(source, outlet, entry?.seq), outlet, `${source}:${outlet}`)];
  });
  return { inputs, outputs: audio(node.outputs).map((name) => row(name, latest(node.id, name), name)) };
}

function Channels({ block, expanded, dbfs }) {
  const { samples, channels, format, valid_frames: frames } = block;
  if (!samples?.length) return <p className="dbg-muted">无可用样本</p>;
  const fullScale = fullScaleFor(format);
  const peak = dbfs ? 1 : samples.reduce((max, value) =>
    Number.isFinite(value) ? Math.max(max, Math.abs(value) / fullScale) : max, 1);
  const { domain: yDomain, clipped } = dbfs ? dbViewport(samples, format) : { domain: [-peak, peak], clipped: false };
  const xDomain = [1, Math.max(2, frames)];
  const x = (point) => projectValue(point, xDomain, PLOT.left, PLOT.right, {});
  const y = (db) => projectValue(Math.max(db, yDomain[0]), yDomain, PLOT.bottom, PLOT.top, {});
  const tickCount = Math.min(5, frames);
  const xTicks = Array.from({ length: tickCount }, (_, i) =>
    1 + Math.round(i * (frames - 1) / Math.max(1, tickCount - 1)));
  const yTickMargin = (yDomain[1] - yDomain[0]) / 10;
  const yTicks = [yDomain[0], ...axisTicks({}, yDomain, 6)
    .filter((db) => db > yDomain[0] + yTickMargin && db < yDomain[1] - yTickMargin), yDomain[1]];
  const count = Math.min(channels, expanded ? channels : 2);
  const paths = Array.from({ length: count }, (_, channel) => {
    let path = '', connected = false;
    for (let i = channel, point = 1; i < samples.length; i += channels, point += 1) {
      const sample = samples[i];
      if (!Number.isFinite(sample)) { connected = false; continue; }
      const value = dbfs ? sampleDbfs(sample, format) : sample / fullScale;
      path += (connected ? 'L' : 'M') + x(point) + ' ' + y(value) + (connected ? '' : 'h0');
      connected = true;
    }
    return path;
  });
  return <>
    {samples.length !== frames * channels && <small className="dbg-muted">仅保留部分样本</small>}
    {clipped && <p className="dbg-muted">低于 {yDomain[0]} dBFS 的样本绘在底边</p>}
    {paths.map((path, i) => <div className="dbg-channel" key={i}>
      <span>声道 {i + 1}</span>
      {path ? <svg role="img" aria-label={`声道 ${i + 1} 波形`} viewBox="0 0 420 148">
        <title>{dbfs ? '采样点从 1 开始；幅值以 dBFS 表示，静音按 −120 dBFS 计'
          : '采样点从 1 开始；保留 PCM 样本正负，±1 表示满幅'}</title>
        <g className="dbg-grid">
          {xTicks.map((point) => <line key={point} x1={x(point)} x2={x(point)} y1={PLOT.top} y2={PLOT.bottom} />)}
          {yTicks.map((db) => <line key={db} x1={PLOT.left} x2={PLOT.right} y1={y(db)} y2={y(db)} />)}
        </g>
        {!dbfs && <line className="dbg-axes" x1={PLOT.left} x2={PLOT.right} y1={y(0)} y2={y(0)} />}
        <path className="dbg-axes" d={`M${PLOT.left} ${PLOT.top}V${PLOT.bottom}H${PLOT.right}`} />
        <g className="dbg-ticks" textAnchor="middle">
          {xTicks.map((point) => <text key={point} x={x(point)} y={PLOT.bottom + 14}>{point}</text>)}
          <text x={(PLOT.left + PLOT.right) / 2} y="143">采样点</text>
        </g>
        <g className="dbg-ticks" textAnchor="end" dominantBaseline="middle">
          {yTicks.map((db) => <text key={db} x={PLOT.left - 6} y={y(db)}>{db}</text>)}
          <text transform={`translate(14 ${(PLOT.top + PLOT.bottom) / 2}) rotate(-90)`} textAnchor="middle">
            {dbfs ? '幅值（dBFS）' : 'PCM（线性）'}
          </text>
        </g>
        <path className="dbg-signal" d={path} />
      </svg> : <small className="dbg-muted">无可绘制样本</small>}
    </div>)}
  </>;
}

function Ports({ title, rows, reader, expanded, dbfs }) {
  return <section className="dbg-card dbg-wave-ports" aria-label={title}>
    <h3>{title}</h3>
    {!rows.length && <p className="dbg-muted">{title === '输入' ? '无已连接的音频输入' : '无音频端口'}</p>}
    {rows.map(({ name, source, port, event }) => <div key={name}>
      <strong>{name}</strong>{source && <small title="上游发布">{' ← ' + source}</small>}
      {port ? <BlockPayload event={event} port={port} reader={reader}>
        {(block) => <Channels block={block} expanded={expanded} dbfs={dbfs} />}
      </BlockPayload> : <p className="dbg-muted">本拍无发布记录</p>}
    </div>)}
  </section>;
}

export default function DebugWaveforms({ node, links, events, stop, reader, dbfs }) {
  const [expanded, setExpanded] = useState(false);
  const { inputs, outputs } = nodeWaveforms(node, links, events, stop);
  const multi = [...inputs, ...outputs].some(({ port }) => port?.channels > 2);
  return <div className="dbg-waveforms">
    <div className="dbg-flex dbg-wave-title">
      <h3>{node.source_path?.join(' › ') || node.id}</h3>
      {multi && <button aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
        {expanded ? '只看前 2 路' : '显示全部声道'}
      </button>}
    </div>
    <Ports title="输入" rows={inputs} reader={reader} expanded={expanded} dbfs={dbfs} />
    <Ports title="输出" rows={outputs} reader={reader} expanded={expanded} dbfs={dbfs} />
  </div>;
}
