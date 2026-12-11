const { test, expect } = require('@playwright/test');
const fs = require('node:fs/promises');
const path = require('node:path');

test.use({ viewport: { width: 1600, height: 1000 } });

test('两页面只允许一个写者，接管刷新、保留失权页未保存内容及关闭释放', async ({ browser, request }) => {
  const name = `test_edit_lease_${Date.now()}`;
  const headersFor = async () => {
    const response = await request.post('/api/editor/acquire', { data: { takeover: true } });
    expect(response.ok(), await response.text()).toBeTruthy();
    return { 'X-Orpheus-Edit-Token': (await response.json()).token };
  };
  const setupHeaders = await headersFor();
  const contexts = [];
  try {
    expect((await request.post('/api/projects', { data: { name }, headers: setupHeaders })).status()).toBe(201);
    const document = {
      version: '0.1.0', block_size: 32, sample_rate: 48000,
      graph: { nodes: [{ id: 'gain', component: 'orpheus.builtin.gain',
        params: { gain_db: 1, channels: 1 }, position: { x: 200, y: 120 } }], connections: [] },
    };
    const initial = await request.get(`/api/projects/${name}`);
    expect((await request.put(`/api/projects/${name}`, {
      data: document, headers: { ...setupHeaders, 'If-Match': initial.headers().etag },
    })).ok()).toBeTruthy();
    expect((await request.post('/api/editor/release', { headers: setupHeaders })).ok()).toBeTruthy();
    const open = async () => {
      const context = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
      contexts.push(context);
      const page = await context.newPage();
      await page.route('**/api/projects', (route) =>
        route.request().method() === 'GET' ? route.fulfill({ json: [{ name }] }) : route.continue());
      return page;
    };
    const a = await open();
    const grant = a.waitForResponse((response) =>
      response.url().endsWith('/api/editor/acquire') && response.status() === 200);
    await a.goto('/');
    const oldToken = (await (await grant).json()).token;
    await expect(a.locator('.edit-lease-status')).toContainText('可编辑');
    await a.locator('.react-flow__node[data-id="gain"] .node-title').click();
    const gainA = a.locator('[data-interface="parameter:gain_db"] .param-field input');
    await expect(gainA).toHaveValue('1');
    await gainA.fill('5');
    await gainA.press('Tab');
    await expect.poll(async () => {
      const stored = await (await request.get(`/api/projects/${name}`)).json();
      return stored.graph.nodes[0].params.gain_db;
    }).toBe(5);
    await a.getByRole('checkbox', { name: '自动保存', exact: true }).uncheck();
    await gainA.fill('9');
    await gainA.press('Tab');
    const popupEvent = a.waitForEvent('popup');
    await a.getByRole('button', { name: '独立窗口', exact: true }).click();
    const popup = await popupEvent;
    const popupGain = popup.locator('[data-interface="parameter:gain_db"] .param-field input');
    await expect(popupGain).toHaveValue('9');
    const b = await open();
    await b.goto('/');
    await expect(b.locator('.edit-lease-status')).toContainText('只读');
    await b.getByRole('button', { name: '工程', exact: true }).click();
    await expect(b.getByRole('button', { name: '新建工程', exact: true })).toBeDisabled();
    await b.keyboard.press('Escape');
    expect((await request.put(`/api/projects/${name}/node_notes`, {
      data: { notes: { gain: '只读页打开后才保存的新笔记' } },
      headers: { 'X-Orpheus-Edit-Token': oldToken },
    })).ok()).toBeTruthy();
    b.on('dialog', (dialog) => dialog.accept());
    await b.getByRole('button', { name: '接管并刷新', exact: true }).click();
    await expect(b.locator('.edit-lease-status')).toContainText('可编辑');
    await b.locator('.react-flow__node[data-id="gain"] .node-title').click();
    const gainB = b.locator('[data-interface="parameter:gain_db"] .param-field input');
    await expect(gainB).toHaveValue('5');
    await expect(b.locator('.rightbar .node-notes-textarea')).toHaveValue('只读页打开后才保存的新笔记');
    await a.keyboard.press('Control+s');
    await expect(a.locator('.edit-lease-status')).toContainText('只读');
    await expect(popupGain).toBeDisabled();
    await expect(popupGain).toHaveValue('9');
    for (const operation of ['renew', 'release']) {
      expect((await request.post(`/api/editor/${operation}`, {
        headers: { 'X-Orpheus-Edit-Token': oldToken },
      })).status()).toBe(409);
    }
    expect((await request.put(`/api/projects/${name}`, {
      data: document, headers: { 'X-Orpheus-Edit-Token': oldToken },
    })).status()).toBe(409);
    await gainB.fill('7');
    await gainB.press('Tab');
    await expect.poll(async () =>
      (await (await request.get(`/api/projects/${name}`)).json()).graph.nodes[0].params.gain_db
    ).toBe(7);
    await expect(a.getByRole('button', { name: '重新加载磁盘版本' })).toBeVisible();
    await expect(popupGain).toHaveValue('9');
    await b.close();
    await expect.poll(async () =>
      (await (await request.get('/api/editor/lease')).json()).occupied
    ).toBe(false);
    a.on('dialog', (dialog) => dialog.accept());
    await a.getByRole('button', { name: '接管并刷新', exact: true }).click();
    await expect(a.locator('.edit-lease-status')).toContainText('可编辑');
    await a.locator('.react-flow__node[data-id="gain"] .node-title').click();
    await expect(popup.locator('[data-interface="parameter:gain_db"] .param-field input')).toHaveValue('7');
    const observer = await open();
    await observer.goto('/');
    await expect(observer.locator('.edit-lease-status')).toContainText('只读');
    await expect(observer.getByText(`已打开工程 ${name}`, { exact: true })).toBeVisible();
    const agent = await headersFor();
    const workspace = process.env.ORPHEUS_E2E_WORKSPACE || path.resolve(__dirname, '..', '..', 'workspace');
    const manifest = path.join(workspace, name, 'project.yaml');
    const original = await fs.readFile(manifest, 'utf8');
    const changed = original.replace('  - id: gain\n', '  - id: gain\n    label: 后台修改后的名称\n');
    expect(changed).not.toBe(original);
    await fs.writeFile(manifest + '.next', changed);
    await fs.rename(manifest + '.next', manifest);
    const node = observer.locator('.react-flow__node[data-id="gain"]');
    await expect(node).toContainText('后台修改后的名称');
    await expect(observer.locator('.edit-lease-status')).toContainText('只读');
    const box = await node.locator('.node-title').boundingBox();
    await observer.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await observer.mouse.down();
    await observer.mouse.move(box.x + box.width / 2 + 100, box.y + box.height / 2 + 65, { steps: 5 });
    await observer.mouse.up();
    await expect.poll(async () =>
      (await (await request.get(`/api/projects/${name}`)).json()).graph.nodes[0].position.x
    ).toBeGreaterThan(200);
    expect((await request.post('/api/editor/renew', { headers: agent })).ok()).toBeTruthy();
  } finally {
    for (const context of contexts) await context.close();
    const cleanupHeaders = await headersFor();
    expect((await request.delete(`/api/projects/${name}`, { headers: cleanupHeaders })).ok()).toBeTruthy();
    await request.post('/api/editor/release', { headers: cleanupHeaders });
  }
});
