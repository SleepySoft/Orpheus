import React, { useEffect, useRef } from 'react';
import { resolveViewPath, retainChainTabs } from './viewHierarchy';
import { nodeIdentity, viewEntry } from './identityUtils';
import { subViewKey } from './graphUtils';
import './ViewNavigation.css';
import { t as $t } from './i18n';

export default function ViewNavigation({ current, views, openTabs, activeView, viewPaths, viewPath,
  catalogById, subsMeta, environmentLabel, onActivate, onClose, onRetainChain }) {
  const strip = useRef(null);
  const trail = useRef(null);
  const tabs = openTabs.map((key) => {
    const path = resolveViewPath(views, key, viewPaths[key]);
    const entry = viewEntry(views, path);
    const componentName = subsMeta.find((sub) => subViewKey(sub.id) === key)?.name || key;
    const identity = entry ? nodeIdentity(entry, catalogById[entry.data.component]) : null;
    return { key, label: key === 'main' ? environmentLabel || $t('主图') : identity?.purpose || componentName,
      title: identity ? $t("{0}\n当前页编辑共享组件定义", [identity.tooltip])
        : key === 'main' ? $t('工程主图') : $t("组件名称：{0}\n未从工程实例进入的共享定义", [componentName]) };
  });
  useEffect(() => {
    strip.current?.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }, [activeView, openTabs]);
  useEffect(() => {
    if (trail.current) trail.current.scrollLeft = trail.current.scrollWidth;
  }, [viewPath]);
  const navigateTabs = (event) => {
    if (event.target.getAttribute('role') !== 'tab') return;
    const index = tabs.findIndex((tab) => tab.key === activeView);
    const next = { ArrowLeft: (index - 1 + tabs.length) % tabs.length,
      ArrowRight: (index + 1) % tabs.length, Home: 0, End: tabs.length - 1 }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    onActivate(tabs[next].key);
    strip.current.querySelectorAll('[role="tab"]')[next]?.focus();
  };
  return <>
    <div className="tabbar view-tabs">
      <div className="tabstrip" role="tablist" aria-label={$t("打开的画布")} ref={strip} onKeyDown={navigateTabs}>
        {tabs.map(({ key, label, title }) => <div key={key}
          className={`tab ${key === 'main' ? 'identity-main-tab' : 'identity-tab'} ${activeView === key ? 'active' : ''}`}
          title={title}>
          <button type="button" className="tab-label" role="tab" aria-selected={activeView === key}
            tabIndex={activeView === key ? 0 : -1} onClick={() => onActivate(key)}>{label}</button>
          {key !== 'main' && <button type="button" className="tab-close" aria-label={$t("关闭标签：{0}", [label])}
            title={$t("关闭标签：{0}（保留编辑内容）", [label])} onClick={() => onClose(key)}>×</button>}
        </div>)}
      </div>
      <div className="tab-tools">
        <select aria-label={$t("标签列表")} title={$t("列出所有已打开标签，包括滚动区域外的标签")}
          value="" onChange={(event) => onActivate(event.target.value)}>
          <option value="" disabled>{$t("标签列表（")}{tabs.length}{$t("）")}</option>
          {tabs.map(({ key, label }) => <option key={key} value={key}>{activeView === key ? '● ' : ''}{label}</option>)}
        </select>
        <button type="button" onClick={onRetainChain}
          disabled={retainChainTabs(openTabs, viewPath).length === openTabs.length}
          title={$t("保留主图、当前模块及其上级标签，关闭其它标签；保留所有编辑内容")}>{$t("保留当前链")}</button>
      </div>
    </div>
    {current && <nav className="view-hierarchy view-location" aria-label={$t("画布层级")}>
      <span className="view-location-caption">{$t("当前位置")}</span>
      <ol ref={trail}>
        {viewPath.map(({ viewKey, nodeId }, index) => {
          const node = views[viewPath[index - 1]?.viewKey]?.nodes.find((item) => item.id === nodeId);
          const label = viewKey === 'main' ? environmentLabel || $t('主图') : node?.data.label || nodeId
            || tabs.find((tab) => tab.key === viewKey)?.label || viewKey;
          return <li key={index} title={node ? nodeIdentity(node, catalogById[node.data.component]).tooltip : viewKey}>
            {index > 0 && <span className="view-hierarchy-separator" aria-hidden="true">›</span>}
            {index === viewPath.length - 1 ? <span aria-current="location">{label}</span>
              : <button type="button" onClick={() => onActivate(viewKey, viewPath.slice(0, index + 1))}>{label}</button>}
          </li>;
        })}
      </ol>
    </nav>}
  </>;
}
