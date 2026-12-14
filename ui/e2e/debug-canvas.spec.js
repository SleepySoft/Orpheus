const { test, expect } = require('@playwright/test');

// 专用临时根：DebugSuite/Harness、HostReplayDemo、HostReplayNested。最后一个工程
// 将示例的 delay_program 替换为 first/second 两个复合实例，均含 unit__stage → delay__program。
// 测试仅用宿主合成记录；网络守卫拒绝编辑工程、访问声卡和普通运行，不模拟调试响应。
test('在原画布上设断点、跟随交付和查看历史，跨层定位不混淆同一组件的多个挂载', async ({ page, baseURL }) => {
  test.skip(process.env.ORPHEUS_CANVAS_E2E !== '1', '需要独立原图测试夹具');
  test.setTimeout(245000);
  page.setDefaultTimeout(10000);
  expect(new URL(baseURL).hostname).toBe('127.0.0.1');
  const errors = [];
  const commands = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await page.route('**/api/devices', (route) => route.abort());
  await page.route('**/api/projects**', (route) => {
    const q = route.request();
    const path = new URL(q.url()).pathname;
    if (['PATCH', 'PUT', 'DELETE'].includes(q.method()) ||
        /\/(rt\/start|run|run_generated)$/.test(path) ||
        (path.endsWith('/debug/open') && q.postDataJSON().source !== 'host_replay')) {
      errors.push(q.method() + ' ' + path);
      return route.abort();
    }
    if (path.endsWith('/debug/command')) commands.push(q.postDataJSON().op);
    return route.continue();
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  const current = page.getByLabel('当前工程', { exact: true });
  await expect(current).toHaveValue('DebugSuite/Harness');
  const panel = page.getByRole('dialog', { name: '音频调试工作台' });
  const button = (name) => panel.getByRole('button', { name, exact: true });
  const node = (id) => page.locator('.react-flow__node[data-id="' + id + '"]');
  const instance = panel.getByLabel('运行实例');
  const flow = page.locator('.react-flow__viewport');
  const main = page.getByRole('tab', { name: '主图', exact: true });
  const shot = panel.getByRole('region', { name: '调试快照' });
  const input = shot.getByRole('region', { name: '调用输入' });
  const output = shot.getByRole('region', { name: '本次输出' });
  const internal = shot.getByRole('region', { name: '内部状态' });
  const state = panel.getByRole('region', { name: '运行状态' });
  const coordinates = (id) => node(id).evaluate((el) => el.style.transform);
  const drag = async (id) => {
    const position = await coordinates(id);
    const box = await node(id).boundingBox();
    await page.mouse.move(box.x + box.width * 0.53, box.y + box.height * 0.35);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width * 0.53 + 64, box.y + box.height * 0.35 + 41, { steps: 7 });
    await page.mouse.up();
    await expect.poll(() => coordinates(id)).not.toBe(position);
    return coordinates(id);
  };
  const open = async (name) => {
    await current.selectOption(name);
    await expect(current).toHaveValue(name);
    await page.getByRole('button', { name: '构建与运行' }).click();
    await page.getByRole('button', { name: '音频调试工作台', exact: true }).click();
    await expect(panel).toHaveAttribute('aria-modal', 'false');
    await panel.getByLabel('输入来源').selectOption('host_replay');
    await button('建立宿主调试会话').click();
    await expect(panel).toContainText('已核对保存版本', { timeout: 180000 });
    await button('高级调试').click();
  };
  const close = async () => {
    await button('停止调试').click();
    await expect(panel).toContainText('已停止');
    await button('退出调试').click();
    await expect(panel).toHaveCount(0);
    await expect(page.locator('.dbg-node-marker,.dbg-stop-node,.dbg-break-node,.dbg-history-node')).toHaveCount(0);
  };

  await open('HostReplayDemo');
  await node('vehicle').click();
  await expect(instance).toHaveValue('vehicle');
  await node('select_ch0').click();
  await expect(instance).toHaveValue('select_ch0');
  await expect(panel.getByLabel('断点位置')).toHaveValue('ENTER');
  const shape = node('select_ch0');
  const position = await shape.evaluate((el) => el.style.transform);
  const shifted = await drag('select_ch0');
  await page.keyboard.press('Delete');
  await page.keyboard.press('Control+s');
  await expect(shape).toBeVisible();
  expect(await coordinates('select_ch0')).toBe(shifted);
  await button('还原临时布局').click();
  await expect.poll(() => coordinates('select_ch0')).toBe(position);
  await button('全图').click();
  await panel.getByLabel('观察端口').selectOption('out');
  await button('设置断点').click();
  await expect(shape).toHaveClass(/dbg-break-node/);
  await button('启动宿主调试').click();
  await expect(shape).toHaveClass(/dbg-stop-node/);
  await expect(panel).toContainText('停点 · select_ch0 · PUBLISH');
  await expect(input).toContainText('30 路 × 32 帧');
  await expect(input).toContainText('整块');
  await input.getByLabel('输入样本声道').selectOption('29');
  await input.getByLabel('输入样本游标').press('End');
  await expect(input).toContainText('帧 31 · 0.04492188');
  await expect(output).toContainText('1 路 × 32 帧');
  await expect(output).toContainText('帧 0 · -0.4667969');
  const before = await flow.getAttribute('style');
  await button('下一次发布').click();
  await expect(node('delay_program')).toHaveClass(/dbg-stop-node/);
  await expect(shape).not.toHaveClass(/dbg-stop-node/);
  await expect.poll(() => flow.getAttribute('style')).not.toBe(before);
  await expect(input).toContainText('帧 0 · -0.4667969');
  await expect(output).toContainText('帧 0 · 0');
  await expect(internal).toContainText('write_pos');
  await expect(internal).toContainText('0 → 32');
  await expect(internal).toContainText('交错样本');
  await internal.getByText(/编译配置/).click();
  await expect(internal).toContainText('delay_samples');
  await internal.getByText(/编译配置/).click();
  const paused = await state.locator('summary').innerText();
  expect(paused).toMatch(/停点 [1-9]/);
  const stationary = commands.slice();
  const original = await coordinates('delay_program');
  const moved = await drag('delay_program');
  await expect(node('delay_program')).toHaveClass(/dbg-stop-node/);
  await expect(state.locator('summary')).toHaveText(paused);
  await expect(internal).toContainText('0 → 32');
  expect(commands).toEqual(stationary);
  await panel.getByRole('region', { name: '调用与交付记录' }).getByRole('button')
    .filter({ hasText: 'vehicle:out' }).filter({ hasText: '发布' }).click();
  await expect(node('vehicle')).toHaveClass(/dbg-history-node/);
  await expect(input).toContainText('tick');
  await expect(input).toContainText('不含样本');
  await expect(input).toContainText('宿主供数');
  await expect(output).toContainText('帧 0 · -0.5');
  await expect(internal).not.toContainText('write_pos');
  await expect(node('delay_program')).toHaveClass(/dbg-stop-node/);
  await expect(button('逐拍')).toBeDisabled();
  await button('回到执行点').click();
  await expect(node('vehicle')).not.toHaveClass(/dbg-history-node/);
  await expect(internal).toContainText('0 → 32');
  expect(await coordinates('delay_program')).toBe(moved);
  expect(commands).toEqual(stationary);
  await button('收起调试').click();
  await expect(button('退出调试')).toBeVisible();
  await button('展开调试').click();
  await close();

  await expect.poll(() => coordinates('delay_program')).toBe(original);

  await open('HostReplayNested');
  const enter = async (branch) => {
    if (branch === 'first') {
      await node(branch).getByRole('button', { name: '进入复合组件：first' }).click();
    } else await node(branch).dblclick();
    await node('unit__stage').dblclick();
    await node('delay__program').click();
    await expect(instance).toHaveValue(branch + '__unit__stage__delay__program');
  };
  await enter('second');
  await node('delay__program').getByRole('button', { name: '设置入口断点：delay__program' }).click();
  await expect(node('delay__program')).toHaveClass(/dbg-break-node/);
  await main.click();
  await expect(node('second')).toHaveClass(/dbg-break-node/);
  await expect(node('first')).not.toHaveClass(/dbg-break-node/);
  await button('启动宿主调试').click();
  await expect(node('delay__program')).toHaveClass(/dbg-stop-node/);
  await expect(panel).toContainText('停点 · second › unit__stage › delay__program · ENTER');
  await expect(output).toContainText('尚未发布');
  await expect(output.getByRole('slider')).toHaveCount(0);
  const second = await coordinates('delay__program');
  const shiftedSecond = await drag('delay__program');
  await main.click();
  await enter('first');
  await expect(node('delay__program')).not.toHaveClass(/dbg-stop-node/);
  expect(await coordinates('delay__program')).toBe(second);
  await button('定位停点').click();
  await expect(node('delay__program')).toHaveClass(/dbg-stop-node/);
  await expect.poll(() => coordinates('delay__program')).toBe(shiftedSecond);
  await close();
  expect(errors).toEqual([]);
});
