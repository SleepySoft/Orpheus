const { test, expect } = require('./editor-test');

test('复合组件自动排布仅保存当前页坐标，刷新后保留', async ({ page, request }) => {
  const name = `test_canvas_layout_${Date.now()}`;
  const url = `/api/projects/${name}`;
  const component = 'test.layout_chain';
  const ids = Array.from({ length: 120 }, (_, i) => `n${i}`);
  const document = {
    version: '0.1.0',
    graph: { nodes: [{ id: 'instance', component, position: { x: 130, y: 170 } }], connections: [] },
    subcomponents: [{
      id: component, name: '排布测试',
      graph: {
        nodes: [
          ...[...ids].reverse().map((id, i) => ({
            id, component: 'orpheus.builtin.gain', position: { x: 100 + (i % 12) * 30, y: 100 },
          })),
          { id: 'history', component: 'orpheus.builtin.scalar_memory', params: { write_after_call: true } },
          { id: 'step', component: 'orpheus.builtin.scalar_math' },
        ],
        connections: [
          ...ids.slice(12).map((id, i) => ({ from: `${ids[i]}:out`, to: `${id}:in` })),
          { from: 'history:out', to: 'step:a' }, { from: 'step:out', to: 'history:in' },
        ],
      },
    }],
  };
  expect((await request.post('/api/projects', { data: { name } })).status()).toBe(201);
  try {
    const saved = await request.put(url, { data: document });
    expect(saved.ok(), await saved.text()).toBeTruthy();
    await page.route('**/api/projects', (route) => route.fulfill({ json: [{ name }] }));
    const load = async () => {
      await page.goto('/');
      await page.locator('.react-flow__node[data-id="instance"]').dblclick();
      await expect(page.locator('.react-flow__node')).toHaveCount(ids.length + 2);
    };
    const read = async () => (await request.get(url)).json();
    await load();
    const before = await read();
    const patched = page.waitForResponse((response) =>
      response.url().endsWith(`${url}/layout`) && response.request().method() === 'PATCH');
    await page.getByRole('button', { name: '自动排布', exact: true }).click();
    const response = await patched;
    expect(response.ok(), await response.text()).toBeTruthy();
    expect(response.request().postDataJSON().view).toBe(`sub:${component}`);
    const after = await read();
    expect(after.graph).toEqual(before.graph);
    const graph = after.subcomponents[0].graph;
    expect(graph.connections).toEqual(before.subcomponents[0].graph.connections);
    const xy = Object.fromEntries(graph.nodes.map(({ id, position }) => [id, position]));
    for (const id of ids.slice(12)) {
      expect(xy[id].x).toBeGreaterThan(xy[`n${Number(id.slice(1)) - 12}`].x);
    }
    expect(xy.step.x).toBeGreaterThan(xy.history.x);
    const feedback = page.locator('[data-history-write="true"] .react-flow__edge-path');
    await expect(feedback).toHaveCSS('stroke-dasharray', '6px, 4px');
    expect((await feedback.boundingBox()).y).toBeLessThan(
      (await page.locator('.react-flow__node[data-id="history"]').boundingBox()).y,
    );
    const fits = await page.locator('.react-flow').evaluate((canvas) => {
      const bounds = canvas.getBoundingClientRect();
      return [...canvas.querySelectorAll('.react-flow__node')].every((node) => {
        const rect = node.getBoundingClientRect();
        return rect.left >= bounds.left && rect.right <= bounds.right
          && rect.top >= bounds.top && rect.bottom <= bounds.bottom;
      });
    });
    expect(fits).toBe(true);
    await load();
    const last = page.locator('.react-flow__node[data-id="n119"]');
    await expect(last).toHaveCSS('transform', `matrix(1, 0, 0, 1, ${xy.n119.x}, ${xy.n119.y})`);
  } finally {
    expect((await request.delete(url)).ok()).toBeTruthy();
  }
});
