const { test, expect } = require('@playwright/test');

// 只对隔离根开放：真实项目 HostReplayDemo = 13，真实调试宿主。
// 仅按本机合成输入；不伪造会话、事件、整块、编辑权或画布响应。
test('点选、回看与折叠不锁断点；单一圆点跟随后端，浮动条控制真实停点', async ({ page, baseURL }) => {
  test.skip(process.env.ORPHEUS_BLOCK_E2E !== '1', '需要专用合成输入工程');
  test.setTimeout(280000);
  expect(new URL(baseURL).hostname).toBe('127.0.0.1');
  await page.setViewportSize({ width: 1280, height: 800 });
  const commands = [];
  const errors = [];
  page.on('pageerror', (err) => errors.push(err.message));
  await page.route('**/api/devices', (r) => r.abort());
  await page.route('**/api/projects**', (r) => {
    const q = r.request();
    const path = new URL(q.url()).pathname;
    if (['PATCH', 'PUT', 'DELETE'].includes(q.method()) || /\/(rt\/start|run|run_generated)$/.test(path)
      || (path.endsWith('/debug/open') && q.postDataJSON().source !== 'host_replay')) {
      errors.push(path);
      return r.abort();
    }
    if (path.endsWith('/debug/command')) commands.push(q.postDataJSON());
    return r.continue();
  });
  await page.goto('/');
  const project = page.getByLabel('当前工程', { exact: true });
  const panel = page.getByRole('dialog', { name: '音频调试工作台' });
  const control = panel.getByRole('region', { name: '运行状态' });
  const point = panel.getByRole('region', { name: '调试快照' });
  const node = (id) => page.locator('.react-flow__node[data-id="' + id + '"]');
  const btn = (name) => panel.getByRole('button', { name, exact: true });
  const open = async (name) => {
    await project.selectOption(name);
    await expect(project).toHaveValue(name);
    await page.getByRole('button', { name: '构建与运行' }).click();
    await page.getByRole('button', { name: '音频调试工作台', exact: true }).click();
    await panel.getByText('使用测试输入', { exact: true }).click();
    await btn('建立双路合成演示').click();
    await expect(control).toContainText('跟块单步', { timeout: 180000 });
    await expect(btn('越过')).toHaveCount(0);
  };
  const close = async () => {
    await btn('停止调试').click();
    await expect(control).toContainText('已停止');
    await btn('退出调试').click();
    await expect(panel).toHaveCount(0);
  };
  const tools = panel.getByRole('toolbar', { name: '调试控制' });
  const circle = (id) => node(id).locator('button.dbg-breakpoint');
  const ack = async (press) => {
    const answer = page.waitForResponse((r) => r.url().endsWith('/debug/command')
      && r.request().postDataJSON()?.op === 'breakpoint');
    await press();
    const res = await answer;
    expect(res.status()).toBe(200);
    return res.json();
  };
  const geometry = async (dot) => {
    await expect(dot).toBeVisible();
    await expect(dot.locator('circle')).toHaveCount(1);
    await expect(dot).toHaveText('');
    await expect(dot).toHaveCSS('border-top-width', '0px');
    return dot.evaluate((el) => {
      const shape = el.querySelector('circle').getBoundingClientRect();
      const box = el.getBoundingClientRect();
      return [shape.width, shape.height, shape.x + shape.width / 2, shape.y + shape.height / 2,
        box.x + box.width / 2, box.y + box.height / 2];
    });
  };
  const press = async (id) => {
    const dot = circle(id);
    await expect(dot).toBeEnabled();
    await dot.hover();
    const [,, x, y] = await geometry(dot);
    const reply = await ack(() => page.mouse.click(x, y));
    await expect(dot).toHaveAttribute('aria-pressed', String(reply.breakpoint?.kind === 'ENTER'));
    return reply;
  };
  await open('HostReplayDemo');
  await expect(tools).toHaveCSS('position', 'fixed');
  await expect(tools.getByRole('button', { name: '启动宿主调试' })).toBeVisible();
  await btn('启动宿主调试').click();
  await expect(point).toContainText('TICK_BEGIN');
  await btn('到下一节点').press('Tab');
  await expect(btn('下一次发布')).toBeFocused();
  await expect(tools.getByRole('tooltip').filter({ hasText: '下一次发布' })).toBeVisible();
  expect(await btn('下一次发布').evaluate((el) => el.offsetWidth)).toBe(await btn('到下一节点').evaluate((el) => el.offsetWidth));
  await btn('全图').click();
  const id = 'delay_program';
  await node(id).click();
  await expect(point).toContainText('本拍未保留此实例的调用记录');
  const dot = circle(id);
  await expect(dot).toHaveAttribute('aria-pressed', 'false');
  const before = await geometry(dot);
  expect(before[0]).toBeCloseTo(before[1], 2);
  expect(before[2]).toBeCloseTo(before[4], 2);
  expect(before[3]).toBeCloseTo(before[5], 2);
  const armed = await press(id);
  expect(armed.breakpoint).toMatchObject({ node: id, kind: 'ENTER', port: '' });
  const after = await geometry(dot);
  after.forEach((v, i) => expect(v).toBeCloseTo(before[i], 2));
  await expect(dot.locator('circle')).toHaveAttribute('fill', 'currentColor');
  await expect(point).toContainText('本拍未保留此实例的调用记录');
  await expect(btn('继续调试')).toHaveCount(0);
  await btn('收起调试').click();
  await expect(point).toBeHidden();
  await expect(btn('停止调试')).toBeVisible();
  await btn('回到执行点').click();
  await expect(btn('继续调试')).toBeVisible();
  await btn('继续调试').click();
  await expect(node(id)).toHaveClass(/dbg-stop-node/);
  await expect(panel.locator('.dbg-mini')).toContainText(id);
  await btn('展开调试').click();
  await expect(point).toContainText('ENTER delay_program:in');
  const pause = await control.locator('summary').innerText();
  const area = await tools.boundingBox();
  const target = await node(id).boundingBox();
  expect(area.y + area.height).toBeLessThan(target.y);
  // 相邻节点在默认布局略有重叠，真停点的高亮层不能挡住右侧入口。
  await expect.poll(() => circle('audio_out').evaluate((el) => {
    const box = el.getBoundingClientRect();
    return el.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2));
  })).toBe(true);
  await btn('全图').click();
  await node('audio_in').click();
  await expect(point).toContainText('PUBLISH audio_in:out');
  await expect(node(id)).toHaveClass(/dbg-stop-node/);
  await btn('全图').click();
  const removed = await press(id);
  expect(removed.breakpoint).toBeNull();
  expect(removed.pause_id).toBeGreaterThan(armed.pause_id);
  expect(removed.current.node).toBe(id);
  expect(removed.current.kind).toBe('ENTER');
  await expect(dot.locator('circle')).toHaveAttribute('fill', 'white');
  await expect(control.locator('summary')).toHaveText(pause);
  await expect(point).toContainText('PUBLISH audio_in:out');
  const earlier = await press('audio_in');
  expect(earlier.breakpoint.node).toBe('audio_in');
  expect(earlier.pause_id).toBe(removed.pause_id);
  await btn('高级调试').click();
  await panel.getByLabel('运行实例').selectOption(id);
  await panel.getByLabel('观察端口').selectOption('out');
  const publish = await ack(() => btn('设置断点').click());
  expect(publish.breakpoint).toMatchObject({ node: id, kind: 'PUBLISH', port: 'out' });
  await expect(circle('audio_in')).toHaveAttribute('aria-pressed', 'false');
  await expect(dot).toHaveAttribute('aria-pressed', 'false');
  await expect(node(id)).toContainText('发布断点:out');
  await expect(btn('逐拍')).toBeDisabled();
  const changed = await press(id);
  expect(changed.breakpoint).toMatchObject({ node: id, kind: 'ENTER', port: '' });
  expect(changed.pause_id).toBe(removed.pause_id);
  await expect(node(id)).not.toContainText('发布断点');
  await dot.focus();
  const cleared = await ack(() => page.keyboard.press('Enter'));
  expect(cleared.breakpoint).toBeNull();
  expect(cleared.pause_id).toBe(removed.pause_id);
  await btn('跟块单步').click();
  await btn('回到执行点').click();
  await page.setViewportSize({ width: 1024, height: 720 });
  await btn('收起调试').click();
  await btn('到下一节点').click();
  await expect(node('audio_out')).toHaveClass(/dbg-stop-node/);
  await btn('展开调试').click();
  await expect(point).toContainText('ENTER audio_out:in');
  await close();
  expect(commands.filter((q) => q.op !== 'snapshot').map((q) => q.op)).toEqual([
    'start', 'breakpoint', 'continue', 'breakpoint', 'breakpoint', 'breakpoint',
    'breakpoint', 'breakpoint', 'next_call', 'stop',
  ]);
  expect(errors).toEqual([]);
});
