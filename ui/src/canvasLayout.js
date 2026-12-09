import { isDriveEdge, projectDriveEdgesForView } from './graphUtils';

export function sameLayoutInput(before, after) {
  return before.nodes.length === after.nodes.length && before.edges.length === after.edges.length
    && before.nodes.every((node, index) => {
      const next = after.nodes[index];
      return node.id === next.id && node.data === next.data
        && node.position.x === next.position.x && node.position.y === next.position.y;
    }) && before.edges.every((edge, index) => {
      const next = after.edges[index];
      return edge.id === next.id && edge.type === next.type && edge.source === next.source
        && edge.target === next.target && edge.sourceHandle === next.sourceHandle
        && edge.targetHandle === next.targetHandle;
    });
}

export function isHistoryWrite(edge, target) {
  return !isDriveEdge(edge) && edge.type !== 'control'
    && target?.data?.component === 'orpheus.builtin.scalar_memory'
    && target.data.params?.write_after_call === true && edge.targetHandle === 'in';
}

export function historyReturnLanes(nodes, edges) {
  const byId = new Map(nodes.map((node) => [node.id, node]));
  const top = nodes.reduce((y, node) => Math.min(y, node.position.y), Infinity);
  const lanes = new Map();
  for (const edge of edges) {
    if (byId.has(edge.source) && isHistoryWrite(edge, byId.get(edge.target))) {
      lanes.set(edge.id, top - 36 - lanes.size * 12);
    }
  }
  return lanes;
}

export async function layoutCanvas(nodes, edges) {
  const byId = new Map(nodes.map((node) => [node.id, node]));
  const triggerPorts = new Map(nodes.map(({ id, data }) =>
    [id, new Set((data?.ports || []).filter((port) => port.type === 'trigger').map((port) => port.id))]));
  const dataNodes = new Set();
  const calls = [];
  const successors = new Map(nodes.map(({ id }) => [id, new Set()]));
  for (const edge of projectDriveEdgesForView(nodes, edges)) {
    const { source, target } = edge;
    if (source === target || !byId.has(source) || !byId.has(target)
      || edge.type === 'control' || isHistoryWrite(edge, byId.get(target))) continue;
    if (isDriveEdge(edge) || (triggerPorts.get(source).has(edge.sourceHandle)
      && triggerPorts.get(target).has(edge.targetHandle))) {
      calls.push(edge);
    } else {
      successors.get(source).add(target);
      dataNodes.add(source);
      dataNodes.add(target);
    }
  }
  // 没有数据依赖的纯驱动节点仍可排入图中，但其调用线不能改写数据流方向。
  for (const { source, target } of calls) {
    if (dataNodes.has(source) && dataNodes.has(target)) continue;
    const pending = [target];
    const seen = new Set(pending);
    while (pending.length && !seen.has(source)) {
      for (const next of successors.get(pending.pop())) {
        if (seen.has(next)) continue;
        seen.add(next);
        pending.push(next);
      }
    }
    if (!seen.has(source)) successors.get(source).add(target);
  }

  const elkIds = new Map(nodes.map(({ id }, index) => [id, `n${index}`]));
  const links = [...successors].flatMap(([source, targets]) =>
    [...targets].map((target) => ({
      id: `${elkIds.get(source)}-${elkIds.get(target)}`,
      sources: [elkIds.get(source)], targets: [elkIds.get(target)],
    })));
  const { default: ELK } = await import('elkjs/lib/elk.bundled.js');
  const graph = await new ELK().layout({
    id: 'canvas',
    layoutOptions: {
      'elk.algorithm': 'layered',
      'elk.direction': 'RIGHT',
      'elk.spacing.nodeNode': '40',
      'elk.layered.spacing.nodeNodeBetweenLayers': '112',
    },
    children: nodes.map((node) => ({
      id: elkIds.get(node.id), width: Math.ceil(node.width), height: Math.ceil(node.height),
    })),
    edges: links,
  });
  const positions = new Map(graph.children.map(({ id, x, y }) =>
    [nodes[Number(id.slice(1))].id, { x: Math.round(x), y: Math.round(y) }]));
  const lanes = historyReturnLanes(nodes.map(({ id, data }) => ({ id, data, position: positions.get(id) })), edges);
  const top = Math.min(0, ...lanes.values());
  const side = lanes.size ? 24 : 0;
  return { positions, bounds: { x: -side, y: top, width: graph.width + 2 * side, height: graph.height - top } };
}
