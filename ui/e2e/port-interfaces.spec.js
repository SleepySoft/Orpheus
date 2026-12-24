const { test, expect } = require('./editor-test');

test.use({ viewport: { width: 1600, height: 1000 } });

test('端口检查完成及重新打开组件时，节点和初始视口不跳动', async ({ page, request }) => {
  const name = `test_interface_geometry_${Date.now()}`;
  const url = `/api/projects/${name}`;
  const component = 'test.stable_geometry';
  expect((await request.post('/api/projects', { data: { name } })).status()).toBe(201);
  let finishCheck;
  const pending = new Promise((resolve) => { finishCheck = resolve; });
  try {
    const saved = await request.put(url, { data: {
      version: '0.1.0',
      graph: { nodes: [{ id: 'instance', component }], connections: [] },
      subcomponents: [{
        id: component, name: '几何测试',
        graph: {
          nodes: [
            { id: 'src', component: 'orpheus.builtin.gain', position: { x: 200, y: 180 } },
            { id: 'dst', component: 'orpheus.builtin.gain', position: { x: 700, y: 240 } },
            { id: 'clock', component: 'orpheus.builtin.signal_gen', position: { x: 10, y: 100 } },
            { id: 'sink', component: 'orpheus.builtin.host_audio', params: { mode: 1 },
              position: { x: 920, y: 270 } },
          ],
          connections: [{ from: 'clock:out', to: 'src:in' },
            { from: 'src:out', to: 'dst:in' }, { from: 'dst:out', to: 'sink:in' }],
        },
      }],
    } });
    expect(saved.ok(), await saved.text()).toBeTruthy();
    await page.route('**/api/projects', (route) => route.fulfill({ json: [{ name }] }));
    await page.route(`**${url}/interfaces`, async (route) => {
      if (route.request().postDataJSON().view_key === `sub:${component}`) await pending;
      await route.continue();
    });
    await page.goto('/');
    await page.locator('.react-flow__node[data-id="instance"]').dblclick();
    const badge = page.locator('.react-flow__node[data-id="src"] .ch-badge').first();
    await expect(badge).toContainText('连线校验中');
    const measure = () => page.locator('.react-flow').evaluate((flow) => ({
      camera: flow.querySelector('.react-flow__viewport').style.transform,
      nodes: [...flow.querySelectorAll('.react-flow__node')].map((node) => ({
        position: node.style.transform,
        width: node.offsetWidth,
        height: node.offsetHeight,
        handles: [...node.querySelectorAll('.react-flow__handle')].map((handle) => {
          const rect = handle.getBoundingClientRect();
          const bounds = node.getBoundingClientRect();
          return [rect.left - bounds.left, rect.top - bounds.top].map((offset) => Math.round(offset * 100) / 100);
        }),
      })),
    }));
    const before = await measure();
    finishCheck();
    await expect(badge).toContainText('48000Hz');
    await expect(badge).toHaveAttribute('title', /48000Hz/);
    expect(await measure()).toEqual(before);
    await page.locator('.tabbar .tab').filter({ hasText: '主图' }).click();
    await page.locator('.react-flow__node[data-id="instance"]').dblclick();
    await expect(badge).toContainText('48000Hz');
    await expect.poll(measure).toEqual(before);
  } finally {
    finishCheck();
    expect((await request.delete(url)).ok()).toBeTruthy();
  }
});

test('连线标签按端点配对，可跳转、保存并恢复实线', async ({ page, request }) => {
  const name = `test_signal_tags_${Date.now()}`;
  const url = `/api/projects/${name}`;
  expect((await request.post('/api/projects', { data: { name } })).ok()).toBeTruthy();
  const connections = [{ from: 'src:out', to: 'bad:in' }, { from: 'src:out', to: 'ok:in' }];
  try {
    const document = {
      version: '0.1.0',
      graph: { connections, nodes: [
        { id: 'src', component: 'orpheus.builtin.signal_gen', params: { channels: 2 }, position: { x: 0, y: 100 } },
        { id: 'bad', component: 'orpheus.builtin.gain', params: { channels: 1 }, position: { x: 750, y: 100 } },
        { id: 'ok', component: 'orpheus.builtin.null_sink', params: { channels: 2 }, position: { x: 750, y: 400 } },
      ] },
      layout: { version: 1, views: {}, edge_labels: { main: [
        { ...connections[1], label: '音频' },
      ] } },
    };
    expect((await request.put(url, { data: document })).ok()).toBeTruthy();
    await page.route('**/api/projects', (route) => route.fulfill({ json: [{ name }] }));
    await page.goto('/');
    await page.getByRole('checkbox', { name: '自动保存', exact: true }).uncheck();
    const invalid = page.locator('.audio-edge-path.mismatch');
    const middle = await invalid.locator('.react-flow__edge-interaction').evaluate((path) => {
      const point = path.getPointAtLength(path.getTotalLength() / 2).matrixTransform(path.getScreenCTM());
      return { x: point.x, y: point.y };
    });
    await page.mouse.click(middle.x, middle.y);
    await page.getByRole('textbox', { name: '标签名称' }).fill('音频');
    await page.getByRole('button', { name: '转为标签' }).click();
    await expect(page.locator('.signal-tag')).toHaveCount(4);
    const geometry = await page.locator('.signal-tag').evaluateAll((tags) => tags.map((tag) => {
      const rect = tag.getBoundingClientRect();
      const outgoing = tag.classList.contains('signal-out');
      const handle = document.querySelector(outgoing
        ? '[data-id="src"] .react-flow__handle[data-handleid="out"]'
        : `[data-id="${tag.classList.contains('invalid') ? 'bad' : 'ok'}"] .react-flow__handle[data-handleid="in"]`);
      const port = handle.getBoundingClientRect();
      return { outgoing, left: rect.left, right: rect.right, deltaY: (rect.top + rect.bottom - port.top - port.bottom) / 2 };
    }));
    for (const tag of geometry) expect(Math.abs(tag.deltaY)).toBeLessThan(1);
    const outgoing = geometry.filter((tag) => tag.outgoing).sort((a, b) => a.left - b.left);
    expect(outgoing[1].left).toBeGreaterThan(outgoing[0].right);
    const validColor = (side) => page.locator(`.signal-tag.signal-${side}:not(.invalid)`)
      .evaluate((tag) => getComputedStyle(tag).backgroundColor);
    expect(await validColor('out')).not.toBe(await validColor('in'));
    await expect(invalid.locator('.react-flow__edge-path')).toHaveCount(0);
    const badTag = page.locator('.signal-tag.invalid').filter({ hasText: '入' });
    await badTag.click();
    await expect(page.locator('.signal-tag.highlighted')).toHaveCount(2);
    await expect(page.locator('.signal-tag.highlighted:not(.invalid)')).toHaveCount(0);
    await expect(page.getByRole('status', { name: '连线错误' })).toContainText('通道数');
    const viewport = page.locator('.react-flow__viewport');
    const transform = await viewport.getAttribute('style');
    await page.getByRole('button', { name: '跳到去向' }).click();
    await expect(viewport).not.toHaveAttribute('style', transform);
    await page.getByRole('button', { name: '临时显示连线' }).click();
    await expect(invalid.locator('.react-flow__edge-path')).toHaveCount(1);
    await page.getByRole('button', { name: '保存', exact: true }).click();
    await expect.poll(async () => (await (await request.get(url)).json()).layout.edge_labels.main.length).toBe(2);
    expect((await (await request.get(url)).json()).graph.connections).toEqual(connections);
    await page.reload();
    await page.getByRole('checkbox', { name: '自动保存', exact: true }).uncheck();
    await expect(page.locator('.signal-tag')).toHaveCount(4);
    await badTag.click();
    await page.getByRole('textbox', { name: '标签名称' }).fill('新名称');
    await page.getByRole('button', { name: '修改标签' }).click();
    await expect(page.locator('.signal-tag').filter({ hasText: '新名称' })).toHaveCount(2);
    await page.getByRole('button', { name: '恢复实线' }).click();
    await expect(page.locator('.signal-tag')).toHaveCount(2);
    await expect(invalid.locator('.react-flow__edge-path')).toHaveCount(1);
  } finally {
    expect((await request.delete(url)).ok()).toBeTruthy();
  }
});

test('真实 API 递归解析实例端口，编辑快照不落盘且定义视图使用自身默认值', async ({ page, request }) => {
  const name = `test_port_interfaces_${Date.now()}`;
  expect((await request.post('/api/projects', { data: { name } })).status()).toBe(201);
  const document = {
    version: '0.1.0', block_size: 48, sample_rate: 32000,
    graph: { nodes: [
      { id: 'a', component: 'test.port_outer', params: { width: 7 }, position: { x: 100, y: 100 } },
      { id: 'b', component: 'test.port_outer', params: { width: 3 }, position: { x: 700, y: 100 } },
    ], connections: [] },
    layout: { version: 1, views: {}, node_ui: { main: {
      a: { exposedPorts: ['in', 'out'] }, b: { exposedPorts: ['in', 'out'] },
    } } },
    subcomponents: [{
      id: 'test.port_inner', name: '内层',
      ports: [{ id: 'in', direction: 'input', maps_to: 'body:in' },
        { id: 'out', direction: 'output', maps_to: 'body:out' }],
      public_parameters: [{ id: 'channels', type: 'int', default: 2, direction: 'input',
        maps_to: 'body:channels_in', update_policy: 'restart_required' }],
      graph: { nodes: [{ id: 'body', component: 'orpheus.builtin.channel_router',
        params: { channels_in: 2, channels_out: 1, select: '1' } }], connections: [] },
    }, {
      id: 'test.port_outer', name: '外层',
      ports: [{ id: 'in', direction: 'input', maps_to: 'child:in' },
        { id: 'out', direction: 'output', maps_to: 'child:out' }],
      public_parameters: [{ id: 'width', type: 'int', default: 5, direction: 'input',
        maps_to: 'child:channels', update_policy: 'restart_required' }],
      graph: { nodes: [{ id: 'child', component: 'test.port_inner' }], connections: [] },
    }],
  };
  const blocked = [];
  const interfaceRequests = [];
  page.on('request', (request) => {
    if (new URL(request.url()).pathname === `/api/projects/${name}/interfaces`)
      interfaceRequests.push(request.postDataJSON().view_key);
  });

  try {
    const saved = await request.put(`/api/projects/${name}`, { data: document });
    expect(saved.ok(), await saved.text()).toBeTruthy();
    await page.route('**/api/**', async (route) => {
      const { pathname } = new URL(route.request().url());
      if (pathname.startsWith('/api/editor/')) return route.continue();
      const method = route.request().method();
      if (pathname === '/api/projects' && method === 'GET') {
        await route.fulfill({ json: [{ name }] });
        return;
      }
      const own = pathname === `/api/projects/${name}` || pathname.startsWith(`/api/projects/${name}/`);
      if ((pathname.startsWith('/api/projects/') && !own)
        || (!['GET', 'HEAD'].includes(method) && (!own || !pathname.endsWith('/interfaces')))) {
        blocked.push(`${method} ${pathname}`);
        await route.abort();
        return;
      }
      await route.continue();
    });
    await page.goto('/');
    await page.getByRole('checkbox', { name: '自动保存', exact: true }).uncheck();
    const a = page.locator('.react-flow__node[data-id="a"]');
    const b = page.locator('.react-flow__node[data-id="b"]');
    await expect(a).toContainText('f32 · 7ch · 48帧 · 32000Hz');
    await expect(a).toContainText('f32 · 1ch · 48帧 · 32000Hz');
    await expect(b).toContainText('f32 · 3ch · 48帧 · 32000Hz');
    await a.locator('.node-title').click();
    await expect(page.locator('[data-interface="port:in"]')).toContainText('a__child__body:in');
    const width = page.locator('[data-interface="parameter:width"] .param-field input');
    await width.fill('9');
    await width.press('Tab');
    await expect(a).toContainText('f32 · 9ch · 48帧');
    await expect(b).toContainText('f32 · 3ch · 48帧');
    const stored = await (await request.get(`/api/projects/${name}`)).json();
    expect(stored.graph.nodes.find((node) => node.id === 'a').params.width).toBe(7);
    await a.dblclick();
    await expect(page.locator('.react-flow__node[data-id="child"]')).toContainText('f32 · 5ch · 48帧');
    await page.locator('.react-flow__node[data-id="child"]').dblclick();
    await expect(page.locator('.react-flow__node[data-id="body"]')).toContainText('f32 · 2ch · 48帧');
    const hierarchy = page.getByRole('navigation', { name: '画布层级' });
    await expect(hierarchy.getByRole('listitem')).toHaveText(['主图', '›a', '›child']);
    await hierarchy.getByRole('button', { name: 'a', exact: true }).click();
    await expect(page.locator('.react-flow__node[data-id="child"]')).toBeVisible();
    await hierarchy.getByRole('button', { name: '主图', exact: true }).click();
    await b.dblclick();
    await expect(hierarchy.getByRole('listitem')).toHaveText(['主图', '›b']);
    await page.locator('.react-flow__node[data-id="child"]').dblclick();
    await expect(hierarchy.getByRole('listitem')).toHaveText(['主图', '›b', '›child']);
    const requestCount = interfaceRequests.length;
    await page.getByRole('tab', { name: 'b', exact: true }).click();
    await expect(page.locator('.react-flow__node[data-id="child"]')).toContainText('f32 · 5ch · 48帧');
    await page.locator('.tab').filter({ hasText: '主图' }).click();
    await expect(a).toContainText('f32 · 9ch · 48帧');
    await page.getByRole('tab', { name: 'child', exact: true }).click();
    await expect(page.locator('.react-flow__node[data-id="body"]')).toContainText('f32 · 2ch · 48帧');
    await expect(hierarchy.getByRole('listitem')).toHaveText(['主图', '›b', '›child']);
    expect(interfaceRequests.length).toBe(requestCount);
    expect(blocked).toEqual([]);
  } finally {
    expect((await request.delete(`/api/projects/${name}`)).ok()).toBeTruthy();
  }
});

test('已配置格式直接显示，失配仅标红对应线，用户修正参数后恢复且不偷偷保存', async ({ page, request }) => {
  const name = `test_configured_ports_${Date.now()}`;
  expect((await request.post('/api/projects', { data: { name } })).status()).toBe(201);
  const document = {
    version: '0.1.0', block_size: 32, sample_rate: 48000,
    graph: {
      nodes: [
        { id: 'source', component: 'orpheus.builtin.signal_gen', params: { channels: 2 },
          position: { x: 100, y: 100 } },
        { id: 'target', component: 'orpheus.builtin.gain', params: { channels: 1 },
          position: { x: 700, y: 100 } },
        { id: 'ok', component: 'orpheus.builtin.null_sink', params: { channels: 2 },
          position: { x: 700, y: 400 } },
      ],
      connections: [{ from: 'source:out', to: 'target:in' }, { from: 'source:out', to: 'ok:in' }],
    },
  };
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  const blocked = [];
  try {
    expect((await request.put(`/api/projects/${name}`, { data: document })).ok()).toBeTruthy();
    await page.route('**/api/**', async (route) => {
      const { pathname } = new URL(route.request().url());
      if (pathname.startsWith('/api/editor/')) return route.continue();
      const method = route.request().method();
      if (pathname === '/api/projects' && method === 'GET') {
        await route.fulfill({ json: [{ name }] });
        return;
      }
      const own = pathname === `/api/projects/${name}` || pathname.startsWith(`/api/projects/${name}/`);
      if ((pathname.startsWith('/api/projects/') && !own)
        || (!['GET', 'HEAD'].includes(method) && (!own || !pathname.endsWith('/interfaces')))) {
        blocked.push(`${method} ${pathname}`);
        await route.abort();
        return;
      }
      if (pathname.endsWith('/interfaces')) await gate;
      await route.continue();
    });
    await page.goto('/');
    await page.getByRole('checkbox', { name: '自动保存', exact: true }).uncheck();
    const source = page.locator('.react-flow__node[data-id="source"]');
    const target = page.locator('.react-flow__node[data-id="target"]');
    await expect(source).toContainText('配置：audio · f32 · 2ch');
    await expect(target).toContainText('配置：audio · f32 · 1ch');
    release();
    const invalid = page.locator('.audio-edge-path.mismatch');
    await expect(invalid).toHaveCount(1);
    await expect(invalid.locator('title')).toContainText('通道数：source:out（2） → target:in（1）');
    await expect(invalid.locator('.react-flow__edge-path')).toHaveCSS('stroke', 'rgb(224, 49, 49)');
    await expect(page.locator('.audio-edge-path[data-connection-status="matched"]')).toHaveCount(1);
    const hitArea = invalid.locator('.react-flow__edge-interaction');
    const middle = await hitArea.evaluate((path) => {
      const point = path.getPointAtLength(path.getTotalLength() / 2).matrixTransform(path.getScreenCTM());
      return { x: point.x, y: point.y };
    });
    await page.mouse.click(middle.x, middle.y);
    const error = page.getByRole('status', { name: '连线错误' });
    await expect(error).toContainText('通道数：source:out（2） → target:in（1）');
    await target.locator('.node-title').click();
    await expect(error).toHaveCount(0);
    const channels = page.locator('[data-interface="parameter:channels"] .param-field input');
    await expect(channels).toHaveValue('1');
    await channels.fill('2');
    await channels.press('Tab');
    await expect(invalid).toHaveCount(0);
    await expect(page.locator('.audio-edge-path[data-connection-status="matched"]')).toHaveCount(2);
    const stored = await (await request.get(`/api/projects/${name}`)).json();
    expect(stored.graph.nodes.find((node) => node.id === 'target').params.channels).toBe(1);
    expect(stored.graph.connections).toEqual(document.graph.connections);
    expect(blocked).toEqual([]);
  } finally {
    release();
    expect((await request.delete(`/api/projects/${name}`)).ok()).toBeTruthy();
  }
});
