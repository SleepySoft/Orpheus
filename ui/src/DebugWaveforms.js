import React, { useState } from 'react';
import { BlockPayload } from './DebugBlock';
import { inspectPorts, parentPublication } from './audioDebugModel';

export function nodeWaveforms(node, links, events, stop) {
  const recent = Number.isSafeInteger(stop?.tick)
    ? events.filter((event) => event.tick === stop.tick && event.seq <= stop.seq).reverse() : [];
  const latest = (id, port, before = stop?.seq) => recent.find((event) =>
    event.kind === 'PUBLISH' && event.node === id && event.port === port && event.seq <= before);
  const row = (name, event, port, source) => ({
    name, event, source, port: inspectPorts(event, 'outputs').find((data) => data.port === port),
  });
  const audio = (ports) => ports.filter((name) => node.signatures?.[name]?.type === 'audio');
  const inputs = audio(node.inputs).map((name) => {
    const incoming = links.filter((link) => link.target === node.id && link.inlet === name);
    const entry = recent.find((event) => event.kind === 'ENTER' && event.node === node.id
      && event.inspection?.driver?.port === name);
    if (entry?.parent_emit_id) {
      const event = parentPublication(recent, entry);
      if (event && incoming.some((link) => link.source === event.node && link.outlet === event.port)) {
        return row(name, event, event.port, `${event.node}:${event.port}`);
      }
      return row(name);
    }
    if (incoming.length !== 1) return row(name);
    const { source, outlet } = incoming[0];
    return row(name, latest(source, outlet, entry?.seq), outlet, `${source}:${outlet}`);
  });
  return { inputs, outputs: audio(node.outputs).map((name) => row(name, latest(node.id, name), name)) };
}

function Channels({ block, expanded }) {
  const { samples, channels, format, valid_frames: frames } = block;
  if (!samples?.length) return <p className="dbg-muted">无可用样本</p>;
  const max = samples.reduce((peak, value) => Number.isFinite(value) ? Math.max(peak, Math.abs(value)) : peak,
    format === 'f32' ? 1 : 0);
  const count = Math.min(channels, expanded ? channels : 2);
  const paths = Array.from({ length: count }, (_, channel) => {
    let path = '', connected = false;
    for (let i = channel, frame = 0; i < samples.length; i += channels, frame += 1) {
      const sample = samples[i];
      if (!Number.isFinite(sample)) { connected = false; continue; }
      const x = 2 + 596 * frame / Math.max(frames - 1, 1);
      const y = 24 - 21 * sample / (max || 1);
      path += (connected ? 'L' : 'M') + x + ' ' + y + (connected ? '' : 'h0');
      connected = true;
    }
    return path;
  });
  return <>
    {samples.length !== frames * channels && <small className="dbg-muted">仅保留部分样本</small>}
    {paths.map((path, i) => <div className="dbg-channel" key={i}>
      <span>声道 {i + 1}</span>
      {path ? <svg role="img" aria-label={`声道 ${i + 1} 波形`} viewBox="0 0 600 48" preserveAspectRatio="none">
        <path className="dbg-zero" d="M0 24H600" />
        <path className="dbg-signal" d={path} />
      </svg> : <small className="dbg-muted">无可绘制样本</small>}
    </div>)}
  </>;
}

function Ports({ title, rows, reader, expanded }) {
  return <section className="dbg-card dbg-wave-ports" aria-label={title}>
    <h3>{title}</h3>
    {!rows.length && <p className="dbg-muted">无音频端口</p>}
    {rows.map(({ name, source, port, event }) => <div key={name}>
      <strong>{name}</strong>{source && <small title="上游发布">{' ← ' + source}</small>}
      {port ? <BlockPayload event={event} port={port} reader={reader}>
        {(block) => <Channels block={block} expanded={expanded} />}
      </BlockPayload> : <p className="dbg-muted">本拍无发布记录</p>}
    </div>)}
  </section>;
}

export default function DebugWaveforms({ node, links, events, stop, reader }) {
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
    <Ports title="输入" rows={inputs} reader={reader} expanded={expanded} />
    <Ports title="输出" rows={outputs} reader={reader} expanded={expanded} />
  </div>;
}
