import React, { useState } from 'react';
import { BaseEdge, EdgeLabelRenderer, getBezierPath } from 'reactflow';

export function audioEdgeError(data) {
  if (data?.status === 'error') return `连线解析失败：${data.message}`;
  if (data?.status !== 'mismatch') return null;
  const labels = {
    type: '数据类型', sample_format: '样本格式', channels: '通道数',
    frames: '块长（交付）', sample_rate: '采样率', layout: '布局', frame_size: '帧结构',
  };
  const differences = (data.differences || []).map((item) =>
    `${labels[item.field] || item.field}：${data.from}（${item.source ?? '未声明'}） → `
    + `${data.to}（${item.target ?? '未声明'}）`).join('\n');
  return `连线配置不匹配，请手动修改；配置和连线均保留。\n${differences || data.message}`;
}

/** Audio signal edge: solid cool-colored path, visually distinct from control links. */
export default function AudioEdge({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  data,
  selected,
}) {
  const [hovered, setHovered] = useState(false);
  const [edgePath] = getBezierPath({
    sourceX,
    sourceY,
    sourcePosition,
    targetX,
    targetY,
    targetPosition,
  });
  const error = audioEdgeError(data);
  const invalid = !!error;
  const lane = data?.feedbackLane;
  const feedback = Number.isFinite(lane);
  const path = feedback
    ? `M ${sourceX},${sourceY} H ${sourceX + 24} V ${lane} H ${targetX - 24} V ${targetY} H ${targetX}`
    : edgePath;
  const statusTitle = error || (data?.status === 'matched' ? '两端端口规格匹配'
    : data?.status === 'blocked' ? `连线未校验：${data.message}` : '等待后端连线校验');
  const title = feedback ? `历史写回（下次调用读取） · ${statusTitle}` : statusTitle;
  const labelled = !!data?.signalLabel;
  const highlight = hovered || data?.labelSelected;
  const offset = (side, slot) => (side === 'out' ? 1 : -1) * (12 + slot * 160);
  const endpoints = [
    { side: 'out', x: sourceX, y: sourceY, slot: data?.sourceTagSlot || 0 },
    { side: 'in', x: targetX, y: targetY, slot: data?.targetTagSlot || 0 },
  ];
  const endpointLabel = (side, x, y, slot) => (
    <button key={side} type="button" className={`signal-tag signal-${side} nodrag nopan${highlight ? ' highlighted' : ''}${invalid ? ' invalid' : ''}`}
      style={{ left: x + offset(side, slot), top: y }}
      title={`${data.signalLabel} · ${title}`}
      aria-label={`${side === 'out' ? '源端' : '目标端'}标签：${data.signalLabel}`}
      onMouseEnter={() => setHovered(true)} onMouseLeave={() => setHovered(false)}
      onFocus={() => setHovered(true)} onBlur={() => setHovered(false)}
      onClick={(event) => { event.stopPropagation(); data.inspectLabel?.(); }}>
      <span className="signal-tag-direction">{side === 'out' ? '出' : '入'}</span>
      <span className="signal-tag-name">{data.signalLabel}</span>
      {invalid ? <span aria-hidden="true">⚠</span> : data.status === 'blocked' ? <span aria-hidden="true">?</span> : null}
    </button>
  );
  return (
    <>
    <g className={`audio-edge-path${invalid ? ' mismatch' : ''}`}
      data-history-write={feedback || undefined}
      data-connection-status={data?.status || 'pending'}>
      <title>{title}</title>
      {labelled && !data.showLabelWire && endpoints.map(({ side, x, y, slot }) => (
        <line key={side} className={`signal-lead signal-${side}${invalid ? ' invalid' : ''}`}
          x1={x} x2={x + offset(side, slot)} y1={y} y2={y} />
      ))}
      {(!labelled || data.showLabelWire) && <BaseEdge
        id={id}
        path={path}
        style={{ strokeWidth: selected ? 3 : 2.2, ...(feedback ? { strokeDasharray: '6 4' } : {}),
          ...(invalid ? { stroke: '#e03131' } : {}) }}
      />}
    </g>
    {labelled && <EdgeLabelRenderer>
      {endpoints.map(({ side, x, y, slot }) => endpointLabel(side, x, y, slot))}
    </EdgeLabelRenderer>}
    </>
  );
}
