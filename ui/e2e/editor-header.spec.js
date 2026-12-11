const { test, expect } = require('./editor-test');

const name = `e2e_header_${Date.now()}`;
const longName = `${name}_用于验证工程名称很长时工具栏仍保持固定布局的音频学习工程`;
const project = (projectName) => ({
  version: '0.1.0', metadata: { name: projectName }, sample_rate: 48000, block_size: 128,
  graph: { nodes: [
    { id: 'a', component: 'orpheus.builtin.gain', label: '输入增益', params: { channels: 2, gain_db: 0 }, position: { x: 100, y: 100 } },
    { id: 'b', component: 'orpheus.builtin.gain', label: '输出增益', params: { channels: 2, gain_db: 0 }, position: { x: 500, y: 100 } },
  ], connections: [{ from: 'a:out', to: 'b:in' }] },
});
test.beforeAll(async ({ request }) => {
  for (const projectName of [name, longName]) {
    expect((await request.post('/api/projects', { data: { name: projectName } })).ok()).toBeTruthy();
    expect((await request.put(`/api/projects/${projectName}`, { data: project(projectName) })).ok()).toBeTruthy();
  }
});
test.afterAll(async ({ request }) => {
  for (const projectName of [name, longName]) await request.delete(`/api/projects/${projectName}`);
});

for (const width of [1600, 1024, 768]) {
  test(`顶部菜单可发现、禁用有说明，动态状态不改变控件几何位置（${width}px）`, async ({ page }, testInfo) => {
    test.setTimeout(45000);
    await page.setViewportSize({ width, height: 1000 });
    let running = false; let compileRoute; let diagnose = false;
    const port = 'COM_用于模拟名称非常长的外部音频设备访问端点_1234567890';
    const errors = [];
    page.on('pageerror', (error) => errors.push(error.message));
    await page.route('**/api/devices', (route) => route.fulfill({ json: { capture: [], playback: [] } }));
    await page.route('**/api/projects', (route) => route.request().method() === 'GET'
      ? route.fulfill({ json: [{ name }, { name: longName }] }) : route.continue());
    await page.route('**/api/link/ports', (route) => route.fulfill({ json: { ports: [{ device: port }] } }));
    await page.route('**/rt/status', (route) => route.fulfill({ json: { running, logs: [], probes: {} } }));
    await page.route('**/rt/start', (route) => { running = true; return route.fulfill({ json: {} }); });
    await page.route('**/rt/stop', (route) => { running = false; return route.fulfill({ json: {} }); });
    await page.route('**/compile', (route) => { compileRoute = route; });
    await page.route('**/interfaces', (route) => diagnose ? route.fulfill({ json: {
      view_key: 'main', nodes: {}, diagnostics: [{ message: '接口诊断信息用于验证很长的提示不挤动其它字段。'.repeat(12), nodes: [] }],
    } }) : route.continue());
    await page.goto('/');
    await expect(page.locator('.status')).toContainText(`已打开工程 ${name}`);
    await page.getByRole('checkbox', { name: '自动保存', exact: true }).uncheck();
    const positions = () => page.locator('.editor-header').evaluate((header) => {
      const selectors = ['.editor-menubar', '.editor-commandbar', '.editor-statusbar', '.header-project',
        '.edit-lease-status', '.header-takeover', '.header-save-state', '.status', '.header-interface-state', '.header-run-state',
        '.header-selection', '.rt-target', '.header-quick.primary', '.header-quick.stop'];
      return Object.fromEntries(selectors.map((selector) => {
        const { x, y, width: w, height } = header.querySelector(selector).getBoundingClientRect();
        return [selector, [x, y, w, height]];
      }));
    });
    const baseline = await positions();
    const alignment = await page.locator('.editor-statusbar').evaluate((bar) => {
      const rect = bar.getBoundingClientRect();
      const center = rect.y + bar.clientHeight / 2;
      return [...bar.querySelectorAll(':scope > span')].map((span) => {
        const box = span.getBoundingClientRect();
        return Math.abs(box.y + box.height / 2 - center);
      });
    });
    for (const offset of alignment) expect(offset).toBeLessThan(0.6);
    const stable = async () => {
      const actual = await positions();
      for (const selector of Object.keys(baseline)) {
        for (let index = 0; index < 4; index += 1)
          expect(Math.abs(actual[selector][index] - baseline[selector][index]), selector).toBeLessThan(0.6);
      }
      const overflow = await page.locator('.editor-header').evaluate((header) => header.scrollWidth > window.innerWidth);
      expect(overflow).toBe(false);
    };
    await expect(page.getByRole('button', { name: '■ 停止', exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: '■ 停止', exact: true })).toBeDisabled();
    await page.getByRole('button', { name: '编辑', exact: true }).click();
    const editMenu = page.getByRole('region', { name: '编辑菜单', exact: true });
    await expect(editMenu.getByRole('button', { name: '包装为子组件', exact: true })).toBeDisabled();
    await expect(editMenu).toContainText('先在画布选择至少一个节点');
    await stable();
    await page.keyboard.press('Escape');
    await expect(page.getByRole('button', { name: '编辑', exact: true })).toBeFocused();

    await page.locator('.react-flow__node[data-id="a"] .node-title').click();
    await page.locator('.sidebar [data-interface="parameter:gain_db"] input[type="number"]').fill(`${-width / 100}`);
    await expect(page.locator('.header-save-state')).toContainText('未保存');
    await stable();
    await page.getByRole('button', { name: '保存', exact: true }).click();
    await expect(page.locator('.header-save-state')).toContainText('已保存');
    await stable();

    await page.getByRole('button', { name: '构建与运行', exact: true }).click();
    const buildMenu = page.getByRole('region', { name: '构建与运行菜单', exact: true });
    await expect(buildMenu).toContainText('不编译组件 C/C++ 源码');
    await page.screenshot({ path: testInfo.outputPath(`header-menu-${width}.png`) });
    await buildMenu.getByRole('button', { name: '检查图', exact: true }).click();
    await expect.poll(() => !!compileRoute).toBe(true);
    await expect(page.locator('.header-run-state')).toContainText('处理中');
    await stable();
    await compileRoute.fulfill({ json: { nodes: 2, buffers: 1, execution_order: ['a', 'b'], plan_path: 'build/plan.json' } });
    await expect(page.locator('.status')).toContainText('图检查通过');
    await expect(page.getByRole('button', { name: '▶ 运行', exact: true })).toBeEnabled();
    await page.getByRole('combobox', { name: '访问端点', exact: true }).selectOption(`serial:${port}`);
    await stable();
    await page.getByRole('button', { name: '▶ 运行', exact: true }).click();
    await expect(page.locator('.header-run-state')).toContainText('会话运行中');
    await expect(page.locator('.status')).toContainText(port);
    await expect(page.getByRole('button', { name: '■ 停止', exact: true })).toBeEnabled();
    await stable();
    await page.getByRole('button', { name: '■ 停止', exact: true }).click();
    await expect(page.locator('.header-run-state')).toContainText('待机');
    await stable();

    diagnose = true;
    await page.getByRole('combobox', { name: '当前工程', exact: true }).selectOption(longName);
    await expect(page.locator('.status')).toContainText(`已打开工程 ${longName}`);
    await expect(page.locator('.header-interface-state')).toContainText('需检查');
    await stable();
    const acquired = await page.request.post('/api/editor/acquire', { data: { takeover: true } });
    const { token } = await acquired.json();
    try {
      await expect(page.locator('.edit-lease-status')).toHaveClass(/readonly/, { timeout: 15000 });
      await stable();
    } finally {
      await page.request.post('/api/editor/release', { headers: { 'X-Orpheus-Edit-Token': token } });
    }
    await page.screenshot({ path: testInfo.outputPath(`header-stable-${width}.png`) });
    expect(errors).toEqual([]);
  });
}
