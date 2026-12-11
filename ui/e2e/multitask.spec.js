const { test, expect } = require('./editor-test');

test.use({ viewport: { width: 1920, height: 1080 } });

const projectName = `e2e_multitask_${Date.now()}`;
let createdProject = false;

async function expectControlLeadAtBorder(row, direction) {
  const inactiveContent = await row.evaluate((element, side) => (
    getComputedStyle(element, side === 'input' ? '::after' : '::before').content
  ), direction);
  expect(inactiveContent).toBe('none');
  const error = await row.evaluate((element, side) => {
    const nodeBox = element.closest('.orpheus-node').getBoundingClientRect();
    const rowBox = element.getBoundingClientRect();
    const viewport = element.closest('.react-flow__viewport');
    const scale = new DOMMatrixReadOnly(getComputedStyle(viewport).transform).a;
    const style = getComputedStyle(element, side === 'input' ? '::before' : '::after');
    const width = parseFloat(style.width);
    const endpoint = side === 'input'
      ? rowBox.left + (parseFloat(style.left) + width) * scale
      : rowBox.right - (parseFloat(style.right) + width) * scale;
    const boundary = side === 'input' ? nodeBox.left : nodeBox.right;
    return Math.abs(endpoint - boundary) / scale;
  }, direction);
  expect(error).toBeLessThan(0.25);
}

const project = {
  version: '0.1.0',
  metadata: { name: projectName },
  sample_rate: 48000,
  block_size: 128,
  buffer_size: 0,
  double_bank: 'auto',
  target: 'auto',
  bridges: [{
    id: 'debug_uart', transport: 'uart', codec: 'olink', enabled: true,
    params: { resource: 'uart2', baud: 921600, probe_interval_ms: 200 },
    position: { x: 850, y: 300 },
  }],
  tasks: [
    { id: 'producer', name: 'Producer', sample_rate: 48000, block_size: 24, priority: 1 },
    { id: 'consumer', name: 'Consumer', sample_rate: 48000, block_size: 32, priority: 0 },
  ],
  lesson: {
    title: '多任务检查',
    steps: [{ title: '确认节点', body: '检查 gain_node 组件。' }],
    checks: [{
      id: 'gain', label: 'Gain 节点存在', type: 'node_component',
      node: 'gain_node', component: 'orpheus.builtin.gain',
    }],
  },
  graph: {
    nodes: [
      {
        id: 'src', component: 'orpheus.builtin.signal_gen', task: 'producer',
        params: { frequency: 440, amplitude: 0.2, channels: 1 }, position: { x: 20, y: 80 },
      },
      {
        id: 'meter', component: 'orpheus.builtin.level_detect', task: 'producer',
        params: { channels: 1 }, position: { x: 220, y: 80 },
      },
      {
        id: 'chain1', component: 'sub:chain', task: 'producer',
        params: { gain: -6 }, position: { x: 430, y: 80 },
      },
      {
        id: 'sink', component: 'orpheus.builtin.null_sink', task: 'producer',
        params: { channels: 1 }, position: { x: 650, y: 80 },
      },
      {
        id: 'gain_node', component: 'orpheus.builtin.gain', task: 'producer',
        params: { gain_db: 0, channels: 1 }, position: { x: 260, y: 300 },
      },
    ],
    connections: [
      { from: 'src:out', to: 'meter:in' },
      { from: 'meter:out', to: 'chain1:in' },
      { from: 'chain1:out', to: 'sink:in' },
    ],
  },
  control_connections: [{ from: 'meter:level', to: 'chain1:gain' }],
  subcomponents: [{
    id: 'chain', name: 'Gain Chain',
    ports: [
      { id: 'in', direction: 'input', maps_to: 'gain:in' },
      { id: 'out', direction: 'output', maps_to: 'gain:out' },
    ],
    public_parameters: [
      {
        id: 'gain', name: '增益', direction: 'input', maps_to: 'gain:gain_db',
        type: 'float', default: -6, update_policy: 'smoothed',
        bindable: true,
      },
      {
        id: 'level', name: '电平', direction: 'output', maps_to: 'observer:level',
        type: 'float', update_policy: 'immediate',
        control_source: true,
      },
    ],
    graph: {
      nodes: [
        {
          id: 'gain', component: 'orpheus.builtin.gain', task: 'producer',
          params: { gain_db: -6, channels: 1 }, position: { x: 160, y: 120 },
        },
        {
          id: 'observer', component: 'orpheus.builtin.level_detect', task: 'producer',
          params: { channels: 1 }, position: { x: 700, y: 120 },
        },
      ],
      connections: [{ from: 'gain:out', to: 'observer:in' }],
    },
  }],
};

test.beforeAll(async ({ request }) => {
  const existing = await request.get(`/api/projects/${projectName}`);
  expect(existing.status()).toBe(404);
  const created = await request.post('/api/projects', { data: { name: projectName } });
  expect(created.ok()).toBeTruthy();
  createdProject = true;
  const saved = await request.put(`/api/projects/${projectName}`, { data: project });
  expect(saved.ok()).toBeTruthy();
});

test.afterAll(async ({ request }) => {
  if (!createdProject) return;
  const deleted = await request.delete(`/api/projects/${projectName}`);
  expect(deleted.ok()).toBeTruthy();
  expect((await request.get(`/api/projects/${projectName}`)).status()).toBe(404);
});

test('配置 Task、区分链路并定位导出引脚', async ({ page, request }, testInfo) => {
  const blockedRequests = [];
  await page.route('**/api/**', async (route) => {
    const { pathname } = new URL(route.request().url());
    if (pathname.startsWith('/api/editor/')) return route.continue();
    const method = route.request().method();
    if (pathname === '/api/projects' && method === 'GET') {
      await route.fulfill({ json: [{ name: projectName }] });
      return;
    }
    const ownProject = pathname === `/api/projects/${projectName}`
      || pathname.startsWith(`/api/projects/${projectName}/`);
    if ((pathname.startsWith('/api/projects/') && !ownProject)
      || (!['GET', 'HEAD'].includes(method) && !ownProject)) {
      blockedRequests.push(`${method} ${pathname}`);
      await route.abort();
      return;
    }
    await route.continue();
  });
  await page.goto('/');
  await page.locator('.toolbar select').first().selectOption(projectName);
  await expect(page.getByText(`已打开工程 ${projectName}`)).toBeVisible();
  const paletteSearch = page.getByPlaceholder('搜索组件（中/英文模糊）');
  await paletteSearch.fill('访问桥');
  await expect(page.locator('.palette-item').filter({ hasText: '访问桥' })).toBeVisible();
  await paletteSearch.fill('orpheus.builtin.uart_link');
  await expect(page.locator('.palette-item-id').filter({ hasText: /^orpheus\.builtin\.uart_link$/ })).toHaveCount(0);
  await paletteSearch.fill('');
  const bridgeNode = page.locator('.react-flow__node').filter({ hasText: 'debug_uart' });
  await expect(bridgeNode).toBeVisible();
  await expect(bridgeNode.locator('.react-flow__handle')).toHaveCount(0);
  await bridgeNode.click();
  await expect(page.locator('.param-field').filter({ hasText: '所属 Task' })).toHaveCount(0);

  await page.getByRole('button', { name: '工程', exact: true }).click();
  await page.getByRole('button', { name: '工程设置', exact: true }).click();
  const modal = page.locator('.modal');
  await expect(modal.getByText('任务 (Task)')).toBeVisible();
  await modal.getByRole('button', { name: '新增 Task' }).click();
  await modal.getByRole('button', { name: '保存' }).click();

  await page.getByRole('button', { name: '构建与运行', exact: true }).click();
  const debugToggle = page.getByRole('checkbox', { name: '调试旁路', exact: true });
  await debugToggle.click();
  await expect(page.getByText('已开启并保存调试旁路')).toBeVisible();
  await page.reload();
  await page.locator('.toolbar select').first().selectOption(projectName);
  await expect(page.getByText(`已打开工程 ${projectName}`)).toBeVisible();
  await page.getByRole('button', { name: '构建与运行', exact: true }).click();
  await expect(page.getByRole('checkbox', { name: '调试旁路', exact: true })).toBeChecked();
  await page.keyboard.press('Escape');

  await page.getByRole('button', { name: '构建与运行', exact: true }).click();
  await page.getByRole('button', { name: '检查图', exact: true }).click();
  await expect(page.getByText(/图检查通过:.*调试旁路跳过 1 个节点/)).toBeVisible();

  await page.locator('.react-flow__node').filter({ hasText: 'gain_node' }).click();
  await page.locator('.param-field').filter({ hasText: '所属 Task' }).locator('select').selectOption('task_3');
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect(page.getByText(new RegExp(`已保存 ${projectName}`))).toBeVisible();

  const response = await request.get(`/api/projects/${projectName}`);
  expect(response.ok()).toBeTruthy();
  const saved = await response.json();
  expect(saved.tasks.map((task) => task.id)).toEqual(['producer', 'consumer', 'task_3']);
  expect(saved.graph.nodes.find((node) => node.id === 'gain_node').task).toBe('task_3');
  expect(saved.debug_mode).toBe(true);
  expect(saved.graph.nodes.some((node) => node.id === 'debug_uart')).toBe(false);
  expect(saved.bridges).toEqual([{
    id: 'debug_uart', transport: 'uart', codec: 'olink', enabled: true,
    params: { resource: 'uart2', baud: 921600, probe_interval_ms: 200 },
    position: { x: 850, y: 300 },
  }]);
  expect(saved.control_connections).toEqual([{ from: 'meter:level', to: 'chain1:gain' }]);

  await page.getByRole('button', { name: '帮助', exact: true }).click();
  await page.getByRole('button', { name: '工程教学', exact: true }).click();
  const lesson = page.locator('.lesson-panel');
  await expect(lesson.getByText('多任务检查')).toBeVisible();
  await lesson.getByRole('button', { name: '检查当前工程' }).click();
  await expect(lesson.getByText('1/1 项通过')).toBeVisible();
  await lesson.getByRole('button', { name: '关闭' }).click();

  await page.getByRole('button', { name: '视图', exact: true }).click();
  const controlToggle = page.getByRole('checkbox', { name: '控制链路', exact: true });
  await expect(controlToggle).not.toBeChecked();
  await expect(page.locator('.control-edge-path')).toHaveCount(1);
  await page.screenshot({ path: testInfo.outputPath('control-links-off.png'), fullPage: true });
  await controlToggle.check();
  await page.keyboard.press('Escape');
  await expect(page.locator('.node-controls')).toHaveCount(2);
  await expect(page.locator('.legend-control')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('control-links-on.png'), fullPage: true });
  await expect(page.locator('.control-edge-path')).toHaveCount(1);

  const chainInstance = page.locator('.react-flow__node').filter({ hasText: 'chain1' });
  await expect(chainInstance.locator('.export-pin, .export-control-pin')).toHaveCount(0);
  await chainInstance.dblclick();
  await expect(page.getByRole('tab', { name: 'chain1', exact: true, selected: true })).toBeVisible();
  await page.getByRole('button', { name: 'fit view', exact: true }).click();
  await page.getByRole('button', { name: 'zoom out', exact: true }).click();
  await page.getByRole('button', { name: 'zoom out', exact: true }).click();

  const internalGain = page.locator('.react-flow__node').filter({ hasText: 'gain' });
  const exportedInput = internalGain.locator('.export-input .export-handle');
  const exportedOutput = internalGain.locator('.export-output .export-handle');
  await expect(exportedInput).toBeVisible();
  await expect(exportedOutput).toBeVisible();
  const internalGainBox = await internalGain.locator('.orpheus-node').boundingBox();
  const flowScale = await internalGain.locator('.orpheus-node').evaluate((node) => (
    node.getBoundingClientRect().width / node.offsetWidth
  ));
  const inputBox = await exportedInput.boundingBox();
  const outputBox = await exportedOutput.boundingBox();
  expect((internalGainBox.x - (inputBox.x + inputBox.width / 2)) / flowScale).toBeGreaterThan(40);
  expect((outputBox.x + outputBox.width / 2 - (internalGainBox.x + internalGainBox.width)) / flowScale).toBeGreaterThan(40);
  await exportedInput.click();
  await expect(page.locator('.subports')).toBeVisible();
  await expect(page.locator('.subport-row.export-highlight').filter({ hasText: 'in' })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('audio-export-revealed.png'), fullPage: true });

  await exportedOutput.click();
  await expect(page.locator('.subport-row.export-highlight').filter({ hasText: 'out' })).toBeVisible();
  await expect(internalGain.locator('.export-control-input')).toHaveCount(0);
  await internalGain.locator('.node-title').click();
  const gainExposure = page.getByRole('checkbox', { name: '显露 exposedParameters:gain_db', exact: true });
  await expect(gainExposure).toBeEnabled();
  await expect(gainExposure).not.toBeChecked();
  await gainExposure.check();
  const exportedControlInput = internalGain.locator('.export-control-input .export-control-handle');
  const controlInputBox = await exportedControlInput.boundingBox();
  expect((internalGainBox.x - (controlInputBox.x + controlInputBox.width / 2)) / flowScale).toBeGreaterThan(30);
  await expectControlLeadAtBorder(internalGain.locator('.export-control-input'), 'input');
  await exportedControlInput.click();
  await expect(page.locator('.control-export-row.export-highlight').filter({ hasText: 'gain' })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('control-export-revealed.png'), fullPage: true });

  const observer = page.locator('.react-flow__node[data-id="observer"]');
  await expect(observer.locator('.export-control-output')).toHaveCount(0);
  await observer.locator('.node-title').click();
  await page.getByRole('checkbox', { name: '显露 exposedParameters:level', exact: true }).check();
  const controlOutputRow = observer.locator('.export-control-output');
  await controlOutputRow.locator('.export-control-handle').click();
  await expect(page.locator('.control-export-row.export-highlight').filter({ hasText: 'level' })).toBeVisible();
  const minZoom = 0.02; // 与画布配置一致，不能沿用 React Flow 的默认 0.5。
  for (let step = 0; step < 8; step += 1) {
    await expectControlLeadAtBorder(internalGain.locator('.export-control-input'), 'input');
    await expectControlLeadAtBorder(controlOutputRow, 'output');
    const previousZoom = await page.locator('.react-flow__viewport').evaluate(
      (element) => new DOMMatrixReadOnly(getComputedStyle(element).transform).a
    );
    const zoomOut = page.getByRole('button', { name: 'zoom out', exact: true });
    if (previousZoom <= minZoom + 0.0001) {
      await expect(zoomOut).toBeDisabled();
      break;
    }
    await zoomOut.click();
    await expect.poll(() => page.locator('.react-flow__viewport').evaluate(
      (element) => new DOMMatrixReadOnly(getComputedStyle(element).transform).a
    )).toBeCloseTo(Math.max(minZoom, previousZoom / 1.2), 3);
  }
  await expectControlLeadAtBorder(internalGain.locator('.export-control-input'), 'input');
  await expectControlLeadAtBorder(controlOutputRow, 'output');
  for (const platform of ['win', 'dsp', 'multi', 'other']) {
    await internalGain.locator('.orpheus-node').evaluate(
      (node, name) => node.classList.add(`platform-${name}`), platform
    );
    await expectControlLeadAtBorder(internalGain.locator('.export-control-input'), 'input');
    await internalGain.locator('.orpheus-node').evaluate(
      (node, name) => node.classList.remove(`platform-${name}`), platform
    );
  }
  expect(blockedRequests).toEqual([]);
});
