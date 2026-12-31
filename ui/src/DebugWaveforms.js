import React, { useState } from 'react';
import { BlockPayload } from './DebugBlock';
import { inspectPorts, parentPublication } from './audioDebugModel';
import { axisTicks, projectValue } from './plot/plotScales';
import { bulkDescriptor, hasLogicalPort, logicalIndexLabel, physicalElementLabel, hasWholeBlockPort } from './interfaceModel';
import { t as $t } from './i18n';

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
    name, event, source, signature:node.signatures?.[name], port: inspectPorts(event, 'outputs').find((data) => data.port === port),
  });
  const audio = (ports) => ports.filter((name) => node.signatures?.[name]?.type === 'audio' && !hasWholeBlockPort(node.signatures?.[name]));
  const inputs = audio(node.inputs).flatMap((name) => {
    const incoming = links.filter((link) => link.target === node.id && link.inlet === name);
    if (!incoming.length) return [];
    const entry = recent.find((event) => event.kind === 'ENTER' && event.node === node.id
      && event.inspection?.driver?.port === name);
    const received = inspectPorts(entry, 'inputs').find((data) => data.port === name && data.timed !== false
      && (data.samples?.length || data.snapshot_status === 'saved'));
    if (received) {
      const event = parentPublication(recent, entry);
      return [{ name, signature:node.signatures?.[name], port: received, event: entry, direction: 'input',
        source: event ? `${event.node}:${event.port}` : undefined }];
    }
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

// 数据输入看本次 ENTER 实际绑定的值，不从上游最后一次发布猜测。
// 例如慢拍读取的 latest 数组，可以来自更早的拍或另一入口。
export function nodeDataPorts(node, events, stop) {
  const recent = Number.isSafeInteger(stop?.tick) ? events.filter((event) =>
    event.tick === stop.tick && event.seq <= stop.seq && event.node === node.id).reverse() : [];
  const onCall = stop?.node === node.id && stop.call_id > 0 ? stop.call_id : null;
  const entry = recent.find((event) => event.kind === 'ENTER' && (!onCall || event.call_id === onCall));
  const activeCall = onCall || entry?.call_id;
  const names = (side) => (node[side] || []).filter((name) => {
    const type = node.signatures?.[name]?.type;
    return type === 'bulk' || type === 'trigger' || hasWholeBlockPort(node.signatures?.[name]);
  });
  const describe = (name, direction) => {
    const signature = node.signatures[name];
    const event = direction === 'input' ? entry : recent.find((item) =>
      item.kind === 'PUBLISH' && item.port === name && (!activeCall || item.call_id === activeCall));
    const port = inspectPorts(event, direction + 's').find((item) => item.port === name);
    const fired = signature.type === 'trigger' && !!event
      && (direction === 'output' || (event.inspection?.driver?.port || event.port) === name);
    return { name, signature, event, port, fired, direction };
  };
  return {
    inputs: names('inputs').map((name) => describe(name, 'input')),
    outputs: names('outputs').map((name) => describe(name, 'output')),
  };
}

// Compare the immediately preceding occurrence of this endpoint, not the
// previous pipeline step, a different outlet, or a stale value across a gap.
function portHistory(events, event, name, direction, limit = 1) {
  if (!event || !Number.isSafeInteger(event.seq)) return [];
  const driver = (e) => e.inspection?.driver?.port || e.port || null;
  const isInput = direction === 'input';
  return events.filter((item) => Number.isSafeInteger(item.seq) && item.seq < event.seq
    && item.node === event.node && item.kind === event.kind
    && (isInput ? driver(item) === driver(event) : item.port === name))
    .sort((a, b) => a.seq - b.seq).slice(-limit)
    .map((previous) => ({ event: previous, port: inspectPorts(previous, direction + 's').find((p) => p.port === name) }));
}

export function previousPort(events, event, name, direction) {
  return portHistory(events, event, name, direction)[0] || null;
}

export function portComparison(before, after, complex = false) {
  if (!before?.samples?.length || !after?.samples?.length) return { kind: 'unavailable' };
  if (before.channels !== after.channels || before.valid_frames !== after.valid_frames || before.format !== after.format) {
    return { kind: 'shape' };
  }
  if (complex) {
    const total = after.channels * after.valid_frames / 2;
    const retained = Math.floor(Math.min(before.samples.length, after.samples.length) / 2);
    const changes = [];let changed=0, finite=0, max=0;
    for(let i=0;i<retained;i++){
      const a=before.samples.slice(2*i,2*i+2), b=after.samples.slice(2*i,2*i+2);
      if (![...a,...b].every(Number.isFinite)) continue;
      finite++;const delta=[b[0]-a[0],b[1]-a[1]], norm=Math.hypot(...delta);
      if(norm)changed++;
      max=Math.max(max,norm);
      if(changes.length<8&&(norm||total===1))changes.push({index:i,before:a,after:b,delta});
    }
    return {kind:finite?'values':'unavailable',total,retained,finite,changed,max,changes,complex:true};
  }
  const total = after.channels * after.valid_frames;
  const retained = Math.min(before.samples.length, after.samples.length);
  const changes = [];
  let changed = 0, finite = 0, max = 0;
  for (let i = 0; i < retained; i++) {
    const a = before.samples[i], b = after.samples[i];
    if (!Number.isFinite(a) || !Number.isFinite(b)) continue;
    finite++;
    const delta = b - a;
    if (delta !== 0) changed++;
    max = Math.max(max, Math.abs(delta));
    if (changes.length < 8 && (delta !== 0 || total === 1)) changes.push({ index: i, before: a, after: b, delta });
  }
  return { kind: finite ? 'values' : 'unavailable', total, retained, finite, changed, max, changes };
}

const numeric = (value) => Number.isInteger(value) ? String(value) : String(Number(value.toPrecision(8)));
const complexText = pair => {
  const re=pair?.[0],im=pair?.[1];
  return pair?.length!==2 ? $t('复数不完整') + ' · Re=' + (Number.isFinite(re)?numeric(re):$t('非有限值'))
    : (Number.isFinite(re)?numeric(re):$t('非有限值')) + (Number.isFinite(im)&&im<0?' − ':' + ')
      + (Number.isFinite(im)?numeric(Math.abs(im)):$t('非有限值'))+'j';
};
const eventPosition = (e) => Number.isSafeInteger(e.tick) ? $t("第 {0} 拍 · #{1}", [e.tick + 1, e.seq]) : `#${e.seq}`;
function DeltaReadout({ previous, port, event, audio = false, descriptor }) {
  if (!event || !port) return null;
  if (!previous) return <small className="dbg-muted">{$t("无可比较的前次记录")}</small>;
  const comparison = portComparison(previous.port, port, descriptor?.complex);
  return <div className="dbg-port-delta" aria-label={$t("与同端口前次记录比较")}>
    <small>{eventPosition(previous.event)} → {eventPosition(event)}</small>
    {comparison.kind === 'shape' ? <p>{$t("形状或格式不同，不逐项比较")}</p>
      : comparison.kind === 'unavailable' ? <p>{$t("前次或本次数值未记录，或没有可比较的有限值")}</p>
      : <>
        {comparison.total !== 1 && <p>{comparison.finite} {$t("项可比较，")}{comparison.changed} {$t("项变化")}
          {comparison.changed > 0 ? $t(" · 最大 |Δ| {0}", [numeric(comparison.max)]) : ''}
          {comparison.retained !== comparison.total ? $t(" · 仅对照前 {0} / {1} 项", [comparison.retained, comparison.total]) : ''}</p>}
        {!audio && comparison.changes.map(({ index, before, after, delta }) => <div key={index}>
          {comparison.total !== 1 ? (descriptor?.wholeBlock && !descriptor?.complex ? physicalElementLabel(index,descriptor) : logicalIndexLabel(index, descriptor?.shape))+' ' : ''}<code>{comparison.complex?complexText(before):numeric(before)} → {comparison.complex?complexText(after):numeric(after)}</code>
          {' · Δ '}<code>{comparison.complex?complexText(delta):(delta>0?'+':'')+numeric(delta)}</code>
        </div>)}
      </>}
  </div>;
}

function CurrentTransfer({ node, events, stop }) {
  if (stop?.node !== node.id || !['ENTER', 'PUBLISH'].includes(stop.kind)) return null;
  const input = stop.kind === 'ENTER';
  const port = input ? (stop.inspection?.driver?.port || stop.port) : stop.port;
  if (!port) return null;
  const parent = input && parentPublication(events, stop);
  const signature = node.signatures?.[port];
  const type = signature?.type === 'audio' ? (hasLogicalPort(signature)?bulkDescriptor(signature).text:$t('音频')) : signature?.type === 'trigger' ? $t('触发 · 无数值载荷')
    : signature?.type === 'bulk' ? bulkDescriptor(signature).text
      : signature?.type;
  return <section className="dbg-card dbg-current-transfer" aria-label={$t("本步实际传递")}>
    <strong>{input ? $t('本步接收') : $t('本步发布')} · {port}</strong>
    {type && <small> · {type}</small>}
    <p>{parent ? `${parent.node}:${parent.port} → ${node.id}:${port}`
      : eventPosition(stop)}</p>
  </section>;
}

function ObservedSlots({ stop, node, events }) {
  if (stop?.node !== node.id) return null;
  const driver = (e) => e.inspection?.driver?.port || e.port || null;
  const previous = events.reduce((best, e) => e.node === stop.node && e.kind === stop.kind
    && driver(e) === driver(stop) && e.seq < stop.seq && (!best || e.seq > best.seq) ? e : best, null);
  const groups = [['settings', $t('设置槽')], ['state', $t('状态槽')]];
  if (!groups.some(([key]) => Object.keys(stop.inspection?.[key] || {}).length > 0)) return null;
  return <section className="dbg-card" aria-label={$t("本步组件观测槽")}>
    <h3>{$t("本步组件观测槽")}</h3>
    <small>{$t("注册存储的读数，不代表实际接口载荷")}</small>
    {groups.flatMap(([key, title]) => Object.entries(stop.inspection?.[key] || {}).map(([name, value]) => {
      const prior = previous?.inspection?.[key]?.[name];
      const delta = Number.isFinite(value) && Number.isFinite(prior) ? value - prior : null;
      return <div key={`${key}:${name}`}>
        <strong>{title} · {name}</strong>{' '}
        {delta === null ? <><code>{Number.isFinite(value) ? numeric(value) : $t('非有限值')}</code>
          {' '}<small>{$t("无可比较的前次值")}</small></>
          : <code>{numeric(prior)} → {numeric(value)} · Δ {delta > 0 ? '+' : ''}{numeric(delta)}</code>}
      </div>;
    }))}
  </section>;
}

function DataPayload({ block, page, setPage, expanded, semantic, shape, complex, descriptor }) {
  const { samples = [], channels: width, valid_frames: rows } = block;
  const count = width * rows / (complex?2:1);
  const elements = complex ? Array.from({length:Math.ceil(samples.length/2)},(_,i)=>samples.slice(2*i,2*i+2)) : samples;
  const display = value => complex ? complexText(value) : value === null ? $t('非有限值') : String(value);
  if (!samples.length) return <small className="dbg-muted">{$t("无已记录数据")}</small>;
  const size = expanded ? 32 : 8;
  const offset = expanded ? Math.min(page * size, Math.floor((elements.length - 1) / size) * size) : 0;
  const values = elements.slice(offset, offset + size);
  return <>
    {semantic === 'scalar' || (!semantic && count === 1)
      ? <output className="dbg-scalar" aria-label={$t("标量值")}>{display(elements[0])}</output>
      : <ol className="dbg-data-values" aria-label={$t("数组元素（索引从 0 开始）")}>
        {values.map((value, i) => <li key={offset + i}>
          <span>{descriptor?.wholeBlock && !complex ? physicalElementLabel(offset+i,descriptor) : logicalIndexLabel(offset+i,shape)}</span> <code>{display(value)}</code>
        </li>)}
      </ol>}
    {samples.length !== width*rows && <small className="dbg-muted">{$t("已保留")} {complex?Math.floor(samples.length/2):samples.length} / {count} {$t("个元素")}</small>}
    {complex && samples.length%2!==0 && <small className="dbg-muted">{$t('最后一个复数缺少虚部')}</small>}
    {expanded && elements.length > size && <div className="dbg-flex">
      <button type="button" onClick={() => setPage(offset / size - 1)} disabled={!offset}>{$t("上一页元素")}</button>
      <small>{$t("索引")} {offset}–{offset + values.length - 1}</small>
      <button type="button" onClick={() => setPage(offset / size + 1)}
        disabled={offset + size >= elements.length}>{$t("下一页元素")}</button>
    </div>}
  </>;
}

function DataPort({ row, reader, events, stop }) {
  const { name, signature, direction, port, event, fired } = row;
  const [expanded, setExpanded] = useState(false);
  const [page, setPage] = useState(0);
  const trigger = signature.type === 'trigger';
  const width = port?.channels || signature.channels || 0;
  const rows = port?.valid_frames || signature.frames || 0;
  const count = width * rows;
  const descriptor = bulkDescriptor({ ...signature, channels: width, frames: rows });
  const label = trigger ? $t('触发') : descriptor.label;
  const format = !trigger && ((port?.format !== 'unsupported' && port?.format) || signature.sample_format);
  const missing = port?.status === 'unbound' ? $t('未绑定数据')
    : port?.status === 'not_watched' ? $t('未纳入当前观测')
      : port?.status === 'unsupported' ? $t('不支持此数据格式')
        : port?.status === 'budget' ? $t('记录预算已满，未保留数据')
          : event?.inspection?.truncated ? $t('本次观测不完整，未保留此值')
    : direction === 'input' ? $t('未记录本次绑定值') : $t('本拍无发布记录');
  const history = !trigger && !descriptor.complex && descriptor.semantic === 'scalar' && port?.samples?.length ? portHistory(events, event, name, direction, 5) : [];
  const current = stop?.seq === event?.seq && (direction === 'input' ? stop?.kind === 'ENTER' && (stop.inspection?.driver?.port || stop.port) === name
    : stop?.kind === 'PUBLISH' && stop.port === name);
  return <div className={'dbg-data-port' + (current ? ' dbg-active-delivery' : '')} aria-label={$t("{0}数据 {1}", [direction === 'input' ? $t('输入') : $t('输出'), name])}>
    <div className="dbg-flex">
      <strong>{name}</strong>{current && <small>{$t("本步")}</small>}
      <small>{(descriptor.complex||descriptor.wholeBlock)?descriptor.text:<>{label}{format ? ` · ${format}` : ''}{!trigger && descriptor.semantic !== 'scalar' && count > 0 ? $t(" · {0} 项", [count]) : ''}
        {!trigger && descriptor.shape?.length > 0 ? ' [' + descriptor.shape.join('×') + ']' : ''}{!trigger && signature.unit ? ' · ' + signature.unit : ''}</>}</small>
    </div>
    {trigger ? <small>{fired ? $t('已触发 · 无数值载荷') : $t('未观察到触发')}</small>
      : port && (port.samples?.length || port.snapshot_status === 'saved') ? <>
        <BlockPayload event={event} port={port} direction={direction} reader={expanded || count <= 8 ? reader : null}>
          {(block) => <DataPayload {...{ block, page, setPage, expanded }} semantic={descriptor.semantic} shape={descriptor.shape} complex={descriptor.complex} descriptor={descriptor}/>}
        </BlockPayload>
        {count > 8 && <button type="button" aria-expanded={expanded} onClick={() => {
          setPage(0);
          setExpanded(!expanded);
        }}>{expanded ? $t('收起数组') : $t('查看数组元素')}</button>}
      </> : <small className="dbg-muted">{missing}</small>}
    {!trigger && <DeltaReadout previous={previousPort(events, event, name, direction)} port={port} event={event} descriptor={descriptor} />}
    {history.length >= 2 && <ol className="dbg-value-history" aria-label={$t("最近同端口标量记录")}>
      {[...history, { event, port }].map(({ event: sampleEvent, port: samplePort }) => <li key={sampleEvent.seq}>
        <small>{eventPosition(sampleEvent)}</small>
        <code>{samplePort?.samples?.length && samplePort.channels === port.channels
          && samplePort.valid_frames === port.valid_frames && samplePort.format === port.format
          && Number.isFinite(samplePort.samples[0]) ? numeric(samplePort.samples[0]) : '—'}</code>
      </li>)}
    </ol>}
  </div>;
}

function Channels({ block, expanded, dbfs, descriptor }) {
  const { samples, channels, format, valid_frames: frames } = block;
  if (!samples?.length) return <p className="dbg-muted">{$t("无可用样本")}</p>;
  dbfs = dbfs && !descriptor;
  const fullScale = descriptor?1:fullScaleFor(format);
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
    {samples.length !== frames * channels && <small className="dbg-muted">{$t("仅保留部分样本")}</small>}
    {clipped && <p className="dbg-muted">{$t("低于")} {yDomain[0]} {$t("dBFS 的样本绘在底边")}</p>}
    {paths.map((path, i) => <div className="dbg-channel" key={i}>
      <span>{descriptor?physicalElementLabel(i, descriptor):$t('声道')+' '+(i+1)}</span>
      {path ? <svg role="img" aria-label={descriptor?physicalElementLabel(i,descriptor)+' '+$t('波形'):$t('声道 {0} 波形',[i+1])} viewBox="0 0 420 148">
        <title>{dbfs ? $t('采样点从 1 开始；幅值以 dBFS 表示，静音按 −120 dBFS 计')
          : descriptor?$t('真实存储分量，非 PCM 声压或满幅'): $t('采样点从 1 开始；保留 PCM 样本正负，±1 表示满幅')}</title>
        <g className="dbg-grid">
          {xTicks.map((point) => <line key={point} x1={x(point)} x2={x(point)} y1={PLOT.top} y2={PLOT.bottom} />)}
          {yTicks.map((db) => <line key={db} x1={PLOT.left} x2={PLOT.right} y1={y(db)} y2={y(db)} />)}
        </g>
        {!dbfs && <line className="dbg-axes" x1={PLOT.left} x2={PLOT.right} y1={y(0)} y2={y(0)} />}
        <path className="dbg-axes" d={`M${PLOT.left} ${PLOT.top}V${PLOT.bottom}H${PLOT.right}`} />
        <g className="dbg-ticks" textAnchor="middle">
          {xTicks.map((point) => <text key={point} x={x(point)} y={PLOT.bottom + 14}>{point}</text>)}
          <text x={(PLOT.left + PLOT.right) / 2} y="143">{$t("采样点")}</text>
        </g>
        <g className="dbg-ticks" textAnchor="end" dominantBaseline="middle">
          {yTicks.map((db) => <text key={db} x={PLOT.left - 6} y={y(db)}>{db}</text>)}
          <text transform={`translate(14 ${(PLOT.top + PLOT.bottom) / 2}) rotate(-90)`} textAnchor="middle">
            {dbfs ? $t('幅值（dBFS）') : descriptor?$t('分量（线性）'):$t('PCM（线性）')}
          </text>
        </g>
        <path className="dbg-signal" d={path} />
      </svg> : <small className="dbg-muted">{$t("无可绘制样本")}</small>}
    </div>)}
  </>;
}

function Ports({ title, rows, data, reader, expanded, dbfs, events, stop, featured }) {
  return <section className="dbg-card dbg-wave-ports" aria-label={title}>
    <h3>{title}</h3>
    {!rows.length && !data.length && !featured && <p className="dbg-muted">{title === '输入' ? $t('无已连接的音频输入') : $t('无输出端口')}</p>}
    {rows.map(({ name, source, port, event, signature, direction = 'output' }) => <div key={name}>
      <strong>{name}</strong>{hasLogicalPort(signature)&&<small> · {bulkDescriptor(signature).text}</small>}{source && <small title={$t("上游发布")}>{' ← ' + source}</small>}
      {port ? <BlockPayload event={event} port={port} reader={reader} direction={direction}>
        {(block) => <Channels block={block} expanded={expanded} dbfs={dbfs} descriptor={hasLogicalPort(signature)?bulkDescriptor(signature):undefined} />}
      </BlockPayload> : <p className="dbg-muted">{$t("本拍无发布记录")}</p>}
      {port && <DeltaReadout previous={previousPort(events, event, port.port, direction)} port={port} event={event} audio descriptor={hasLogicalPort(signature)?bulkDescriptor(signature):undefined} />}
    </div>)}
    {data.map((row) => <DataPort key={row.name} {...{ row, reader, events, stop }} />)}
  </section>;
}

export default function DebugWaveforms({ node, links, events, stop, reader, dbfs }) {
  const [expanded, setExpanded] = useState(false);
  const { inputs, outputs } = nodeWaveforms(node, links, events, stop);
  const data = nodeDataPorts(node, events, stop);
  const multi = [...inputs, ...outputs].some(({ port }) => port?.channels > 2);
  const currentData = stop?.node === node.id ? [...data.inputs, ...data.outputs].find((row) =>
    row.name === (stop.kind === 'ENTER' ? stop.inspection?.driver?.port || stop.port : stop.port)
    && row.signature.type !== 'trigger' && row.event?.seq === stop.seq) : null;
  return <div className="dbg-waveforms">
    <div className="dbg-flex dbg-wave-title">
      <h3>{node.source_path?.join(' › ') || node.id}</h3>
      {multi && <button aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
        {expanded ? $t('只看前 2 路') : $t('显示全部声道')}
      </button>}
    </div>
    <CurrentTransfer {...{ node, events, stop }} />
    {currentData && <DataPort key={currentData.name + currentData.direction} row={currentData} {...{ reader, events, stop }} />}
    <Ports featured={currentData?.direction === 'input'} title={$t("输入")} rows={inputs} data={data.inputs.filter((row) => row !== currentData)} {...{ reader, expanded, dbfs, events, stop }} />
    <Ports featured={currentData?.direction === 'output'} title={$t("输出")} rows={outputs} data={data.outputs.filter((row) => row !== currentData)} {...{ reader, expanded, dbfs, events, stop }} />
    <ObservedSlots {...{ node, events, stop }} />
  </div>;
}
