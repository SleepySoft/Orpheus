const { test, expect } = require('./editor-test');

test.use({ viewport: { width: 1800, height: 1050 } });

test('编译宏配置、候选连线、检查与显示切换不污染原图', async ({ page, request }, testInfo) => {
  const name = `e2e_compile_macro_${Date.now()}`;
  const legacy = name + '_legacy';
  const url = '/api/projects/' + name;
  const tone = (id, frequency, x, y) => ({
    id, component: 'orpheus.builtin.signal_gen', position: { x, y },
    params: { channels: 1, duration_s: 0.1, frequency },
  });
  const sink = (id, x, y) => ({ id, component: 'orpheus.builtin.null_sink',
    params: { channels: 1 }, position: { x, y } });
  const graph = {
    version: '0.1.0', target: 'win', sample_rate: 48000, block_size: 48,
    graph: {
      nodes: [tone('tone_normal', 100, 30, 90), tone('tone_test', 300, 30, 350),
        { id: 'gain', component: 'orpheus.builtin.gain', params: { channels: 1 },
          position: { x: 450, y: 200 } }, sink('out', 850, 200)],
      connections: [{ from: 'tone_normal:out', to: 'gain:in' }, { from: 'gain:out', to: 'out:in' }],
    },
  };
  try {
    expect((await request.post('/api/projects', { data: { name } })).ok()).toBeTruthy();
    const created = await request.put(url, { data: graph });
    expect(created.ok(), await created.text()).toBeTruthy();
    expect((await request.post('/api/projects', { data: { name: legacy } })).ok()).toBeTruthy();
    expect((await request.put('/api/projects/' + legacy, { data: {
      version: '0.1.0', graph: { nodes: [tone('legacy_tone', 180, 30, 90),
        sink('legacy_sink', 450, 90)], connections: [{ from: 'legacy_tone:out', to: 'legacy_sink:in' }] },
    } })).ok()).toBeTruthy();

    await page.goto('/');
    const picker = page.getByLabel('当前工程', { exact: true });
    await picker.selectOption(name);
    const node = id => page.locator(`.react-flow__node[data-id="${id}"]`);
    await expect(node('tone_normal')).toBeVisible();
    await expect(node('tone_test')).toBeVisible();
    await page.getByRole('checkbox', { name: '自动保存', exact: true }).uncheck();

    await page.getByRole('button', { name: '编译宏配置', exact: true }).click();
    const controls = page.getByRole('dialog', { name: '编译宏配置' });
    await controls.getByLabel('注册宏', { exact: true }).fill('TEST');
    await controls.getByLabel('命名配置', { exact: true }).fill('normal:\nlab: TEST');
    await controls.getByRole('button', { name: '保存配置', exact: true }).click();
    await expect(controls).toHaveCount(0);
    await expect(page.getByLabel('编译配置', { exact: true })).toHaveValue('normal');

    await node('tone_normal').locator('.node-header').click({ position: { x: 25, y: 12 } });
    await page.getByLabel('节点编译宏', { exact: true }).selectOption('!TEST');
    await node('tone_test').locator('.node-header').click({ position: { x: 25, y: 12 } });
    await page.getByLabel('节点编译宏', { exact: true }).selectOption('TEST');

    const start = node('tone_test').locator('.react-flow__handle[data-handleid="out"]');
    const end = node('gain').locator('.react-flow__handle[data-handleid="in"]');
    await start.hover();
    const a = await start.boundingBox(), b = await end.boundingBox();
    expect(a).not.toBeNull();
    expect(b).not.toBeNull();
    await page.mouse.move(a.x + a.width / 2, a.y + a.height / 2);
    await page.mouse.down();
    await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps: 20 });
    await page.mouse.up();

    const compile = async config => {
      await page.getByLabel('编译配置', { exact: true }).selectOption(config);
      await page.getByRole('button', { name: '构建与运行', exact: true }).click();
      const waiting = page.waitForResponse(r => r.url().endsWith(url + '/compile') && r.request().method() === 'POST');
      await page.getByRole('button', { name: '检查图', exact: true }).click();
      const response = await waiting;
      expect(response.ok(), await response.text()).toBeTruthy();
      return response.json();
    };

    const normal = await compile('normal');
    expect(normal.execution_order).toEqual(['tone_normal', 'gain', 'out']);
    expect(normal.compile_selection.name).toBe('normal');
    const display = page.getByLabel('宏显示过滤', { exact: true });
    await display.selectOption('effective');
    await expect(node('tone_normal')).toBeVisible();
    await expect(node('tone_test')).toBeHidden();
    const bench = await compile('lab');
    expect(bench.execution_order).toEqual(['tone_test', 'gain', 'out']);
    expect(bench.compile_selection.defines).toEqual(['TEST']);
    await expect(node('tone_normal')).toBeHidden();
    await expect(node('tone_test')).toBeVisible();

    const saved = (await (await request.get(url)).json());
    expect(saved.graph.nodes.map(n => n.id).sort()).toEqual(['gain', 'out', 'tone_normal', 'tone_test']);
    expect(saved.graph.connections).toEqual(expect.arrayContaining([
      expect.objectContaining({ from: 'tone_normal:out', to: 'gain:in' }),
      expect.objectContaining({ from: 'tone_test:out', to: 'gain:in' }),
    ]));
    await display.selectOption('all');
    await expect(node('tone_normal')).toBeVisible();
    await expect(node('tone_test')).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath('compile-macro-full-graph.png'), fullPage: true });

    await display.selectOption('macro:TEST');
    await picker.selectOption(legacy);
    await expect(node('legacy_tone')).toBeVisible();
    await expect(node('legacy_sink')).toBeVisible();
  } finally {
    await request.delete(url);
    await request.delete('/api/projects/' + legacy);
  }
});
