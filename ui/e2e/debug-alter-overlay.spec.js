const { test, expect } = require('@playwright/test');
const fs = require('node:fs');
const path = require('node:path');

const root = path.resolve(__dirname, '../build');
const origin = 'http://orpheus-preview.invalid';
const project = 'debug-alter-preview';
const revision = JSON.stringify(project);
const component = { id: 'orpheus.builtin.gain', name: '增益', ports: [], parameters: [] };
const document = {
  version: '1.0.0', metadata: { name: project }, sample_rate: 48000, block_size: 32,
  graph: { nodes: ['source', 'gain'].map((id, i) => ({
    id, component: component.id, alters: [i ? 'source' : 'gain'],
    position: { x: 200 + i * 290, y: 210 }, params: {},
  })),
    connections: [] },
};
test.use({ viewport: { width: 1440, height: 900 } });

test('平台替代框在普通与调试画布中都随节点平移缩放', async ({ page }) => {
  test.skip(!fs.existsSync(path.join(root, 'index.html')), '需要先构建前端静态文件');
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  const commands = [];
  let running = false;
  let paused = false;
  const closed = { ok: true, session_id: null, state: 'closed', input_options: {
    graph: { available: true }, original_source: 'graph',
  } };
  const current = {
    node: 'gain', kind: 'PUBLISH', port: 'out', seq: 3, call_id: 2, tick: 1, frame_index: 0,
    inspection: { outputs: [{ port: 'out', sample_format: 'f32', channels: 1, valid_frames: 1, samples: [0.5] }] },
  };
  const status = () => running ? {
    ok: true, project_revision: revision, session_id: 'alter-session', run_id: 1, source: 'graph',
    pause_id: paused ? 19 : 0, state_revision: paused ? 9 : 8,
    state: paused ? 'PAUSED' : 'READY_PAUSED', paused,
    nodes: ['source', 'gain'].map((id) => ({
      id, source_path: [id], component: component.id, inputs: ['in'], outputs: ['out'],
      signatures: { out: { type: 'audio' } },
    })),
    audio_links: [], current: paused ? current : null, events: paused ? [
      { node: 'source', kind: 'ENTER', port: 'tick', seq: 1, call_id: 1, tick: 1 },
      { node: 'gain', kind: 'ENTER', port: 'in', seq: 2, call_id: 2, tick: 1 },
      current,
    ] : [],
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
    else if (p.endsWith('/debug/close')) { running = false; json = closed; }
    else if (p.endsWith('/debug/status')) json = status();
    else if (p.endsWith('/debug/command')) {
      const command = request.postDataJSON();
      commands.push(command);
      if (command.op === 'start') paused = true;
      json = status();
    } else if (p.endsWith('/debug/open') || p.endsWith('/jobs') && request.method() === 'POST') {
      running = true;
      json = p.endsWith('/jobs') ? { job_id: 'alter-job' } : status();
    } else if (p === '/api/jobs/alter-job') {
      json = { state: 'done', result: status(), steps: [] };
    } else if (p === '/api/projects/' + project && request.method() === 'GET') json = document;
    return route.fulfill({ status: json === undefined ? 404 : 200,
      json: json ?? { detail: p }, headers: { etag: revision } });
  });

  await page.goto(origin);
  const frame = page.locator('.alter-group-frame');
  const left = page.locator('.react-flow__node[data-id="source"]');
  const right = page.locator('.react-flow__node[data-id="gain"]');
  await expect(frame).toHaveCount(1);
  await expect(frame.getByText('平台替代 · 2 选 1')).toBeVisible();
  const box = async (target) => {
    const found = await target.boundingBox();
    expect(found).not.toBeNull();
    return found;
  };
  async function offsets() {
    const [f, a, b] = await Promise.all([box(frame), box(left), box(right)]);
    return {
      top: Math.min(a.y, b.y) - f.y,
      bottom: f.y + f.height - Math.max(a.y + a.height, b.y + b.height),
      left: Math.min(a.x, b.x) - f.x,
      right: f.x + f.width - Math.max(a.x + a.width, b.x + b.width),
      width: f.width,
    };
  }
  await expect.poll(async () => (await offsets()).bottom).toBeGreaterThan(0);
  const basis = await offsets();
  expect(basis.top).toBeGreaterThan(0);
  expect(basis.bottom).toBeGreaterThan(0);
  await page.getByRole('button', { name: '构建与运行' }).click();
  await page.getByRole('button', { name: '音频调试工作台', exact: true }).click();
  const panel = page.getByRole('dialog', { name: '音频调试工作台' });
  await panel.getByRole('button', { name: '调试原输入', exact: true }).click();
  await panel.getByRole('button', { name: '启动原输入调试', exact: true }).click();
  const stopped = panel.getByRole('status', { name: '当前停点' });
  await expect(stopped).toHaveText(/停点：gain · (输出|发布) out/);
  const before = commands.slice();

  const screenGap = await offsets();
  for (const side of ['top', 'bottom', 'left', 'right']) {
    expect(screenGap[side], side).toBeGreaterThan(0);
    expect(Math.abs(screenGap[side] - basis[side]), side).toBeLessThan(2);
  }

  // Reproduce the former parent without running an old package or changing application state.
  const oldShift = await frame.evaluate((element) => {
    const overlay = element.closest('.alter-group-overlay');
    const parent = overlay.parentElement;
    const next = overlay.nextSibling;
    const canvas = parent.closest('.canvas');
    const fixed = element.getBoundingClientRect().top;
    try {
      canvas.appendChild(overlay);
      const old = element.getBoundingClientRect().top;
      return { pixels: fixed - old, padding: parseFloat(getComputedStyle(canvas).paddingTop) };
    } finally {
      parent.insertBefore(overlay, next);
    }
  });
  expect(oldShift.padding).toBeGreaterThan(0);
  expect(Math.abs(oldShift.pixels - oldShift.padding)).toBeLessThan(2);

  const zoom = page.getByRole('button', { name: 'zoom out', exact: true });
  await zoom.click();
  await expect.poll(async () => (await offsets()).width).toBeLessThan(screenGap.width - 12);
  const scaled = await offsets();
  for (const side of ['top', 'bottom', 'left', 'right']) {
    expect(Math.abs(scaled[side] - screenGap[side]), side).toBeLessThan(2);
  }
  page.once('dialog', (dialog) => dialog.accept());
  await panel.getByRole('button', { name: '退出调试', exact: true }).click();
  await expect(panel).toHaveCount(0);
  const beforeDrag = await offsets();
  const header = await box(right.locator('.node-header'));
  await page.mouse.move(header.x + header.width / 2, header.y + 12);
  await page.mouse.down();
  await page.mouse.move(header.x + header.width / 2 + 100, header.y + 48, { steps: 8 });
  await page.mouse.up();
  await expect.poll(async () => (await offsets()).width).toBeGreaterThan(beforeDrag.width + 50);
  const afterDrag = await offsets();
  for (const side of ['top', 'bottom', 'left', 'right']) {
    expect(Math.abs(afterDrag[side] - beforeDrag[side]), side).toBeLessThan(2);
  }
  expect(commands).toEqual(before);
  expect(errors).toEqual([]);
});
