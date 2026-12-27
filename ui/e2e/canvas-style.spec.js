const { test, expect } = require('./editor-test');

test.use({ viewport: { width: 1280, height: 800 } });
const name = `e2e_canvas_style_${Date.now()}`;
test.beforeAll(async ({ request }) => {
  expect((await request.post('/api/projects', { data: { name } })).ok()).toBeTruthy();
  expect((await request.put(`/api/projects/${name}`, { data: {
    version: '0.1.0', metadata: { name }, sample_rate: 48000, block_size: 128,
    graph: { nodes: [
      { id: 'source', component: 'orpheus.builtin.signal_gen', label: '测试音源',
        params: { channels: 2 }, position: { x: 0, y: 0 } },
      { id: 'gain', component: 'orpheus.builtin.gain', label: '输出音量',
        params: { channels: 2 }, position: { x: 450, y: 0 } },
    ], connections: [{ from: 'source:out', to: 'gain:in' }] },
  } })).ok()).toBeTruthy();
});
test.afterAll(async ({ request }) => { await request.delete(`/api/projects/${name}`); });

test('小屏切换只改变画布密度，端口连线对齐，经典风格可恢复且偏好可持久化', async ({ page, request }, testInfo) => {
  await page.route('**/api/devices', (route) => route.fulfill({ json: { capture: [], playback: [] } }));
  await page.route('**/api/projects', (route) => route.request().method() === 'GET'
    ? route.fulfill({ json: [{ name }] }) : route.continue());
  await page.goto('/');
  await expect(page.getByText(`已打开工程 ${name}`, { exact: true })).toBeVisible();
  await page.getByRole('checkbox', { name: '自动保存', exact: true }).uncheck();
  const picker = page.getByRole('combobox', { name: '画布图形风格' });
  const node = page.locator('.react-flow__node[data-id="gain"]');
  const measure = () => node.evaluate((element) => {
    const box = element.getBoundingClientRect();
    const scale = new DOMMatrixReadOnly(getComputedStyle(element.closest('.react-flow__viewport')).transform).a;
    return { width: box.width / scale, height: box.height / scale };
  });
  await expect(picker).toHaveValue('classic');
  const audio = node.locator('[data-port="in"] .ch-badge');
  await expect(audio.locator('strong')).toHaveText('2ch × 128帧');
  await expect(audio.locator('span')).toHaveText('f32 · 48000Hz');
  await node.locator('.node-title').click();
  const sidebar = page.locator('.selection-context');
  await expect(sidebar).toBeVisible();
  const sidebarBefore = await sidebar.boundingBox();
  const documentBefore = await (await request.get(`/api/projects/${name}`)).json();
  const classic = await measure();
  await page.screenshot({ path: testInfo.outputPath('classic-1280.png') });
  await picker.selectOption('compact');
  await expect(page.locator('.canvas')).toHaveClass(/canvas-style-compact/);
  await expect.poll(async () => (await measure()).width).toBeLessThan(classic.width * 0.9);
  expect((await measure()).height).toBeLessThan(classic.height * 0.8);
  await expect(node.locator('.node-title')).toHaveText('工程用途输出音量');
  await expect(node.locator('.node-subtitle')).toContainText('组件名称');
  await expect(node.locator('.ch-badge').first()).toContainText('2ch');
  await expect(node.locator('[data-port="in"]')).toHaveAttribute('title', /audio.*128帧/);
  expect(await sidebar.boundingBox()).toEqual(sidebarBefore);
  // 通过 SVG 的实际屏幕坐标验证缩小后连线仍连接到端口，而非旧锚点。
  const checkAnchor = () => expect.poll(() => page.evaluate(() => {
    const path = document.querySelector('.audio-edge-path .react-flow__edge-path');
    const target = document.querySelector('[data-id="gain"] [data-port="in"] .react-flow__handle');
    if (!path || !target) return 999;
    const point = path.getPointAtLength(path.getTotalLength()).matrixTransform(path.getScreenCTM());
    const box = target.getBoundingClientRect();
    // React Flow 的 Left 端口终点位于圆点外缘中点。
    return Math.hypot(point.x - box.x, point.y - box.y - box.height / 2);
  })).toBeLessThan(2);
  await checkAnchor();
  await page.screenshot({ path: testInfo.outputPath('compact-1280.png') });
  const compact = await measure();
  const canvas = page.locator('.canvas');
  const before = await canvas.boundingBox();
  await picker.selectOption('minimal');
  await expect(page.locator('.side-toggle-right')).toHaveText('属性');
  await expect.poll(async () => (await canvas.boundingBox()).width).toBeGreaterThan(before.width + 300);
  expect((await canvas.boundingBox()).height).toBeGreaterThan(before.height);
  expect((await measure()).width).toBeLessThan(compact.width);
  await expect(node.locator('.node-title')).toContainText('输出音量');
  await expect(node.locator('.minimal-ch').first()).toHaveText('2ch');
  await expect(page.locator('.react-flow__minimap')).toBeHidden();
  await checkAnchor();
  await page.locator('.side-toggle-right').click();
  await expect(sidebar).toBeVisible();
  await page.locator('.side-toggle-right').click();
  expect(await (await request.get(`/api/projects/${name}`)).json()).toEqual(documentBefore);
  await picker.selectOption('classic');
  await expect(sidebar).toBeVisible();
  await expect.poll(() => canvas.boundingBox()).toEqual(before);
  await expect.poll(async () => (await measure()).width).toBeCloseTo(classic.width, 1);
  expect((await measure()).height).toBeCloseTo(classic.height, 1);
  await picker.selectOption('compact');
  await page.reload();
  await expect(picker).toHaveValue('compact');
  await expect(node.locator('.node-title')).toContainText('输出音量');
});

test('同层端口双向悬停预览，固定后不被其他端口覆盖，Esc 关闭', async ({ page }) => {
  await page.route('**/api/projects', route => route.fulfill({ json: [{ name }] }));
  await page.goto('/');
  const input = page.locator('[data-id="gain"] [data-port="in"]');
  const output = page.locator('[data-id="source"] [data-port="out"]');
  const trace = page.locator('.port-trace-ghost');
  await output.hover();
  await expect(trace).toContainText('下游真实接点 · 1');
  await expect(trace.locator('.port-trace-target')).toHaveText('gain.in');
  // 端口仍在指针下，点选节点也应清除临时预览，避免切页后浮窗残留。
  await output.click();
  await expect(trace).toBeHidden();
  await input.hover();
  await expect(trace).toContainText('上游真实接点 · 1');
  await expect(trace.locator('.port-trace-target')).toHaveText('source.out');
  await input.locator('.port-trace-badge').click();
  await expect(trace).toHaveClass(/pinned/);
  await output.hover();
  await expect(trace).toContainText('真实连线');
  await expect(trace.locator('.port-trace-target')).toHaveText('source.out');
  await page.keyboard.press('Escape');
  await expect(trace).toBeHidden();
});
