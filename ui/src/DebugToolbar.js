import { compositeAdvanceOps } from './debugCompositeBoundary';
import React, { useId, useLayoutEffect, useRef } from 'react';
import { callSteps, continueStep, nextAudioStep, nextCallStep, publishStep, stepReason, tickStep } from './audioDebugModel';
import { t as $t } from './i18n';

// 图标使用统一的 24px 几何坐标。指令仍走原会话的身份检查和设备确认。
const icons = {
  start: 'M6 4L20 12 6 20Z',
  continue: 'M4 5L15 12 4 19Z M19 5V19',
  pause: 'M8 5V19 M16 5V19',
  stop: 'M5 5H19V19H5Z',
  next_call: 'M3 12H17 M11 6L17 12 11 18 M21 5V19',
  next_audio: 'M2 12H5L8 6 11 18 14 12H19 M16 9L19 12 16 15 M22 5V19',
  step_tick: 'M3 6L10 12 3 18 M11 6L18 12 11 18 M21 5V19',
  step_into: 'M12 3V15 M6 9L12 15 18 9 M8 20H16',
  step_over: 'M3 14C3 4 19 4 19 14 M14 11L19 15 22 9 M9 20H15',
  step_out: 'M12 16V4 M6 10L12 4 18 10 M8 21H16',
  step_delivery: 'M3 12H10V5L21 12 10 19V16H3Z',
  return_live: 'M20 10A8 8 0 1 0 19 17 M20 4V10H14 M10 9L15 12 10 15Z',
  expand: 'M5 4L13 12 5 20 M13 4L21 12 13 20',
};

function Tool({ action, label, hint, disabled, click, tone = '', expanded }) {
  const tipId = useId();
  const title = hint ? label + ' · ' + hint : label;
  return <span className="dbg-tool-slot" title={disabled ? title : undefined}>
    <button type="button" aria-label={label} aria-describedby={hint ? tipId : undefined} aria-expanded={expanded}
      title={title} className={'dbg-tool ' + tone} disabled={disabled} onClick={click}>
      <svg aria-hidden="true" viewBox="0 0 24 24"><path d={icons[action]} /></svg>
    </button>
    <span className="dbg-tool-tip" id={hint ? tipId : undefined} role="tooltip">{title}</span>
  </span>;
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

export default function DebugToolbar({ s, concise, toggleMode, busy, blocked, disabled, run,
  armed, paused, stopped, ended, end, liveAvailable, configurable, boundary }) {
  const { bar, grip } = useDock();
  const resume = s.source === 'device' ? $t('启动设备调试') : s.source === 'host_replay' ? $t('启动宿主调试')
    : s.source === 'graph' ? $t('启动原输入调试') : $t('启动合成调试');
  const active = paused && !ended;
  const audioStep = s.capabilities?.next_audio === true;
  const acrossTicks = audioStep && s.capabilities.next_audio_across_ticks === true;
  const modern = audioStep || s.capabilities?.next_call === true;
  const [rawOp, rawLabel, rawHint] = configurable
    ? ['next_audio', '下一停点', '停在下一个所选阶段'] : audioStep ? nextAudioStep : nextCallStep;
  const [primaryOp, primaryLabel, primaryHint] = [rawOp, $t(rawLabel), $t(rawHint)];
  const move = (op, label, hint, tone) => {
    const entering = boundary && compositeAdvanceOps.has(op);
    const reason = entering ? '' : boundary && ['step_over', 'step_out'].includes(op)
      ? $t('先进入子模块查看实际调用') : stepReason(s, op);
    if (entering) hint = $t('查看下一层，保留当前实际停点');
    return <Tool key={op} action={op} label={label} hint={reason || hint} tone={tone}
      disabled={blocked || !!reason} click={() => run(op)} />;
  };
  return <div ref={bar} role="toolbar" aria-label={$t("调试控制")} className="dbg-tools">
    <span className="dbg-grip" title={$t("拖动控制条，双击还原")} {...grip} />
    {armed && <Tool action="start" label={resume} tone="go" disabled={blocked} click={() => run('start')} />}
    {(s.state === 'RUNNING' || !modern) && <Tool action="pause" label={$t("暂停执行")}
      hint={s.state !== 'RUNNING' ? $t('当前未运行') : undefined}
      disabled={disabled || s.state !== 'RUNNING'} click={() => run('pause')} />}
    {modern && active && (!end || acrossTicks) && move(primaryOp, primaryLabel,
      primaryHint + (acrossTicks ? $t('；本块没有结果时接着看下一块') : ''), 'primary')}
    {(!concise || (!audioStep && active && !end)) && move(publishStep[0], $t(publishStep[1]), $t(publishStep[2]))}
    {end && (!concise || (active && !acrossTicks))
      && move(tickStep[0], concise ? $t('执行下一拍') : $t(tickStep[1]), $t(tickStep[2]), acrossTicks ? '' : 'primary')}
    {(!concise || active) && move(continueStep[0], $t(continueStep[1]), $t(continueStep[2]), 'go')}
    {liveAvailable && (!modern || paused) && <Tool action="return_live" label={$t("回到现场")}
      hint={$t("放弃旧缓存，从新输入恢复")} disabled={blocked || !paused} click={() => run('return_live')} />}
    <Tool action="stop" label={$t("停止调试")} tone="stop" disabled={!!busy || stopped || s.state === 'STOPPING'} click={() => run('stop')} />
    {!concise && <>
      {audioStep && s.capabilities.next_call && move(nextCallStep[0], $t(nextCallStep[1]), $t(nextCallStep[2]))}
      {callSteps.map(([op, label, hint]) => move(op, $t(label), $t(hint)))}
      {!end && move(tickStep[0], $t(tickStep[1]), $t(tickStep[2]))}
    </>}
    {modern && <>
      <span className="dbg-divider" />
      <Tool action="expand" label={concise ? $t('高级调试') : $t('跟块单步')} expanded={!concise}
        hint={concise ? $t('展开调用单步') : $t('收起调用单步')} click={toggleMode} />
    </>}
  </div>;
}
