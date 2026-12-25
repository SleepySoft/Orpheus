const { test, expect } = require('./editor-test');

const name = `e2e_port_presentation_${Date.now()}`;
const url = `/api/projects/${name}`;

test.beforeAll(async ({ request }) => {
  expect((await request.post('/api/projects', { data: { name } })).ok()).toBeTruthy();
  const doc = await (await request.get(url)).json();
  doc.graph.nodes = [{ id: 'gain', component: 'orpheus.builtin.gain',
    position: { x: 200, y: 160 }, params: { channels: 2 } }];
  doc.graph.connections = [];
  doc.layout = { version: 1, views: {}, node_ui: { main: { gain: { exposedPorts: [] } } } };
  const result = await request.put(url, { data: doc });
  expect(result.ok(), await result.text()).toBeTruthy();
});
test.afterAll(async ({ request }) => { await request.delete(url); });

test('old empty layout displays primary audio pins, auxiliary exposure persists independently', async ({ page }) => {
  await page.goto('/');
  await page.getByLabel('当前工程', { exact: true }).selectOption(name);
  const node = page.locator('.react-flow__node[data-id="gain"]');
  await expect(node.locator('[data-handleid="in"]')).toBeVisible();
  await expect(node.locator('[data-handleid="out"]')).toBeVisible();
  await expect(node.locator('[data-handleid="gain_db_slot"]')).toHaveCount(0);
  await node.click();
  const section = page.locator('.rightbar details.interface-section').filter({
    has: page.locator('[data-interface="port:gain_db_slot"]'),
  });
  const aux = section.locator('[data-interface="port:gain_db_slot"] input[type="checkbox"]');
  if (!await aux.isVisible()) await section.locator('summary').click();
  await expect(section.locator('[data-interface="port:in"] input[type="checkbox"]')).toBeChecked();
  await expect(section.locator('[data-interface="port:in"] input[type="checkbox"]')).toBeDisabled();
  await aux.check();
  await expect(node.locator('[data-handleid="gain_db_slot"]')).toBeVisible();
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect(page.getByText(new RegExp(`已保存 ${name}`))).toBeVisible();
  await page.reload();
  await page.getByLabel('当前工程', { exact: true }).selectOption(name);
  await expect(node.locator('[data-handleid="gain_db_slot"]')).toBeVisible();
});
