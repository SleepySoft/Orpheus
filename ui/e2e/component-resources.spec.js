const { test, expect } = require('./editor-test');

test.use({ viewport: { width: 1600, height: 1000 } });
const name = `e2e_resources_${Date.now()}`;

test.beforeAll(async ({ request }) => {
  expect((await request.post('/api/projects', { data: { name } })).ok()).toBeTruthy();
});
test.afterAll(async ({ request }) => { await request.delete(`/api/projects/${name}`); });

test('组件库与画布实例共用源码阅读，声明说明可切换且不修改工程', async ({ page, request }, testInfo) => {
  await page.route('**/api/devices', (route) => route.fulfill({ json: { capture: [], playback: [] } }));
  await page.route('**/api/projects', (route) => route.request().method() === 'GET'
    ? route.fulfill({ json: [{ name }] }) : route.continue());
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto('/');
  await expect(page.getByText(`已打开工程 ${name}`, { exact: true })).toBeVisible();
  await page.getByPlaceholder('搜索组件（中/英文模糊）').fill('gain');
  const item = page.locator('.palette-item').filter({ has: page.getByText('orpheus.builtin.gain', { exact: true }) });
  await item.getByTitle('浏览组件资源（源码 / YAML / 说明）', { exact: true }).click();
  const dialog = page.getByRole('dialog', { name: '组件资源浏览器' });
  await expect(dialog.locator('.resource-toolbar strong')).toHaveText('user/algorithm.c');
  await expect(dialog.locator('.resource-code .token.keyword').first()).toBeVisible();
  await dialog.getByLabel('查找文件内容').fill('gain');
  await expect(dialog.locator('.resource-code-line.matched').first()).toBeVisible();
  await dialog.getByRole('button', { name: '声明', exact: true }).click();
  await expect(dialog.locator('.resource-toolbar strong')).toHaveText('component.yaml');
  await expect(dialog.getByLabel('文件代码')).toContainText('interfaces:');
  await dialog.getByRole('button', { name: '说明', exact: true }).click();
  await expect(dialog.locator('.resource-markdown h1')).toBeVisible();
  await dialog.getByRole('button', { name: '源码', exact: true }).click();
  await expect(dialog.getByLabel('文件代码')).toBeVisible();
  await dialog.getByRole('button', { name: '放大字号' }).click();
  await expect(dialog.getByLabel('文件代码')).toHaveCSS('font-size', '14px');
  await dialog.getByRole('checkbox', { name: '自动换行' }).check();
  await page.keyboard.press('Control+f');
  await expect(dialog.getByLabel('查找文件内容')).toBeFocused();
  await page.screenshot({ path: testInfo.outputPath('component-resources.png') });
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await item.dragTo(page.locator('.canvas'));
  const node = page.locator('.react-flow__node').first();
  await expect(node).toBeVisible();
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect(page.getByText(new RegExp(`已保存 ${name}`))).toBeVisible();
  const before = await (await request.get(`/api/projects/${name}`)).json();
  await node.getByTitle('浏览组件资源（源码 / YAML / 说明）', { exact: true }).click();
  await dialog.getByRole('button', { name: '实例', exact: true }).click();
  await expect(dialog.getByLabel('文件代码')).toContainText('gain_db');
  await expect(dialog.locator('.resources-heading p')).toContainText('实例');
  await dialog.getByRole('button', { name: '生成代码', exact: true }).click();
  await expect(dialog.locator('.resource-status')).toContainText('由声明生成');
  await dialog.getByRole('button', { name: '关闭资源浏览器' }).click();
  const after = await (await request.get(`/api/projects/${name}`)).json();
  expect(after).toEqual(before);
  expect(errors).toEqual([]);
});

test('内嵌子组件在库和实例上均可浏览当前声明', async ({ page, request }) => {
  const document = {
    version: '0.1.0', metadata: { name }, sample_rate: 48000, block_size: 128,
    graph: { nodes: [{ id: 'lesson_instance', component: 'sub:lesson', params: {} }], connections: [] },
    subcomponents: [{ id: 'lesson', name: '教学增益子图', ports: [],
      graph: { nodes: [{ id: 'gain', component: 'orpheus.builtin.gain', params: { gain_db: -3 } }], connections: [] } }],
  };
  expect((await request.put(`/api/projects/${name}`, { data: document })).ok()).toBeTruthy();
  await page.route('**/api/devices', (route) => route.fulfill({ json: { capture: [], playback: [] } }));
  await page.route('**/api/projects', (route) => route.request().method() === 'GET'
    ? route.fulfill({ json: [{ name }] }) : route.continue());
  await page.goto('/');
  await expect(page.getByText(`已打开工程 ${name}`, { exact: true })).toBeVisible();
  await page.getByPlaceholder('搜索组件（中/英文模糊）').fill('教学增益子图');
  await page.locator('.palette-item').getByTitle('浏览组件资源（源码 / YAML / 说明）', { exact: true }).click();
  const dialog = page.getByRole('dialog', { name: '组件资源浏览器' });
  await expect(dialog.getByLabel('文件代码')).toContainText('gain_db');
  await expect(dialog).toContainText('当前画布 · 内嵌声明');
  await page.keyboard.press('Escape');
  await page.locator('.react-flow__node').getByTitle('浏览组件资源（源码 / YAML / 说明）', { exact: true }).click();
  await dialog.getByRole('button', { name: '实例', exact: true }).click();
  await expect(dialog.getByLabel('文件代码')).toContainText('lesson_instance');
});
