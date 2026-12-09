import { layoutCanvas } from './canvasLayout';

const node = (id, width = 200, height = 120) => ({ id, width, height });
const edge = (source, target, type) => ({ source, target, type });

test('反馈和重复连线不阻止按驱动与数据依赖分列', () => {
  const nodes = ['result', 'memory', 'seq', 'parameter', 'math', 'isolated'].map((id) => node(id));
  nodes[1].data = { ports: [{ id: 'in', direction: 'input', timing: 'latest' }] };
  const feedback = { ...edge('math', 'memory'), targetHandle: 'in' };
  const edges = [
    feedback, { ...feedback },
    edge('seq', 'parameter', 'drive'), edge('memory', 'seq', 'drive'),
    edge('parameter', 'math'), edge('math', 'result'),
    edge('seq', 'seq', 'drive'), edge('absent', 'result'),
  ];
  const { positions } = layoutCanvas(nodes, edges);
  const chain = ['memory', 'seq', 'parameter', 'math', 'result'];
  chain.slice(1).forEach((id, index) => {
    expect(positions.get(id).x).toBeGreaterThan(positions.get(chain[index]).x + 200);
  });
  expect(positions.size).toBe(nodes.length);
});

test('120 个尺寸不同的组件无重叠，且全部落在视图范围内', () => {
  const nodes = Array.from({ length: 120 }, (_, i) => node(`n${i}`, 160 + i % 10 * 17, 60 + i % 17 * 19));
  const edges = nodes.slice(12).map(({ id }, i) => edge(nodes[i].id, id));
  const { positions, bounds } = layoutCanvas(nodes, edges);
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
