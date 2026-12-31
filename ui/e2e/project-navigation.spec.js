const { test, expect } = require('./editor-test');

test('工程导航定位实例保留导航并选中画布节点', async ({ page, request }) => {
  const name = 'e2e_project_locate_' + Date.now();
  const url = '/api/projects/' + name;
  try {
    const created = await request.post('/api/projects', { data: { name, from_example: 'model_ports' } });
    expect(created.ok(), await created.text()).toBeTruthy();
    await page.route('**/api/projects', route => route.fulfill({ json: [{ name }] }));
    await page.goto('/');
    await page.getByRole('checkbox', { name: '自动保存', exact: true }).uncheck();
    const panel = page.locator('.side-panel-left');
    const nav = panel.locator('.ws-project');
    const tabs = page.getByRole('tablist', { name: '编辑页面' });
    const leaf = label => nav.locator('.ws-leaf').getByText(label, { exact: true });
    const locate = async (id, title) => {
      await leaf(id).click();
      await expect(nav).toBeVisible();
      await expect(panel.locator('.palette')).toBeHidden();
      await expect(page.locator('.react-flow__node.selected')).toHaveCount(1);
      await expect(page.locator('.react-flow__node.selected')).toHaveAttribute('data-id', id);
      await expect(page.locator('.react-flow__node.selected')).toBeInViewport();
      await expect(leaf(id)).toHaveAttribute('aria-pressed', 'true');
      await expect(tabs.getByRole('tab', { selected: true })).toHaveAttribute('aria-label', title);
    };
    await panel.getByRole('button', { name: '工程导航', exact: true }).click();
    await nav.getByRole('button', { name: '展开 双声道增益', exact: true }).click();
    await locate('gain', '模型 · 双声道增益');
    await locate('gain', '模型 · 双声道增益');
    await nav.getByRole('button', { name: '展开 默认环境', exact: true }).click();
    await locate('tone', '环境 · 默认环境');
    await locate('clock', '环境 · 默认环境');
    await locate('amp', '环境 · 默认环境');
    await nav.getByRole('button', { name: '展开 音频回调', exact: true }).click();
    await locate('source', '环境 · 音频回调');
    await expect(page.getByLabel('活动环境', { exact: true })).toHaveValue('默认环境');
    await locate('gain', '模型 · 双声道增益');
    await nav.getByRole('button', { name: '打开环境 默认环境', exact: true }).click();
    await expect(nav).toBeVisible();
    await expect(tabs.getByRole('tab', { selected: true })).toHaveAttribute('aria-label','环境 · 默认环境');
    await panel.getByRole('button', { name: '组件库', exact: true }).click();
    await expect(panel.locator('.palette')).toBeVisible();
    await expect(nav).toBeHidden();
  } finally {
    await page.close();
    await request.delete(url);
  }
});
