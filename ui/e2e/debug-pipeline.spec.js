const { test, expect } = require('@playwright/test');
const fs = require('node:fs');
const path = require('node:path');

const root = path.resolve(process.env.ORPHEUS_UI_BUILD_DIR || path.join(__dirname, '../build'));
const origin = 'http://orpheus-preview.invalid';
const project = 'debug-pipeline-preview';
const revision = JSON.stringify(project);
const component = { id: 'orpheus.builtin.gain', name: '增益', ports: [], parameters: [] };
const document = {
  version: '1.0.0', metadata: { name: project }, sample_rate: 48000, block_size: 32,
  graph: { nodes: ['source', 'gain', 'sink', 'tick_sink'].map((id, i) => ({
    id, component: component.id, position: { x: i * 235, y: 220 }, params: {},
  })),
    connections: [] },
};
test.use({ viewport: { width: 1440, height: 900 } });

test('单条实际调用显示折返、因果端口和单步动画', async ({ page }) => {
  test.skip(!fs.existsSync(path.join(root, 'index.html')), '需要先构建前端静态文件');
  await page.addInitScript(() => {
    const scrollTo = Element.prototype.scrollTo;
    window.pipelineScrolls = [];
    Element.prototype.scrollTo = function (options) {
      if (this.matches('.pipeline-scroll')) window.pipelineScrolls.push(options);
      return scrollTo.apply(this, arguments);
    };
  });
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  const commands = [];
  const writes = [];
  let running = false;
  let paused = false;
  const closed = { ok: true, session_id: null, state: 'closed', input_options: {
    graph: { available: true, kind: 'file' }, original_source: 'graph',
  } };
  const event = (seq, kind, node, extra = {}) => ({ node, seq, kind, tick: 1, frame_index: 0, ...extra });
  const fromSource = { parent_call_id: 1, parent_emit_id: 11, parent_publish_seq: 3,
    inspection: { driver: { kind: 'trigger', port: 'tick' } } };
  const trace = [
    event(1, 'TICK_BEGIN', ''),
    event(2, 'ENTER', 'source', { call_id: 1 }),
    event(3, 'PUBLISH', 'source', { call_id: 1, emit_id: 11, port: 'tick' }),
    event(4, 'ENTER', 'tick_sink', { ...fromSource, call_id: 2, port: 'tick' }),
    event(5, 'RETURN', 'tick_sink', { ...fromSource, call_id: 2 }),
    event(6, 'ENTER', 'gain', { ...fromSource, call_id: 3, port: 'tick' }),
  ];
  const gainPublish = {
    node: 'gain', kind: 'PUBLISH', port: 'out', seq: 7, call_id: 3, emit_id: 12, tick: 1, frame_index: 0,
    inspection: { outputs: [{ port: 'out', sample_format: 'f32', channels: 1, valid_frames: 1, samples: [0.5] }] },
  };
  let current = gainPublish;
  const status = () => running ? {
    ok: true, project_revision: revision, session_id: 'pipeline-session', run_id: 1, source: 'graph',
    pause_id: paused ? current.seq + 16 : 0, state_revision: paused ? current.seq + 6 : 8,
    state: paused ? 'PAUSED' : 'READY_PAUSED', paused,
    execution_note: '同步兼容观测，不代表宿主多 Task 的运行。',
    source_kind: 'file', decoded_source_frames: 96000, source_window_frames: 95976,
    decoded_short_tail_frames: 24, next_source_frame: paused ? 32 : 0,
    nodes: ['source', 'gain', 'sink', 'tick_sink'].map((id) => ({
      id, source_path: [id], component: component.id, inputs: ['in'], outputs: ['out'],
      signatures: { out: { type: 'audio' } },
    })),
    execution_plan: {
      entry_nodes: ['source'], execution_order: ['source', 'gain', 'sink', 'tick_sink'],
      call_graph: { gain: [
        { node: 'sink', source_interface: 'out', target_interface: 'in', every: 2, phase: 1 },
        { node: 'tick_sink', source_interface: 'tick', target_interface: 'tick' },
      ] },
      truncated: false,
    },
    audio_links: [], current: paused ? current : null, events: paused ? [...trace, gainPublish, current] : [],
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
      if (command.op === 'next_call') current = {
        ...current, node: 'sink', kind: 'ENTER', port: 'in', seq: 8, call_id: 4, emit_id: 0,
        parent_call_id: 3, parent_emit_id: 12, parent_publish_seq: 7,
        inspection: { driver: { kind: 'delivery', port: 'in' } },
      };
      json = status();
    } else if (p.endsWith('/jobs') && request.method() === 'POST' && request.postDataJSON()?.operation === 'run') {
      json = { job_id: 'run-job', title: '运行工程' };
    } else if (p === '/api/jobs/run-job') {
      json = { state: 'done', steps: [], result: { status: 'ok', warnings: ['示例通用警告'],
        execution_note: '同步兼容运行，不代表宿主多 Task 的运行。' } };
    } else if (p.endsWith('/debug/open') || p.endsWith('/jobs') && request.method() === 'POST') {
      running = true;
      json = p.endsWith('/jobs') ? { job_id: 'pipeline-job' } : status();
    } else if (p === '/api/jobs/pipeline-job') {
      json = { state: 'done', result: status(), steps: [] };
    } else if (p === '/api/projects/' + project && request.method() === 'GET') json = document;
    if (!['GET', 'HEAD'].includes(request.method()) && !p.startsWith('/api/editor/')
        && !p.includes('/debug/') && !p.endsWith('/jobs') && !p.endsWith('/interfaces')) writes.push(p);
    return route.fulfill({ status: json === undefined ? 404 : 200,
      json: json ?? { detail: p }, headers: { etag: revision } });
  });

  await page.goto(origin);
  await page.getByRole('button', { name: '▶ 运行', exact: true }).click();
  const editorStatus = page.getByRole('group', { name: '工程状态' }).locator('.status');
  await expect(editorStatus).toContainText('执行说明：同步兼容运行，不代表宿主多 Task 的运行。');
  await expect(editorStatus).toContainText('有警告');
  await expect(editorStatus).not.toContainText('占位模块');
  await page.getByRole('button', { name: '构建与运行' }).click();
  await page.getByRole('button', { name: '音频调试工作台', exact: true }).click();
  const panel = page.getByRole('dialog', { name: '音频调试工作台' });
  await expect(panel.getByText('回放工程文件输入，不录制硬件。')).toBeVisible();
  await panel.getByRole('button', { name: '调试原输入', exact: true }).click();
  await panel.getByRole('button', { name: '启动原输入调试', exact: true }).click();
  const stopped = panel.getByRole('status', { name: '当前停点' });
  await expect(stopped).toHaveText(/停点：gain · (输出|发布) out/);
  await expect(panel.locator('.dbg-execution-note')).toHaveText('执行说明：同步兼容观测，不代表宿主多 Task 的运行。');
  const fileProgress = panel.locator('[aria-label="MP3 文件进度"]');
  await expect(fileProgress).toContainText('解码共 96,000 帧');
  await expect(fileProgress).toContainText('下一块起始帧 32');
  await expect(fileProgress).toContainText('文件尾部 24 帧不足整块，不参与单步');
  const before = commands.slice();

  const flow = page.getByRole('region', { name: '执行流程' });
  await expect(flow).toBeVisible();
  const runtime = flow.getByRole('group', { name: '本拍实际调用轨迹' });
  const active = runtime.locator('[aria-current="step"]');
  await expect(runtime.getByRole('listitem')).toHaveCount(7);
  await expect(runtime).toContainText('↩ tick_sink → source');
  await expect(runtime).toContainText('source.tick → gain.tick · 纯触发');
  await expect(active).toHaveText('发布 gain.out');
  await flow.getByRole('button', { name: '看编译顺序' }).click();
  await expect(flow.getByRole('group', { name: '编译执行顺序' }).getByRole('listitem')).toHaveCount(4);
  await flow.getByRole('button', { name: '看实际调用' }).click();
  await runtime.getByRole('button', { name: '进入 source', exact: true }).click();
  const follow = flow.getByRole('checkbox', { name: '画布跟随停点' });
  await follow.uncheck();
  await expect(follow).not.toBeChecked();
  await expect(active).toHaveText('发布 gain.out');
  await expect(stopped).toHaveText(/停点：gain · (输出|发布) out/);
  expect(commands).toEqual(before);

  const scroll = () => runtime.evaluate((el) => el.scrollLeft);
  const startScroll = await scroll();
  await page.getByRole('toolbar', { name: '调试控制' }).getByRole('button', { name: '到下一节点', exact: true }).click();
  await expect(active).toHaveText('gain.out → sink.in · 带数据');
  await expect.poll(scroll).toBeGreaterThan(startScroll + 40);
  await expect.poll(() => page.evaluate(() => window.pipelineScrolls.at(-1)?.behavior)).toBe('smooth');
  expect(commands.slice(before.length).map((command) => command.op)).toEqual(['next_call']);
  expect(writes).toEqual([]);
  expect(errors).toEqual([]);
});
