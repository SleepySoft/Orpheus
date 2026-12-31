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
    await expect(page.getByLabel('活动环境', { exact: true })).toHaveValue('音频回调');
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

for (const example of ['19_ehc_learning', '20_rnc_learning']) {
  test(`${example} 工程导航各页面与实例选择不改变侧栏`, async ({ page, request }) => {
    test.setTimeout(120000);
    const name = 'e2e_navigation_learning_' + Date.now();
    const url = '/api/projects/' + name;
    try {
      const created = await request.post('/api/projects', { data: { name, from_example: example } });
      expect(created.ok(), await created.text()).toBeTruthy();
      await page.route('**/api/projects', route => route.fulfill({ json: [{ name }] }));
      await page.goto('/');
      const sidebar = page.locator('.side-panel-left');
      const nav = sidebar.locator('.ws-project');
      const navigation = sidebar.getByRole('button', { name: '工程导航', exact: true });
      const assertNavigation = async () => {
        await expect(navigation).toHaveClass(/active/);
        await expect(nav).toBeVisible();
        await expect(sidebar.locator('.library-panel')).toBeHidden();
      };
      await navigation.click();
      const entries = nav.locator('.ws-entry');
      const count = example === '19_ehc_learning' ? 6 : 5;
      await expect(entries).toHaveCount(count);
      await page.getByRole('checkbox',{name:'自动保存',exact:true}).uncheck();
      // Exercise both page-level and leaf-level navigation without autosave race, then verify saved environment.
      for (let i = 0; i < count; i++) {
        const entry = entries.nth(i);
        await entry.locator('.ws-open').click();
        await assertNavigation();
        await expect(entry).toHaveClass(/selected/);
        const pageLabel=await entry.locator('.ws-open').getAttribute('aria-label');
        if(pageLabel.startsWith('打开环境 '))await expect(page.getByLabel('活动环境',{exact:true})).toHaveValue(pageLabel.slice('打开环境 '.length));
        const expand = entry.locator('.ws-child');
        if (await expand.getAttribute('aria-expanded') === 'false') await expand.click();
        const leaves = entry.locator('..').locator('.ws-leaf');
        expect(await leaves.count()).toBeGreaterThan(0);
        for (const leaf of [leaves.first(), leaves.last()]) {
          await leaf.click();
          await assertNavigation();
          await expect(leaf).toHaveAttribute('aria-pressed', 'true');
          await expect(page.locator('.react-flow__node.selected')).toHaveCount(1);
        }
      }
      // Cross-page leaf selection even when different environments reuse IDs.
      for (const i of [0, 3, 1, 4, 0]) {
        const entry = entries.nth(i);
        const leaf = entry.locator('..').locator('.ws-leaf').first();
        await leaf.click();
        await assertNavigation();
        await expect(entry).toHaveClass(/selected/);
        await expect(leaf).toHaveAttribute('aria-pressed', 'true');
      }
    } finally {
      await page.close();
      await request.delete(url);
    }
  });
}
