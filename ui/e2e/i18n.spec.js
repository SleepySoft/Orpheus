const { test, expect } = require('./editor-test');

test.use({ viewport: { width: 1600, height: 1000 } });
const name = `e2e_i18n_${Date.now()}`;

test.beforeAll(async ({ request }) => {
  expect((await request.post('/api/projects', { data: { name } })).ok()).toBeTruthy();
});
test.afterAll(async ({ request }) => { await request.delete(`/api/projects/${name}`); });

test('界面语言切换后菜单、组件目录与本地化文档同步生效，并在刷新后保持', async ({ page }) => {
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.route('**/api/devices', (route) => route.fulfill({ json: { capture: [], playback: [] } }));
  await page.route('**/api/projects', (route) => route.request().method() === 'GET'
    ? route.fulfill({ json: [{ name }] }) : route.continue());
  await page.goto('/');
  await expect(page.getByText(`已打开工程 ${name}`, { exact: true })).toBeVisible();
  const language = page.locator('.header-language');
  await expect(language).toHaveValue('zh-CN');
  await expect(page.getByRole('button', { name: '保存', exact: true })).toBeVisible();

  const localized = page.waitForResponse((response) => response.url().includes('/components?lang=en-US')
    && response.status() === 200);
  await language.selectOption('en-US');
  await localized;
  await expect(page.locator('html')).toHaveAttribute('lang', 'en');
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Project', exact: true })).toBeVisible();
  await page.getByPlaceholder('Search components (fuzzy, Chinese/English)').fill('gain');
  const item = page.locator('.palette-item').filter({ has: page.getByText('orpheus.builtin.gain', { exact: true }) });
  await expect(item).toContainText('Gain');
  await expect(item).toHaveAttribute('title', /Audio gain processing/);
  await item.getByTitle('Browse component resources (source / YAML / docs)', { exact: true }).click();
  const dialog = page.getByRole('dialog', { name: 'Component resource browser' });
  await expect(dialog.locator('.resource-toolbar strong')).toHaveText('user/algorithm.c');
  await dialog.locator('button[title="component.en.yaml"]').click();
  await expect(dialog.locator('.resource-toolbar strong')).toHaveText('component.en.yaml');
  await expect(dialog.getByLabel('File code')).toContainText('name: Gain');
  await dialog.locator('button[title="README.en.md"]').click();
  await expect(dialog.locator('.resource-markdown h1')).toContainText('Gain');
  await dialog.getByRole('button', { name: 'Close resource browser' }).click();
  await expect(dialog).toHaveCount(0);

  await page.reload();
  await expect(page.locator('.header-language')).toHaveValue('en-US');
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toBeVisible();
  await expect(page.locator('html')).toHaveAttribute('lang', 'en');

  await page.locator('.header-language').selectOption('zh-CN');
  await expect(page.getByRole('button', { name: '保存', exact: true })).toBeVisible();
  await expect(page.locator('html')).toHaveAttribute('lang', 'zh-CN');
  expect(errors).toEqual([]);
});