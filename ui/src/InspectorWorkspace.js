import React, { useEffect, useId, useState } from 'react';
import ParameterWorkspace from './ParameterWorkspace';
import './InspectorWorkspace.css';

/** 模块定义与选中实例各自保留表单状态，切换检查范围不改变画布选择。 */
export default function InspectorWorkspace({ contextKey, selectionKey, module, node, edge,
  focusModuleKey, modulePanel, selectionPanel, ...workspaceProps }) {
  const [scope, setScope] = useState(selectionKey ? 'selection' : 'module');
  const id = useId();
  useEffect(() => {
    // 导出定位后的画布选择通知可能晚到；显式的模块定位优先于这类通知。
    setScope(focusModuleKey ? 'module' : selectionKey ? 'selection' : 'module');
  }, [contextKey, selectionKey, focusModuleKey]);

  const active = module ? scope : 'selection';
  const selectionTitle = edge ? '连线属性' : '组件属性';
  const tabs = [['selection', selectionTitle], ['module', '模块属性']];
  const navigation = module && <div className="inspector-tabs" role="tablist" aria-label="属性范围">
    {tabs.map(([key, title], index) => <button key={key} role="tab" type="button"
      id={`${id}-tab-${key}`} aria-controls={`${id}-pane-${key}`}
      aria-selected={active === key} tabIndex={active === key ? 0 : -1}
      onClick={() => setScope(key)} onKeyDown={(event) => {
        if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
        event.preventDefault();
        const next = event.key === 'Home' ? 0 : event.key === 'End' ? 1 : 1 - index;
        setScope(tabs[next][0]);
        event.currentTarget.parentElement.querySelectorAll('[role="tab"]')[next].focus();
      }}><span>{title}</span><small>{key === 'selection' ? edge ? '当前连线' : '选中节点' : '对外定义'}</small></button>)}
  </div>;

  return <ParameterWorkspace {...workspaceProps} navigation={navigation}>
    <section className="inspector-pane" role={module ? 'tabpanel' : undefined}
      id={`${id}-pane-selection`} aria-labelledby={module ? `${id}-tab-selection` : undefined}
      hidden={active !== 'selection'}>
      {(node || edge) && <div className="inspector-context selection-context">
        <span className="inspector-scope-label">{edge ? '选中的连线' : '选中的组件实例'}</span>
        <strong>{edge ? `${edge.source} → ${edge.target}` : node.data.label || node.data.name || node.id}</strong>
        <code>{edge ? edge.id : node.id}</code>
        <p>{module ? `位于模块「${module.name || module.id}」内。` : '位于主图。'}
          {edge ? '以下设置属于此连线。' : module
            ? '此处编辑内部节点参数，使用同一定义的模块实例会共享这些设置。'
            : '以下参数属于当前节点实例。'}</p>
      </div>}
      {selectionPanel}
    </section>
    {module && <section className="inspector-pane" role="tabpanel" id={`${id}-pane-module`}
      aria-labelledby={`${id}-tab-module`} hidden={active !== 'module'}>
      <div className="inspector-context module-context">
        <span className="inspector-scope-label">当前模块定义{module.read_only ? ' · 只读' : ''}</span>
        <strong>{module.name || module.id}</strong><code>{module.id}</code>
        <p>管理模块对外的端口、公开参数和内部映射；定义由使用此模块的实例共享。</p>
      </div>
      <fieldset className="inspector-module-fields" disabled={!!module.read_only}>
        {typeof modulePanel === 'function' ? modulePanel(active === 'module') : modulePanel}
      </fieldset>
    </section>}
  </ParameterWorkspace>;
}
