import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { NodeToolbar, Position, useReactFlow, useViewport } from 'reactflow';
import { eventNames, sourceBindings, sourcePick, stopPhase } from './audioDebugModel';
import { compositeStops } from './debugCompositeBoundary';
import { activeTraceEdge } from './debugExecutionTrace';
import { t as $t, useLocale } from './i18n';

// 编辑器保留 React Flow 原图。标记只出现在它的显示层，不能写入 views / 工程。
// A temporary debugger focus is not a persisted visibility preference.
export function debugPortFocus(active, nodeId) {
  if (!active || nodeId == null) return [];
  return [...new Set([
    active.portFocus?.node === nodeId ? active.portFocus.port : null,
    active.delivery?.node === nodeId ? active.delivery.inlet : null,
    active.delivery?.pub?.node === nodeId ? active.delivery.pub.port : null,
    active.breakpoint?.node === nodeId ? active.breakpoint.port : null,
  ].filter(Boolean))];
}

export function useDebugCanvas({ debug, setDebug, current, activeView, path, activateView, ready, canEdit, externalChange }) {
  const { fitView, getNode, getZoom, setCenter } = useReactFlow();
  const [frame, setFrame] = useState(null);
  const [move, setMove] = useState(null);
  const quick = useRef(null);
  const prefix = activeView === 'main' ? [] : path?.slice(1).map((p) => p.nodeId) || null;
  // 只移动 React Flow 显示层。按实例链分隔同一复合定义的多个挂载，不改 views，
  // 不经过普通拖动的自动保存、撤销和脏标记。退出工作台时丢弃所有临时位置。
  const [positions, setPositions] = useState(() => new Map());
  const layer = JSON.stringify([activeView, prefix]);
  const overlay = positions.get(layer);
  const moveNodes = (changes) => {
    const moves = changes.filter((c) => c.type === 'position'
      && Number.isFinite(c.position?.x) && Number.isFinite(c.position?.y));
    if (!moves.length) return;
    setPositions((prev) => {
      const next = new Map(prev.get(layer));
      moves.forEach(({ id, position }) => next.set(id, { x: position.x, y: position.y }));
      return new Map(prev).set(layer, next);
    });
  };
  const preview = (node) => {
    const position = overlay?.get(node.id);
    return position ? { ...node, position } : node;
  };
  const location = useRef(null);
  location.current = { activeView, prefix };
  const changed = !!debug && (externalChange || current !== debug.project);
  const active = debug && !changed && canEdit && frame?.revision === debug.revision ? frame : null;
  const locate = useCallback((address) => {
    const here = location.current;
    if (address && (address.viewKey !== here.activeView
        || JSON.stringify(address.path.slice(0, -1)) !== JSON.stringify(here.prefix))) {
      activateView(address.viewKey, address.trail);
    }
    setMove({ address });
  }, [activateView]);

  const open = !!debug;
  useEffect(() => {
    if (open) setMove({ address: null });
    else { setFrame(null); setMove(null); setPositions(new Map()); }
  }, [open]);

  // 页面挂载、跨层切换及 React Flow 测量是异步的。只消费一次定位请求，不在轮询时抢回视野。
  useEffect(() => {
    if (!open || !move || !ready || (move.address && (!active || move.address.viewKey !== activeView))) return;
    let id;
    const center = () => {
      if (!move.address) fitView({ padding: 0.14 });
      else {
        const node = getNode(move.address.leaf);
        if (!node?.width || !node.height) return;
        setCenter(node.position.x + node.width / 2, node.position.y + node.height / 2,
          { zoom: Math.max(0.82, Math.min(1.35, getZoom())) });
      }
      setMove(null);
    };
    id = requestAnimationFrame(() => { id = requestAnimationFrame(center); });
    return () => cancelAnimationFrame(id);
  }, [open, ready, move, activeView, active, fitView, getNode, getZoom, setCenter]);

  const pick = (node) => {
    if (!debug || !canEdit || changed) return;
    const choice = sourcePick(prefix, node);
    setDebug({ ...debug, pick: choice && { ...choice, stopKey: active?.stopKey } });
  };
  const decorateEdge = (edge) => {
    if (!['audio', 'drive'].includes(edge.type) || !prefix || !active) return edge;
    const at = (id) => active.bindings.byPath.get(JSON.stringify([...prefix, id]))?.id;
    const source = at(edge.source);
    // The sequence widget replaces the rendered handle with an edge ID.
    const sourcePort = edge.data?.logicalSourceHandle || edge.sourceHandle;
    const output = active.output && active.output.node === source && active.output.port === sourcePort;
    const matched = (e) => e?.pub && e.pub.node === source && e.pub.port === sourcePort
      && e.node === at(edge.target) && e.inlet === edge.targetHandle;
    const observed = matched(active.delivery);
    const highlight = observed ? (active.delivery.returning ? 'dbg-return-edge' : 'dbg-live-edge')
      : edge.type === 'audio' && output ? 'dbg-output-edge' : '';
    if (!highlight) return edge;
    return { ...edge, data: { ...edge.data, showLabelWire: true,
      ...(observed && edge.type === 'drive' ? { display: 'wires' } : {}) },
      className: [edge.className, highlight].filter(Boolean).join(' ') };
  };
  const decorate = (node, enterNode) => {
    if (!active || !prefix) return { node };
    const inside = (address) => address && prefix.every((id, i) => id === address.path[i])
      && address.path[prefix.length] === node.id;
    const mapped = active.bindings.byPath.get(JSON.stringify([...prefix, node.id]));
    const stop = inside(active.stop);
    const selected = inside(active.selected);
    const point = inside(active.point);
    const reveal = stop && active.stop?.compositeBoundary && !active.disabled ? active.reveal : null;
    const enter = node.data.component?.startsWith('sub:') && debug.views[node.data.component]
      ? reveal || (() => enterNode(null, node)) : null;
    if (!mapped && !enter && !stop && !selected && !point) return { node };
    const classes = [node.className, stop && 'dbg-stop-node', selected && 'dbg-selected-node',
      point && 'dbg-break-node'].filter(Boolean).join(' ');
    const marker = (mapped || enter || stop || point) ? { stop, point, enter, phase: active.phase, nested: !mapped,
      configurable: active.configurable,
      breakpoint: point ? active.breakpoint : null, disabled: active.disabled,
      toggle: mapped && (() => quick.current?.(mapped.id)) } : null;
    const zIndex = stop ? 11000 : selected ? 10000 : point ? 9000 : node.zIndex;
    const debugVisiblePorts = debugPortFocus(active, mapped?.id);
    return { node: { ...node, zIndex, className: classes, data: { ...node.data, debugVisiblePorts } }, marker };
  };
  return { decorate, decorateEdge, preview, moveNodes, pick, prefix, graph: debug && {
    ...debug, changed, locate, quick, publish: setFrame,
  } };
}

export function DebugMarker({ id, marker }) {
  useLocale();
  const { zoom } = useViewport();
  if (!marker) return null;
  const { stop, point, enter, nested, toggle, disabled, breakpoint, configurable } = marker;
  const scale = stop ? 1 : zoom;
  const entry = !!point && breakpoint?.kind === 'ENTER';
  const armed = configurable ? !!point : entry;
  const title = (armed ? $t('清除断点') : configurable ? $t('设置断点') : $t('设置入口断点')) + $t('：') + id;
  const other = !entry && point && breakpoint;
  const kind = other && (other.phases || [other.kind]).map((phase) => $t(eventNames[phase] || phase)).join($t('／'));
  return <NodeToolbar nodeId={id} isVisible position={Position.Top} align="start" offset={12 * scale}
    className="dbg-node-overlay">
    <div style={{ transform: `scale(${scale})` }} className={`dbg-node-marker nodrag nopan${stop ? ' dbg-node-marker-stop' : ''}`}
      role="group" aria-label={$t("{0} 的调试栏", [id])} onClick={(e) => e.stopPropagation()}>
      {enter && <button className="nodrag nopan dbg-enter" type="button" aria-label={$t('进入复合组件：') + id}
        title={$t('进入复合组件：') + id} onDoubleClick={(e) => e.stopPropagation()}
        onClick={(e) => { e.stopPropagation(); enter(); }}>↳</button>}
      {toggle && <button type="button" className="nodrag nopan dbg-breakpoint" aria-label={title}
        title={other ? title + ' · ' + kind : title} aria-pressed={armed} disabled={disabled}
        onPointerDown={(e) => e.stopPropagation()} onMouseDown={(e) => e.stopPropagation()}
        onKeyDown={(e) => e.stopPropagation()} onDoubleClick={(e) => e.stopPropagation()}
        onClick={(e) => { e.stopPropagation(); toggle(); }}>
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <circle cx="12" cy="12" r="9" stroke="currentColor" strokeWidth="2.5" fill={armed ? 'currentColor' : 'white'} />
        </svg>
      </button>}
      {nested && point && <span className="dbg-armed">{$t("内有断点")}</span>}
      {!nested && other && <span className="dbg-armed">{kind}{$t("断点")}{other.port && ':' + other.port}</span>}
      {stop && <span className="dbg-stop-label">{(nested ? $t('内部 · ') : '') + marker.phase}</span>}
    </div>
  </NodeToolbar>;
}

// Stable empty identity: publishing a frame updates the parent editor. A fresh
// array here would change reveal on every render and publish recursively.
const NO_COMPOSITE_STOPS = Object.freeze([]);

export function useDebugTrace(graph, s, disabled, stale, follow = true) {
  const linked = !!graph?.revision && !graph.changed && !stale && graph.revision === s.project_revision
    && graph.component?.node === s.component_node;
  const views = graph?.views;
  const bindings = useMemo(() => linked && sourceBindings(views, s.nodes), [linked, views, s.nodes]);
  const running = s.state !== 'STOPPED';
  const pause = s.state === 'PAUSED' && s.paused && !s.draining ? s.current : null;
  const portType = pause?.kind === 'PUBLISH'
    ? s.nodes?.find((node) => node.id === pause.node)?.signatures?.[pause.port]?.type : undefined;
  const find = (event) => running && bindings ? bindings.byId.get(event?.node) : undefined;
  const atom = find(pause);
  const key = atom && JSON.stringify([s.session_id, s.run_id, s.pause_id, pause.seq, atom.path]);
  const prior = useRef(null);
  const [cursor, setCursor] = useState(null);
  const stops = !key ? NO_COMPOSITE_STOPS : cursor?.key === key ? cursor.stops
    : compositeStops(s, pause, atom, prior.current, s.events || [], bindings.byId);
  const index = cursor?.key === key ? cursor?.index : 0;
  const boundary = follow && key ? stops[index] : null;
  const stop = boundary || atom;
  const stopKey = stop && JSON.stringify([key, stop.path]);
  const phase = boundary ? $t('子模块入口') : stale ? '' : stopPhase(pause, s.reason, portType);
  useLayoutEffect(() => {
    if (!key) return;
    if (cursor?.key !== key) {
      setCursor({ key, stops, index: 0 });
      prior.current = { session: s.session_id, run: s.run_id, tick: pause.tick,
        seq: pause.seq, call: pause.call_id, leaf: atom };
    }
  }, [key, cursor?.key, stops, s.session_id, s.run_id, pause, atom]);
  const reveal = useCallback(() => {
    if (!boundary || disabled) return false;
    setCursor({ key, stops, index: index + 1 });
    return true;
  }, [boundary, disabled, key, stops, index]);
  // 拍首、拍末没有节点可跟随；到下一个节点停点时再取消手动查看。
  const pick = !stopKey || graph?.pick?.stopKey === stopKey ? graph?.pick : undefined;
  const selected = pick && bindings ? bindings.byPath.get(JSON.stringify(pick.path)) : undefined;
  const point = find(s.breakpoint);
  const publish = graph?.publish;
  const locate = graph?.locate;
  const configurable = s.capabilities?.stop_phases === true;
  const last = useRef('');
  useLayoutEffect(() => {
    if (!publish) return;
    const delivery = boundary ? null : activeTraceEdge(s.events || [], pause);
    const output = !boundary && portType === 'audio' && pause.valid_frames > 0 ? pause : null;
    publish(bindings && running ? { revision: s.project_revision, bindings, stop, stopKey, selected, point, disabled,
      phase, breakpoint: s.breakpoint, delivery, output,
      portFocus: !boundary && pause?.kind === 'PUBLISH' ? pause : null, configurable, reveal } : null);
  }, [publish, bindings, running, s.project_revision, stop, stopKey, selected, point, disabled, pause, s.events, s.breakpoint, phase, portType, configurable, boundary, reveal]);
  useLayoutEffect(() => () => publish?.(null), [publish]);
  useEffect(() => {
    if (follow && stop && stopKey !== last.current) locate?.(stop);
    last.current = follow && stop ? stopKey : '';
  }, [locate, stopKey, stop, follow]);
  return { linked, focus: pick ? selected : boundary ? undefined : atom,
    stop, pick, phase, bindings, boundary, pendingAtom: boundary ? atom : null, reveal };
}
