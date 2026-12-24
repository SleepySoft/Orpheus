const { test, expect } = require('./editor-test');
const fs = require('fs');
const path = require('path');

test.use({ viewport: { width: 1600, height: 1000 } });
const name = `e2e_lifecycle_${Date.now()}`;
const cid = `project.custom.lifecycle_${Date.now()}`;
const packagePath = path.resolve(__dirname, '../../workspace', name, 'components/my_effect');

test.beforeAll(async ({ request }) => {
  expect((await request.post('/api/projects', { data: { name } })).ok()).toBeTruthy();
  const configuration = `id: ${cid}
name: 哈希构建测试组件
version: 0.1.0
interfaces:
  input: {type: audio, direction: input, channels: 1, process: true}
  output: {type: audio, direction: output, channels: 1}
  gain: {type: float, default: 1.0, update_policy: immediate}
`;
  const saved = await request.put(`/api/projects/${name}/source-components/my_effect`, { data: { configuration } });
  expect(saved.ok()).toBeTruthy();
  const generated = await request.post(`/api/projects/${name}/source-components/my_effect/generate`, {
    data: { expected_sha256: (await saved.json()).sha256 },
  });
  expect((await generated.json()).registered).toBeTruthy();
});
test.afterAll(async ({ request }) => { await request.delete(`/api/projects/${name}`); });
async function open(page) {
  await page.route('**/api/devices', (route) => route.fulfill({ json: { capture: [], playback: [] } }));
  await page.route('**/api/projects', (route) => route.request().method() === 'GET'
    ? route.fulfill({ json: [{ name }] }) : route.continue());
  await page.goto('/');
  await expect(page.getByText(`已打开工程 ${name}`, { exact: true })).toBeVisible();
}

test('界面生成、构建项目组件并检测外部编辑，保留手写算法', async ({ page }, testInfo) => {
  test.setTimeout(120000);
  await open(page);
  await page.getByPlaceholder('搜索组件（中/英文模糊）').fill(cid);
  await page.locator('.palette-item').dragTo(page.locator('.canvas'));
  await page.locator('.palette-item').getByTitle('浏览组件资源（源码 / YAML / 说明）', { exact: true }).click();
  const resources = page.getByRole('dialog', { name: '组件资源浏览器' });
  const lifecycle = resources.getByRole('region', { name: '组件生成与构建' });
  await expect(lifecycle).toContainText('生成：最新');
  await lifecycle.getByRole('button', { name: '校验声明' }).click();
  await expect(lifecycle).toContainText('声明校验通过');
  await lifecycle.getByRole('button', { name: '构建组件' }).click();
  await expect(lifecycle).toContainText('构建：最新', { timeout: 90000 });
  const algorithm = path.join(packagePath, 'user/algorithm.c');
  const original = fs.readFileSync(algorithm, 'utf8');
  const edited = original + '\n/* lifecycle external edit */\n';
  fs.writeFileSync(algorithm, edited);
  await lifecycle.getByRole('button', { name: '刷新状态' }).click();
  await expect(lifecycle).toContainText('构建：待构建');
  await resources.getByRole('button', { name: '刷新文件', exact: true }).click();
  await expect(resources.getByLabel('文件代码')).toContainText('lifecycle external edit');
  await lifecycle.getByRole('button', { name: '构建组件' }).click();
  await expect(lifecycle).toContainText('构建：最新', { timeout: 90000 });
  fs.appendFileSync(path.join(packagePath, 'component.yaml'), '\n  learning_value: {type: float, default: 0.25, update_policy: immediate}\n# external declaration change\n');
  await lifecycle.getByRole('button', { name: '刷新状态' }).click();
  await expect(lifecycle).toContainText('生成：待生成');
  await expect(lifecycle.getByRole('button', { name: '构建组件' })).toBeDisabled();
  await lifecycle.getByRole('button', { name: '生成组件代码' }).click();
  await expect(lifecycle).toContainText('生成：最新');
  expect(fs.readFileSync(algorithm, 'utf8')).toBe(edited);
  await expect(lifecycle).toContainText('手写算法保留');
  await expect(lifecycle.getByRole('button', { name: '构建组件', exact: true })).toBeEnabled();
  await expect(resources.getByLabel('文件代码')).toContainText('lifecycle external edit');
  await page.screenshot({ path: testInfo.outputPath('component-lifecycle.png') });
  await resources.getByRole('button', { name: '关闭资源浏览器' }).click();
  await page.locator('.react-flow__node .node-title').click();
  await expect(page.locator('.sidebar [data-interface="parameter:learning_value"]')).toBeVisible();
});

test('工程菜单只构建所用组件，不运行，第二次复用匹配的哈希记录', async ({ page, request }) => {
  test.setTimeout(120000);
  const document = {
    version: '0.1.0', metadata: { name }, sample_rate: 48000, block_size: 128,
    imports: ['components/my_effect/component.yaml'],
    graph: { nodes: [
      { id: 'signal', component: 'orpheus.builtin.signal_gen', params: { channels: 1, duration: 0.01 } },
      { id: 'effect', component: cid, params: {} },
      { id: 'output', component: 'orpheus.builtin.wav_out', params: { channels: 1, file_path: 'outputs/test.wav' } },
    ], connections: [{ from: 'signal:out', to: 'effect:input' }, { from: 'effect:output', to: 'output:in' }] },
  };
  expect((await request.put(`/api/projects/${name}`, { data: document })).ok()).toBeTruthy();
  await open(page);
  const build = async () => {
    await page.getByRole('button', { name: '构建与运行', exact: true }).click();
    const response = page.waitForResponse((value) => value.url().endsWith('/build-components'));
    await page.getByRole('button', { name: '构建所用组件', exact: true }).click();
    const result = await response;
    expect(result.ok(), await result.text()).toBeTruthy();
    return result.json();
  };
  const first = await build();
  expect(first.built).toContain(cid);
  const second = await build();
  expect(second.count).toBe(0);
  await expect(page.getByText('构建完成：更新 0 个组件；其余内容哈希未变', { exact: true }).first()).toBeVisible();
});
