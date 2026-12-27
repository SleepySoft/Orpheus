const { test, expect } = require('./editor-test');

test.use({ viewport: { width: 1600, height: 1000 } });
const name = `e2e_inspector_${Date.now()}`;
test.beforeAll(async ({ request }) => {
  expect((await request.post('/api/projects', { data: { name } })).ok()).toBeTruthy();
  const document = {
    version: '0.1.0', metadata: { name }, sample_rate: 48000, block_size: 128,
    graph: { nodes: [{ id: 'module_instance', component: 'sub:mix', params: {}, position: { x: 100, y: 100 } }], connections: [] },
    subcomponents: [{ id: 'mix', name: '节目混音模块',
      ports: [{ id: 'ehc_packed_data', direction: 'input', maps_to: 'harmonic_processing:in' },
        { id: 'input', direction: 'input', maps_to: 'gain_a:in' }, { id: 'output', direction: 'output', maps_to: 'gain_a:out' }],
      public_parameters: [{ id: 'level', direction: 'input', maps_to: 'gain_a:gain_db', type: 'float', default: 0 }],
      graph: { nodes: [
        { id: 'harmonic_processing', component: 'orpheus.builtin.gain', params: {}, position: { x: 100, y: 400 } },
        { id: 'gain_a', component: 'orpheus.builtin.gain', label: '节目增益', params: { channels: 2, gain_db: -3 }, position: { x: 100, y: 100 } },
        { id: 'gain_b', component: 'orpheus.builtin.gain', label: '参考增益', params: { channels: 2, gain_db: -6 }, position: { x: 500, y: 100 } },
      ], connections: [] } }],
  };
  expect((await request.put(`/api/projects/${name}`, { data: document })).ok()).toBeTruthy();
});
test.afterAll(async ({ request }) => { await request.delete(`/api/projects/${name}`); });

test('模块与实例范围分开，选中切换、公开定位和独立窗口保持一致', async ({ page, request }, testInfo) => {
  await page.route('**/api/devices', (route) => route.fulfill({ json: { capture: [], playback: [] } }));
  await page.route('**/api/projects', (route) => route.request().method() === 'GET'
    ? route.fulfill({ json: [{ name }] }) : route.continue());
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto('/');
  await expect(page.getByText(`已打开工程 ${name}`, { exact: true })).toBeVisible();
  await page.getByRole('checkbox', { name: '自动保存', exact: true }).uncheck();
  await page.locator('.react-flow__node[data-id="module_instance"] .node-title').dblclick();
  const moduleTab = page.getByRole('tab', { name: /模块属性/ });
  const componentTab = page.getByRole('tab', { name: /组件属性/ });
  await expect(moduleTab).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByRole('heading', { name: '模块对外端口' })).toBeVisible();
  await page.setViewportSize({ width: 1280, height: 800 });
  const row = page.locator('.audio-export-row').filter({ hasText: 'ehc_packed_data' });
  const mapping = await row.locator('.subport-maps').boundingBox();
  const role = await row.locator('select').boundingBox();
  expect(mapping.y).toBeGreaterThanOrEqual(role.y + role.height);
  expect(mapping.width).toBeGreaterThan(180);
  expect(mapping.height).toBeLessThan(24);
  await row.locator('select').click({ trial: true });
  await row.locator('.subport-del').click({ trial: true });
  await page.setViewportSize({ width: 1600, height: 1000 });
  const gainA = page.locator('.react-flow__node[data-id="gain_a"]');
  const gainB = page.locator('.react-flow__node[data-id="gain_b"]');
  await gainA.locator('.node-title').click();
  await expect(componentTab).toHaveAttribute('aria-selected', 'true');
  await expect(page.locator('.selection-context')).toContainText('节目增益');
  await expect(page.getByRole('heading', { name: '模块对外端口' })).not.toBeVisible();
  await page.locator('.selection-context .identity-details summary').click();
  await expect(page.getByRole('textbox', { name: '实例 ID', exact: true })).toHaveValue('gain_a');
  const gainField = page.locator('.sidebar [data-interface="parameter:gain_db"] input[type="number"]');
  await gainField.fill('-9');
  await gainField.blur();
  await expect(componentTab).toBeInViewport();
  await expect(moduleTab).toBeInViewport();
  await moduleTab.click();
  await expect(page.locator('.module-context')).toContainText('节目混音模块');
  await expect(page.locator('.sidebar')).not.toBeVisible();
  await componentTab.click();
  await expect(gainField).toHaveValue('-9');
  await page.screenshot({ path: testInfo.outputPath('component-scope.png') });
  await moduleTab.click();
  await gainB.locator('.node-title').click();
  await expect(componentTab).toHaveAttribute('aria-selected', 'true');
  await page.locator('.selection-context .identity-details summary').click();
  await expect(page.getByRole('textbox', { name: '实例 ID', exact: true })).toHaveValue('gain_b');
  await gainA.getByTitle(/导出输出 output：点击定位接口定义/).click();
  await expect(moduleTab).toHaveAttribute('aria-selected', 'true');
  await expect(page.locator('.subport-row.export-highlight')).toContainText('output');
  await expect(gainA.locator('[data-port="out"]')).toHaveClass(/export-endpoint-highlight/);
  await page.getByTitle('定位内部端口 gain_a:in', { exact: true }).click();
  await expect(moduleTab).toHaveAttribute('aria-selected', 'true');
  await expect(gainA.locator('[data-port="in"]')).toHaveClass(/export-endpoint-highlight/);
  await expect(gainA.locator('[data-port="out"]')).not.toHaveClass(/export-endpoint-highlight/);
  await expect(gainB.locator('.export-endpoint-highlight')).toHaveCount(0);
  await page.getByTitle('定位内部参数 gain_a:gain_db', { exact: true }).click();
  await expect(gainA.locator('[data-parameter="gain_db"]')).toHaveClass(/export-endpoint-highlight/);
  await expect(gainA.locator('[data-port="in"]')).not.toHaveClass(/export-endpoint-highlight/);
  await page.screenshot({ path: testInfo.outputPath('module-scope.png') });
  const popupPromise = page.waitForEvent('popup');
  await page.getByRole('button', { name: '独立窗口', exact: true }).click();
  const popup = await popupPromise;
  await expect(popup.getByRole('tab', { name: /模块属性/ })).toHaveAttribute('aria-selected', 'true');
  await popup.getByTitle('定位内部端口 gain_a:out', { exact: true }).click();
  await expect(gainA.locator('[data-port="out"]')).toHaveClass(/export-endpoint-highlight/);
  await expect(gainA.locator('[data-parameter="gain_db"]')).toHaveCount(0);
  await popup.getByRole('tab', { name: /组件属性/ }).click();
  await expect(popup.locator('.selection-context')).toBeVisible();
  await popup.getByRole('button', { name: '收回侧栏', exact: true }).click();
  await expect(componentTab).toHaveAttribute('aria-selected', 'true');
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect(page.getByText(new RegExp(`已保存 ${name}`))).toBeVisible();
  const saved = await (await request.get(`/api/projects/${name}`)).json();
  expect(saved.subcomponents[0].graph.nodes.find((node) => node.id === 'gain_a').params.gain_db).toBe(-9);
  expect(saved.subcomponents[0].ports).toHaveLength(3);
  expect(saved.subcomponents[0].public_parameters[0].default).toBe(0);
  expect(saved.layout?.node_ui?.['sub:mix']?.gain_a?.exposedParameters || []).not.toContain('gain_db');
  expect(saved.graph.nodes[0].params).toEqual({});
  expect(errors).toEqual([]);
});

test('导出端口与公开参数删除必须确认，取消保留映射，确认只移除公开定义', async ({ page, request }) => {
  await page.route('**/api/devices', (route) => route.fulfill({ json: { capture: [], playback: [] } }));
  await page.route('**/api/projects', (route) => route.request().method() === 'GET'
    ? route.fulfill({ json: [{ name }] }) : route.continue());
  await page.goto('/');
  await expect(page.getByText(`已打开工程 ${name}`, { exact: true })).toBeVisible();
  await page.getByRole('checkbox', { name: '自动保存', exact: true }).uncheck();
  await page.locator('.react-flow__node[data-id="module_instance"] .node-title').dblclick();
  const outputRow = page.locator('.audio-export-row').filter({ has: page.locator('.subport-id', { hasText: /^output$/ }) });
  page.once('dialog', async (dialog) => {
    expect(dialog.type()).toBe('confirm');
    expect(dialog.message()).toContain('output');
    expect(dialog.message()).toContain('gain_a:out');
    expect(dialog.message()).toContain('所有实例');
    await dialog.dismiss();
  });
  await outputRow.getByTitle('删除端口', { exact: true }).click();
  await expect(outputRow).toBeVisible();
  page.once('dialog', (dialog) => dialog.accept());
  await outputRow.getByTitle('删除端口', { exact: true }).click();
  await expect(outputRow).toHaveCount(0);
  await expect(page.locator('.react-flow__node[data-id="gain_a"]')).toBeVisible();

  const popupPromise = page.waitForEvent('popup');
  await page.getByRole('button', { name: '独立窗口', exact: true }).click();
  const popup = await popupPromise;
  const parameterRow = popup.locator('.control-export-row');
  popup.once('dialog', async (dialog) => {
    expect(dialog.message()).toContain('level');
    await dialog.dismiss();
  });
  await parameterRow.getByTitle('删除公开参数', { exact: true }).click();
  await expect(parameterRow).toBeVisible();
  popup.once('dialog', (dialog) => dialog.accept());
  await parameterRow.getByTitle('删除公开参数', { exact: true }).click();
  await expect(parameterRow).toHaveCount(0);
  await popup.getByRole('button', { name: '收回侧栏', exact: true }).click();
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect(page.getByText(new RegExp(`已保存 ${name}`))).toBeVisible();
  const saved = await (await request.get(`/api/projects/${name}`)).json();
  expect(saved.subcomponents[0].ports.map((port) => port.id)).toEqual(['ehc_packed_data', 'input']);
  expect(saved.subcomponents[0].public_parameters || []).toEqual([]);
  expect(saved.subcomponents[0].graph.nodes.map((node) => node.id)).toEqual(['harmonic_processing', 'gain_a', 'gain_b']);
  expect(saved.subcomponents[0].graph.nodes.find((node) => node.id === 'gain_a').params).toHaveProperty('gain_db');
});
