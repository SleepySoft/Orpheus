import { historyReturnLanes, layoutCanvas } from './canvasLayout';

const node = (id, width = 200, height = 120) => ({ id, width, height });
const edge = (source, target, type) => ({ source, target, type });

test('能量与历史输入在计算左侧，反向 tick 不抢数据方向，只有历史写回走回线', async () => {
  const nodes = ['result', 'memory', 'energy', 'clock', 'math', 'latest'].map((id) => node(id));
  nodes[1].data = { component: 'orpheus.builtin.scalar_memory', params: { write_after_call: true } };
  nodes[2].data = { ports: [{ id: 'tick', type: 'trigger' }] };
  nodes[4].data = { ports: [{ id: 'ready', type: 'trigger' }, { id: 'b', timing: 'latest' }] };
  const feedback = { ...edge('math', 'memory'), id: 'write', targetHandle: 'in' };
  const edges = [
    feedback,
    edge('result', 'math', 'drive'), edge('clock', 'energy', 'drive'),
    { ...edge('math', 'energy'), sourceHandle: 'ready', targetHandle: 'tick' },
    edge('energy', 'math'), edge('memory', 'math'),
    { ...edge('latest', 'math'), id: 'latest', targetHandle: 'b' }, edge('math', 'result'),
  ];
  const { positions, bounds } = await layoutCanvas(nodes, edges);
  for (const [from, to] of [
    ['clock', 'energy'], ['energy', 'math'], ['memory', 'math'], ['latest', 'math'], ['math', 'result'],
  ]) expect(positions.get(to).x).toBeGreaterThan(positions.get(from).x + 200);
  const lanes = historyReturnLanes(nodes.map((n) => ({ ...n, position: positions.get(n.id) })), edges);
  expect([...lanes.keys()]).toEqual(['write']);
  expect(lanes.get('write')).toBeLessThan(positions.get('memory').y);
  expect(bounds.y).toBeLessThanOrEqual(lanes.get('write'));
});

test('120 个尺寸不同的组件含普通环路也无重叠，且全部落在视图范围内', async () => {
  const nodes = Array.from({ length: 120 }, (_, i) => node(`n${i}`, 160 + i % 10 * 17, 60 + i % 17 * 19));
  const edges = [...nodes.slice(12).map(({ id }, i) => edge(nodes[i].id, id)), edge('n108', 'n0')];
  const { positions, bounds } = await layoutCanvas(nodes, edges);
  expect(positions.size).toBe(120);
  nodes.forEach(({ id, width, height }, index) => {
    const { x, y } = positions.get(id);
    expect(x).toBeGreaterThanOrEqual(bounds.x);
    expect(y).toBeGreaterThanOrEqual(bounds.y);
    expect(x + width).toBeLessThanOrEqual(bounds.x + bounds.width);
    expect(y + height).toBeLessThanOrEqual(bounds.y + bounds.height);
    for (const other of nodes.slice(index + 1)) {
      const next = positions.get(other.id);
      expect(x + width <= next.x || next.x + other.width <= x
        || y + height <= next.y || next.y + other.height <= y).toBe(true);
    }
  });
});
