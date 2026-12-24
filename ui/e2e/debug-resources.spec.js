const { test, expect } = require('@playwright/test');
const fs = require('node:fs');
const path = require('node:path');

const root = path.resolve(__dirname, '../build');
const origin = 'http://orpheus-preview.invalid';
const project = 'debug-resources-preview';
const revision = JSON.stringify(project);
const component = { id: 'orpheus.builtin.gain', name: '增益', ports: [], parameters: [] };
const document = {
  version: '1.0.0', metadata: { name: project }, sample_rate: 48000, block_size: 32,
  graph: { nodes: [{ id: 'gain', component: component.id, position: { x: 200, y: 220 }, params: {} }],
    connections: [] },
};
const files = [
  { path: 'user/algorithm.c', group: '源码', language: 'c', readable: true, content: 'float example_gain = 0.5f;' },
  { path: 'README.md', group: '说明', language: 'markdown', readable: true, content: '# 演示组件算法\n\n将样本乘以增益。' },
];

test.use({ viewport: { width: 1440, height: 900 } });

test('原图暂停可在节点打开同一组件的源码和 README，不改变调试停点', async ({ page }) => {
  test.skip(!fs.existsSync(path.join(root, 'index.html')), '需要先构建前端静态文件');
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  const commands = [];
  const writes = [];
  const openedFiles = [];
  let running = false;
  let paused = false;
  const closed = { ok: true, session_id: null, state: 'closed', input_options: {
    graph: { available: true }, original_source: 'graph',
  } };
  const current = {
    node: 'gain', kind: 'PUBLISH', port: 'out', seq: 1, tick: 1, frame_index: 0,
    inspection: { outputs: [{ port: 'out', sample_format: 'f32', channels: 1, valid_frames: 1, samples: [0.5] }] },
  };
  const status = () => running ? {
    ok: true, project_revision: revision, session_id: 'resources-session', run_id: 1, source: 'graph',
    pause_id: paused ? 19 : 0, state_revision: paused ? 9 : 8,
    state: paused ? 'PAUSED' : 'READY_PAUSED', paused,
    nodes: [{ id: 'gain', source_path: ['gain'], component: component.id, inputs: [], outputs: ['out'], signatures: { out: { type: 'audio' } } }],
    audio_links: [], current: paused ? current : null, events: paused ? [current] : [],
    capabilities: { stepping: true, next_call: true, snapshot: true },
  } : closed;

  await page.route('**/*', async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin !== origin) return route.abort();
    const p = url.pathname;
    if (!p.startsWith('/api/')) {
      const file = path.join(root, p === '/' ? 'index.html' : p);
      if (!fs.existsSync(file) || !fs.statSync(file).isFile()) return route.fulfill({ status: 404 });
      const contentType = { '.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html' }[path.extname(file)];
      return route.fulfill({ path: file, ...(contentType ? { contentType } : {}) });
    }
    let json;
    if (p.startsWith('/api/editor/')) json = { token: 'preview-token', expires_in: 120, editable: true };
    else if (p === '/api/projects') json = [{ name: project }];
    else if (p === '/api/components' || p.endsWith('/components')) json = [component];
    else if (p === '/api/examples') json = [];
    else if (p === '/api/devices') json = { capture: [], playback: [] };
    else if (p.endsWith('/revision')) json = { revision };
    else if (p.endsWith('/interfaces')) json = { nodes: [], connections: [], diagnostics: [] };
    else if (p.endsWith('/node_notes')) json = { notes: {} };
    else if (p.endsWith('/rt/status')) json = { running: false, logs: [], probes: {} };
    else if (p.endsWith('/debug/status')) json = status();
    else if (p.endsWith('/debug/command')) {
      const command = request.postDataJSON();
      commands.push(command);
      if (command.op === 'start') paused = true;
      json = status();
    } else if (p.endsWith('/debug/open') || p.endsWith('/jobs') && request.method() === 'POST') {
      running = true;
      json = p.endsWith('/jobs') ? { job_id: 'resources-job' } : status();
    } else if (p === '/api/jobs/resources-job') {
      json = { state: 'done', result: status(), steps: [] };
    } else if (p.endsWith('/resources')) {
      const name = url.searchParams.get('file');
      if (name) {
        openedFiles.push(name);
        json = files.find((file) => file.path === name);
      } else {
        json = { ...component, package_type: 'source', origin: '组件库', files };
      }
    } else if (p === '/api/projects/' + project && request.method() === 'GET') json = document;
    if (!['GET', 'HEAD'].includes(request.method()) && !p.startsWith('/api/editor/')
        && !p.includes('/debug/') && !p.endsWith('/jobs') && !p.endsWith('/interfaces')) writes.push(p);
    return route.fulfill({ status: json === undefined ? 404 : 200,
      json: json ?? { detail: p }, headers: { etag: revision } });
  });

  await page.goto(origin);
  await page.getByRole('button', { name: '构建与运行' }).click();
  await page.getByRole('button', { name: '音频调试工作台', exact: true }).click();
  const panel = page.getByRole('dialog', { name: '音频调试工作台' });
  await panel.getByRole('button', { name: '调试原输入', exact: true }).click();
  await panel.getByRole('button', { name: '启动原输入调试', exact: true }).click();
  const stopped = panel.getByRole('status', { name: '当前停点' });
  await expect(stopped).toHaveText(/停点：gain · (输出|发布) out/);
  const before = commands.slice();

  const node = page.locator('.react-flow__node[data-id="gain"]');
  await node.hover();
  await node.getByRole('button', { name: '浏览组件资源', exact: true }).click();
  const browser = page.getByRole('dialog', { name: '组件资源浏览器' });
  await expect(browser.getByLabel('文件代码')).toContainText('float example_gain = 0.5f;');
  await browser.getByRole('button', { name: '说明', exact: true }).click();
  await expect(browser.getByRole('heading', { name: '演示组件算法' })).toBeVisible();
  await browser.getByRole('button', { name: '关闭资源浏览器' }).click();
  await expect(browser).toHaveCount(0);

  await expect(stopped).toHaveText(/停点：gain · (输出|发布) out/);
  expect(openedFiles).toEqual(['user/algorithm.c', 'README.md']);
  expect(commands).toEqual(before);
  expect(writes).toEqual([]);
  expect(errors).toEqual([]);
});
