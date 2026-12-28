import React, { useEffect, useId, useMemo, useRef, useState } from 'react';
import './ClockTree.css';
import { projectTaskClock } from './TaskClockProjection';
import { t as $t, useLocale } from './i18n';

const dispatchTypes = {
  port_fanout: '同出口扇出', multi_port: '多个驱动出口', mixed: '多个驱动出口且含同口扇出',
  legacy_fanout: '兼容续调扇出',
};
const dispatchType = (node) => Object.prototype.hasOwnProperty.call(dispatchTypes, node?.dispatch_style)
  ? $t(dispatchTypes[node.dispatch_style]) : null;
const clocks = { file: '文件', timer: '定时', device: '设备', hardware: '硬件', host: '宿主' };
const unattachedReasons = { isolated_root: '无驱动下游', binding_only: '只供数据或参数',
  no_driver_connection: '没有驱动连线', inactive_platform_alternative: '当前平台未启用',
  excluded_from_plan: '未进入当前编译计划', manual_task_entry: '已公开，尚未接入驱动根' };
const formatPath = (path, fallback) => path?.join(' › ') || fallback;
const integer = Number.isSafeInteger;
const pathKey = (path) => JSON.stringify(path || []);
const targetKey = (path, entry) => JSON.stringify([path, entry]);
const isReleasedTask = (node) => node.role === 'derived_task';

function clockReleaseRoots(timing) {
  if (Array.isArray(timing?.task_release_roots)) return timing.task_release_roots.map((item) => ({
    task: item.task, root: { node: item.node, source_path: item.source_path },
    sample_rate: item.sample_rate, tick_frames: item.frames,
  }));
  return (timing?.clock_trees || []).filter((tree) => tree.root);
}

export function clockReleaseTargets(timing, rootPath, routes) {
  if (timing?.clock_tree_capabilities?.instance_task_release !== true) return [];
  const roots = clockReleaseRoots(timing);
  if (roots.length !== 1) return [];
  const root = roots[0];
  if (pathKey(root.root.source_path) !== pathKey(rootPath)) return [];
  if (!rootPath?.length) return [];
  const bound = new Set((routes || []).map((route) => targetKey(route.to?.instance_path, route.to?.entry)));
  return (timing.task_release_targets || []).filter((target) => target.instance_path?.length && target.entry
    && target.task !== root.task && !bound.has(targetKey(target.instance_path, target.entry))
    && (!root.sample_rate || !target.sample_rate || root.sample_rate === target.sample_rate)
    && (!root.tick_frames || !target.frames || (target.frames >= root.tick_frames
      && target.frames % root.tick_frames === 0)));
}

export function makeClockRelease(routes, rootPath, target, everyText, phaseText) {
  const every = Number(everyText);
  const phase = Number(phaseText);
  if (!rootPath?.length || !target?.instance_path?.length || !target.entry
      || !/^\d+$/.test(everyText) || !/^\d+$/.test(phaseText)
      || !integer(every) || every < 1 || every > 192000 || !integer(phase) || phase >= every) return null;
  if (routes?.some((route) => targetKey(route.to?.instance_path, route.to?.entry)
      === targetKey(target.instance_path, target.entry))) return null;
  const ids = new Set((routes || []).map((route) => route.id));
  let index = 1;
  while (ids.has('release_' + index)) index += 1;
  return { id: 'release_' + index, from: { root_source_path: [...rootPath], branch_path: [] },
    cadence: { every, phase }, to: { instance_path: [...target.instance_path], entry: target.entry } };
}
const divides = (node) => node.role === 'divider' && node.divider?.every !== 1;
const selects = (node) => node.role === 'selector' && !/^1+$/.test(node.selector?.pattern || '');
// 新编译器给出明确的组件语义；老编译器只对专用分频和选拍组件使用这些角色。
const isTimingDistributor = (node) => node.timing_distribution ?? (node.role === 'divider' || node.role === 'selector');
const passthrough = (node) => (node.role === 'divider' && !divides(node)) || (node.role === 'selector' && !selects(node));

// 定位完整的编译实例路径：不能用共享定义或同名叶节点猜测具体的挂载位置。
export function resolveClockAddress(views, path, rootView = 'main') {
  if (!Array.isArray(path) || !path.length || path.some((part) => typeof part !== 'string' || !part)) return null;
  let viewKey = rootView;
  const trail = [{ viewKey }];
  for (const id of path.slice(0, -1)) {
    const child = views[viewKey]?.nodes.find((node) => node.id === id)?.data.component;
    if (!child?.startsWith('sub:') || !views[child]) return null;
    viewKey = child;
    trail.push({ viewKey, nodeId: id });
  }
  const leaf = path.at(-1);
  return views[viewKey]?.nodes.some((node) => node.id === leaf) ? { viewKey, trail, leaf } : null;
}

// 默认突出编译确认的分发源及节奏变化；展开后保留该驱动根可达的全部节点。
export function clockBranches(tree, focus, showOrdinary = false) {
  const all = new Map((tree?.nodes || []).map((node) => [node.id, node]));
  const root = all.get(tree?.root?.node);
  if (!root) return null;

  const outgoing = new Map([...all.keys()].map((id) => [id, []]));
  for (const node of all.values()) for (const edge of node.incoming || []) {
    if (outgoing.has(edge.node)) outgoing.get(edge.node).push({ ...edge, to: node.id });
  }
  for (const [id, edges] of outgoing) {
    const groups = new Map();
    for (const edge of edges) {
      const key = edge.from_port || '';
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(edge);
    }
    outgoing.set(id, [...groups.values()].flatMap((group) => group
      .sort((a, b) => (a.ordinal ?? 0) - (b.ordinal ?? 0))
      .map((edge) => ({ ...edge, siblingCount: group.length }))));
  }

  const reached = new Set();
  const visit = (id) => {
    if (reached.has(id)) return;
    reached.add(id);
    outgoing.get(id).forEach((edge) => visit(edge.to));
  };
  visit(root.id);
  const keep = new Set([root.id]);
  const protectedNodes = [...reached].filter((id) => {
    const node = all.get(id);
    return divides(node) || selects(node) || isTimingDistributor(node) || isReleasedTask(node);
  });
  protectedNodes.forEach((id) => keep.add(id));
  if (showOrdinary) reached.forEach((id) => keep.add(id));
  if (reached.has(focus) && !passthrough(all.get(focus))) keep.add(focus);

  const reachesGate = new Map();
  const gate = (id, seen = new Set()) => {
    if (reachesGate.has(id)) return reachesGate.get(id);
    if (seen.has(id)) return false;
    const node = all.get(id);
    const next = new Set([...seen, id]);
    const found = isReleasedTask(node) || isTimingDistributor(node) || divides(node) || selects(node) || outgoing.get(id).some((edge) => gate(edge.to, next));
    reachesGate.set(id, found);
    return found;
  };
  for (const id of reached) {
    if (outgoing.get(id).filter((edge) => gate(edge.to)).length > 1) keep.add(id);
  }

  // 根和节奏节点的每条实际分支都须有去向，即使之后没有分频；1:1 不作为节奏变化。
  const keepNext = (id, seen) => {
    if (seen.has(id)) return;
    const next = new Set([...seen, id]);
    if (keep.has(id) || !passthrough(all.get(id)) || outgoing.get(id).length !== 1) { keep.add(id); return; }
    outgoing.get(id).forEach((edge) => keepNext(edge.to, next));
  };
  // 原有根和节奏节点沿用可读出口；分发源的普通下游只在展开后出现。
  [root.id, ...protectedNodes.filter((id) => divides(all.get(id)) || selects(all.get(id)))]
    .forEach((id) => outgoing.get(id).forEach((edge) => keepNext(edge.to, new Set([id]))));

  const memo = new Map();
  const nextKept = (edge, seen) => {
    if (seen.has(edge.to)) return [];
    if (keep.has(edge.to)) return [{ to: edge.to, inlet: edge.to_port, skipped: 0 }];
    if (memo.has(edge.to)) return memo.get(edge.to);
    const next = new Set([...seen, edge.to]);
    const found = new Map();
    for (const continuation of outgoing.get(edge.to)) for (const result of nextKept(continuation, next)) {
      const key = JSON.stringify([result.to, result.inlet ?? null]);
      const old = found.get(key);
      const skipped = result.skipped + 1;
      found.set(key, { ...result, skipped: Math.min(skipped, old?.skipped ?? Infinity),
        joined: !!(old || result.joined) });
    }
    // 找不到下一个保留节点时停在现有可命名边界，不推断其后的关系。
    const steps = [...found.values()];
    memo.set(edge.to, steps);
    return steps;
  };

  const children = new Map();
  const incomingCount = new Map();
  for (const id of keep) {
    const ds = outgoing.get(id).flatMap((edge) => nextKept(edge, new Set([id])).map((result) => ({ ...result, edge })));
    children.set(id, ds);
    ds.forEach(({ to }) => incomingCount.set(to, (incomingCount.get(to) || 0) + 1));
  }
  const emitted = new Set();
  const form = (id, branch) => {
    if (emitted.has(id)) return { node: all.get(id), branch, reference: true, children: [] };
    emitted.add(id);
    return { node: all.get(id), branch, incomingCount: incomingCount.get(id), branchCount: outgoing.get(id).length,
      children: (children.get(id) || []).map((entry) => form(entry.to, entry)) };
  };
  return { root: form(root.id), folded: reached.size - emitted.size,
    dispatchers: [...emitted].filter((id) => isTimingDistributor(all.get(id)) && !isReleasedTask(all.get(id))).length };
}

const cadence = (tree) => [
  integer(tree.sample_rate) ? tree.sample_rate + ' Hz' : null,
  integer(tree.tick_frames) && tree.tick_frames > 0 ? tree.tick_frames + $t(' 帧/拍') : null,
  integer(tree.sample_rate) && integer(tree.tick_frames) && tree.sample_rate > 0 && tree.tick_frames > 0
    ? (1000 * tree.tick_frames / tree.sample_rate).toFixed(3).replace(/\.?0+$/, '') + $t(' ms/拍') : null,
].filter(Boolean).join(' · ');

export function clockNames(nodes) {
  const unique = [...new Map(nodes.map((node) => [node.id, node])).values()];
  const ending = (node, size) => formatPath(node.source_path?.slice(-size), node.id);
  return new Map(unique.map((node) => {
    let spans = Math.min(2, node.source_path?.length || 1);
    while (spans < (node.source_path?.length || 1)
        && unique.some((other) => other.id !== node.id && ending(node, spans) === ending(other, spans))) spans += 1;
    return [node.id, ending(node, spans)];
  }));
}

function NodeName({ name, path, onLocate, canLocate }) {
  const identity = formatPath(path, name);
  return canLocate(path) ? <button type="button" className="clock-node-link" title={$t('定位到原图并关闭此窗：') + identity}
    onClick={() => onLocate(path)}>{name}</button> : <span title={identity}>{name}</span>;
}

function BranchLabel({ branch, firstHopTarget }) {
  const { edge, inlet, skipped, joined } = branch;
  if (edge.kind === 'task_release') return <span className="clock-wire-label clock-release-wire"
    title={$t("宿主 Task 释放，不是音频连接或同步调用")}>{$t("Task 释放")}
    {integer(edge.every) && ' · ÷' + edge.every + $t(' · 相位 ') + edge.phase}</span>;
  const source = edge.source_path?.at(-1) || edge.node;
  const route = firstHopTarget
    ? (source + (edge.from_port ? '.' + edge.from_port : $t('（续调）'))
      + (skipped > 0 ? ' … → ' : ' → ') + firstHopTarget + (inlet ? '.' + inlet : ''))
    : [edge.from_port || $t('续调'), inlet && '→ ' + inlet].filter(Boolean).join(' ');
  const ordinal = edge.siblingCount > 1 && integer(edge.ordinal) ? $t('同出口派发 ') + edge.ordinal : null;
  const period = edge.kind === 'sync_continue' && integer(edge.every) && edge.every > 1
    ? '÷' + edge.every + (integer(edge.phase) ? $t(' · 相位 ') + edge.phase : '') : null;
  return <span className="clock-wire-label"
    title={[route, ordinal, period && $t('按收到的续调计数：') + period, skipped > 0 && $t('经过 ') + skipped + $t(' 个折叠节点'),
      joined && $t('存在多条中间路径')].filter(Boolean).join($t('；'))}>
    {route}{period && ' · ' + period}{!firstHopTarget && skipped > 0 && ' · …'}
  </span>;
}

export function taskEntryName(node, fallback) {
  const release = node.task_release;
  if (release?.target_instance_path?.length && release.entry) return [...release.target_instance_path, release.entry].join('.');
  return fallback || node.source_path?.join(' › ') || node.id;
}

export function patternCadence(pattern) {
  if (!/^[01]+$/.test(pattern || '')) return $t('选拍未知');
  const count = [...pattern].filter((bit) => bit === '1').length;
  if (!count) return $t('不放行');
  if (count === 1) return '÷' + pattern.length + $t(' · 相位 ') + pattern.indexOf('1');
  return $t('每 ') + pattern.length + $t(' 次放行 ') + count + $t(' 次');
}

function ClockNode({ item, tree, selected, canLocate, onLocate, name, viewMode, executionIndex, firstHop }) {
  const { node, branch, reference, incomingCount, branchCount, children } = item;
  const root = !branch;
  const primary = viewMode === 'clock';
  const released = isReleasedTask(node);
  const executionTree = primary ? executionIndex?.get(node.task || (root ? tree.task : null)) : null;
  const [showExecution, setShowExecution] = useState(() => Boolean(executionTree?.initiallyOpen));
  const executionId = useId();
  const dispatch = !primary && !reference && isTimingDistributor(node) && !released;
  const divider = !primary && !reference && (divides(node) || (dispatch && node.role === 'divider'));
  const selector = !primary && !reference && (selects(node) || (dispatch && node.role === 'selector'));
  const topology = !primary && !reference && dispatchType(node);
  const branchNames = clockNames(children.map((child) => child.node));
  return <li className={'clock-tree-node' + (root ? ' clock-root' : '')
    + (primary && released ? ' clock-released-task' : '')
    + (reference ? ' clock-reference' : '') + (dispatch ? ' clock-dispatch' : '') + (node.id === selected ? ' clock-focused' : '')}>
    <div className="clock-tree-row">
      <div className={'clock-card' + (divider || selector ? ' clock-gate' : '')}
        title={topology ? $t('编译确认：') + topology + $t('，') + branchCount + $t(' 条直接调用边') : undefined}>
        <div className="clock-card-line">
          {root && <span className="clock-badge">{primary ? $t('根') : $t('Task 内入口')}</span>}
          {primary && !reference && released && <span className="clock-badge clock-release-wire">{$t("Task 入口")}</span>}
          {branch && <BranchLabel branch={branch} firstHopTarget={firstHop ? node.source_path?.at(-1) || node.id : undefined} />}
          {reference && <span className="clock-inbound" title={$t("从本支路汇入已显示的同一实例，不是第二个节点")}>{$t("↪ 汇入")}</span>}
          <NodeName name={primary && released ? taskEntryName(node, name) : name || (node.source_path?.at(-1) || node.id)} path={node.source_path} canLocate={canLocate} onLocate={onLocate} />
          {dispatch && <span className="clock-dispatch-badge"
            title={$t("专用触发分发组件；按收到的触发分频或选拍")}>{$t("分发源")}</span>}
          {divider && <strong className="clock-ratio" title={$t("按此节点收到的输入触发计数，不是相对全图时钟")}>
            {node.divider ? '÷' + node.divider.every + $t(' · 相位 ') + node.divider.phase : $t('分频未知')}
          </strong>}
          {selector && <strong className="clock-ratio" title={$t('按收到的输入触发计数')
            + (node.selector?.pattern ? $t('；选拍模式 ') + node.selector.pattern : '')}>
            {patternCadence(node.selector?.pattern)}
          </strong>}
          {incomingCount > 1 && <small className="clock-inbound">{incomingCount} {$t("路汇入")}</small>}
          {executionTree && !reference && <button type="button" className="clock-execution-toggle"
            aria-expanded={showExecution} aria-controls={executionId} onClick={() => setShowExecution(!showExecution)}>
            {showExecution ? $t('收起执行树') : $t('展开执行树')}
          </button>}
        </div>
        {root && <small className="clock-root-info">
          {[primary ? null : tree.task, cadence(tree), tree.root_clock_hint && $t(clocks[tree.root_clock_hint] || tree.root_clock_hint),
            !primary && tree.clock_domain && $t('域 ') + tree.clock_domain,
            !primary && tree.trigger_group && $t('组 ') + tree.trigger_group].filter(Boolean).join(' · ')}
        </small>}
        {primary && !reference && released && node.task_release?.target_frames && <small className="clock-derived-info">
          {cadence({ sample_rate: node.task_release.sample_rate, tick_frames: node.task_release.target_frames })}
          {node.task_release.release && ' · ' + node.task_release.release + (executionTree?.modelOnly ? '' : ' · ' +
            (node.task_release.policy === 'direct' ? '直接调用' : '外部调度 ' + node.task_release.endpoint))}
        </small>}
      </div>
    </div>
    {executionTree && !reference && <div className="clock-inline-execution" id={executionId}
      role="region" aria-label={executionTree.task + $t(' 执行树')} hidden={!showExecution}>
      {showExecution && <TaskTree tree={executionTree} viewMode="execution" {...{ selected, canLocate, onLocate }} />}
    </div>}
    {children.length > 0 && <ul className="clock-children">
      {children.map((child, index) => <ClockNode key={index} name={branchNames.get(child.node.id)}
        {...{ item: child, tree, selected, canLocate, onLocate, viewMode, executionIndex }} />)}
    </ul>}
  </li>;
}

// 拖动窗口只改变外框，不为每个指针坐标重绘整棵时钟树。
const TaskTree = React.memo(function TaskTree({ tree, selected, viewMode, ...props }) {
  useLocale();
  const primary = viewMode === 'clock';
  const [showOrdinary, setShowOrdinary] = useState(false);
  const branchId = useId();
  const compact = useMemo(() => clockBranches(tree, selected), [tree, selected]);
  const expanded = useMemo(() => showOrdinary ? clockBranches(tree, selected, true) : null, [tree, selected, showOrdinary]);
  const model = expanded || compact;
  if (!model) return null;
  const branchNames = primary ? null : clockNames(model.root.children.map((child) => child.node));
  return <section className={'clock-tree-task' + (primary ? ' clock-primary-tree' : ' clock-execution-tree')}
    aria-label={primary ? tree.task + $t(' 时钟树') : undefined}>
    {primary && <small className="clock-task-count">{tree.nodes.length} {$t("个 Task")}</small>}
    {!primary && (compact.dispatchers > 0 || compact.folded > 0) && <div className="clock-expand-bar">
      {compact.dispatchers > 0 && <small>{compact.dispatchers} {$t("个分发源")}</small>}
      {compact.folded > 0 && <button type="button" aria-expanded={showOrdinary} aria-controls={branchId}
        onClick={() => setShowOrdinary(!showOrdinary)}>
        {showOrdinary ? $t('收起普通节点') : $t('展开普通节点（') + compact.folded + $t('）')}
      </button>}
    </div>}
    {primary ? <ul id={branchId} className="clock-forest" aria-label={tree.task + $t(' 驱动分支')}>
      <ClockNode item={model.root} tree={tree} selected={selected} viewMode={viewMode} {...props} />
    </ul> : model.root.children.length > 0
      ? <ul id={branchId} className="clock-forest clock-children clock-execution-branches" aria-label={tree.task + $t(' 执行分支')}>
        {model.root.children.map((child, index) => <ClockNode key={index} item={child} tree={tree}
          name={branchNames.get(child.node.id)}
          selected={selected} viewMode={viewMode} firstHop {...props} />)}
      </ul> : <small id={branchId} className="clock-fold-note">{$t("此 Task 没有下游同步调用。")}</small>}
  </section>;
});

const windowGutter = 10;
const viewportSize = () => ({ width: window.innerWidth, height: window.innerHeight });

export function clampClockWindow(bounds, viewport, fill = false, preserveSize = false) {
  const inset = Math.min(windowGutter, Math.floor(Math.min(viewport.width, viewport.height) / 8));
  const maxW = Math.max(1, viewport.width - 2 * inset);
  const maxH = Math.max(1, viewport.height - 2 * inset);
  if (fill) return { width: maxW, height: maxH, left: inset, top: inset };
  const width = Math.max(preserveSize ? 1 : Math.min(380, maxW), Math.min(bounds.width, maxW));
  const height = Math.max(preserveSize ? 1 : Math.min(240, maxH), Math.min(bounds.height, maxH));
  return { width, height, left: Math.max(inset, Math.min(bounds.left, viewport.width - inset - width)),
    top: Math.max(inset, Math.min(bounds.top, viewport.height - inset - height)) };
}

function useClockWindow(dialog) {
  const [viewport, setViewport] = useState(viewportSize);
  const [bounds, setBounds] = useState(null);
  const [maximized, setMaximized] = useState(false);
  const current = useRef(null);
  const [gesture, setGesture] = useState(null);
  useEffect(() => {
    const resize = () => setViewport(viewportSize());
    window.addEventListener('resize', resize);
    return () => window.removeEventListener('resize', resize);
  }, []);
  const style = maximized ? clampClockWindow(null, viewport, true)
    : bounds ? clampClockWindow(bounds, viewport, false, true) : undefined;

  function applyDelta(kind, rect, dx, dy) {
    const move = kind === 'move';
    setBounds(clampClockWindow({
      left: rect.left + (move ? dx : 0), top: rect.top + (move ? dy : 0),
      width: rect.width + (move ? 0 : dx), height: rect.height + (move ? 0 : dy),
    }, viewportSize(), false, move));
  }

  function stop(event) {
    if (current.current?.id !== event.pointerId) return;
    current.current = null;
    setGesture(null);
  }

  // 标题区和尺寸手柄共用同一套指针捕获、释放和视口边界。
  const controls = (kind) => ({
    onPointerDown(event) {
      if (event.button !== 0 || !event.isPrimary || maximized || current.current || !dialog.current) return;
      if (kind === 'move' && event.target.closest('button, a, input, select, textarea')) return;
      event.preventDefault();
      event.stopPropagation();
      const rect = dialog.current.getBoundingClientRect();
      current.current = { kind, id: event.pointerId, rect, x: event.clientX, y: event.clientY };
      event.currentTarget.setPointerCapture(event.pointerId);
      setGesture(kind);
    },
    onPointerMove(event) {
      const start = current.current;
      if (!start || start.kind !== kind || start.id !== event.pointerId || maximized) return;
      applyDelta(kind, start.rect, event.clientX - start.x, event.clientY - start.y);
    },
    onPointerUp(event) {
      if (current.current?.kind !== kind || current.current.id !== event.pointerId) return;
      event.stopPropagation();
      stop(event);
    },
    onPointerCancel: stop,
    onLostPointerCapture: stop,
    onKeyDown(event) {
      if (!dialog.current || maximized || event.target !== event.currentTarget) return;
      const deltas = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
      const delta = deltas[event.key];
      if (!delta) return;
      event.preventDefault();
      const step = event.shiftKey ? 48 : 16;
      applyDelta(kind, dialog.current.getBoundingClientRect(), delta[0] * step, delta[1] * step);
    },
  });

  return { style, maximized, gesture, toggle: () => setMaximized((value) => !value),
    grip: controls('resize'), titlebar: controls('move') };
}

function TaskReleaseEditor({ timing, routes, onAdd, onUndo, canUndo }) {
  const trees = clockReleaseRoots(timing);
  const [root, setRoot] = useState('');
  const [entry, setEntry] = useState('');
  const [every, setEvery] = useState('1');
  const [phase, setPhase] = useState('0');
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const request = useRef(null);
  useEffect(() => () => request.current?.abort(), []);
  const rootTree = trees.find((tree) => pathKey(tree.root.source_path) === root);
  const rootPath = rootTree?.root.source_path;
  const targets = clockReleaseTargets(timing, rootPath, routes);
  const target = targets.find((item) => targetKey(item.instance_path, item.entry) === entry);
  const ratio = target?.frames && rootTree?.tick_frames ? target.frames / rootTree.tick_frames : null;
  const route = ratio !== null && Number(every) !== ratio ? null : makeClockRelease(routes, rootPath, target, every, phase);
  const enabled = timing?.clock_tree_capabilities?.instance_task_release === true;
  const pickerRoots = trees.filter((tree) => clockReleaseTargets(timing, tree.root.source_path, routes).length > 0);
  const submitRelease = async (submit) => {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setSubmitting(true);
    setError('');
    try {
      if (await submit(controller.signal)) { setEditing(false); setEntry(''); }
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure.message);
    } finally {
      request.current = null;
      if (!controller.signal.aborted) setSubmitting(false);
    }
  };
  return <section className="clock-release-editor" aria-label={$t("Task 释放绑定")}>
    {enabled && onAdd && pickerRoots.length > 0 && <button type="button" aria-expanded={editing}
      disabled={submitting} onClick={() => { setError(''); setEditing(!editing); if (!pickerRoots.some((tree) => pathKey(tree.root.source_path) === root) && pickerRoots.length === 1) setRoot(pathKey(pickerRoots[0].root.source_path)); }}>
      {editing ? $t('取消接入') : $t('接入 Task 入口')}</button>}
    {!enabled && timing && onAdd && <small>{$t("当前后端不支持编辑 Task 释放绑定。")}</small>}
    {onUndo && canUndo && <button type="button" disabled={submitting}
      onClick={() => submitRelease(onUndo)}>{$t("撤销上次绑定")}</button>}
    {error && <small role="alert">{error}</small>}
    {editing && enabled && onAdd && <form onSubmit={(event) => {
      event.preventDefault();
      if (route) submitRelease((signal) => onAdd(route, signal));
    }}>
      <fieldset disabled={submitting}>
      <label>{$t("驱动根")}<select value={root} onChange={(event) => { setRoot(event.target.value); setEntry(''); }}>
        <option value="">{$t("请选择")}</option>
        {pickerRoots.map((tree) => <option
          key={tree.task} value={pathKey(tree.root.source_path)}>
          {formatPath(tree.root.source_path, tree.root.node)}</option>)}
      </select></label>
      <label>{$t("实例 Task 入口")}<select value={entry} onChange={(event) => {
        const key = event.target.value;
        setEntry(key);
        const frames = targets.find((item) => targetKey(item.instance_path, item.entry) === key)?.frames;
        if (frames && rootTree?.tick_frames) setEvery(String(frames / rootTree.tick_frames));
        setPhase('0');
      }} disabled={!targets.length}>
        <option value="">{targets.length ? $t('请选择') : $t('没有可接入入口')}</option>
        {targets.map((item) => <option key={targetKey(item.instance_path, item.entry)}
          value={targetKey(item.instance_path, item.entry)}>
          {formatPath(item.instance_path, item.node)} · {item.entry}</option>)}
      </select></label>
      <label>{$t("分频")}<input type="number" min="1" max="192000" step="1" value={every} onChange={(event) => setEvery(event.target.value)} /></label>
      <label>{$t("相位")}<input type="number" min="0" step="1" value={phase} onChange={(event) => setPhase(event.target.value)} /></label>
      <button type="submit" disabled={!route}>{submitting ? $t('验证中…') : $t('加入工程')}</button>
      </fieldset>
      {ratio !== null && Number(every) !== ratio && <small role="status">{$t("入口块长需要 ÷")}{ratio}{$t("。")}</small>}
      <small>{$t("只支持从驱动根接入；不改音频连线，执行方式由宿主决定。相位从 0 起且小于分频。")}</small>
    </form>}
  </section>;
}

const sourceAdapterKinds = new Set([
  'wav_delivery', 'mp3_delivery', 'device_capture', 'embed_callback', 'sport_tdm_event',
  'sweep_delivery', 'constant_delivery',
]);

export default function ClockTree({ modelTree, modelOnly, open = true, timing, selected, onLocate, canLocate, onClose,
  previewError, onRefresh, previewBlocked, draftPreview,
  releaseRoutes, onAddRelease, onUndoRelease, canUndoRelease, releaseSaveState, releaseSaveError, onSaveRelease }) {
  const dialog = useRef(null);
  const heading = useId();
  const frame = useClockWindow(dialog);
  const viewport = useRef(null);
  const scroll = useRef(null);
  useEffect(() => {
    const element = dialog.current;
    const surface = viewport.current;
    if (!open || !element) return;
    if (typeof element.showModal === 'function') element.showModal();
    else element.setAttribute('open', '');
    if (surface && scroll.current) {
      surface.scrollLeft = scroll.current.left;
      surface.scrollTop = scroll.current.top;
    }
    return () => {
      if (surface) scroll.current = { left: surface.scrollLeft, top: surface.scrollTop };
      if (typeof element.close === 'function') element.close();
      else element.removeAttribute('open');
    };
  }, [open]);
  const { primaryTrees, executionTrees, unattachedSources } = useMemo(() => projectTaskClock(timing), [timing]);
  const unattached = unattachedSources?.filter((source) => source.source_kind !== 'task_entry');
  const availableTaskEntries = unattachedSources?.filter((source) => source.source_kind === 'task_entry');
  const executionIndex = useMemo(() => new Map(executionTrees.map((tree) => [tree.task, {
    ...tree, modelOnly, initiallyOpen: modelOnly || (Boolean(modelTree) && executionTrees.length === 1),
  }])), [executionTrees, modelOnly, modelTree]);
  return <dialog ref={dialog}
    className={'clock-tree-dialog' + (frame.style ? ' clock-window-positioned' : '')
      + (frame.gesture ? ' clock-window-dragging' : '')}
    style={frame.style} aria-labelledby={heading} closedby="closerequest"
    onPointerDown={(event) => { if (event.target === event.currentTarget) event.stopPropagation(); }}
    onClick={(event) => {
      if (event.target === event.currentTarget) { event.preventDefault(); event.stopPropagation(); }
    }}
    onKeyDown={(event) => event.stopPropagation()}
    onCancel={(event) => { event.preventDefault(); onClose(); }}>
    <header className={'clock-window-titlebar' + (!frame.maximized ? ' clock-window-movable' : '')}
      tabIndex={frame.maximized ? undefined : 0}
      aria-label={frame.maximized ? undefined : $t('移动时钟树窗口')}
      title={frame.maximized ? undefined : $t('拖动标题栏移动窗口，或用方向键（Shift 加快）')}
      {...frame.titlebar}>
      <h2 id={heading}>{$t("时钟树")}</h2>
      <div className="clock-tree-actions">
        {releaseSaveState && onSaveRelease && <button type="button" onClick={onSaveRelease}>{$t("保存工程")}</button>}
        {!timing && previewError && onRefresh && <button type="button" onClick={onRefresh}>{$t("重试")}</button>}
        <button type="button" onClick={frame.toggle} aria-pressed={frame.maximized}>
          {frame.maximized ? $t('还原') : $t('最大化')}
        </button>
        <button type="button" onClick={onClose}>{$t("关闭")}</button>
      </div>
    </header>
    <div ref={viewport} className="clock-window-viewport" role="region" tabIndex={0} aria-label={$t("时钟树滚动画布")}>
      <div className="clock-window-content">
        {open && modelTree}
        {releaseSaveState && <small role="status">
          {releaseSaveState === 'saving' ? $t('时钟树已更新，正在保存工程…')
            : releaseSaveError ? $t('工程尚未保存：') + releaseSaveError : $t('时钟树已更新，工程尚未保存。')}
        </small>}
        {draftPreview && <small role="status">{$t("当前为未保存草稿的只读预览；不会保存工程。")}</small>}
        {timing?.task_release_routes?.some((route) => sourceAdapterKinds.has(route.source_release_contract?.kind)) &&
          <small className="clock-fold-note">{$t("此音频源的子 Task 由生成宿主适配器释放；本机默认运行不会自动派发。")}</small>}
        {!modelOnly && open && (onAddRelease || canUndoRelease) && <TaskReleaseEditor timing={timing} routes={releaseRoutes}
          onAdd={onAddRelease} onUndo={onUndoRelease} canUndo={canUndoRelease} />}
        {!timing ? (previewError ? <p role="alert">{$t("无法生成时钟树：")}{previewError}</p>
          : <p role="status">{previewBlocked || $t('正在读取时钟树…')}</p>)
          : !primaryTrees.length ? <p>{$t("当前编译计划没有已接入的驱动根。")}</p>
            : primaryTrees.map((tree) => <TaskTree key={tree.task} tree={tree} viewMode="clock"
              {...{ selected, onLocate, canLocate, executionIndex }} />)}
        {timing && !modelOnly && <aside className="clock-unattached" aria-label={$t("未接入时钟树的源")}>
          <h3>{$t("未接入时钟树的源")}</h3>
          {!Array.isArray(unattached) ? <p>{$t("当前后端未提供未接入源。")}</p> : unattached.length === 0 ? <p>{$t("无")}</p> :
            <ul>{unattached.map((source) => <li key={source.node}>
              <NodeName name={formatPath(source.source_path, source.node)} path={source.source_path} canLocate={canLocate} onLocate={onLocate} />
              {' · ' + (source.source_kind === 'host_audio_input' ? $t('宿主音频输入 · ') : '')
                + $t(unattachedReasons[source.reason] || '未进入当前编译计划')}
            </li>)}</ul>}
        </aside>}
        {availableTaskEntries?.length > 0 && <aside className="clock-unattached" aria-label={$t("未绑定的 Task 入口")}>
          <h3>{$t("未绑定的 Task 入口")}</h3>
          <ul>{availableTaskEntries.map((entry) => <li key={entry.node}>
            <NodeName name={taskEntryName({ ...entry, task_release: { target_instance_path: entry.instance_path, entry: entry.entry } })}
              path={entry.source_path} canLocate={canLocate} onLocate={onLocate} />
          </li>)}</ul>
        </aside>}
        {timing && !modelOnly && primaryTrees.length > 0 && <small className="clock-fold-note">{$t("枝条表示 Task 释放，不是组件调用或实测硬件同步。")}</small>}
      </div>
    </div>
    <footer className="clock-window-footer">
      {!frame.maximized && <button type="button" className="clock-window-grip" aria-label={$t("调整窗口大小")}
        title={$t("拖动右下角调整窗口大小，或用方向键（Shift 加快）")} {...frame.grip} />}
    </footer>
  </dialog>;
}
