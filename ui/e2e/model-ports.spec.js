const { test, expect } = require('./editor-test');

test('空白模型工程环境组件置顶且允许通用组件，模型仍限制环境组件', async ({ page, request }) => {
  const name = 'e2e_model_new_' + Date.now();
  const url = '/api/projects/' + name;
  page.setDefaultTimeout(12000);
  try {
    const created = await request.post('/api/projects', { data: { name, model_project: true } });
    expect(created.ok(), await created.text()).toBeTruthy();
    await page.route('**/api/projects', route => route.fulfill({ json: [{ name }] }));
    await page.goto('/');
    await expect(page.locator('.palette h3')).toHaveText('环境组件与通用组件');
    const search = page.locator('.palette-search');
    const library = page.locator('.palette-item-id');
    await search.fill('orpheus.builtin.device_in');
    await expect(library.getByText('orpheus.builtin.device_in', { exact: true })).toHaveCount(1);
    await search.fill('orpheus.builtin.gain');
    await expect(library.getByText('orpheus.builtin.gain', { exact: true })).toHaveCount(1);
    await search.clear();
    await expect(page.locator('.palette-list > .palette-category > .palette-category-header').first()).toHaveAttribute('aria-label', '环境与平台组件');
    await search.fill('orpheus.builtin.gain');
    await page.locator('.palette-item').filter({ has: library.getByText('orpheus.builtin.gain', { exact: true }) })
      .dragTo(page.locator('.canvas'), { targetPosition: { x: 200, y: 160 } });
    await expect(page.locator('.react-flow__node[data-id="gain"]')).toHaveCount(1);
    await search.fill('orpheus.builtin.device_in');
    await page.locator('.palette-item').filter({ has: library.getByText('orpheus.builtin.device_in', { exact: true }) })
      .dragTo(page.locator('.canvas'), { targetPosition: { x: 420, y: 300 } });
    const device = page.locator('.react-flow__node[data-id="device_in"]');
    await expect(device).toHaveCount(1);
    await device.click();
    await page.keyboard.press('Control+c');
    await search.fill('orpheus.builtin.gain');
    await page.getByRole('button', { name: '工程导航', exact: true }).click();
    await page.getByRole('button', { name: '新建模型' }).click();
    await page.getByLabel('模型 ID').fill('demo.new_model');
    await page.getByRole('button', { name: '新建', exact: true }).click();
    await expect(page.locator('.palette h3')).toHaveText('算法与功能组件');
    await page.locator('.react-flow__pane').click({ position: { x: 20, y: 20 } });
    await page.keyboard.press('Control+v');
    await expect(page.locator('.react-flow__node[data-id="device_in"]')).toHaveCount(0);
    await expect(page.locator('.editor-statusbar')).toContainText('无法粘贴');
    await page.setViewportSize({ width: 1280, height: 800 });
    const panel = page.locator('.side-panel-left');
    await expect(panel.locator('.side-tabs button').first()).toHaveText('工程导航');
    const palette = panel.locator('.palette');
    await expect(panel.locator('.ws-project')).toBeHidden();
    await expect(panel.locator('.mp-kinds')).toBeHidden();
    expect((await palette.boundingBox()).height).toBeGreaterThan((await panel.boundingBox()).height * 0.85);
    await panel.getByRole('button', { name: '工程导航' }).click();
    await expect(panel.locator('.ws-project')).toBeVisible();
    await expect(palette).toBeHidden();
    await panel.getByRole('button', { name: '组件库' }).click();
    await expect(search).toHaveValue('orpheus.builtin.gain');
    await search.clear();
    const list = palette.locator('.palette-list');
    const searchBox = await search.boundingBox();
    await list.evaluate(element => { element.scrollTop = element.scrollHeight; });
    expect(await list.evaluate(element => element.scrollTop)).toBeGreaterThan(0);
    expect(await search.boundingBox()).toEqual(searchBox);
    await search.fill('orpheus.builtin.gain');
    await expect(list.locator('.palette-item-id').getByText('orpheus.builtin.gain', { exact: true })).toBeInViewport();
    await panel.getByRole('button', { name: '添加模型端口' }).click();
    await expect(page.locator('.mp-kinds button')).toHaveCount(7);
    await page.getByRole('button', { name: '＋ 音频输入' }).dragTo(page.locator('.canvas'), {
      targetPosition: { x: 160, y: 150 },
    });
    await expect(panel.locator('.mp-kinds')).toBeHidden();
    const create = page.getByRole('dialog');
    await create.getByLabel('端口 ID').fill('mic');
    await create.getByRole('button', { name: '保存端口' }).click();
    const mic = page.locator('[data-id="@port/mic"]');
    await expect(mic).toBeVisible();
    await page.locator('.side-toggle-left').click();
    await page.locator('.side-toggle-right').click();
    await mic.dblclick();
    await expect(page.locator('.mp-inspector')).toBeVisible();
    await expect(page.locator('.mp-panel')).toHaveCount(0);
    page.once('dialog', dialog => dialog.accept());
    await page.keyboard.press('Delete');
    await expect(mic).toHaveCount(0);
    await page.locator('.side-toggle-left').click();
    await expect(library.getByText('orpheus.builtin.gain', { exact: true })).toHaveCount(1);
    await search.fill('orpheus.builtin.device_in');
    await expect(library.getByText('orpheus.builtin.device_in', { exact: true })).toHaveCount(0);
  } finally {
    await page.close();
    await request.delete(url);
  }
});

test('普通复合定义可在环境和模型间复用且保留公开端口', async ({ page, request }) => {
  const name = 'e2e_env_reuse_' + Date.now();
  const url = '/api/projects/' + name;
  try {
    const created = await request.post('/api/projects', { data: { name, from_example: 'model_ports' } });
    expect(created.ok(), await created.text()).toBeTruthy();
    const doc = await (await request.get(url)).json();
    doc.subcomponents.push({ id: 'demo.shared_filter', name: '普通复合组件', ports: [
      { id: 'in', direction: 'input', maps_to: 'inner:in' },
      { id: 'out', direction: 'output', maps_to: 'inner:out' },
    ], graph: { nodes: [{ id: 'inner', component: 'orpheus.builtin.gain', params: { channels: 2 } }], connections: [] } });
    doc.subcomponents.push({ id: 'demo.environment_source', name: '环境专用复合组件', ports: [
      { id: 'out', direction: 'output', maps_to: 'source:out' },
    ], graph: { nodes: [{ id: 'source', component: 'orpheus.builtin.device_in', params: { channels: 2 } }], connections: [] } });
    const saved = await request.put(url, { data: doc });
    expect(saved.ok(), await saved.text()).toBeTruthy();
    await page.route('**/api/projects', route => route.fulfill({ json: [{ name }] }));
    await page.goto('/');
    await page.getByRole('checkbox', { name: '自动保存', exact: true }).uncheck();
    const search = page.locator('.palette-search');
    const item = id => page.locator('.palette-item').filter({ hasText: 'sub:' + id });
    await search.fill('demo.environment_source');
    await expect(item('demo.environment_source')).toHaveCount(1);
    await search.fill('demo.shared_filter');
    await expect(item('demo.shared_filter')).toHaveCount(1);
    await item('demo.shared_filter').dragTo(page.locator('.canvas'), { targetPosition: { x: 280, y: 380 } });
    const instance = page.locator('.react-flow__node').filter({ hasText: '普通复合组件' });
    await expect(instance).toHaveCount(1);
    await expect(instance.locator('[data-handleid="in"]')).toBeVisible();
    await expect(instance.locator('[data-handleid="out"]')).toBeVisible();
    await instance.click();
    await page.keyboard.press('Control+c');
    await page.getByRole('button', { name: '工程导航', exact: true }).click();
    await page.getByRole('button', { name: '打开模型 双声道增益', exact: true }).click();
    await page.getByRole('button', { name: '组件库', exact: true }).click();
    await expect(page.locator('.palette h3')).toHaveText('算法与功能组件');
    await search.fill('demo.environment_source');
    await expect(item('demo.environment_source')).toHaveCount(0);
    await search.fill('demo.shared_filter');
    await expect(item('demo.shared_filter')).toHaveCount(1);
    await page.locator('.react-flow__pane').click({ position: { x: 20, y: 20 } });
    await page.keyboard.press('Control+v');
    await expect(instance).toHaveCount(1);
    await expect(instance.locator('[data-handleid="in"]')).toBeVisible();
    await expect(instance.locator('[data-handleid="out"]')).toBeVisible();
    // Unlike model/environment pages, ordinary component definitions start folded.
    await page.getByRole('button', { name: '工程导航', exact: true }).click();
    const nav = page.locator('.ws-project');
    await nav.locator('.ws-heading button').filter({ hasText: '工程组件' }).click();
    for (const [name, id] of [['普通复合组件', 'inner'], ['环境专用复合组件', 'source']]) {
      await nav.getByRole('button', { name: '打开工程组件 ' + name, exact: true }).click();
      await nav.getByRole('button', { name: '展开 ' + name, exact: true }).click();
      await nav.locator('.ws-entry.selected').locator('..').locator('.ws-leaf').click();
      await expect(nav).toBeVisible();
      await expect(page.locator('.library-panel')).toBeHidden();
      await expect(page.locator('.react-flow__node.selected')).toHaveAttribute('data-id', id);
    }
  } finally {
    await page.close();
    await request.delete(url);
  }
});

test('模型端口编辑、环境切换、检查和独立导出', async ({ page, request }) => {
  page.setDefaultTimeout(12000);
  const name = 'e2e_ports_' + Date.now();
  const url = '/api/projects/' + name;
  await page.setViewportSize({ width: 1600, height: 960 });
  await page.route('**/api/projects', route => route.fulfill({ json: [{ name }] }));
  const button = text => page.getByRole('button', { name: text, exact: true });
  const open = () => page.locator('.mp-toggle').click();
  const save = async () => {
    const response = page.waitForResponse(r => r.url().endsWith(url) && r.request().method() === 'PUT');
    await page.keyboard.press('Control+s');
    const result = await response;
    expect(result.ok(), await result.text()).toBeTruthy();
  };
  try {
    const created = await request.post('/api/projects', { data: { name, from_example: 'model_ports' } });
    expect(created.ok(), await created.text()).toBeTruthy();
    await page.goto('/');
    await page.getByRole('checkbox', { name: '自动保存', exact: true }).uncheck();
    await expect(page.locator('.palette h3')).toHaveText('环境组件与通用组件');
    const search = page.locator('.palette-search');
    await search.fill('orpheus.builtin.gain');
    await expect(page.locator('.palette-item-id').getByText('orpheus.builtin.gain', { exact: true })).toHaveCount(1);
    await search.fill('');
    await open();
    await button('检查当前环境').click();
    await expect(page.locator('.mp-dialog [role=status]')).toContainText('检查通过', { timeout: 20000 });
    await page.locator('.mp-dialog [aria-label="关闭"]').click();
    const targetBox = await page.getByLabel('活动环境', { exact: true }).boundingBox();
    const localeBox = await page.locator('.header-language').boundingBox();
    expect(targetBox.x + targetBox.width).toBeLessThan(localeBox.x);
    const active = page.getByLabel('活动环境', { exact: true });
    const tab = name => page.getByRole('tab', { name, exact: true });
    const model = tab('模型 · 双声道增益');
    await page.getByRole('button', { name: '工程导航', exact: true }).click();
    await button('管理环境 默认环境').click();
    await button('复制').click();
    await page.getByLabel('环境名称').fill('部署');
    await page.getByRole('dialog').getByText('复制', { exact: true }).click();
    await expect(tab('环境 · 部署')).toHaveAttribute('aria-selected', 'true');
    await expect(active).toHaveValue('部署');
    await open();
    await page.locator('.mp-binding').first().getByText('断开').click();
    await button('检查当前环境').click();
    await expect(page.locator('.mp-dialog [role=status]')).toContainText('amp:in');
    const download = page.waitForEvent('download');
    await button('导出独立模型').click();
    expect((await download).suggestedFilename()).toBe('demo.amp.zip');
    await page.getByLabel('amp:in').selectOption('tone:out');
    await page.locator('.mp-binding').nth(1).getByText('断开').click();
    await page.getByLabel('amp:tick').selectOption('tone:out');
    await button('检查当前环境').click();
    await expect(page.locator('.mp-dialog [role=status]')).toContainText('检查通过', { timeout: 20000 });
    await button('编辑模型').click();
    await expect(page.locator('.mp-node')).toHaveCount(3);
    await expect(page.locator('.palette h3')).toHaveText('算法与功能组件');
    await search.fill('orpheus.builtin.device_in');
    await expect(page.locator('.palette-item-id').getByText('orpheus.builtin.device_in', { exact: true })).toHaveCount(0);
    await search.fill('');
    const mic = page.locator('.mp-node').filter({ hasText: '音频输入' });
    const start = await mic.boundingBox();
    const x = start.x + start.width / 2;
    const y = start.y + start.height / 2;
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + 60, y - 40, { steps: 10 });
    await page.mouse.up();
    await expect.poll(async () => (await mic.boundingBox()).x).toBeCloseTo(start.x + 60, 0);
    await expect(page.locator('.mp-dialog')).toHaveCount(0);
    await page.locator('.react-flow__pane').click({ position: { x: 65, y: 96 } });
    await mic.click();
    await expect(page.locator('.mp-dialog')).toHaveCount(0);
    await expect(page.locator('.react-flow__node.selected .mp-node')).toHaveCount(1);
    await page.locator('.mp-inspector').getByLabel('显示名称', { exact: true }).fill('麦克风');
    await button('保存端口').click();
    await expect(page.locator('.mp-node').filter({ hasText: '麦克风' })).toHaveCount(1);
    await button('添加模型端口').click();
    await button('＋ 驱动输出').click();
    await page.getByLabel('端口 ID').fill('done');
    await button('保存端口').click();
    const newPort = page.locator('.mp-node').filter({ hasText: '驱动输出' });
    await expect(newPort).toContainText('待连接内部接点');
    await newPort.click();
    page.once('dialog', dialog => dialog.accept());
    await button('删除端口').click();
    await expect(page.locator('.mp-node')).toHaveCount(3);
    await save();
    await active.selectOption('音频回调');
    await expect(tab('环境 · 音频回调')).toHaveAttribute('aria-selected', 'true');
    await expect(page.locator('.ws-tab')).toHaveCount(4);
    await button('▶ 运行').click();
    await expect(page.locator('.editor-statusbar')).toContainText('运行成功', { timeout: 135000 });
    await expect(tab('环境 · 音频回调')).toHaveAttribute('aria-selected', 'true');
    const saved = await (await request.get(url)).json();
    expect(saved.active_environment).toBe('音频回调');
    expect(saved.graph.nodes.map(n => n.id)).toContain('source');
    expect(saved.environments.find(e => e.name === '部署').settings.graph.connections).toContainEqual(
      expect.objectContaining({ from: 'tone:out', to: 'amp:tick' }));
    expect(saved.environments.find(e => e.name === '默认环境').settings.graph.connections).toHaveLength(4);
    expect(saved.subcomponents[0].ports[0].model_port.name).toBe('麦克风');
    const position = saved.subcomponents[0].ports[0].model_port.position;
    expect(position).toEqual({ x: expect.any(Number), y: expect.any(Number) });
    await page.reload();
    await expect(tab('环境 · 音频回调')).toHaveAttribute('aria-selected', 'true');
    await model.click();
    await expect(model).toHaveAttribute('aria-selected', 'true');
    const restored = page.locator('.react-flow__node-modelPort').filter({ hasText: '麦克风' });
    await expect.poll(() => restored.evaluate((el, point) => {
      const m = new DOMMatrixReadOnly(getComputedStyle(el).transform);
      return Math.hypot(m.e - point.x, m.f - point.y);
    }, position)).toBeLessThan(1);
    await expect(active).toHaveValue('音频回调');
    await page.getByRole('button', { name: '工程导航', exact: true }).click();
    await button('打开环境 音频回调').click();
    await page.getByRole('button', { name: '组件库', exact: true }).click();
    await open();
    await button('检查当前环境').click();
    await expect(page.locator('.mp-dialog [role=status]')).toContainText('检查通过', { timeout: 20000 });
    await page.locator('.mp-dialog [aria-label="关闭"]').click();
    await button('关闭标签：音频回调').click();
    await tab('环境 · 默认环境').click();
    await expect(active).toHaveValue('默认环境');
    await open();
    await button('检查当前环境').click();
    await expect(page.locator('.mp-dialog [role=status]')).toContainText('检查通过', { timeout: 20000 });
    await page.locator('.mp-dialog [aria-label="关闭"]').click();
    await page.locator('.react-flow__node[data-id=amp]').dblclick();
    await page.locator('.mp-node').filter({ hasText: '音频输出' }).click();
    page.once('dialog', dialog => dialog.accept());
    await button('删除端口').click();
    await button('添加模型端口').click();
    await button('＋ 音频输出').click();
    await page.getByLabel('端口 ID').fill('monitor');
    await page.getByLabel('内部接点').selectOption('gain:out');
    await button('保存端口').click();
    await save();
    const edited = await (await request.get(url)).json();
    expect(edited.graph.connections.some(c => c.from === 'amp:out')).toBe(true);
    expect(edited.environments.every(e => e.settings.graph.connections.some(c => c.from === 'amp:out'))).toBe(true);
    await page.reload();
    await tab('环境 · 部署').click();
    await expect(page.locator('.mp-toggle')).toContainText('待重接');
    await open();
    await expect(page.locator('.mp-stale')).toContainText('amp:out');
    await button('检查当前环境').click();
    await expect(page.locator('.mp-dialog [role=status]')).toContainText('amp:out');
    const standalone = page.waitForEvent('download');
    await button('导出独立模型').click();
    expect((await standalone).suggestedFilename()).toBe('demo.amp.zip');
    await button('断开旧线').click();
    await page.getByLabel('amp:monitor').selectOption('sink:in');
    await button('检查当前环境').click();
    await expect(page.locator('.mp-dialog [role=status]')).toContainText('检查通过');
    await page.locator('.mp-dialog [aria-label="关闭"]').click();
    await page.getByRole('button', { name: '工程导航', exact: true }).click();
    await button('打开环境 音频回调').click();
    await page.getByRole('button', { name: '组件库', exact: true }).click();
    await open();
    await expect(page.locator('.mp-stale')).toContainText('amp:out');
  } finally {
    await page.close();
    await request.delete(url);
  }
});

test('新建、重命名、移除环境与带修改切换工程', async ({ page, request }) => {
  const name = 'e2e_navigation_' + Date.now();
  const second = name + '_other';
  const button = text => page.getByRole('button', { name: text, exact: true });
  const submit = text => page.getByRole('dialog').getByRole('button', { name: text, exact: true }).click();
  const projects = [name, second];
  try {
    for (const id of projects) {
      expect((await request.post('/api/projects', { data: { name: id, model_project: true } })).ok()).toBeTruthy();
    }
    await page.route('**/api/projects', route => route.fulfill({ json: projects.map(name => ({ name })) }));
    await page.goto('/');
    await page.getByRole('checkbox', { name: '自动保存', exact: true }).uncheck();
    await page.getByRole('button', { name: '工程导航', exact: true }).click();
    await button('新建环境').click();
    await page.getByLabel('环境名称').fill('回归');
    await submit('新建');
    await page.getByRole('button', { name: '工程导航', exact: true }).click();
    await button('管理环境 回归').click();
    await button('重命名').click();
    await page.getByLabel('环境名称').fill('离线');
    await submit('重命名');
    const tab = page.getByRole('tab', { name: '环境 · 离线' });
    await expect(tab).toHaveAttribute('aria-selected', 'true');
    const project = page.getByLabel('当前工程', { exact: true });
    await project.selectOption(second);
    await expect(project).toHaveValue(second);
    await expect(tab).toHaveCount(0);
    await project.selectOption(name);
    await expect(tab).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByLabel('活动环境', { exact: true })).toHaveValue('默认环境');
    await page.getByRole('button', { name: '工程导航', exact: true }).click();
    await button('管理环境 离线').click();
    await button('移除').click();
    await submit('移除');
    await expect(tab).toHaveCount(0);
    await expect(page.getByRole('tab', { name: '环境 · 默认环境' })).toHaveAttribute('aria-selected', 'true');
  } finally {
    await page.close();
    for (const id of projects) await request.delete('/api/projects/' + id);
  }
});

test('任务释放在环境选择交付，在模型查看分频和目标', async ({ page, request }) => {
  const name = 'e2e_release_' + Date.now();
  const url = '/api/projects/' + name;
  const button = text => page.getByRole('button', { name: text, exact: true });
  page.setDefaultTimeout(16000);
  try {
    const created = await request.post('/api/projects', { data: { name, from_example: '18_task_release' } });
    expect(created.ok(), await created.text()).toBeTruthy();
    await page.route('**/api/projects', route => route.fulfill({ json: [{ name }] }));
    await page.goto('/');
    await button('时钟树').click();
    const tree = page.getByLabel('模型驱动关系');
    await expect(tree).toContainText('直接调用');
    await expect(page.locator('.clock-tree-dialog')).not.toContainText('正在读取时钟树');
    await expect(page.locator('.clock-tree-dialog')).not.toContainText('无法生成时钟树');
    await expect(page.locator('.clock-tree-dialog .clock-execution-toggle')).toHaveCount(3);
    await page.locator('.clock-tree-dialog').getByText('关闭', { exact: true }).click();
    await page.locator('.mp-toggle').click();
    const delivery = page.getByLabel('engine:release_B 交付方式');
    await expect(delivery).toHaveValue('direct');
    await delivery.selectOption('external');
    await page.getByPlaceholder('例如 SWI_0').fill('SWI_7');
    await button('检查当前环境').click();
    await expect(page.locator('.mp-dialog [role=status]')).toContainText('检查通过');
    await button('编辑模型').click();
    await button('时钟树').click();
    await expect(tree).toContainText('÷2');
    await expect(tree).toContainText('释放 C');
    await expect(tree).not.toContainText('SWI_7');
    await expect(page.locator('.clock-inline-execution:visible')).toHaveCount(3);
    await expect(page.locator('.clock-inline-execution:visible').first()).toContainText('÷2');
    await expect(page.locator('.clock-tree-dialog')).not.toContainText('外部调度');
    await tree.getByRole('button', { name: 'release_B', exact: true }).click();
    await expect(page.getByLabel('目标驱动')).toHaveValue('B');
    await expect(page.getByLabel('来源驱动')).toHaveValue('A');
  } finally {
    await page.close();
    await request.delete(url);
  }
});


test('模型数据端口编辑保留 RPM 初值、标量语义与非 PCM 输出', async ({ page, request }) => {
  const name = 'e2e_bulk_boundary_' + Date.now();
  const url = '/api/projects/' + name;
  page.setDefaultTimeout(20000);
  try {
    expect((await request.post('/api/projects', { data: { name, from_example: '19_ehc_learning' } })).ok()).toBeTruthy();
    await page.route('**/api/projects', route => route.fulfill({ json: [{ name }] }));
    await page.goto('/');
    await page.getByRole('checkbox', { name: '自动保存', exact: true }).uncheck();
    const button = text => page.getByRole('button', { name: text, exact: true });
    await button('工程导航').click();
    await page.getByRole('button', { name: /打开模型 EHC/ }).click();
    const rpm = page.locator('[data-id="@port/rpm"]');
    await expect(rpm).toContainText('数据输入');
    await expect(rpm).toContainText('标量 · f32 · rpm');
    await rpm.click();
    const inspector = page.locator('.mp-inspector');
    await expect(inspector.getByLabel('初始值')).toHaveValue('850');
    await expect(inspector.getByLabel('采样率 (Hz)')).toHaveCount(0);
    await inspector.getByLabel('初始值').fill('1200');
    await inspector.getByRole('button', { name: '保存端口' }).click();
    await page.getByRole('button', { name: '组件库', exact: true }).click();
    await button('添加模型端口').click();
    await button('＋ 数据输出').click();
    const dialog = page.getByRole('dialog');
    await dialog.getByLabel('端口 ID').fill('frequency_monitor');
    await dialog.getByLabel('内部接点').selectOption('reference:frequency');
    await dialog.getByLabel('单位（可选）').fill('Hz');
    await expect(dialog.getByLabel('采样率 (Hz)')).toHaveCount(0);
    await dialog.getByRole('button', { name: '保存端口' }).click();
    const output = page.locator('[data-id="@port/frequency_monitor"]');
    await expect(output).toContainText('标量 · f32 · Hz');
    await button('添加模型端口').click();
    await button('＋ 数据输出').click();
    await dialog.getByLabel('端口 ID').fill('weights_monitor');
    await dialog.getByLabel('内部接点').selectOption('weights:out');
    await expect(dialog.getByLabel('数据语义')).toHaveValue('vector');
    await dialog.getByLabel('数据语义').selectOption('matrix');
    await dialog.getByLabel('逻辑形状').fill('2×3');
    await expect(dialog.getByRole('button', { name: '保存端口' })).toBeDisabled();
    await dialog.getByLabel('逻辑形状').fill('1×2');
    await dialog.getByRole('button', { name: '保存端口' }).click();
    await expect(page.locator('[data-id="@port/weights_monitor"]')).toContainText('矩阵 · [1×2] · f32');
    const saving = page.waitForResponse(r => r.url().endsWith(url) && r.request().method() === 'PUT');
    await page.keyboard.press('Control+s');
    const saved = await saving;
    expect(saved.ok(), await saved.text()).toBeTruthy();
    const doc = await (await request.get(url)).json();
    const ports = doc.subcomponents.find(s => s.ports.some(p => p.id === 'rpm')).ports;
    expect(ports.find(p => p.id === 'rpm')).toMatchObject({ type: 'bulk', timing: 'latest', process: false,
      semantic: 'scalar', shape: [], unit: 'rpm', model_port: { initial: 1200 } });
    expect(ports.find(p => p.id === 'frequency_monitor')).toMatchObject({ type: 'bulk', semantic: 'scalar',
      shape: [], unit: 'Hz', maps_to: 'reference:frequency' });
    expect(ports.find(p => p.id === 'rpm')).not.toHaveProperty('sample_rate');
    expect(ports.find(p => p.id === 'frequency_monitor')).not.toHaveProperty('sample_rate');
    expect(ports.find(p => p.id === 'frequency_monitor')).not.toHaveProperty('timing');
    expect(ports.find(p => p.id === 'weights_monitor')).toMatchObject({ type: 'bulk', semantic: 'matrix', shape: [1,2], channels: 1, block_size: 2 });
    await page.reload();
    await expect(page.locator('[data-id="@port/frequency_monitor"]')).toContainText('标量 · f32 · Hz');
    await expect(page.locator('[data-id="@port/weights_monitor"]')).toContainText('矩阵 · [1×2] · f32');
  } finally {
    await page.close();
    await request.delete(url);
  }
});
