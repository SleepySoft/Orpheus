const { test: base, expect } = require('@playwright/test');

// 这组用例要实际拖动滚动条；保留工程的浏览器启动配置，仅取消默认隐藏滚动条。
const test = base.extend({
  launchOptions: [async ({ launchOptions }, use) => {
    const ignored = launchOptions.ignoreDefaultArgs;
    await use({ ...launchOptions, ignoreDefaultArgs: ignored === true ? true
      : [...new Set([...(ignored || []), '--hide-scrollbars'])] });
  }, { scope: 'worker' }],
});
const fs = require('node:fs');
const path = require('node:path');

const root = path.resolve(process.env.ORPHEUS_UI_BUILD_DIR || path.join(__dirname, '../build'));
const origin = 'http://orpheus-timing.invalid';
const project = 'timing-preview';
const revision = JSON.stringify(project);
const comp = 'orpheus.builtin.timing_fixture';
const ports = [
  { id: 'in', direction: 'input', type: 'audio', process: true, channels: 2 },
  { id: 'out', direction: 'output', type: 'audio', drive_port_no: 1, channels: 2 },
  { id: 'tick', direction: 'output', type: 'trigger', drive_port_no: 2 },
];
const nodes = ['beat', 'first', 'second'];
const endpoint = (node) => ({ node, source_path: [node] });
const components = [{ id: comp, name: '测试组件', ports, parameters: [] },
  { id: 'orpheus.builtin.sweep_gen', name: '扫频信号源', source_family: 'test_signal', source_capabilities: { debug_inputs: ['graph'] } },
  { id: 'orpheus.builtin.sport_tdm_in', name: 'SPORT 输入', source_family: 'hardware_audio', source_capabilities: { debug_inputs: [] } },
];
const document = {
  version: '1.0.0', metadata: { name: project }, sample_rate: 48000, block_size: 32,
  graph: { nodes: nodes.map((id, i) => ({
    id, component: comp, position: { x: 80 + (i ? 280 : 0), y: 80 + i * 115 }, params: {},
  })).concat(['left', 'right'].map((id, i) => ({
    id, label: id === 'left' ? '左支路' : '右支路', component: 'sub:repeat', position: { x: 650, y: 85 + 120 * i },
  }))), connections: [{ from: 'beat:out', to: 'first:in' }, { from: 'beat:out', to: 'second:in' }] },
  subcomponents: [{ id: 'repeat', name: '重复的子组件', ports: [], graph: {
    nodes: [{ id: 'worker', component: comp, position: { x: 130, y: 105 } }], connections: [],
  } }],
};
const timing = {
  project_revision: revision,
  tasks: [{ id: 'drive', sample_rate: 48000, tick_frames: 32, clock_domain: 'dsp',
    source: endpoint('beat'), entries: [endpoint('beat')] }],
  nodes: nodes.map((id) => ({ id, source_path: [id], task: 'drive', sample_rate: 48000, frames: 32,
    emission: id === 'beat' ? { kind: 'declared', ports: ['out', 'tick'], may_skip: true } : { kind: 'unknown' },
    dispatch: id === 'beat' ? ['first', 'second'].map((to, i) => ({
      from_port: 'out', to_node: to, to_path: [to], to_port: 'in', kind: 'audio', ordinal: i + 1,
    })) : [],
  })).concat(['left', 'right'].map((id) => ({
    id: id + '__worker', source_path: [id, 'worker'], task: 'drive', sample_rate: 48000, frames: 32,
    emission: { kind: 'unknown' }, dispatch: [],
  }))),
  clock_trees: [{ task: 'drive', root: endpoint('beat'), sample_rate: 48000, tick_frames: 32, clock_domain: 'dsp',
    root_clock_hint: 'file', nodes: [
      { id: 'beat', source_path: ['beat'], role: 'root', dispatch_style: 'multi_port', incoming: [] },
      ...['first', 'second'].map((id, i) => ({
        id, source_path: [id], role: 'member',
        incoming: [{ ...endpoint('beat'), from_port: 'out', to_port: 'in', kind: 'sync_emit', ordinal: i + 1 }],
      })),
      { id: 'mid', source_path: ['mid'], role: 'member',
        incoming: [{ ...endpoint('first'), from_port: 'out', to_port: 'in', kind: 'sync_emit' }] },
      { id: 'fan', source_path: ['fan'], role: 'dispatch', dispatch_style: 'port_fanout',
        incoming: [{ ...endpoint('mid'), from_port: 'out', to_port: 'in', kind: 'sync_emit' }] },
      ...['leafA', 'leafB'].map((id, i) => ({ id, source_path: [id], role: 'member',
        incoming: [{ ...endpoint('fan'), from_port: 'out', to_port: 'in', kind: 'sync_emit', ordinal: i + 1 }] })),
      ...['left', 'right'].map((id, i) => ({
        id: id + '__worker', source_path: [id, 'worker'], role: 'divider',
        divider: { every: i ? 10 : 8, phase: 0, basis: 'received_trigger' }, ...(i ? { dispatch_style: 'mixed' } : {}),
        incoming: [{ ...endpoint('beat'), from_port: 'tick', to_port: 'tick', kind: 'sync_emit' }],
      })),
    ] }],
  unattached_sources: [{ node: 'independent', source_path: ['independent'], reason: 'isolated_root', source_kind: 'clock_source' }],
  clock_tree_capabilities: { queued_task_activation: false, physical_alignment_verified: false },
};

async function badgeContrast(badge) {
  return badge.evaluate((element) => {
    const styles = getComputedStyle(element);
    const luminance = (color) => {
      const channels = color.match(/[0-9.]+/g).slice(0, 3).map((value) => Number(value) / 255);
      return channels.map((x) => x <= 0.04045 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4))
        .reduce((sum, component, i) => sum + component * [0.2126, 0.7152, 0.0722][i], 0);
    };
    const values = [luminance(styles.color), luminance(styles.backgroundColor)].sort((a, b) => a - b);
    return { color: styles.color, background: styles.backgroundColor, ratio: (values[1] + 0.05) / (values[0] + 0.05) };
  });
}

async function mockTimingEditor(page, timingData, persistence) {
  let savedDocument = persistence?.document || document;
  await page.route('**/*', async (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) return route.abort();
    const p = url.pathname;
    if (!p.startsWith('/api/')) {
      const file = path.join(root, p === '/' ? 'index.html' : p);
      if (!fs.existsSync(file) || !fs.statSync(file).isFile()) return route.fulfill({ status: 404 });
      const contentType = { '.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html' }[path.extname(file)];
      return route.fulfill({ path: file, ...(contentType ? { contentType } : {}) });
    }
    let json;
    if (p === '/api/editor/acquire' && persistence?.readOnly) {
      return route.fulfill({ status: 409, json: { detail: '编辑权由其它页面持有' } });
    }
    if (p.startsWith('/api/editor/')) json = { token: 'preview-token', expires_in: 120, editable: true };
    else if (p === '/api/projects') json = [{ name: project }];
    else if (p === '/api/projects/' + project && persistence && route.request().method() === 'PUT') {
      if (persistence.rejectWrite) return route.fulfill({ status: 412, json: { detail: '版本已变化' } });
      if (persistence.failWrite) return route.fulfill({ status: 503, json: { detail: '测试保存失败' } });
      savedDocument = route.request().postDataJSON();
      persistence.writes.push(savedDocument);
      json = { revision };
    } else if (p === '/api/projects/' + project) json = savedDocument;
    else if (p === '/api/components' || p.endsWith('/components')) json = components;
    else if (p === '/api/examples') json = [];
    else if (p === '/api/devices') json = { capture: [], playback: [] };
    else if (p.endsWith('/revision')) json = { revision };
    else if (p.endsWith('/interfaces')) json = { nodes: [], connections: [], diagnostics: [] };
    else if (p.endsWith('/node_notes')) json = { notes: {} };
    else if (p.endsWith('/rt/status')) json = { running: false, logs: [], probes: {} };
    else if (p.endsWith('/compile')) {
      if (persistence?.calls) persistence.calls.compile += 1;
      json = { nodes: 3, buffers: 2, execution_order: nodes };
    }
    else if (p.endsWith('/timing')) {
      const draft = route.request().postDataJSON()?.document;
      if (persistence?.calls) persistence.calls.timing.push(draft);
      if (persistence?.failTiming) return route.fulfill({ status: 422, json: { detail: '测试时序读取失败' } });
      if (draft && persistence?.verify) {
        persistence.preflights.push(draft);
        if (!persistence.verify()) return route.fulfill({ status: 422, json: { detail: '时序检查失败：测试拒绝' } });
      }
      json = typeof timingData === 'function' ? timingData(draft || savedDocument) : timingData;
    }
    return route.fulfill({ status: json === undefined ? 404 : 200,
      json: json ?? { detail: p }, headers: { etag: revision } });
  });
}

test('原图检查显示任务时钟、局部发口和派发序，未知先后不猜', async ({ page }) => {
  test.skip(!fs.existsSync(path.join(root, 'index.html')), '先构建前端静态文件');
  const pageErrors = [];
  page.on('pageerror', (error) => pageErrors.push(error.message));
  await mockTimingEditor(page, timing);
  await page.goto(origin);
  await expect(page.locator('.palette-category').filter({ hasText: '测试信号' })).toContainText('调试输入：原图输入');
  await expect(page.locator('.palette-category').filter({ hasText: '硬件音频入口' })).toContainText('当前无已声明调试输入');
  await page.getByRole('button', { name: '构建与运行', exact: true }).click();
  await page.getByRole('button', { name: '检查图', exact: true }).click();
  const beat = page.locator('.react-flow__node[data-id="beat"]');
  await expect(beat).toContainText('驱动根 · 48000 Hz · 每拍 32 帧');
  await beat.locator('.node-title').click();
  const panel = page.getByRole('region', { name: '编译时序' });
  await expect(panel).toContainText('时钟域 dsp');
  await expect(panel).toContainText('out → tick');
  await expect(panel).toContainText('first.in');
  await expect(page.locator('.graph-timing-edge[data-edge-id="e-beat:out-first:in"]')).toHaveText('#1');
  await expect(page.locator('.graph-timing-edge[data-edge-id="e-beat:out-second:in"]')).toHaveText('#2');
  await page.locator('.react-flow__node[data-id="first"] .node-title').click();
  await expect(panel).toContainText('发口先后未声明');
  await expect(page.locator('.graph-timing-edge[data-edge-id="e-beat:out-first:in"]')).toHaveText('#1');

  const quick = page.getByRole('group', { name: '常用操作' });
  const clockButton = quick.getByRole('button', { name: '时钟树', exact: true });
  for (const width of [360, 830]) {
    await page.setViewportSize({ width, height: 840 });
    const settings = await quick.getByRole('button', { name: '参数总览', exact: true }).boundingBox();
    const clock = await clockButton.boundingBox();
    expect(clock.x).toBeGreaterThanOrEqual(settings.x + settings.width);
    expect(clock.y).toBe(settings.y);
    expect(clock.x + clock.width).toBeLessThanOrEqual(width);
    expect(await quick.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  const openTree = async () => {
    await clockButton.click();
    await expect(page.getByRole('dialog', { name: '时钟树' })).toBeVisible();
  };
  await openTree();
  const tree = page.getByRole('dialog', { name: '时钟树' });
  await expect(tree.locator('.clock-dispatch-badge')).toHaveCount(0);
  await expect(tree).not.toContainText(/leafA|leafB|÷8|÷10/);
  const expandExecution = () => tree.getByRole('button', { name: '展开执行树', exact: true }).click();
  await expandExecution();
  const execution = tree.locator('.clock-inline-execution:visible');
  const rootNode = execution.locator('.clock-execution-branches');
  const direct = rootNode.locator(':scope > .clock-tree-node');
  await expect(execution.locator('.clock-root, .clock-root-info')).toHaveCount(0);
  await expect(tree.locator('.clock-root-info')).toHaveCount(1);
  await expect(direct).toHaveCount(4);
  await expect(direct.first()).toContainText('beat.out → first.in');
  await expect(direct.first().locator(':scope > .clock-tree-row .clock-wire-label')).toHaveAttribute('title', /同出口派发 1/);
  const branchStrokes = await direct.first().evaluate((node) => ({
    vertical: getComputedStyle(node, '::before').borderLeftWidth,
    horizontal: getComputedStyle(node, '::after').borderTopWidth,
  }));
  expect(branchStrokes).toEqual({ vertical: '2px', horizontal: '2px' });
  await expect(tree).toContainText('÷8');
  await expect(tree).toContainText('÷10');
  await expect(tree).toContainText('2 个分发源');
  await expect(tree.locator('.clock-dispatch-badge')).toHaveCount(2);
  const fan = tree.locator('.clock-card-line').filter({ hasText: 'fan' });
  await expect(fan.locator('.clock-dispatch-badge')).toHaveCount(0);
  await expect(tree).not.toContainText(/mid|leafA|leafB/);
  await tree.getByRole('button', { name: /展开普通节点/ }).click();
  await expect(tree).toContainText('mid');
  await expect(tree).toContainText('leafA');
  await expect(tree.locator('.clock-dispatch-badge')).toHaveCount(2);
  await tree.getByRole('button', { name: '收起普通节点' }).click();
  await expect(tree).not.toContainText(/mid|leafA|leafB/);
  await expect(tree).not.toContainText(/驱动源直连|分频与选拍|所选实例|发口 out/);
  const unattached = tree.getByRole('complementary', { name: '未接入时钟树的源' }).filter({ hasText: 'independent' });
  await expect(unattached).toContainText('independent');
  await expect(unattached).toContainText('无驱动下游');
  await expect(rootNode).not.toContainText('independent');
  await rootNode.getByRole('button', { name: 'right › worker', exact: true }).click();
  await expect(tree).not.toBeVisible();
  const ancestry = page.getByRole('navigation', { name: '画布层级' });
  await expect(ancestry.locator('[aria-current]')).toHaveText('右支路');
  const worker = page.locator('.react-flow__node[data-id="worker"]');
  await expect(worker).toHaveClass(/selected/);
  await expect(worker).toContainText('分频 · ÷10');
  await openTree();
  await expect(execution).toBeVisible();
  await rootNode.getByRole('button', { name: 'left › worker', exact: true }).click();
  await expect(ancestry.locator('[aria-current]')).toHaveText('左支路');
  await expect(worker).toContainText('分频 · ÷8');
  expect(pageErrors).toEqual([]);
});


test('时钟树双向滚动，标题可移动，窗口可调大小并保留还原位置', async ({ page }) => {
  test.skip(!fs.existsSync(path.join(root, 'index.html')), '先构建前端静态文件');
  await page.setViewportSize({ width: 1360, height: 800 });
  const ids = Array.from({ length: 34 }, (_, i) => 'wide_clock_branch_for_scroll_' + i);
  const longTiming = { ...timing, clock_trees: [{ ...timing.clock_trees[0], nodes: [
    timing.clock_trees[0].nodes[0],
    ...ids.map((id, i) => ({ id, source_path: [id], role: 'divider',
      divider: { every: 8, phase: 0 },
      incoming: [{ ...endpoint(ids[i - 1] || 'beat'), from_port: 'output_trigger', to_port: 'clock_input',
        kind: 'sync_emit', ordinal: 1 }],
    })),
  ] }] };
  await mockTimingEditor(page, longTiming);
  await page.goto(origin);
  await page.getByRole('button', { name: '构建与运行', exact: true }).click();
  await page.getByRole('button', { name: '检查图', exact: true }).click();
  await expect(page.locator('.react-flow__node[data-id="beat"]')).toContainText('驱动根');
  const open = page.getByRole('group', { name: '常用操作' }).getByRole('button', { name: '时钟树', exact: true });
  await open.click();
  const dialog = page.getByRole('dialog', { name: '时钟树' });
  await dialog.getByRole('button', { name: '展开执行树', exact: true }).click();
  const surface = dialog.getByRole('region', { name: '时钟树滚动画布' });
  const close = dialog.getByRole('button', { name: '关闭', exact: true });
  const resize = dialog.getByRole('button', { name: '调整窗口大小' });
  await expect(resize).toBeVisible();
  const initial = await dialog.boundingBox();
  const address = await surface.boundingBox();
  const collect = () => surface.evaluate((el) => ({
    x: el.scrollLeft, y: el.scrollTop,
    overflowX: el.scrollWidth - el.clientWidth, overflowY: el.scrollHeight - el.clientHeight,
    rail: el.offsetHeight - el.clientHeight,
  }));
  const metrics = await collect();
  expect(metrics.overflowX).toBeGreaterThan(80);
  expect(metrics.overflowY).toBeGreaterThan(100);
  expect(metrics.rail).toBeGreaterThanOrEqual(10);
  expect(address.y + address.height).toBeLessThan(initial.y + initial.height);
  const headerStart = await close.boundingBox();
  await surface.hover({ position: { x: 40, y: 40 } });
  await page.mouse.wheel(0, 340);
  await expect.poll(async () => (await collect()).y).toBeGreaterThan(80);
  // 横向的原生滑条还留在窗底，可以在垂直滚动之后直接拖动。
  const trackY = address.y + address.height - metrics.rail / 2;
  await page.mouse.move(address.x + 30, trackY);
  await page.mouse.down();
  await page.mouse.move(address.x + 200, trackY, { steps: 8 });
  await page.mouse.up();
  await expect.poll(async () => (await collect()).x).toBeGreaterThan(50);
  expect((await close.boundingBox()).y).toBe(headerStart.y);

  await page.mouse.click(4, 4);
  await expect(dialog).toBeVisible();
  const grip = await resize.boundingBox();
  await page.mouse.move(grip.x + grip.width / 2, grip.y + grip.height / 2);
  await page.mouse.down();
  await page.mouse.move(1357, 797, { steps: 9 });
  await page.mouse.up();
  await expect(dialog).toBeVisible();
  const enlarged = await dialog.boundingBox();
  expect(enlarged.width).toBeGreaterThan(initial.width + 60);
  expect(enlarged.height).toBeGreaterThan(initial.height + 20);
  expect(enlarged.x + enlarged.width).toBeLessThanOrEqual(1360);
  expect(enlarged.y + enlarged.height).toBeLessThanOrEqual(800);
  await resize.focus();
  await resize.press('ArrowLeft');
  await expect.poll(async () => (await dialog.boundingBox()).width).toBeLessThan(enlarged.width);

  const titlebar = dialog.locator('.clock-window-titlebar');
  const beforeMove = await dialog.boundingBox();
  const scrollBeforeMove = await collect();
  const title = await dialog.getByRole('heading', { name: '时钟树', exact: true }).boundingBox();
  const titleX = title.x + title.width / 2;
  const titleY = title.y + title.height / 2;
  await page.mouse.move(titleX, titleY);
  await page.mouse.down();
  await page.mouse.move(titleX - 75, Math.max(2, titleY - 30), { steps: 7 });
  await page.mouse.up();
  const afterMove = await dialog.boundingBox();
  expect(afterMove.x).toBeLessThan(beforeMove.x - 50);
  expect(afterMove.y).toBeLessThan(beforeMove.y - 10);
  expect(afterMove.width).toBe(beforeMove.width);
  expect(afterMove.height).toBe(beforeMove.height);
  expect(await collect()).toEqual(scrollBeforeMove);
  await expect(dialog).toBeVisible();

  // 标题拖出窗口也受视口约束；在原位置之外松手不能关闭窗口。
  const parkedTitle = await titlebar.boundingBox();
  await page.mouse.move(parkedTitle.x + 105, parkedTitle.y + 15);
  await page.mouse.down();
  await page.mouse.move(1, 1, { steps: 9 });
  await page.mouse.up();
  await expect.poll(async () => (await dialog.boundingBox()).x).toBe(10);
  await expect.poll(async () => (await dialog.boundingBox()).y).toBe(10);
  await titlebar.focus();
  await titlebar.press('ArrowRight');
  await titlebar.press('ArrowDown');
  const custom = await dialog.boundingBox();
  expect(custom.x).toBe(26);
  expect(custom.y).toBe(26);

  await dialog.getByRole('button', { name: '最大化', exact: true }).click();
  await expect(resize).toHaveCount(0);
  const max = await dialog.boundingBox();
  expect(max.width).toBeGreaterThan(custom.width);
  expect(max.x).toBeGreaterThanOrEqual(0);
  expect(max.y + max.height).toBeLessThanOrEqual(800);
  const maxTitle = await titlebar.boundingBox();
  await page.mouse.move(maxTitle.x + 105, maxTitle.y + 15);
  await page.mouse.down();
  await page.mouse.move(300, 230, { steps: 6 });
  await page.mouse.up();
  expect(await dialog.boundingBox()).toEqual(max);
  await page.mouse.click(4, 4);
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: '还原', exact: true }).click();
  await expect.poll(async () => Math.abs((await dialog.boundingBox()).width - custom.width)).toBeLessThan(1);
  await expect.poll(async () => Math.abs((await dialog.boundingBox()).height - custom.height)).toBeLessThan(1);
  await expect.poll(async () => Math.abs((await dialog.boundingBox()).x - custom.x)).toBeLessThan(1);
  await expect.poll(async () => Math.abs((await dialog.boundingBox()).y - custom.y)).toBeLessThan(1);
  await page.setViewportSize({ width: 360, height: 620 });
  await expect.poll(async () => {
    const narrow = await dialog.boundingBox();
    return narrow.x + narrow.width <= 360 && narrow.y + narrow.height <= 620;
  }).toBe(true);
  await expect(resize).toBeVisible();
  const narrowTitle = await titlebar.boundingBox();
  await page.mouse.move(narrowTitle.x + 100, narrowTitle.y + 12);
  await page.mouse.down();
  await page.mouse.move(355, 250, { steps: 6 });
  await page.mouse.up();
  const narrow = await dialog.boundingBox();
  expect(narrow.x + narrow.width).toBeLessThanOrEqual(360);
  expect(narrow.y + narrow.height).toBeLessThanOrEqual(620);
  await expect(close).toBeVisible();
  expect((await collect()).rail).toBeGreaterThanOrEqual(10);
  await page.keyboard.press('Escape');
  await expect(dialog).not.toBeVisible();
  await open.click();
  await close.click();
  await expect(dialog).not.toBeVisible();
});


test('时钟树绑定具体实例并以同一份工程保存、验证和撤销', async ({ page }) => {
  test.skip(!fs.existsSync(path.join(root, 'index.html')), '先构建前端静态文件');
  const entries = [{ id: 'slow', maps_to: 'worker' }];
  let reject = true;
  const persistence = { document: { ...document, subcomponents: [{ ...document.subcomponents[0], task_entries: entries }] },
    writes: [], preflights: [], verify: () => !reject };
  await mockTimingEditor(page, (saved) => {
    const binding = saved.task_release_routes?.[0];
    const base = timing.clock_trees[0];
    return { ...timing, clock_tree_capabilities: { instance_task_release: true },
      tasks: timing.tasks.concat(['left', 'right'].map((id) => ({ id, sample_rate: 48000,
        tick_frames: 2048, source: { node: id + '__worker', source_path: [id, 'worker'] },
        activation: binding?.to.instance_path[0] === id
          ? { kind: 'task_release', route_id: binding.id } : { kind: 'manual_task_entry' },
      }))),
      nodes: timing.nodes.map((node) => ['left__worker', 'right__worker'].includes(node.id)
        ? { ...node, task: node.source_path[0] } : node),
      task_release_routes: (saved.task_release_routes || []).map(({ id, to, cadence }) => ({
        id, source_task: 'drive', source_node: 'beat', source_path: ['beat'],
        target_task: to.instance_path[0], target_node: to.instance_path[0] + '__worker',
        target_path: [to.instance_path[0], 'worker'], target_instance_path: to.instance_path,
        entry: to.entry, every: cadence.every, phase: cadence.phase, sample_rate: 48000,
        source_frames: 32, target_frames: 2048,
      })),
      task_release_roots: [{ ...endpoint('beat'), task: 'drive', sample_rate: 48000, frames: 32 }],
      task_release_targets: ['left', 'right'].map((id) => ({ instance_path: [id], task: id, node: id + '__worker',
        entry: 'slow', sample_rate: 48000, frames: 2048 })),
      clock_trees: [{ ...base, nodes: base.nodes.map((node) => node.id !== 'right__worker' || !binding ? node : {
        ...node, role: 'derived_task', incoming: [{ ...endpoint('beat'), kind: 'task_release',
          every: binding.cadence.every, phase: binding.cadence.phase, route_id: binding.id }],
      }) }],
    };
  }, persistence);
  await page.goto(origin);
  await page.getByRole('button', { name: '时钟树', exact: true }).click();
  const tree = page.getByRole('dialog', { name: '时钟树' });
  await expect(tree.getByRole('button', { name: '检查图' })).toHaveCount(0);
  await tree.getByRole('button', { name: '接入 Task 入口' }).click();
  await tree.getByLabel('实例 Task 入口').selectOption({ label: 'right · slow' });
  await expect(tree.getByLabel('分频', { exact: true })).toHaveValue('64');
  await tree.getByLabel('分频', { exact: true }).fill('7');
  await expect(tree.getByRole('button', { name: '加入工程' })).toBeDisabled();
  await tree.getByLabel('分频', { exact: true }).fill('64');
  await tree.getByLabel('相位', { exact: true }).fill('64');
  await expect(tree.getByRole('button', { name: '加入工程' })).toBeDisabled();
  await tree.getByLabel('相位', { exact: true }).fill('14');
  await tree.getByRole('button', { name: '加入工程' }).click();
  await expect(tree.getByRole('alert')).toHaveText('时序检查失败：测试拒绝');
  expect(persistence.writes).toHaveLength(0);
  expect(persistence.preflights).toHaveLength(1);
  reject = false;
  await tree.getByRole('button', { name: '加入工程' }).click();
  await expect(tree.getByRole('button', { name: '检查图' })).toHaveCount(0);
  await expect(tree.getByRole('status')).toContainText('工程尚未保存');
  expect(persistence.preflights).toHaveLength(2);
  await expect(tree.locator('.clock-release-wire').filter({ hasText: 'Task 释放' })).toHaveText('Task 释放 · ÷64 · 相位 14');
  const scopes = tree.locator('.clock-inline-execution:visible');
  const primary = tree.locator('.clock-primary-tree');
  const master = primary.locator('.clock-root > .clock-tree-row');
  const derived = primary.locator('.clock-released-task > .clock-tree-row');
  await expect(derived).toContainText('right.slow');
  await master.getByRole('button', { name: '展开执行树', exact: true }).click();
  await expect(scopes).toHaveCount(1);
  await expect(scopes.first()).not.toContainText('right.slow');
  await expect(scopes.first().locator('.clock-release-wire')).toHaveCount(0);
  await derived.getByRole('button', { name: '展开执行树', exact: true }).click();
  await expect(scopes).toHaveCount(2);
  await expect(scopes.locator('.clock-release-wire')).toHaveCount(0);
  await derived.getByRole('button', { name: '收起执行树', exact: true }).click();
  await master.getByRole('button', { name: '收起执行树', exact: true }).click();
  await expect(scopes).toHaveCount(0);
  await expect(tree.locator('.clock-dispatch-badge')).toHaveCount(0);
  const rootBadge = tree.locator('.clock-badge').filter({ hasText: /^根$/ });
  const taskBadge = tree.locator('.clock-badge').filter({ hasText: /^Task 入口$/ });
  const releaseBadge = tree.locator('.clock-release-wire').filter({ hasText: 'Task 释放' });
  for (const colorScheme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme });
    for (const badge of [rootBadge, taskBadge, releaseBadge]) {
      await expect(badge).toBeVisible();
      const { ratio, color, background } = await badgeContrast(badge);
      const measurement = colorScheme + ': ' + color + ' / ' + background;
      if (process.env.ORPHEUS_REPORT_CLOCK_CONTRAST) console.log(await badge.textContent(), measurement, ratio.toFixed(2));
      expect.soft(ratio, measurement).toBeGreaterThanOrEqual(4.5);
    }
  }
  expect(persistence.writes).toHaveLength(0);
  persistence.failWrite = true;
  await tree.getByRole('button', { name: '保存工程' }).click();
  await expect(tree.getByRole('status')).toHaveText('工程尚未保存：测试保存失败');
  await expect(tree.locator('.clock-release-wire').filter({ hasText: 'Task 释放' })).toHaveText('Task 释放 · ÷64 · 相位 14');
  expect(persistence.writes).toHaveLength(0);
  persistence.failWrite = false;
  await tree.getByRole('button', { name: '保存工程' }).click();
  await expect(tree.getByRole('status')).toHaveCount(0);
  await expect(tree.locator('.clock-release-wire').filter({ hasText: 'Task 释放' })).toHaveText('Task 释放 · ÷64 · 相位 14');
  expect(persistence.writes.at(-1).task_release_routes).toEqual([{ id: 'release_1',
    from: { root_source_path: ['beat'], branch_path: [] }, cadence: { every: 64, phase: 14 },
    to: { instance_path: ['right'], entry: 'slow' } }]);
  expect(persistence.writes.at(-1).subcomponents[0].task_entries).toEqual(entries);
  expect(persistence.writes.at(-1).graph.connections).toEqual(document.graph.connections);
  await tree.getByRole('button', { name: '撤销上次绑定' }).click();
  await expect(tree.getByRole('status')).toContainText('工程尚未保存');
  await expect(tree.locator('.clock-release-wire')).toHaveCount(0);
  expect(persistence.preflights).toHaveLength(3);
  await tree.getByRole('button', { name: '保存工程' }).click();
  await expect(tree.getByRole('status')).toHaveCount(0);
  await expect(tree.getByRole('button', { name: '接入 Task 入口' })).toBeVisible();
  expect(persistence.writes.at(-1)).not.toHaveProperty('task_release_routes');

  await tree.getByRole('button', { name: '接入 Task 入口' }).click();
  await tree.getByLabel('实例 Task 入口').selectOption({ label: 'left · slow' });
  await tree.getByRole('button', { name: '加入工程' }).click();
  await expect(tree.getByRole('status')).toContainText('工程尚未保存');
  persistence.rejectWrite = true;
  await tree.getByRole('button', { name: '保存工程' }).click();
  await expect(tree.getByRole('status')).toContainText('磁盘版本已变化');
  await expect(tree.locator('.clock-release-wire')).toHaveCount(0);
  await expect(tree.getByRole('button', { name: '保存工程' })).toHaveCount(0);
  expect(persistence.writes.at(-1)).not.toHaveProperty('task_release_routes');
});


test('首次打开自动只读预览，失败可重试，关闭重开复用已验证结果和执行树展开', async ({ page }) => {
  test.skip(!fs.existsSync(path.join(root, 'index.html')), '需先构建前端');
  const persistence = { calls: { compile: 0, timing: [] }, writes: [], failTiming: true, readOnly: true };
  await mockTimingEditor(page, timing, persistence);
  await page.goto(origin);
  const open = page.getByRole('group', { name: '常用操作' }).getByRole('button', { name: '时钟树', exact: true });
  const tree = page.getByRole('dialog', { name: '时钟树' });
  await open.click();
  await expect(tree.getByRole('alert')).toContainText('测试时序读取失败');
  await expect(tree.getByRole('button', { name: '检查图' })).toHaveCount(0);
  persistence.failTiming = false;
  await tree.getByRole('button', { name: '重试', exact: true }).click();
  await expect(tree.locator('.clock-primary-tree')).toContainText('beat');
  await tree.getByRole('button', { name: '展开执行树' }).click();
  await expect(tree.locator('.clock-inline-execution:visible')).toContainText('beat.out → first.in');
  await tree.getByRole('button', { name: '最大化' }).click();
  await tree.getByRole('button', { name: '关闭' }).click();
  await expect(tree).not.toBeVisible();
  await open.click();
  await expect(tree.getByRole('button', { name: '还原' })).toBeVisible();
  await expect(tree.locator('.clock-inline-execution:visible')).toContainText('beat.out → first.in');
  expect(persistence.calls.timing).toEqual([undefined, undefined]);
  expect(persistence.calls.compile).toBe(0);
  expect(persistence.writes).toEqual([]);
});
