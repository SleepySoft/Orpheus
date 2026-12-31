const { test, expect } = require('./editor-test');
const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');

const name = `e2e_example_series_${Date.now()}`;
const recipeName = `${name}_recipe`;

test.afterAll(async ({ request }) => {
  await request.delete(`/api/projects/${name}`);
  await request.delete(`/api/projects/${recipeName}`);
});

test('配方复制为完整工程后可从工程列表打开', async ({ page, request }) => {
  const root = path.resolve(__dirname, '../..');
  execFileSync(process.env.ORPHEUS_PYTHON || 'python', [
    path.join(root, 'scripts/materialize_example_recipe.py'),
    '01_music_player/recipe_offline.yaml', path.join(root, 'workspace', recipeName),
  ], { cwd: root, encoding: 'utf8', windowsHide: true });
  await page.goto('/');
  await page.getByLabel('当前工程', { exact: true }).selectOption(recipeName);
  await expect(page.locator('.react-flow__node')).toHaveCount(3);
  await expect(page.getByLabel('活动环境', { exact: true })).toHaveValue('文件回归');
  await expect(page.locator('.react-flow__node[data-id="output"]')).toContainText('导出处理结果');
  await page.locator('.react-flow__node[data-id="model"]').dblclick();
  await page.locator('.react-flow__node[data-id="playback"]').dblclick();
  await expect(page.locator('.react-flow__node[data-id="volume"]')).toBeVisible();
  const compiled = await request.post(`/api/projects/${recipeName}/compile`);
  expect(compiled.ok(), await compiled.text()).toBeTruthy();
});

test('推荐菜单只包含公开示例，播放器可导入并展开用途模块', async ({ page, request }) => {
  const examples = await (await request.get('/api/examples')).json();
  const exampleRoot = path.resolve(__dirname, '../../examples');
  const expected = fs.readdirSync(exampleRoot, { withFileTypes: true })
    .filter((entry) => entry.isDirectory() && fs.existsSync(path.join(exampleRoot, entry.name, 'project.yaml')))
    .map((entry) => entry.name).sort();
  expect(examples).toEqual(expected);
  expect(examples).toEqual(expect.arrayContaining(['01_music_player', '12_platform_deployment', '16_stereo_clarity', '17_stereo_clarity_pro']));
  expect(examples).not.toContain('test_fixtures');
  expect(examples).not.toContain('wav_gain_biquad');

  await page.goto('/');
  await page.getByRole('button', { name: '工程', exact: true }).click();
  const selector = page.getByLabel('导入示例', { exact: true });
  await expect(selector.locator('option')).toHaveCount(examples.length + 1);
  page.once('dialog', (dialog) => dialog.accept(name));
  await selector.selectOption('01_music_player');
  await expect(page.getByLabel('当前工程', { exact: true })).toHaveValue(name);
  await expect(page.locator('.react-flow__node')).toHaveCount(3);
  await expect(page.getByLabel('活动环境', { exact: true })).toHaveValue('Windows 播放');
  await page.getByRole('button', { name: '工程导航', exact: true }).click();
  await page.getByRole('button', { name: '打开环境 文件回归' }).click();
  await page.locator('.react-flow__node[data-id="model"]').dblclick();
  await expect(page.getByLabel('活动环境', { exact: true })).toHaveValue('文件回归');
  await expect.poll(async()=> (await (await request.get('/api/projects/'+name)).json()).active_environment).toBe('文件回归');
  await expect(page.locator('.react-flow__node[data-id="tone"]')).toContainText('音色与平衡');

  const directory = path.resolve(__dirname, '../../workspace', name);
  expect(fs.existsSync(path.join(directory, 'assets/music.wav'))).toBeTruthy();
  expect(fs.existsSync(path.join(directory, 'components/tone/component.yaml'))).toBeTruthy();
  await page.locator('.react-flow__node[data-id="tone"]').dblclick();
  await expect(page.locator('.react-flow__node[data-id="bass"]')).toBeVisible();
  await expect(page.locator('.react-flow__node[data-id="balance"]')).toBeVisible();
  const compiled = await request.post(`/api/projects/${name}/compile`);
  expect(compiled.ok(), await compiled.text()).toBeTruthy();
});
