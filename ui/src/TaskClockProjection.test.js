import { projectTaskClock } from './TaskClockProjection';

const endpoint = (node, source_path = [node]) => ({ node, source_path });
const task = (id, node, fields = {}) => ({ id, source: endpoint(node), sample_rate: 48000, tick_frames: 32, ...fields });
const emit = (node, kind = 'sync_emit') => ({ node, kind, from_port: 'out', to_port: 'in', ordinal: 1 });
const release = { id: 'route', source_task: 'main', source_node: 'clock', source_path: ['clock'],
  target_task: 'slow', target_node: 'slow__clock', target_path: ['slow', 'clock'], target_instance_path: ['slow'],
  entry: 'analysis', every: 64, phase: 14, sample_rate: 48000, target_frames: 2048 };
const input = {
  flow_mode: 'task_sequence',
  tasks: [
    task('main', 'clock'),
    task('slow', 'slow__clock', { source: endpoint('slow__clock', ['slow', 'clock']), tick_frames: 2048,
      activation: { kind: 'task_release', route_id: 'route' } }),
    task('independent', 'second'),
    task('unwired', 'spare'),
    task('manual', 'manual__clock', { activation: { kind: 'manual_task_entry' } }),
  ],
  clock_trees: [
    { task: 'main', root: endpoint('clock'), root_clock_hint: 'timer', nodes: [
      { id: 'clock', role: 'root' },
      { id: 'subdivide', role: 'divider', divider: { every: 8, phase: 7 }, incoming: [emit('clock')] },
      { id: 'slow__clock', role: 'derived_task', task_release: release, incoming: [emit('clock', 'task_release')] },
      { id: 'estimate', role: 'member', incoming: [emit('slow__clock'), emit('subdivide')] },
    ] },
    { task: 'independent', root: endpoint('second'), nodes: [{ id: 'second', role: 'root' },
      { id: 'ordinary', role: 'member', incoming: [emit('second')] }] },
  ],
  nodes: [
    { id: 'clock', task: 'main' }, { id: 'subdivide', task: 'main' }, { id: 'slow__clock', task: 'slow' },
    { id: 'estimate', task: 'slow' }, { id: 'second', task: 'independent' },
    { id: 'ordinary', task: 'independent' }, { id: 'spare', task: 'unwired' },
  ],
  task_release_routes: [release],
  task_release_targets: [{ node: 'slow__clock', task: 'slow', instance_path: ['slow'], entry: 'analysis' },
    { node: 'manual__clock', task: 'manual', instance_path: ['manual'], entry: 'entry', source_path: ['manual', 'clock'] }],
  unattached_sources: [{ node: 'spare', reason: 'isolated_root' }, { node: 'alternate', reason: 'inactive_platform_alternative' }],
};

test('only real connected Task entries are shown as clock roots and releases as branches', () => {
  const result = projectTaskClock(input);
  expect(result.primaryTrees.map((tree) => tree.task)).toEqual(['main', 'independent']);
  expect(result.primaryTrees[0].nodes.map((node) => node.id)).toEqual(['clock', 'slow__clock']);
  const derived = result.primaryTrees[0].nodes[1];
  expect(derived.source_path).toEqual(['slow', 'clock']);
  expect(derived.task_release).toBe(release);
  expect(derived.incoming).toEqual([expect.objectContaining({ node: 'clock', kind: 'task_release', every: 64, phase: 14 })]);
  expect(result.primaryTrees[1].nodes.map((node) => node.id)).toEqual(['second']);
  expect(result.unattachedSources.map((source) => source.node)).toEqual(['spare', 'alternate', 'manual__clock']);
  expect(result.unattachedSources[2]).toMatchObject({ reason: 'manual_task_entry', instance_path: ['manual'] });
});

test('same-Task component dividers stay in only their local execution tree', () => {
  const { executionTrees } = projectTaskClock(input);
  const main = executionTrees.find((tree) => tree.task === 'main');
  const slow = executionTrees.find((tree) => tree.task === 'slow');
  expect(main.nodes.map((node) => node.id)).toEqual(['clock', 'subdivide']);
  expect(main.nodes[1]).toMatchObject({ role: 'divider', divider: { every: 8, phase: 7 } });
  expect(slow.tick_frames).toBe(2048);
  expect(slow.nodes[0]).toMatchObject({ role: 'root', incoming: [], timing_distribution: false });
  expect(slow.nodes[0]).not.toHaveProperty('task_release');
  expect(slow.nodes[1].incoming.map((edge) => edge.node)).toEqual(['slow__clock']);
});

test('legacy fallback recognizes explicit derived Task metadata but never promotes a divider', () => {
  const { primaryTrees, executionTrees } = projectTaskClock({ clock_trees: input.clock_trees });
  expect(primaryTrees[0].nodes.map((node) => node.id)).toEqual(['clock', 'slow__clock']);
  expect(executionTrees.find((tree) => tree.task === 'main').nodes.map((node) => node.id)).toEqual(['clock', 'subdivide']);
  const withNoRoutes = projectTaskClock({ ...input, task_release_routes: [] });
  expect(withNoRoutes.primaryTrees[0].nodes.map((node) => node.id)).toEqual(['clock']);
});

test('only an explicitly eligible sole branchless root can accept a published entry', () => {
  const pending = { tasks: [task('main', 'spare')], unattached_sources: [{ node: 'spare', reason: 'isolated_root' }],
    task_release_targets: [{ node: 'manual__clock' }], task_release_roots: [{ node: 'spare' }] };
  expect(projectTaskClock(pending).primaryTrees.map((tree) => tree.task)).toEqual(['main']);
  expect(projectTaskClock({ ...pending, task_release_targets: [] }).primaryTrees).toEqual([]);
  expect(projectTaskClock({ ...pending, flow_mode: 'dataflow' }).primaryTrees).toEqual([]);
});
