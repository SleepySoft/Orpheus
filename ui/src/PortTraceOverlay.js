import React, { useEffect } from 'react';
import { createPortal } from 'react-dom';
import { traceName } from './portTrace';
import './PortTraceOverlay.css';
import { t as $t } from './i18n';

export default function PortTraceOverlay({ trace, onClose, onPin, onGo, onReturn, onEnter, onLeave }) {
  useEffect(() => {
    if (!trace) return;
    const close = e => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', close);
    return () => window.removeEventListener('keydown', close);
  }, [trace, onClose]);
  if (!trace) return null;
  const { rect, routes, pinned, direction, type } = trace;
  const from = direction === 'input';
  const width = Math.min(330, window.innerWidth - 24);
  const right = rect.right + width + 22 <= window.innerWidth
    || rect.left - width - 22 < 12;
  const left = Math.max(12, Math.min(window.innerWidth - width - 12,
    right ? rect.right + 14 : rect.left - width - 14));
  const top = Math.max(12, Math.min(window.innerHeight - 260, rect.top - 12));
  const side = right ? 'right' : 'left';
  const label = type === 'trigger' ? $t('触发 · 无载荷') : type === 'audio' ? $t('音频') : $t('数据');
  const jump = a => { onPin(); onGo(a); };
  return createPortal(<><svg aria-hidden="true" className="port-trace-link"><path d={`M ${right?rect.right:rect.left} ${rect.top+rect.height/2} L ${right?left:left+width} ${top+24}`} /></svg><aside aria-label={$t("端口溯源")} className={'port-trace-ghost '+side+(pinned?' pinned':'')}
    style={{ left, top, width, maxHeight: Math.max(140,window.innerHeight-top-12) }}
    onMouseEnter={onEnter} onMouseLeave={onLeave}>
    <header><b>{from?$t('上游真实接点'):$t('下游真实接点')} · {routes.length}{routes.length>=64?'+':''}</b>
      <button type="button" onClick={onPin}>{pinned?$t('已固定'):$t('固定')}</button><button type="button" aria-label={$t("关闭端口溯源")} onClick={onClose}>×</button>
    </header>
    <small>{traceName(trace.origin)} · {label}</small>
    {routes.map((route,i)=><section className="port-trace-route" key={i}>
      <button type="button" className="port-trace-target" disabled={!route.complete} onClick={()=>jump(route.endpoint)}>
        <strong>{route.endpoint.node}.{route.endpoint.port}</strong><small>{traceName(route.endpoint)} · {route.bindOnly?$t('仅更新数据'):label}</small>
      </button>
      {pinned && <ol>{route.steps.map((step,j)=><li key={j}><span>{step.kind==='mapping'?$t('接口映射'):$t('真实连线')}</span>
        <button type="button" onClick={()=>jump(step.b)}>{traceName(step.b)}</button></li>)}</ol>}
    </section>)}
    {pinned && <button type="button" onClick={onReturn}>{$t("返回原端口")}</button>}
    {!routes.length && <small>{$t("未解析到真实连接点")}</small>}
  </aside></>,document.body);
}
