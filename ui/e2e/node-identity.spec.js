const { test, expect } = require('./editor-test');

test.use({ viewport: { width: 1600, height: 1000 } });
const name = `e2e_identity_${Date.now()}`;
const functionName = '音频延迟与干湿混合';
test.beforeAll(async ({ request }) => {
  expect((await request.post('/api/projects', { data: { name } })).ok()).toBeTruthy();
  expect((await request.put(`/api/projects/${name}`, { data: {
    version: '0.1.0', metadata: { name }, sample_rate: 48000, block_size: 128,
    graph: { nodes: [
      { id: 'left_ref', component: 'sub:align', label: '左侧参考信号预处理', params: {}, position: { x: 100, y: 100 } },
      { id: 'right_ref', component: 'sub:align', label: '右侧参考信号预处理', params: {}, position: { x: 600, y: 100 } },
    ], connections: [] },
    subcomponents: [{ id: 'align', name: '参考信号处理模块', ports: [
      { id: 'in', direction: 'input', maps_to: 'ref_delay:in' },
      { id: 'out', direction: 'output', maps_to: 'ref_delay:out' },
    ], graph: { nodes: [{ id: 'ref_delay', component: 'orpheus.builtin.delay', label: '参考信号时间对齐',
      params: { channels: 2 }, position: { x: 200, y: 150 } }], connections: [] } }],
  } })).ok()).toBeTruthy();
});
test.afterAll(async ({ request }) => { await request.delete(`/api/projects/${name}`); });
test.beforeEach(async ({ page, context }) => {
  await context.addInitScript(() => Object.defineProperty(navigator, 'clipboard', { configurable: true,
    value: { writeText: async (text) => { window.copiedIdentity = text; } } }));
  await page.route('**/api/devices', (route) => route.fulfill({ json: { capture: [], playback: [] } }));
  await page.route('**/api/projects', (route) => route.request().method() === 'GET'
    ? route.fulfill({ json: [{ name }] }) : route.continue());
  await page.goto('/');
  await expect(page.getByText(`已打开工程 ${name}`, { exact: true })).toBeVisible();
  await page.getByRole('checkbox', { name: '自动保存', exact: true }).uncheck();
});

test('工程用途在组件名称之前，页签、工程树与侧栏关联实际进入实例，复制引用可区分共享定义', async ({ page }, testInfo) => {
  const left = page.locator('.react-flow__node[data-id="left_ref"]');
  const right = page.locator('.react-flow__node[data-id="right_ref"]');
  await expect(left.locator('.node-title')).toHaveText('工程用途左侧参考信号预处理');
  await expect(left.locator('.node-subtitle')).toHaveText('组件名称参考信号处理模块');
  await expect(right.locator('.node-subtitle')).toHaveText('组件名称参考信号处理模块');
  await page.getByRole('button', { name: '工程树', exact: true }).click();
  await expect(page.locator('.tree-identity').filter({ hasText: '左侧参考信号预处理' })).toContainText('组件名称参考信号处理模块');
  await left.locator('.node-title').dblclick();
  await expect(page.locator('.tab.active')).toContainText('工程用途：左侧参考信号预处理');
  await expect(page.locator('.tab.active')).toContainText('组件名称：参考信号处理模块 · 定义');
  await expect(page.locator('.tree-item-row.active')).toHaveCount(1);
  await expect(page.locator('.tree-item-row.active')).toContainText('左侧参考信号预处理');
  const leftRow = page.locator('.tree-item-row').filter({ hasText: '左侧参考信号预处理' });
  const rightRow = page.locator('.tree-item-row').filter({ hasText: '右侧参考信号预处理' });
  const leftChildren = leftRow.locator('..').locator(':scope > .tree-item');
  const rightChildren = rightRow.locator('..').locator(':scope > .tree-item');
  await leftRow.click();
  await expect(leftChildren).toHaveCount(0);
  await expect(rightChildren).toHaveCount(1);
  await leftRow.click();
  await expect(leftChildren).toHaveCount(1);
  await expect(page.locator('.module-context .identity-purpose')).toHaveText('工程用途左侧参考信号预处理');
  const delay = page.locator('.react-flow__node[data-id="ref_delay"]');
  await expect(delay.locator('.node-title')).toHaveText('工程用途参考信号时间对齐');
  await expect(delay.locator('.node-subtitle')).toHaveText(`组件名称${functionName}`);
  await delay.locator('.node-title').click();
  const identity = page.locator('.selection-context');
  await expect(identity.locator('.identity-purpose')).toHaveText('工程用途参考信号时间对齐');
  await expect(identity.getByRole('textbox', { name: '实例 ID', exact: true })).toHaveCount(0);
  const before = await identity.boundingBox();
  await identity.getByRole('button', { name: '复制讨论引用', exact: true }).click();
  await expect.poll(() => page.evaluate(() => window.copiedIdentity)).toContain('实例路径：main/left_ref/ref_delay');
  expect(await page.evaluate(() => window.copiedIdentity)).toContain(`组件名称（name）：${functionName}`);
  expect(await page.evaluate(() => window.copiedIdentity)).toContain('共享组件定义');
  expect((await identity.boundingBox()).height).toBe(before.height);
  await identity.locator('.identity-details summary').click();
  await expect(identity.getByRole('textbox', { name: '实例 ID', exact: true })).toHaveValue('ref_delay');
  await expect(identity.getByRole('textbox', { name: '组件 ID', exact: true })).toHaveValue('orpheus.builtin.delay');
  await page.screenshot({ path: testInfo.outputPath('purpose-and-function.png') });
  await page.locator('.identity-main-tab').click();
  await right.locator('.node-title').dblclick();
  await expect(page.locator('.tab.active')).toContainText('工程用途：右侧参考信号预处理');
  await expect(page.locator('.tree-item-row.active')).toHaveCount(1);
  await expect(page.locator('.tree-item-row.active')).toContainText('右侧参考信号预处理');
  await delay.locator('.node-title').click();
  await identity.getByRole('button', { name: '复制讨论引用', exact: true }).click();
  await expect.poll(() => page.evaluate(() => window.copiedIdentity)).toContain('实例路径：main/right_ref/ref_delay');
});

test('编辑长用途和留空回退均不改 ID、组件定义或节点几何尺寸，独立窗口和只读可查标识', async ({ page, request }, testInfo) => {
  const left = page.locator('.react-flow__node[data-id="left_ref"]');
  await left.locator('.node-title').click();
  const initial = await left.boundingBox();
  const purpose = '用于参考信号时间对齐的工程用途说明'.repeat(12);
  page.once('dialog', (dialog) => dialog.accept(purpose));
  await page.getByRole('button', { name: '编辑工程用途', exact: true }).click();
  await expect(left.locator('.node-title')).toContainText(purpose);
  await expect(left.locator('.node-subtitle')).toHaveText('组件名称参考信号处理模块');
  const renamed = await left.boundingBox();
  expect(renamed.width).toBeCloseTo(initial.width, 1);
  expect(renamed.height).toBeCloseTo(initial.height, 1);
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect(page.locator('.status')).toContainText(`已保存 ${name}`);
  let saved = await (await request.get(`/api/projects/${name}`)).json();
  expect(saved.graph.nodes.find((node) => node.id === 'left_ref')).toMatchObject({ id: 'left_ref', label: purpose });
  expect(saved.graph.nodes.find((node) => node.id === 'left_ref').component.replace(/^sub:/, '')).toBe('align');
  expect(saved.subcomponents[0].name).toBe('参考信号处理模块');
  expect(saved.subcomponents[0].graph.nodes[0].label).toBe('参考信号时间对齐');
  await page.screenshot({ path: testInfo.outputPath('long-purpose.png') });
  page.once('dialog', (dialog) => dialog.accept(''));
  await page.getByRole('button', { name: '编辑工程用途', exact: true }).click();
  await expect(left.locator('.node-title')).toHaveText('工程用途left_ref');
  expect((await left.boundingBox()).width).toBeCloseTo(initial.width, 1);
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect(page.locator('.status')).toContainText(`已保存 ${name}`);
  saved = await (await request.get(`/api/projects/${name}`)).json();
  expect(saved.graph.nodes.find((node) => node.id === 'left_ref').label).toBeUndefined();

  const popupPromise = page.waitForEvent('popup');
  await page.getByRole('button', { name: '独立窗口', exact: true }).click();
  const popup = await popupPromise;
  await popup.getByRole('button', { name: '复制讨论引用', exact: true }).click();
  await expect.poll(() => popup.evaluate(() => window.copiedIdentity)).toContain('实例路径：main/left_ref');
  await popup.getByRole('button', { name: '收回侧栏', exact: true }).click();
  const acquired = await page.request.post('/api/editor/acquire', { data: { takeover: true } });
  const { token } = await acquired.json();
  try {
    await expect(page.locator('.edit-lease-status')).toHaveClass(/readonly/, { timeout: 15000 });
    await expect(page.getByRole('button', { name: '编辑工程用途', exact: true })).toBeDisabled();
    await expect(page.getByRole('button', { name: '复制讨论引用', exact: true })).toBeEnabled();
    await page.locator('.selection-context .identity-details summary').click();
    await expect(page.getByRole('textbox', { name: '实例 ID', exact: true })).toBeEnabled();
  } finally { await page.request.post('/api/editor/release', { headers: { 'X-Orpheus-Edit-Token': token } }); }
});

test('拖拽缩小节点尊重身份区最小尺寸，标题不会溢出到端口区外', async ({ page }) => {
  const node = page.locator('.react-flow__node[data-id="left_ref"]');
  await node.locator('.node-title').click();
  const handle = node.locator('.react-flow__resize-control.handle.bottom.right');
  await expect(handle).toBeVisible();
  const corner = await handle.boundingBox();
  await page.mouse.move(corner.x + corner.width / 2, corner.y + corner.height / 2);
  await page.mouse.down();
  await page.mouse.move(corner.x - 180, corner.y - 100, { steps: 8 });
  await page.mouse.up();
  const size = await node.evaluate((element) => {
    const box = element.getBoundingClientRect();
    const header = element.querySelector('.node-header').getBoundingClientRect();
    const scale = new DOMMatrixReadOnly(getComputedStyle(element.closest('.react-flow__viewport')).transform).a;
    return { width: box.width / scale, height: box.height / scale, overflow: header.right - box.right };
  });
  expect(size.width).toBeGreaterThanOrEqual(259.5);
  expect(size.height).toBeGreaterThanOrEqual(119.5);
  expect(size.overflow).toBeLessThanOrEqual(0.5);
});
