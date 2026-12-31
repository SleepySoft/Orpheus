import React, { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { environmentKey, workspacePageNodes } from './workspacePages';
import './WorkspaceNavigator.css';

const titles = { model: '模型', environment: '环境', component: '工程组件', resource: '工程资源' };
const paths = {
  model: 'M3 6l9-4 9 4v12l-9 4-9-4z M3 6l9 5 9-5 M12 11v11',
  environment: 'M2 12h4l3-8 5 16 3-8h5 M3 4h2 M19 20h2',
  component: 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  resource: 'M2 5h8l2 3h10v12H2z',
};
function Icon({ kind }) {
  return <svg className={'ws-icon ws-' + kind} width="16" height="16" viewBox="0 0 24 24" fill="none"
    stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" strokeLinecap="round" aria-hidden="true">
    <path d={paths[kind]} /></svg>;
}

export function PageTabs({ pages, tabs, selected, active, open, close, blockedReason }) {
  const strip = useRef(null);
  const items = tabs.map(key => pages.find(p => p.key === key)).filter(Boolean);
  useEffect(() => {
    strip.current?.querySelector('[aria-selected=true]')?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }, [selected]);
  return <div className="ws-tabs">
    <div className="ws-strip" role="tablist" aria-label="编辑页面" ref={strip}>
      {items.map(({ key, kind, name, sub }, i) => <div key={key} className={'ws-tab' + (key === selected ? ' selected' : '')}>
        <button type="button" role="tab" aria-selected={key === selected} tabIndex={key === selected ? 0 : -1}
          aria-label={titles[kind] + ' · ' + name} title={kind === 'environment' && key !== environmentKey(active) && blockedReason ? blockedReason : titles[kind] + ' · ' + name + (sub ? '\n' + sub.id : '')}
          onClick={() => open(key)} onKeyDown={e => {
            if (e.key === 'Delete') { close(key); return; }
            if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) return;
            e.preventDefault();
            const j = e.key === 'Home' ? 0 : e.key === 'End' ? items.length - 1
              : (i + (e.key === 'ArrowLeft' ? -1 : 1) + items.length) % items.length;
            if (open(items[j].key) === false) return;
            strip.current.querySelectorAll('[role=tab]')[j].focus();
          }}>
          <Icon kind={kind}/><span>{name}</span>
          {key === environmentKey(active) && <i className="ws-dot" title="活动环境"/>}
        </button>
        {items.length > 1 && <button type="button" className="ws-close" aria-label={'关闭标签：' + name} onClick={() => close(key)}>×</button>}
      </div>)}
    </div>
    <select aria-label="标签列表" value="" onChange={e => open(e.target.value)}>
      <option value="" disabled>已打开 · {items.length}</option>
      {items.map(p => <option key={p.key} value={p.key}>{titles[p.kind]} · {p.name}</option>)}
    </select>
  </div>;
}

function PageDialog({ dialog, close, apply }) {
  const { item, kind, action } = dialog;
  const [name, setName] = useState(action === 'copy' ? item.name + ' 副本' : item?.name || '');
  const [error, setError] = useState('');
  const operation = { new: '新建', copy: '复制', rename: '重命名', delete: '移除' }[action];
  const isModel = kind === 'model';
  const label = isModel && action === 'new' ? '模型 ID' : titles[kind] + '名称';
  return createPortal(<div className="mp-overlay" onMouseDown={e => { if (e.target === e.currentTarget) close(); }}>
    <section className="mp-dialog ws-dialog" role="dialog" aria-label={operation + titles[kind]} onKeyDown={e => {
      e.stopPropagation(); if (e.key === 'Escape') close();
    }}>
      <header><strong>{operation + titles[kind]}</strong><button aria-label="关闭" onClick={close}>×</button></header>
      <form onSubmit={e => {
        e.preventDefault();
        const message = apply(action, kind, item, name.trim());
        if (message) setError(message); else close();
      }}>
        {action === 'delete' ? <p>从工程中移除「{item.name}」？磁盘上的原文件将保留。</p> : <>
          <label>{label}<input autoFocus required maxLength={96} value={name} placeholder={isModel ? 'company.product.model' : '例如 Windows 实时调试'}
            onChange={e => setName(e.target.value)}/></label>
          <p>{isModel ? (action === 'new' ? '使用小写英文、数字和下划线，以点分隔至少两段。可单独修改显示名称。' : '保留模型 ID 和原有环境接线。')
            : action === 'rename' ? '名称会同步到导航和标签页。' : '创建后打开对应环境并将其设为运行环境。'}</p>
        </>}
        {error && <p role="alert">{error}</p>}
        <footer><button type="button" onClick={close}>取消</button><button type="submit" className="mp-primary">{operation}</button></footer>
      </form>
    </section>
  </div>, document.body);
}

export default function WorkspaceNavigator({ pages, selected, active, editable, open, apply, resources, views, document, selectedId, locate, setActive, blockedReason }) {
  const [fold, setFold] = useState({ component: true, resource: true });
  const [dialog, setDialog] = useState(null);
  const [options, setOptions] = useState(null);
  const toggle = key => setFold(prev => ({ ...prev, [key]: !prev[key] }));
  const start = (action, kind, item) => { setOptions(null); setDialog({ action, kind, item }); };
  const assets = Object.entries(resources || {});
  return <nav className="ws-project" aria-label="工程树">
    {Object.entries(titles).map(([kind, label]) => {
      const group = pages.filter(p => p.kind === kind);
      const count = kind === 'resource' ? assets.length : group.length;
      const canCreate = editable && ['environment', 'model'].includes(kind);
      return <div className="ws-group" key={kind}>
        <div className="ws-heading">
          <button aria-expanded={!fold[kind]} onClick={() => toggle(kind)}>
            <span className="ws-caret">{fold[kind] ? '▸' : '▾'}</span>{label}<small>{count}</small>
          </button>
          {canCreate && <button className="ws-add" title={'新建' + label} aria-label={'新建' + label}
            onClick={() => start('new', kind)}>＋</button>}
        </div>
        {!fold[kind] && group.map(item => {
          const { key, name, sub } = item;
          const current = key === selected;
          const running = key === environmentKey(active);
          const children = workspacePageNodes(document, views, key);
          const canManage = editable && !sub?.read_only && kind !== 'component';
          return <div key={key}>
            <div className={'ws-entry' + (current ? ' selected' : '')}>
              {!!children.length && <button className="ws-child" aria-expanded={!!fold[key]} aria-label={'展开 ' + name}
                onClick={() => toggle(key)}>{fold[key] ? '▾' : '▸'}</button>}
              <button type="button" className="ws-open" title={kind === "environment" && !running && blockedReason ? blockedReason : sub?.id || name} aria-current={current ? 'page' : undefined}
                aria-label={'打开' + label + ' ' + name} draggable={!!sub && editable}
                onDragStart={e => { e.dataTransfer.setData('application/orpheus-component', key); e.dataTransfer.effectAllowed = 'move'; }}
                onClick={() => { setOptions(null); open(key); }}>
                <Icon kind={kind}/><span>{name}</span>
                {running && <i className="ws-dot" title="活动环境"/>}
              </button>
              {canManage && <button className="ws-more" aria-label={'管理' + label + ' ' + name}
                aria-expanded={options === key} onClick={() => setOptions(options === key ? null : key)}>···</button>}
            </div>
            {options === key && canManage && <div className="ws-options">
              {kind === 'environment' && !running && <button onClick={() => { setActive(name); setOptions(null); }}>设为活动</button>}
              {kind === 'environment' && <button onClick={() => start('copy', kind, item)}>复制</button>}
              <button onClick={() => start('rename', kind, item)}>重命名</button>
              <button disabled={running} title={running ? '请先选择其他活动环境' : '移出工程'}
                onClick={() => start('delete', kind, item)}>移除</button>
            </div>}
            {fold[key] && children.map(n => <button key={n.id} className="ws-leaf" title={n.data.component}
              aria-pressed={current && selectedId === n.id}
              onClick={() => locate(key, n.id)}>{n.data.label || n.id}</button>)}
          </div>;
        })}
        {!fold[kind] && kind === 'resource' && assets.map(([key, value]) => <div key={key} className="ws-resource"
          title={JSON.stringify(value)}><Icon kind={kind}/>{key}</div>)}
        {!fold[kind] && !count && <small className="ws-empty">暂无{label}</small>}
      </div>;
    })}
    {dialog && <PageDialog dialog={dialog} close={() => setDialog(null)} apply={apply} active={active}/>}
  </nav>;
}
