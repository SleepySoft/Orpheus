import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useReactFlow } from 'reactflow';
import { eventNames, parentPublication, sourceBindings, sourcePick } from './audioDebugModel';

// 编辑器保留 React Flow 原图。标记只出现在它的显示层，不能写入 views / 工程。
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

  const pick = (node, edge) => {
    if (debug && canEdit && !changed) setDebug({ ...debug, pick: sourcePick(prefix, node, edge) });
  };
  const decorateEdge = (edge) => {
    if (edge.type !== 'audio' || !prefix || !active) return edge;
    const at = (id) => active.bindings.byPath.get(JSON.stringify([...prefix, id]))?.id;
    const matched = (e) => e?.pub && e.pub.node === at(edge.source) && e.pub.port === edge.sourceHandle
      && e.node === at(edge.target) && e.inlet === edge.targetHandle;
    const highlight = matched(active.previous) ? 'dbg-history-edge' : matched(active.delivery) ? 'dbg-live-edge' : '';
    const data = { ...edge.data, inspectLabel: () => { pick(null, edge); edge.data?.inspectLabel?.(); } };
    if (highlight) data.showLabelWire = true;
    return { ...edge, data, className: [edge.className, highlight].filter(Boolean).join(' ') };
  };
  const decorate = (node, enterNode) => {
    if (!active || !prefix) return node;
    const inside = (address) => address && prefix.every((id, i) => id === address.path[i])
      && address.path[prefix.length] === node.id;
    const mapped = active.bindings.byPath.get(JSON.stringify([...prefix, node.id]));
    const stop = inside(active.stop);
    const history = inside(active.history);
    const point = inside(active.point);
    const watch = inside(active.watch);
    const enter = node.data.component?.startsWith('sub:') && debug.views[node.data.component]
      ? () => enterNode(null, node) : null;
    if (!mapped && !enter && !stop && !history && !point && !watch) return node;
    const classes = [node.className, stop && 'dbg-stop-node', history && 'dbg-history-node',
      point && 'dbg-break-node', watch && 'dbg-watch-node'].filter(Boolean).join(' ');
    const marker = { stop, history, point, watch, enter, phase: active.phase, nested: !mapped,
      breakpoint: point ? active.breakpoint : null, disabled: active.disabled,
      toggle: mapped && (() => quick.current?.(mapped.id)) };
    const zIndex = history ? 12000 : stop ? 11000 : point ? 9000 : node.zIndex;
    return { ...node, zIndex, className: classes, data: { ...node.data, debugMarker: marker } };
  };
  return { decorate, decorateEdge, preview, moveNodes, pick, prefix, graph: debug && {
    moved: !!positions.size, resetPositions: () => setPositions(new Map()),
    ...debug, changed, locate, quick, publish: setFrame, pathKnown: !!prefix,
  } };
}

export function DebugMarker({ id, marker }) {
  if (!marker) return null;
  const { stop, history, point, watch, enter, nested, toggle, disabled, breakpoint } = marker;
  const entry = !!point && breakpoint?.kind === 'ENTER';
  const title = (entry ? '清除断点' : '设置入口断点') + '：' + id;
  const other = !entry && point && breakpoint;
  const kind = other && (eventNames[other.kind] || other.kind);
  return <div className="dbg-node-marker">
    {enter && <button className="nodrag nopan dbg-enter" type="button" aria-label={'进入复合组件：' + id}
      title={'进入复合组件：' + id} onDoubleClick={(e) => e.stopPropagation()}
      onClick={(e) => { e.stopPropagation(); enter(); }}>↳</button>}
    {toggle && <button type="button" className="nodrag nopan dbg-breakpoint" aria-label={title}
      title={other ? title + '（替换' + kind + '断点）' : title} aria-pressed={entry} disabled={disabled}
      onPointerDown={(e) => e.stopPropagation()} onMouseDown={(e) => e.stopPropagation()}
      onKeyDown={(e) => e.stopPropagation()} onDoubleClick={(e) => e.stopPropagation()}
      onClick={(e) => { e.stopPropagation(); toggle(); }}>
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <circle cx="12" cy="12" r="9" stroke="currentColor" strokeWidth="2.5" fill={entry ? 'currentColor' : 'white'} />
      </svg>
    </button>}
    {nested && point && <span className="dbg-armed">内有断点</span>}
    {!nested && other && <span className="dbg-armed">{kind}断点{other.port && ':' + other.port}</span>}
    {stop && <span className="dbg-stop-label">{nested ? '内部停点' : '▶ 停点 · ' + (eventNames[marker.phase] || '当前')}</span>}
    {history && <span className="dbg-history-label">{nested ? '内部历史' : '历史'}</span>}
    {watch && <span className="dbg-watch-label">{nested ? '内部观察' : '观察'}</span>}
  </div>;
}

// 历史查看与执行点独立。只发布已验证、已确认的地址，不能从普通选择推测暂停位置。
export function useDebugTrace(graph, s, selected, disabled, stale) {
  const [follow, setFollow] = useState(true);
  const linked = !!graph?.revision && !graph.changed && !stale && graph.revision === s.project_revision;
  const views = graph?.views;
  const bindings = useMemo(() => linked && sourceBindings(views, s.nodes), [linked, views, s.nodes]);
  const running = s.state !== 'STOPPED';
  const pause = s.state === 'PAUSED' && s.paused && !s.draining ? s.current : null;
  const find = (event) => running && bindings && bindings.byId.get(event?.node);
  const stop = find(pause);
  const history = find(selected);
  const point = find(s.breakpoint);
  const watch = find(s.watch);
  const here = selected ? history : stop;
  const publish = graph?.publish;
  const locate = graph?.locate;
  const last = useRef('');
  useLayoutEffect(() => {
    if (!publish) return;
    const from = (e) => e && { node: e.node, inlet: e.inspection?.driver?.port, pub: parentPublication(s.events, e) };
    publish(bindings && running ? { revision: s.project_revision, bindings, stop, history, point, watch, disabled,
      phase: pause?.kind, breakpoint: s.breakpoint, delivery: from(pause), previous: from(selected) } : null);
  }, [publish, bindings, running, s.project_revision, stop, history, point, watch, disabled, pause, selected, s.events, s.breakpoint]);
  useLayoutEffect(() => () => publish?.(null), [publish]);
  useEffect(() => {
    const key = here && JSON.stringify([s.run_id, s.pause_id, selected?.seq, here.id]);
    if (key && follow && key !== last.current) locate(here);
    last.current = follow ? key : '';
  }, [follow, locate, s.run_id, s.pause_id, selected, here]);
  const target = graph?.pick && { node: bindings && bindings.byPath.get(JSON.stringify(graph.pick.path))?.id,
    receiver: bindings && bindings.byPath.get(JSON.stringify(graph.pick.receiver))?.id,
    port: graph.pick.port, pick: graph.pick };
  return { linked, target, follow, setFollow, here, locate, unmapped: !here && !!(selected || pause)?.node };
}
