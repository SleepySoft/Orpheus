const { test, expect } = require('./editor-test');

test.use({ viewport: { width: 1600, height: 1000 } });

const audioPorts = [
  { id: 'in', type: 'audio', direction: 'input', channels: 'param:channels' },
  { id: 'out', type: 'audio', direction: 'output', channels: 'param:channels' },
];
const components = [
  { id: 'orpheus.builtin.task_source', name: '纯任务驱动源', clock_source: true,
    ports: [], parameters: [{ id: 'frequency_hz', type: 'int', default: 1500 }] },
  { id: 'orpheus.builtin.host_audio', name: '宿主音频缓冲接口', ports: audioPorts,
    parameters: [{ id: 'channels', type: 'int', default: 2 }, { id: 'mode', type: 'int', default: 0 }] },
  { id: 'orpheus.builtin.gain', name: '增益', ports: audioPorts,
    parameters: [{ id: 'channels', type: 'int', default: 2 }] },
];

const triggerIn = { id: 'in', type: 'trigger', direction: 'input', process: true };
const triggerOut = { id: 'out', type: 'trigger', direction: 'output', drive_port_no: 1 };
const document = {
  version: '1.0.0', metadata: { name: 'drive-buffer-preview' },
  flow_mode: 'task_sequence', block_size: 32, sample_rate: 48000,
  graph: {
    nodes: [
      { id: 'clock', component: 'orpheus.builtin.task_source',
        params: { frequency_hz: 1500 }, position: { x: 100, y: 100 } },
      { id: 'host_in', component: 'orpheus.builtin.host_audio',
        params: { channels: 30, mode: 0 }, position: { x: 600, y: 100 } },
      { id: 'gain', component: 'orpheus.builtin.gain',
        params: { channels: 30 }, position: { x: 1100, y: 100 } },
      { id: 'host_out', component: 'orpheus.builtin.host_audio',
        params: { channels: 22, mode: 1 }, position: { x: 600, y: 400 } },
    ],
    connections: [],
  },
  drive_connections: [],
};

async function dragBetween(page, source, target) {
  const from = await source.boundingBox();
  const to = await target.boundingBox();
  expect(from).not.toBeNull();
  expect(to).not.toBeNull();
  await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
  await page.mouse.down();
  await page.mouse.move(to.x + to.width / 2, to.y + to.height / 2, { steps: 20 });
  await page.mouse.up();
}

test('源本体连接普通组件本体，退出后仍可连接PCM，保存两种独立声明', async ({ page }) => {
  let saved;
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.route('**/api/**', async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path.startsWith('/api/editor/')) return route.continue();
    if (request.method() === 'PUT' && path === '/api/projects/drive-buffer-preview') {
      saved = request.postDataJSON();
      await route.fulfill({ json: { revision: '"fixture"' } });
      return;
    }
    if (request.method() !== 'GET') {
      await route.abort();
      return;
    }
    let data;
    if (path === '/api/projects') data = [{ name: 'drive-buffer-preview' }];
    else if (path === '/api/components' || path.endsWith('/components')) data = components;
    else if (path === '/api/examples') data = [];
    else if (path === '/api/devices') data = { capture: [], playback: [] };
    else if (path.endsWith('/node_notes')) data = { notes: {} };
    else if (path.endsWith('/revision')) data = { revision: '"fixture"' };
    else if (path.endsWith('/rt/status')) data = { running: false, logs: [], probes: {} };
    else if (path === '/api/projects/drive-buffer-preview') data = document;
    else {
      await route.fulfill({ status: 404, json: { detail: `未模拟的请求：${path}` } });
      return;
    }
    await route.fulfill({ json: data, headers: { etag: '"fixture"' } });
  });
  await page.goto('/');
  await expect(page.getByRole('dialog', { name: '正在载入工程' })).toHaveCount(0);
  await page.getByRole('checkbox', { name: '自动保存', exact: true }).uncheck();
  const clock = page.locator('.react-flow__node[data-id="clock"]');
  const input = page.locator('.react-flow__node[data-id="host_in"]');
  const output = page.locator('.react-flow__node[data-id="host_out"]');
  const gain = page.locator('.react-flow__node[data-id="gain"]');
  await expect(clock).toContainText('先勾选工具栏「驱动连线」');
  await expect(input.locator('.audio-port-row')).toHaveCount(0);
  await input.locator('.node-title').click();
  await page.getByRole('checkbox', { name: '显露 exposedPorts:out', exact: true }).check();
  await output.locator('.node-title').click();
  await page.getByRole('checkbox', { name: '显露 exposedPorts:in', exact: true }).check();
  await gain.locator('.node-title').click();
  await page.getByRole('checkbox', { name: '显露 exposedPorts:in', exact: true }).check();
  await expect(input.locator('.source-buffer-summary')).toContainText('输入 Buffer');
  await expect(input.locator('.source-buffer-summary')).toContainText('30ch × 32帧');
  await expect(output.locator('.source-buffer-summary')).toContainText('输出 Buffer');
  await expect(output.locator('.source-buffer-summary')).toContainText('22ch × 32帧');
  await expect(input).toContainText('独立驱动');
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect.poll(() => saved).toBeTruthy();
  await expect(page.locator('.status')).toContainText('已保存 drive-buffer-preview');
  saved = undefined;

  await page.getByRole('checkbox', { name: '驱动连线', exact: true }).check();
  await expect(clock).toContainText('拖向目标组件本体，松手连接');
  const source = clock.locator('.drive-source-marker');
  const pane = await page.locator('.react-flow__pane').boundingBox();
  const box = await source.boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.mouse.move(pane.x + 15, pane.y + 15, { steps: 20 });
  await page.mouse.up();
  await expect(page.locator('.react-flow__edge')).toHaveCount(0);
  await expect(page.getByText('驱动入口未连接：请拖向可执行组件本体', { exact: true })).toBeVisible();

  await dragBetween(page, source, input.locator('.node-title'));
  await expect(page.locator('.react-flow__edge-drive')).toHaveCount(1);
  await expect(input.locator('.drive-domain-dot')).toHaveCount(1);
  await page.getByRole('checkbox', { name: '驱动连线', exact: true }).uncheck();
  await dragBetween(page, input.locator('[data-handleid="out"]'), gain.locator('[data-handleid="in"]'));
  await expect(page.locator('.react-flow__edge')).toHaveCount(2);
  await expect(page.locator('.react-flow__edge-drive')).toHaveCount(1);
  await expect(gain.locator('.drive-domain-dot')).toHaveCount(1);
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect.poll(() => saved).toBeTruthy();
  expect(saved.drive_connections).toEqual([{ from: 'clock:out', to: 'host_in:in' }]);
  expect(saved.graph.connections).toEqual([{ from: 'host_in:out', to: 'gain:in' }]);
  expect(errors).toEqual([]);
});

test('顺序调用在两端显示同号接点，重新编号并保存', async ({ page }) => {
  const name = 'drive-sequence-preview';
  const catalog = [...components,
    { id: 'orpheus.builtin.trigger_divider', name: '触发分频器', declared_interfaces: true,
      ports: [triggerIn, triggerOut], parameters: [{ id: 'factor', default: 2, type: 'int' }] },
    { id: 'test.step', name: '处理', declared_interfaces: true, ports: [triggerIn], parameters: [] }];
  const call = (node) => ({ from: 'sequence:out', to: `${node}:in` });
  let persisted = { ...document, metadata: { name },
    graph: { connections: [], nodes: [
      { id: 'sequence', component: 'orpheus.builtin.trigger_divider',
        params: { factor: 1 }, position: { x: 0, y: 0 } },
      ...['alpha', 'bravo', 'charlie', 'delta'].map((id, i) => ({
        id, label: id, component: 'test.step', position: { x: 500, y: 50 + i * 150 },
      })),
    ] },
    drive_connections: [call('alpha'), call('bravo')] };
  await page.route('**/api/**', async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path.startsWith('/api/editor/')) return route.continue();
    if (request.method() === 'PUT' && path === `/api/projects/${name}`) {
      persisted = request.postDataJSON();
      return route.fulfill({ json: { revision: '"fixture"' } });
    }
    let result;
    if (path === '/api/projects') result = [{ name }];
    else if (path === `/api/projects/${name}`) result = persisted;
    else if (path === '/api/components' || path.endsWith('/components')) result = catalog;
    else if (path.endsWith('/revision')) result = { revision: '"fixture"' };
    else if (path.endsWith('/node_notes')) result = { notes: {} };
    else if (path.endsWith('/rt/status')) result = { running: false, logs: [], probes: {} };
    else if (path === '/api/examples') result = [];
    else if (path === '/api/devices') result = { capture: [], playback: [] };
    else return route.fulfill({ status: 404, json: { detail: path } });
    return route.fulfill({ json: result, headers: { etag: '"fixture"' } });
  });
  await page.goto('/');
  const panel = page.getByRole('region', { name: '顺序调用' });
  const source = panel.locator('.drive-step-tag');
  const target = page.locator('.drive-step-target');
  await expect(source).toHaveText(['Step 01', 'Step 02']);
  await expect(panel.locator('li .drive-step-handle')).toHaveCount(2);
  await expect(target).toHaveText(['Step 01', 'Step 02']);
  const targetPosition = async (step) => {
    const tag = await target.getByText(step, { exact: true }).boundingBox();
    return tag.y + tag.height / 2;
  };
  const inputPosition = async (id) => {
    const input = await page.locator(`[data-id="${id}"] [data-handleid="in"]`).boundingBox();
    return input.y + input.height / 2;
  };
  expect(Math.abs(await targetPosition('Step 01') - await inputPosition('alpha'))).toBeLessThan(2);
  expect(Math.abs(await targetPosition('Step 02') - await inputPosition('bravo'))).toBeLessThan(2);
  expect(await targetPosition('Step 01')).toBeLessThan(await targetPosition('Step 02'));
  await expect(page.locator('.react-flow__edge-drive .react-flow__edge-path')).toHaveCount(0);
  await page.getByRole('checkbox', { name: '自动保存', exact: true }).uncheck();
  const connectStep = async (pin, id) => {
    const from = await pin.boundingBox();
    await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
    await page.mouse.down();
    await page.mouse.move(from.x + from.width + 10, from.y + from.height / 2);
    const candidate = page.locator(`[data-id="${id}"] .drive-step-candidate`);
    await expect(candidate).toBeVisible();
    const to = await candidate.boundingBox();
    await page.mouse.move(to.x + to.width / 2, to.y + to.height / 2, { steps: 10 });
    await page.mouse.up();
  };
  await connectStep(panel.locator('.drive-sequence-add .drive-step-handle'), 'charlie');
  await expect(source.last()).toHaveAttribute('aria-label', 'Step 03：charlie · in');
  await connectStep(panel.locator('li .drive-step-handle').last(), 'delta');
  await expect(source.last()).toHaveAttribute('aria-label', 'Step 03：delta · in');
  await source.last().dragTo(source.first());
  await expect(source.first()).toHaveAttribute('aria-label', 'Step 01：delta · in');
  await panel.getByRole('button', { name: '移除 alpha · in' }).click();
  await page.getByRole('button', { name: '保存', exact: true }).click();
  await expect.poll(() => persisted.drive_connections).toEqual([call('delta'), call('bravo')]);
  expect(persisted.graph.connections).toEqual([]);
  await page.reload();
  await expect(source.first()).toHaveAttribute('aria-label', 'Step 01：delta · in');
  await expect(target).toHaveText(['Step 01', 'Step 02']);
  expect(Math.abs(await targetPosition('Step 01') - await inputPosition('delta'))).toBeLessThan(2);
});
