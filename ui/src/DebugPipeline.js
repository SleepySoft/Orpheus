import React, { useLayoutEffect, useRef, useState } from 'react';
import { callDelivery, executionTrace, returnParent } from './debugExecutionTrace';
import './DebugPipeline.css';
import { t as $t } from './i18n';

const phaseNames = {
  ENTER: '进入', BEFORE_BIND: '绑定前', PUBLISH: '发布', RETURN: '返回', RESUME: '续调',
  TICK_BEGIN: '拍首', TICK_END: '拍末', FAULT: '故障', ENTRY_REJECTED: '入口未执行',
};

export default function DebugPipeline({ status, stale, locate, canLocate, follow, setFollow }) {
  const plan = status.execution_plan;
  const order = Array.isArray(plan?.execution_order) ? plan.execution_order : [];
  const [reference, setReference] = useState(false);
  const actual = executionTrace(status);
  const stop = actual.activeSeq == null ? null : status.current;
  const items = reference ? order.map((id, i) => ({
    key: id, event: { node: id }, active: stop?.node === id, number: i + 1,
  })) : actual.items;
  const index = stale ? -1 : items.findIndex((item) => item.active);
  const activeKey = items[index]?.key;
  const scroll = useRef(null);
  const active = useRef(null);
  const last = useRef(null);
  const tick = reference ? null : actual.tick;
  const { session_id: session, run_id: run } = status;

  useLayoutEffect(() => {
    const viewport = scroll.current;
    const step = active.current;
    const previous = last.current;
    if (!viewport) { last.current = null; return; }
    const sameLane = previous?.session === session && previous?.run === run
      && previous?.reference === reference && previous?.tick === tick;
    if (!step) {
      if (!sameLane) viewport.scrollTo?.({ left: 0, behavior: 'auto' });
      return;
    }
    const delta = sameLane ? Math.abs(index - previous.index) : Infinity;
    const canSlide = sameLane && !window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
      && delta > 0 && (reference ? delta <= 3 : true);
    const box = viewport.getBoundingClientRect();
    const node = step.getBoundingClientRect();
    const left = viewport.scrollLeft + node.left - box.left + (node.width - viewport.clientWidth) / 2;
    viewport.scrollTo?.({ left: Math.max(0, left), behavior: canSlide ? 'smooth' : 'auto' });
    last.current = { session, run, reference, tick, index };
  }, [activeKey, index, status.state, session, run, reference, tick]);

  const paths = new Map((status.nodes || []).map((node) => [node.id, node.source_path]));
  const full = (id) => paths.get(id)?.join(' › ') || id;
  const short = (id) => paths.get(id)?.at(-1) || id;
  const endpoint = (id, port, names = short) => [names(id), port].filter(Boolean).join('.');
  const location = status.state === 'READY_PAUSED' ? $t('待启动') : status.state === 'STOPPED' || status.terminal
    ? $t('已停止') : status.state === 'RUNNING' ? $t('运行中') : $t('等待停点');
  const summary = [Number.isSafeInteger(actual.tick) ? $t('第 ') + (actual.tick + 1) + $t(' 拍') : '',
    stop ? [$t(phaseNames[stop.kind] || stop.kind), stop.port].filter(Boolean).join(' ') : location].filter(Boolean).join(' · ');
  return <section aria-label={$t("执行流程")} className="debug-pipeline" onKeyDown={(e) => e.stopPropagation()}>
    <header>
      <strong title={reference ? $t('静态参考，不代表每拍实际调用顺序。') : $t('只显示实际记录；同一节点可以在同一拍出现多次。')}>
        {reference ? $t('编译顺序') : $t('实际调用')}
      </strong>
      <small className="pipeline-location">{stale ? $t('状态待核实') : summary}</small>
      <label><input type="checkbox" checked={follow} onChange={(event) => setFollow(event.target.checked)} />
        {$t("画布跟随停点")}</label>
      {order.length > 0 && <button className="pipeline-switch" type="button" onClick={() => setReference(!reference)}>
        {reference ? $t('看实际调用') : $t('看编译顺序')}
      </button>}
    </header>
    {!stale && items.length > 0 ? <div className="pipeline-scroll" ref={scroll} role="group"
      aria-label={reference ? $t('编译执行顺序') : $t('本拍实际调用轨迹')}>
      <ol className="pipeline-plan">
        {items.map(({ key, event, gap, active: current, number }) => {
          if (gap) return <li key={key} className="pipeline-gap" title={$t("中间的执行事件未保留")}>{$t("… 记录缺口")}</li>;
          const { node, kind, port } = event;
          const isReturn = kind === 'RETURN' || kind === 'ENTRY_REJECTED';
          const to = isReturn ? returnParent(actual.events, event) : null;
          const delivery = ['ENTER', 'BEFORE_BIND'].includes(kind) && callDelivery(actual.events, event);
          const driverType = delivery?.kind || event.inspection?.driver?.kind;
          const transport = driverType === 'trigger' ? $t('纯触发') : driverType === 'delivery' ? $t('带数据') : '';
          let name = reference ? short(node) : $t(phaseNames[kind] || kind) + (node ? ' ' + endpoint(node, port) : '');
          let detail = node ? full(node) : '';
          if (reference) detail = '#' + number + (plan.truncated ? '+' : '') + ' · ' + detail;
          else if (delivery) {
            name = endpoint(delivery.pub.node, delivery.pub.port) + ' → ' + endpoint(node, delivery.inlet) + ' · ' + transport;
            detail = endpoint(delivery.pub.node, delivery.pub.port, full) + ' → ' + endpoint(node, delivery.inlet, full) + ' · ' + transport;
            if (kind === 'BEFORE_BIND') { name = $t('绑定前 · ') + name; detail = $t('绑定前 · ') + detail; }
          } else if (isReturn && to) {
            name = '↩ ' + short(node) + ' → ' + short(to.node);
            detail = $t('控制返回：') + full(node) + ' → ' + full(to.node);
          } else if (isReturn && event.parent_call_id) { name += $t(' · 父调用未记录'); detail += $t(' · 父调用未记录'); }
          else if (transport && ['ENTER', 'BEFORE_BIND'].includes(kind)) { name += ' · ' + transport; detail += ' · ' + transport; }
          if (event.rc && (isReturn || kind === 'RESUME' || kind === 'FAULT')) {
            name += $t(' · 错误 ') + event.rc;
            detail += $t(' · 错误 ') + event.rc;
          }
          const attrs = { className: 'pipeline-chip' + (reference ? '' : ' pipeline-runtime-chip'),
            title: detail || name, 'aria-current': current ? 'step' : undefined };
          return <li key={key} ref={current ? active : null}
            className={[current && 'pipeline-active', isReturn && 'pipeline-return'].filter(Boolean).join(' ')}>
            {node && canLocate(node)
              ? <button type="button" {...attrs} onClick={() => locate(node)}>{name}</button>
              : <span {...attrs}>{name}</span>}
          </li>;
        })}
      </ol>
    </div> : <small className="pipeline-message">
      {stale ? $t('刷新状态后恢复停点位置。') : reference ? $t('暂无编译顺序。') : $t('暂无本拍执行记录。')}
    </small>}
  </section>;
}
