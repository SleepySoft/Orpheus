const { test, expect } = require('./editor-test');

test('空白模型工程分开提供环境与算法组件库', async ({ page, request }) => {
  const name = 'e2e_model_new_' + Date.now();
  const url = '/api/projects/' + name;
  page.setDefaultTimeout(12000);
  try {
    const created = await request.post('/api/projects', { data: { name, model_project: true } });
    expect(created.ok(), await created.text()).toBeTruthy();
    await page.route('**/api/projects', route => route.fulfill({ json: [{ name }] }));
    await page.goto('/');
    await expect(page.locator('.palette h3')).toHaveText('环境组件');
    const search = page.locator('.palette-search');
    const library = page.locator('.palette-item-id');
    await search.fill('orpheus.builtin.device_in');
    await expect(library.getByText('orpheus.builtin.device_in', { exact: true })).toHaveCount(1);
    await search.fill('orpheus.builtin.gain');
    await expect(library.getByText('orpheus.builtin.gain', { exact: true })).toHaveCount(0);
    await page.getByRole('button', { name: '新建模型' }).click();
    await page.getByLabel('模型 ID').fill('demo.new_model');
    await page.getByRole('button', { name: '新建', exact: true }).click();
    await expect(page.locator('.palette h3')).toHaveText('算法与功能组件');
    await expect(page.locator('.mp-kinds button')).toHaveCount(5);
    await expect(library.getByText('orpheus.builtin.gain', { exact: true })).toHaveCount(1);
    await search.fill('orpheus.builtin.device_in');
    await expect(library.getByText('orpheus.builtin.device_in', { exact: true })).toHaveCount(0);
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
    await expect(page.locator('.palette h3')).toHaveText('环境组件');
    const search = page.locator('.palette-search');
    await search.fill('orpheus.builtin.gain');
    await expect(page.locator('.palette-item-id').getByText('orpheus.builtin.gain', { exact: true })).toHaveCount(0);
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
    await button('管理环境 默认环境').click();
    await button('复制').click();
    await page.getByLabel('环境名称').fill('部署');
    await page.getByRole('dialog').getByText('复制', { exact: true }).click();
    await expect(tab('环境 · 部署')).toHaveAttribute('aria-selected', 'true');
    await expect(active).toHaveValue('默认环境');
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
    await page.locator('.mp-node').filter({ hasText: '音频输入' }).click();
    await page.getByLabel('显示名称', { exact: true }).fill('麦克风');
    await button('保存端口').click();
    await expect(page.locator('.mp-node').filter({ hasText: '麦克风' })).toHaveCount(1);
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
    await expect(model).toHaveAttribute('aria-selected', 'true');
    await expect(page.locator('.ws-tab')).toHaveCount(3);
    await button('▶ 运行').click();
    await expect(page.locator('.editor-statusbar')).toContainText('运行成功', { timeout: 135000 });
    await expect(model).toHaveAttribute('aria-selected', 'true');
    const saved = await (await request.get(url)).json();
    expect(saved.active_environment).toBe('音频回调');
    expect(saved.graph.nodes.map(n => n.id)).toContain('source');
    expect(saved.environments.find(e => e.name === '部署').settings.graph.connections).toContainEqual(
      expect.objectContaining({ from: 'tone:out', to: 'amp:tick' }));
    expect(saved.environments.find(e => e.name === '默认环境').settings.graph.connections).toHaveLength(4);
    expect(saved.subcomponents[0].ports[0].model_port.name).toBe('麦克风');
    await page.reload();
    await expect(model).toHaveAttribute('aria-selected', 'true');
    await expect(active).toHaveValue('音频回调');
    await button('打开环境 音频回调').click();
    await open();
    await button('检查当前环境').click();
    await expect(page.locator('.mp-dialog [role=status]')).toContainText('检查通过', { timeout: 20000 });
    await page.locator('.mp-dialog [aria-label="关闭"]').click();
    await button('关闭标签：音频回调').click();
    await tab('环境 · 默认环境').click();
    await expect(active).toHaveValue('音频回调');
    await open();
    await button('检查当前环境').click();
    await expect(page.locator('.mp-dialog [role=status]')).toContainText('检查通过', { timeout: 20000 });
    await page.locator('.mp-dialog [aria-label="关闭"]').click();
    await page.locator('.react-flow__node[data-id=amp]').dblclick();
    await page.locator('.mp-node').filter({ hasText: '音频输出' }).click();
    page.once('dialog', dialog => dialog.accept());
    await button('删除端口').click();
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
    await button('打开环境 音频回调').click();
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
    await button('新建环境').click();
    await page.getByLabel('环境名称').fill('回归');
    await submit('新建');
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
    await tree.getByRole('button', { name: 'release_B', exact: true }).click();
    await expect(page.getByLabel('目标驱动')).toHaveValue('B');
    await expect(page.getByLabel('来源驱动')).toHaveValue('A');
  } finally {
    await page.close();
    await request.delete(url);
  }
});
