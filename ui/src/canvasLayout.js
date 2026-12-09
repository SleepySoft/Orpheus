import { isDriveEdge, projectDriveEdgesForView } from './graphUtils';

export function layoutCanvas(nodes, edges) {
  const byId = new Map(nodes.map((node) => [node.id, node]));
  const successors = new Map(nodes.map(({ id }) => [id, new Set()]));
  const predecessors = new Map(nodes.map(({ id }) => [id, new Set()]));
  const hasPath = (from, to) => {
    const seen = new Set([from]);
    const pending = [from];
    while (pending.length) {
      for (const next of successors.get(pending.pop())) {
        if (next === to) return true;
        if (!seen.has(next)) {
          seen.add(next);
          pending.push(next);
        }
      }
    }
    return false;
  };
  const priority = (edge) => {
    if (isDriveEdge(edge)) return 0;
    if (edge.type === 'control' || byId.get(edge.target)?.data?.ports?.some(
      (port) => port.direction === 'input' && port.id === edge.targetHandle && port.timing === 'latest',
    )) return 2;
    return 1;
  };
  const orderedEdges = projectDriveEdgesForView(nodes, edges)
    .map((edge) => ({ edge, priority: priority(edge) }))
    .sort((a, b) => a.priority - b.priority);
  for (const { edge: { source, target } } of orderedEdges) {
    if (source === target || !byId.has(source) || !byId.has(target)
      || successors.get(source).has(target) || hasPath(target, source)) continue;
    // 反馈线仍保留在画布上，但不参与分列。
    successors.get(source).add(target);
    predecessors.get(target).add(source);
  }

  const rank = new Map(nodes.map(({ id }) => [id, 0]));
  const remaining = new Map(nodes.map(({ id }) => [id, predecessors.get(id).size]));
  const ready = nodes.filter(({ id }) => !remaining.get(id)).map(({ id }) => id);
  const columns = [];
  for (let i = 0; i < ready.length; i++) {
    const id = ready[i];
    const column = rank.get(id);
    (columns[column] ||= []).push(id);
    for (const next of successors.get(id)) {
      rank.set(next, Math.max(rank.get(next), column + 1));
      remaining.set(next, remaining.get(next) - 1);
      if (!remaining.get(next)) ready.push(next);
    }
  }

  const rows = new Map();
  const updateRows = (column) =>
    column.forEach((id, index) => rows.set(id, (index + 0.5) / column.length));
  columns.forEach(updateRows);
  const orderRows = (column, neighbors) => {
    const center = new Map(column.map((id) => {
      const positions = [...neighbors.get(id)].map((next) => rows.get(next));
      return [id, positions.length
        ? positions.reduce((sum, row) => sum + row, 0) / positions.length : rows.get(id)];
    }));
    column.sort((a, b) => center.get(a) - center.get(b));
    updateRows(column);
  };
  columns.forEach((column) => orderRows(column, predecessors));
  [...columns].reverse().forEach((column) => orderRows(column, successors));

  const columnGap = 112;
  const rowGap = 40;
  const heights = columns.map((column) => column.reduce(
    (height, id) => height + Math.ceil(byId.get(id).height) + rowGap, -rowGap,
  ));
  const height = Math.max(0, ...heights);
  const positions = new Map();
  let x = 0;
  columns.forEach((column, index) => {
    let y = Math.round((height - heights[index]) / 2);
    let width = 0;
    for (const id of column) {
      positions.set(id, { x, y });
      const node = byId.get(id);
      width = Math.max(width, Math.ceil(node.width));
      y += Math.ceil(node.height) + rowGap;
    }
    x += width + columnGap;
  });
  return { positions, bounds: { x: 0, y: 0, width: Math.max(0, x - columnGap), height } };
}
