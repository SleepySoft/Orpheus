import React, { useLayoutEffect, useRef } from 'react';
import { publishStep, stepReason, steps } from './audioDebugModel';

// 图标使用统一的 24px 几何坐标。指令仍走原会话的身份检查和设备确认。
const icons = {
  start: 'M6 4L20 12 6 20Z',
  continue: 'M4 5L15 12 4 19Z M19 5V19',
  pause: 'M8 5V19 M16 5V19',
  stop: 'M5 5H19V19H5Z',
  next_call: 'M3 12H17 M11 6L17 12 11 18 M21 5V19',
  step_tick: 'M3 6L10 12 3 18 M11 6L18 12 11 18 M21 5V19',
  step_into: 'M12 3V15 M6 9L12 15 18 9 M8 20H16',
  step_over: 'M3 14C3 4 19 4 19 14 M14 11L19 15 22 9 M9 20H15',
  step_out: 'M12 16V4 M6 10L12 4 18 10 M8 21H16',
  step_delivery: 'M3 12H10V5L21 12 10 19V16H3Z',
  return_live: 'M20 10A8 8 0 1 0 19 17 M20 4V10H14 M10 9L15 12 10 15Z',
  history: 'M9 4L3 10 9 16 M4 10H15A6 6 0 0 1 15 22H12',
  expand: 'M4 7H20 M4 17H20 M9 4V10 M15 14V20',
  fold: 'M5 4L13 12 5 20 M13 4L21 12 13 20',
};

function Tool({ action, label, hint, disabled, click, tone = '', showLabel }) {
  return <button type="button" aria-label={label} title={hint ? label + ' · ' + hint : label}
    className={'dbg-tool ' + tone + (showLabel ? ' dbg-tool-labelled' : '')} disabled={disabled} onClick={click}>
    <svg aria-hidden="true" viewBox="0 0 24 24"><path d={icons[action]} /></svg>
    <span className={showLabel ? undefined : 'dbg-sr'}>{label}</span>
  </button>;
}

// 默认停靠在原图上沿。拖动仅改变这次会话的显示位置，视口缩小时不把停止按钮丢到屏外。
function useDock() {
  const bar = useRef(null);
  const origin = useRef(null);
  const position = useRef(null);
  const place = () => {
    const el = bar.current;
    const canvas = el?.closest('.debugging')?.querySelector('.canvas');
    if (!canvas) return;
    const area = canvas.getBoundingClientRect();
    const width = el.offsetWidth;
    const target = position.current || { x: area.left + (area.width - width) / 2, y: area.top + 6 };
    el.style.left = Math.max(area.left + 4, Math.min(target.x, area.right - width - 4)) + 'px';
    el.style.top = Math.max(area.top + 4, Math.min(target.y, area.bottom - el.offsetHeight - 4)) + 'px';
  };
  useLayoutEffect(() => {
    const canvas = bar.current?.closest('.debugging')?.querySelector('.canvas');
    if (!canvas) return undefined;
    place();
    const resize = new ResizeObserver(place);
    resize.observe(canvas);
    resize.observe(bar.current);
    return () => resize.disconnect();
  }, []);
  const reset = () => { position.current = null; place(); };
  return { bar, grip: {
    onDoubleClick: reset,
    onPointerDown(e) {
      if (e.button !== 0) return;
      const rect = bar.current.getBoundingClientRect();
      origin.current = { x: rect.left - e.clientX, y: rect.top - e.clientY };
      e.currentTarget.setPointerCapture(e.pointerId);
    },
    onPointerMove(e) {
      if (!origin.current || !e.currentTarget.hasPointerCapture(e.pointerId)) return;
      position.current = { x: origin.current.x + e.clientX, y: origin.current.y + e.clientY };
      place();
    },
    onLostPointerCapture() { origin.current = null; },
  } };
}

export default function DebugToolbar({ s, concise, toggleMode, busy, blocked, disabled, run, history, back,
  armed, paused, stopped, ended, end, liveAvailable }) {
  const { bar, grip } = useDock();
  const resume = s.source === 'device' ? '启动设备调试' : s.source === 'host_replay' ? '启动宿主调试' : '启动合成调试';
  const next = end ? 'step_tick' : 'next_call';
  const move = (op, label, hint, tone, showLabel) => {
    const reason = stepReason(s, op);
    return <Tool key={op} action={op} label={label} hint={history ? '请先回到执行点' : reason || hint} tone={tone}
      disabled={blocked || history || !!reason} click={() => run(op)} showLabel={showLabel} />;
  };
  return <div ref={bar} role="toolbar" aria-label="调试控制" className="dbg-tools">
    <span className="dbg-grip" title="拖动控制条，双击还原" {...grip} />
    {armed && <Tool action="start" label={resume} tone="go" disabled={blocked} click={() => run('start')} showLabel />}
    {history && <Tool action="history" label="回到执行点" hint="仅返回查看，不执行" tone="back" click={back} showLabel />}
    {(s.state === 'RUNNING' || !concise) && <Tool action="pause" label="暂停执行"
      disabled={disabled || s.state !== 'RUNNING'} click={() => run('pause')} />}
    {concise && paused && !ended && !history && <>
      {move(next, end ? '执行下一拍' : '到下一节点', end ? '取下一完整缓存块，执行至拍末或更早的停点'
        : '到本拍下一个实际入口，遇断点、故障或拍末先停', 'primary', true)}
      {!end && move(...publishStep, '', true)}
      {move('continue', '继续调试', '保持静音，继续至下一停点', 'go')}
    </>}
    {!concise && steps.map(([op, label, hint]) => move(op, label, hint, op === 'continue' ? 'go' : ''))}
    {liveAvailable && (!concise || (paused && !history)) && <Tool action="return_live" label="回到现场"
      hint="放弃旧缓存，重建历史并从新输入恢复" disabled={blocked || history || !paused} click={() => run('return_live')} />}
    <Tool action="stop" label="停止调试" tone="stop" disabled={!!busy || stopped || s.state === 'STOPPING'} click={() => run('stop')} />
    {s.capabilities?.next_call === true && <>
      <span className="dbg-divider" />
      <Tool action={concise ? 'expand' : 'fold'} label={concise ? '高级调试' : '跟块单步'} click={toggleMode} />
    </>}
  </div>;
}
