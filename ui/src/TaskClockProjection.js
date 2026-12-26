// Compiler schedule relationships are distinct from component calls and data wiring.
const list = (value) => Array.isArray(value) ? value : [];
const relation = (edge) => edge.kind === 'task_release' || edge.kind === 'task_activation';

export function projectTaskClock(timing) {
  if (timing?.flow_mode && timing.flow_mode !== 'task_sequence') {
    return { primaryTrees: [], executionTrees: [], unattachedSources: list(timing.unattached_sources) };
  }
  const legacy = list(timing?.clock_trees);
  const staticNodes = new Map(list(timing?.nodes).map((node) => [node.id, node]));
  const treeNodes = new Map(legacy.flatMap((tree) => list(tree.nodes).map((node) => [node.id, node])));
  const rootMetadata = new Map(legacy.filter((tree) => tree.root?.node).map((tree) => [tree.root.node, tree]));
  const releases = Array.isArray(timing?.task_release_routes) ? timing.task_release_routes
    : [...treeNodes.values()].filter((node) => node.role === 'derived_task' && node.task_release)
      .map((node) => node.task_release);
  const targets = list(timing?.task_release_targets);
  const fallbackTasks = legacy.filter((tree) => tree.root?.node).map((tree) => ({ ...tree, id: tree.task, source: tree.root }));
  if (!Array.isArray(timing?.tasks)) for (const release of releases) {
    if (release.target_task && release.target_node && !fallbackTasks.some((task) => task.id === release.target_task)) {
      fallbackTasks.push({ id: release.target_task, source: { node: release.target_node, source_path: release.target_path },
        sample_rate: release.sample_rate, tick_frames: release.target_frames,
        activation: { kind: 'task_release', route_id: release.id } });
    }
  }
  const tasks = (Array.isArray(timing?.tasks) ? timing.tasks : fallbackTasks)
    .filter((task) => task.id && task.source?.node);
  const byTask = new Map(tasks.map((task) => [task.id, task]));
  const publicNodes = new Set(targets.map((target) => target.node));
  const modelRoutes = list(timing?.model_releases).map(r => {
    const target = byTask.get(r.target_task);
    const step = r.steps?.length === 1 ? r.steps[0] : null;
    return { ...r, id: r.instance + ':' + r.release, source_node: byTask.get(r.source_task)?.source.node,
      target_node: r.root, target_instance_path: [r.instance], entry: r.target,
      target_frames: r.frames, sample_rate: target?.sample_rate, every: step?.every, phase: step?.phase };
  });
  const validReleases = [...releases, ...modelRoutes].filter((release) => release.source_task !== release.target_task
    && byTask.get(release.source_task)?.source.node === release.source_node
    && byTask.get(release.target_task)?.source.node === release.target_node);
  const releasedNodes = new Set(validReleases.map((release) => release.target_node));
  const detachedClockNodes = new Set(list(timing?.unattached_sources)
    .filter((source) => source.reason === 'isolated_root').map((source) => source.node));
  const eligibleRoots = list(timing?.task_release_roots);
  const external = tasks.filter((task) => !task.activation && !publicNodes.has(task.source.node)
    && !releasedNodes.has(task.source.node)
    && (!detachedClockNodes.has(task.source.node)
      || validReleases.some((release) => release.source_node === task.source.node)
      || (targets.length && eligibleRoots.length === 1 && eligibleRoots[0].node === task.source.node)));

  const treeFor = (task, nodes) => ({
    task: task.id, name: task.name, root: task.source, basis: 'task_source', nodes,
    sample_rate: task.sample_rate, tick_frames: task.tick_frames ?? task.block_size,
    clock_domain: task.clock_domain, trigger_group: task.trigger_group,
    root_clock_hint: rootMetadata.get(task.source.node)?.root_clock_hint,
  });
  const sourceNode = (task, incoming = [], release) => ({
    id: task.source.node, source_path: task.source.source_path, task: task.id,
    role: release ? 'derived_task' : 'root', incoming, timing_distribution: Boolean(release),
    ...(release ? { task_release: release } : {}),
  });

  const primaryTrees = external.map((task) => {
    const nodes = [sourceNode(task)];
    const seen = new Set([task.source.node]);
    // Attach only verified Task routes. Never promote an ordinary divider into a Task.
    for (const parent of nodes) for (const release of validReleases) {
      if (release.source_node !== parent.id || seen.has(release.target_node)) continue;
      seen.add(release.target_node);
      nodes.push(sourceNode(byTask.get(release.target_task), [{
        node: parent.id, source_path: parent.source_path, from_port: null, to_port: release.entry,
        kind: 'task_release', route_id: release.id, every: release.every, phase: release.phase,
      }], release));
    }
    return treeFor(task, nodes);
  });

  // The old timing payload merges released components into the master's component DAG.
  // Prefer authoritative membership; only use local DFS for old payloads missing it.
  const incoming = new Map([...treeNodes].map(([id, node]) => [id, list(node.incoming).filter((edge) => !relation(edge))]));
  const typedIncoming = new Map();
  for (const node of staticNodes.values()) for (const edge of list(node.dispatch)) {
    if (!typedIncoming.has(edge.to_node)) typedIncoming.set(edge.to_node, []);
    typedIncoming.get(edge.to_node).push({ node: node.id, source_path: node.source_path,
      from_port: edge.from_port, to_port: edge.to_port,
      kind: edge.from_port == null ? 'sync_continue' : 'sync_emit', ordinal: edge.ordinal,
      ...(edge.every === undefined ? {} : { every: edge.every, phase: edge.phase }) });
  }
  for (const [id, edges] of typedIncoming) if (!incoming.has(id)) incoming.set(id, edges);
  const outgoing = new Map();
  for (const [id, edges] of incoming) for (const edge of edges) {
    if (!outgoing.has(edge.node)) outgoing.set(edge.node, []);
    outgoing.get(edge.node).push(id);
  }
  const allTaskRoots = new Set(tasks.map((task) => task.source.node));
  const legacyOwners = new Map();
  for (const task of tasks) {
    const next = [task.source.node];
    const visited = new Set(next);
    for (const id of next) for (const child of outgoing.get(id) || []) {
      if (visited.has(child) || allTaskRoots.has(child)) continue;
      const ownership = staticNodes.get(child)?.task;
      if (ownership && ownership !== task.id) continue;
      visited.add(child);
      next.push(child);
      if (!ownership) {
        if (!legacyOwners.has(child)) legacyOwners.set(child, new Set());
        legacyOwners.get(child).add(task.id);
      }
    }
  }
  const executionTrees = tasks.map((task) => {
    const root = task.source.node;
    const members = new Set([root]);
    for (const node of staticNodes.values()) if (node.task === task.id) members.add(node.id);
    for (const [node, possible] of legacyOwners) if (possible.size === 1 && possible.has(task.id)) members.add(node);
    const nodes = [...members].map((id) => {
      const compiled = treeNodes.get(id);
      const role = id === root ? 'root'
        : compiled?.role === 'divider' || compiled?.role === 'selector' ? compiled.role : 'member';
      const metadata = { ...compiled };
      delete metadata.task_release;
      return { ...metadata, id, source_path: compiled?.source_path ?? staticNodes.get(id)?.source_path
          ?? (id === root ? task.source.source_path : undefined),
        task: task.id, role,
        timing_distribution: role === 'divider' || role === 'selector',
        incoming: id === root ? [] : list(incoming.get(id)).filter((edge) => members.has(edge.node)) };
    });
    return treeFor(task, nodes);
  });

  const shownNodes = new Set(primaryTrees.flatMap((tree) => tree.nodes.map((node) => node.id)));
  const unattachedSources = list(timing?.unattached_sources).filter((source) => !shownNodes.has(source.node));
  const detached = new Set(unattachedSources.map((item) => item.node));
  for (const target of targets) if (target.node && !detached.has(target.node) && !shownNodes.has(target.node)) {
    detached.add(target.node);
    unattachedSources.push({ ...target, reason: 'manual_task_entry', source_kind: 'task_entry' });
  }
  return { primaryTrees, executionTrees, unattachedSources };
}
