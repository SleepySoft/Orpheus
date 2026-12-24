const { test, expect } = require('./editor-test');

test.use({ viewport: { width: 1280, height: 800 } });
const name = `e2e_navigation_${Date.now()}`;
test.beforeAll(async ({ request }) => {
  expect((await request.post('/api/projects', { data: { name } })).ok()).toBeTruthy();
  const leaf = (id) => ({ id, name: `通用功能 ${id}`, ports: [], graph: {
    nodes: [{ id: 'gain', component: 'orpheus.builtin.gain', label: '调整电平', position: { x: 100, y: 100 } }], connections: [],
  } });
  expect((await request.put(`/api/projects/${name}`, { data: {
    version: '0.1.0', sample_rate: 48000, block_size: 128,
    graph: { nodes: [
      { id: 'parent', component: 'sub:parent', label: '主处理链', position: { x: 0, y: 0 } },
      ...Array.from({ length: 10 }, (_, i) => ({ id: `branch${i}`, component: `sub:branch${i}`,
        label: `支路${i}`, position: { x: (i + 1) * 300, y: 0 } })),
    ], connections: [] },
    subcomponents: [leaf('inner'), ...Array.from({ length: 10 }, (_, i) => leaf(`branch${i}`)),
      { id: 'parent', name: '通用父组件', ports: [], graph: { nodes: [
        { id: 'child', component: 'sub:inner', label: '均衡阶段', position: { x: 0, y: 0 } },
      ], connections: [] } }],
  } })).ok()).toBeTruthy();
});
test.afterAll(async ({ request }) => { await request.delete(`/api/projects/${name}`); });

test('多标签可滚动和跳转，保留当前链不丢失其它组件的未保存编辑', async ({ page, request }, testInfo) => {
  await page.route('**/api/devices', (route) => route.fulfill({ json: { capture: [], playback: [] } }));
  await page.route('**/api/projects', (route) => route.request().method() === 'GET'
    ? route.fulfill({ json: [{ name }] }) : route.continue());
  await page.goto('/');
  await expect(page.getByText(`已打开工程 ${name}`, { exact: true })).toBeVisible();
  await page.getByRole('checkbox', { name: '自动保存', exact: true }).uncheck();
  const tabs = page.getByRole('tablist', { name: '打开的画布' });
  await page.getByRole('button', { name: '工程树', exact: true }).click();
  const open = async (label) => page.locator('.tree-identity').filter({ hasText: new RegExp(`^${label}$`) }).click();
  await open('支路0');
  await page.locator('.react-flow__node[data-id="gain"] .node-title').click();
  page.once('dialog', (dialog) => dialog.accept('未保存的调整'));
  await page.getByRole('button', { name: '编辑工程用途', exact: true }).click();
  for (let i = 1; i < 10; i += 1) await open(`支路${i}`);
  await open('主处理链');
  const child = page.locator('.react-flow__node[data-id="child"] .orpheus-node');
  await expect(child).toHaveClass(/component-project/);
  await expect(child.locator('.node-header')).toHaveCSS('background-color', 'rgb(229, 219, 255)');
  await page.getByRole('button', { name: '组件库', exact: true }).click();
  await page.getByPlaceholder('搜索组件（中/英文模糊）').fill('通用父组件');
  await expect(page.locator('.palette-item.sub.component-project')).toHaveCSS('background-color', 'rgb(248, 245, 255)');
  await page.getByPlaceholder('搜索组件（中/英文模糊）').clear();
  await page.getByRole('button', { name: '工程树', exact: true }).click();
  await child.locator('.node-title').dblclick();
  const location = page.getByRole('navigation', { name: '画布层级' });
  await expect(location.getByRole('listitem')).toHaveText(['主图', '›主处理链', '›均衡阶段']);
  await expect(location.locator('[aria-current]')).toHaveText('均衡阶段');
  await expect(tabs.getByRole('tab', { selected: true })).toHaveText('均衡阶段');
  await expect(tabs.getByRole('tab')).toHaveCount(13);
  expect(await page.locator('.tabstrip').evaluate((el) => el.scrollWidth > el.clientWidth)).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  const strip = await page.locator('.tabstrip').boundingBox();
  const active = await tabs.getByRole('tab', { selected: true }).boundingBox();
  expect(active.x).toBeGreaterThanOrEqual(strip.x - 1);
  expect(active.x + active.width).toBeLessThanOrEqual(strip.x + strip.width + 1);
  await page.getByRole('combobox', { name: '标签列表' }).selectOption('sub:branch0');
  await expect(page.locator('.react-flow__node[data-id="gain"] .node-title')).toContainText('未保存的调整');
  await page.getByRole('combobox', { name: '标签列表' }).selectOption('sub:inner');
  await tabs.getByRole('tab', { selected: true }).focus();
  await page.keyboard.press('Home');
  await expect(tabs.getByRole('tab', { selected: true })).toHaveText('主图');
  await page.keyboard.press('End');
  await expect(tabs.getByRole('tab', { selected: true })).toHaveText('均衡阶段');
  await page.screenshot({ path: testInfo.outputPath('many-tabs-1280.png') });
  await page.getByRole('button', { name: '保留当前链', exact: true }).click();
  await expect(tabs.getByRole('tab')).toHaveText(['主图', '主处理链', '均衡阶段']);
  await expect(page.getByRole('button', { name: '保留当前链', exact: true })).toBeDisabled();
  await page.screenshot({ path: testInfo.outputPath('current-chain-1280.png') });
  await open('支路0');
  await expect(page.locator('.react-flow__node[data-id="gain"] .node-title')).toContainText('未保存的调整');
  const saved = await (await request.get(`/api/projects/${name}`)).json();
  expect(saved.subcomponents.find((sub) => sub.id === 'branch0').graph.nodes[0].label).toBe('调整电平');
  await tabs.getByRole('tab', { name: '主图', exact: true }).click();
  await page.getByRole('button', { name: '保留当前链', exact: true }).click();
  await expect(tabs.getByRole('tab')).toHaveText(['主图']);
});
