const { test, expect } = require('./editor-test');

test.use({ viewport: { width: 1600, height: 1000 } });
const name = `e2e_node_reading_${Date.now()}`;
const note = '# 增益节点说明\n\n**用途**：调节节目音量。\n\n| 参数 | 建议 |\n| --- | --- |\n| gain_db | -6 dB |\n\n- [x] 检查双通道\n- [ ] 试听\n\n```c\noutput = input * gain;\n```\n\n<script>window.readerInjected = true</script>';
test.beforeAll(async ({ request }) => {
  expect((await request.post('/api/projects', { data: { name } })).ok()).toBeTruthy();
  expect((await request.put(`/api/projects/${name}`, { data: {
    version: '0.1.0', metadata: { name }, sample_rate: 48000, block_size: 128,
    graph: { nodes: [
      { id: 'gain', component: 'orpheus.builtin.gain', label: '节目增益', params: { channels: 2, gain_db: -3 }, position: { x: 100, y: 100 },
        todos: [{ id: 'verify', title: '验证增益', status: 'in_progress', source_ref: '`src/gain.c`', source_hash: 'abc123',
          intent: '**保留**双通道行为', next_step: '1. 编译\n2. 对拍', acceptance: '- [ ] 数值误差小于阈值', blocker: '> 等待测试音频' },
        { id: 'done', title: '阅读接口', status: 'done' }] },
      { id: 'module', component: 'sub:mix', params: {}, position: { x: 600, y: 100 } },
    ], connections: [] },
    subcomponents: [{ id: 'mix', name: '混音模块', ports: [], graph: { nodes: [
      { id: 'gain', component: 'orpheus.builtin.gain', label: '模块内增益', params: { channels: 2 }, position: { x: 100, y: 100 } },
    ], connections: [] } }],
  } })).ok()).toBeTruthy();
  expect((await request.put(`/api/projects/${name}/node_notes`, { data: { notes: { gain: note, 'sub:mix/gain': '## 子模块笔记\n\n仅属于模块内节点。' } } })).ok()).toBeTruthy();
});
test.afterAll(async ({ request }) => { await request.delete(`/api/projects/${name}`); });
test.beforeEach(async ({ page }) => {
  await page.route('**/api/devices', (route) => route.fulfill({ json: { capture: [], playback: [] } }));
  await page.route('**/api/projects', (route) => route.request().method() === 'GET' ? route.fulfill({ json: [{ name }] }) : route.continue());
  await page.goto('/');
  await expect(page.getByText(`已打开工程 ${name}`, { exact: true })).toBeVisible();
  await page.getByRole('checkbox', { name: '自动保存', exact: true }).uncheck();
});

test('徽标弹窗渲染笔记与完整 TODO，并阅读尚未落盘的草稿', async ({ page, request }, testInfo) => {
  const gain = page.locator('.react-flow__node[data-id="gain"]');
  await gain.getByTitle('弹窗阅读节点笔记', { exact: true }).click();
  const reader = page.getByRole('dialog', { name: '节目增益', exact: true });
  await expect(reader.getByRole('heading', { name: '增益节点说明', exact: true })).toBeVisible();
  await expect(reader.locator('table')).toContainText('gain_db');
  await expect(reader.locator('pre code')).toContainText('output = input * gain;');
  await expect(reader.locator('strong')).toContainText('用途');
  expect(await page.evaluate(() => window.readerInjected)).toBeUndefined();
  await reader.getByRole('tab', { name: /TODO/ }).click();
  await expect(reader).toContainText('源版本 / SHA-256');
  await expect(reader).toContainText('abc123');
  await expect(reader.locator('ol li')).toHaveCount(2);
  await expect(reader).toContainText('等待测试音频');
  await expect(reader.getByRole('heading', { name: '阅读接口', exact: true })).toBeVisible();
  await reader.getByRole('button', { name: '放大阅读字号' }).click();
  await expect(reader.getByRole('tabpanel')).toHaveCSS('font-size', '17px');
  await page.screenshot({ path: testInfo.outputPath('todo-reading.png') });
  await page.keyboard.press('Escape');
  await expect(reader).toHaveCount(0);
  await expect(gain.getByTitle('弹窗阅读节点笔记', { exact: true })).toBeFocused();

  await gain.locator('.node-title').click();
  // 截住笔记自动保存，确认阅读器使用页面草稿而不是重新读取磁盘。
  await page.route(`**/api/projects/${name}/node_notes`, (route) => route.request().method() === 'PUT'
    ? route.fulfill({ json: { status: 'saved' } }) : route.continue());
  await page.locator('.sidebar .node-notes-textarea').fill('## 未落盘的节点草稿\n\n**最新说明**');
  await page.getByRole('button', { name: '阅读节点笔记', exact: true }).last().click();
  await expect(reader.getByRole('heading', { name: '未落盘的节点草稿', exact: true })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('note-reading.png') });
  await reader.getByRole('button', { name: '关闭节点阅读' }).click();
  const details = page.locator('.sidebar details').filter({ has: page.locator('summary', { hasText: /^TODO/ }) });
  await details.locator('summary').click();
  await details.getByLabel('任务').first().fill('未保存的新任务');
  await page.getByRole('button', { name: '阅读节点 TODO', exact: true }).last().click();
  await expect(reader.getByRole('heading', { name: '未保存的新任务', exact: true })).toBeVisible();
  await page.keyboard.press('Escape');
  const saved = await (await request.get(`/api/projects/${name}`)).json();
  expect(saved.graph.nodes[0].todos[0].title).toBe('验证增益');
  expect(saved.graph.nodes).toHaveLength(2);
  const notes = await (await request.get(`/api/projects/${name}/node_notes`)).json();
  expect(notes.notes.gain).toBe(note);

  await page.getByRole('button', { name: 'TODO', exact: true }).click();
  await page.locator('.todo-item').filter({ hasText: '未保存的新任务' }).getByRole('button', { name: '弹窗阅读', exact: true }).click();
  await expect(reader.locator('[data-todo-id="verify"]')).toHaveClass(/target/);
  await page.keyboard.press('Escape');
});

test('独立属性窗口、子模块与只读页面均可阅读，节点笔记不会串位', async ({ page }) => {
  const gain = page.locator('.react-flow__node[data-id="gain"]');
  await gain.locator('.node-title').click();
  const popupPromise = page.waitForEvent('popup');
  await page.getByRole('button', { name: '独立窗口', exact: true }).click();
  const popup = await popupPromise;
  await popup.getByRole('button', { name: '阅读节点笔记', exact: true }).click();
  await expect(popup.getByRole('dialog', { name: '节目增益' })).toBeVisible();
  await expect(page.getByRole('dialog', { name: '节目增益' })).toHaveCount(0);
  await popup.keyboard.press('Escape');
  await popup.getByRole('button', { name: '收回侧栏', exact: true }).click();

  await page.locator('.react-flow__node[data-id="module"] .node-title').dblclick();
  await page.locator('.react-flow__node[data-id="gain"]').getByTitle('弹窗阅读节点笔记', { exact: true }).click();
  const nestedReader = page.getByRole('dialog', { name: '模块内增益' });
  await expect(nestedReader.getByRole('heading', { name: '子模块笔记', exact: true })).toBeVisible();
  await expect(nestedReader).not.toContainText('调节节目音量');
  await nestedReader.getByRole('tab', { name: /TODO/ }).click();
  await expect(nestedReader).toContainText('此节点暂无 TODO');
  await page.keyboard.press('Escape');
  const acquired = await page.request.post('/api/editor/acquire', { data: { takeover: true } });
  const { token } = await acquired.json();
  try {
    await expect(page.locator('.edit-lease-status')).toHaveClass(/readonly/, { timeout: 15000 });
    await page.locator('.react-flow__node[data-id="gain"]').getByTitle('弹窗阅读节点笔记', { exact: true }).click();
    await expect(nestedReader).toContainText('子模块笔记');
    await page.keyboard.press('Escape');
  } finally {
    await page.request.post('/api/editor/release', { headers: { 'X-Orpheus-Edit-Token': token } });
  }
});
