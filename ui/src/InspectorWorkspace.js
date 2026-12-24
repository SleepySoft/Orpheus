import React, { useEffect, useId, useState } from 'react';
import ParameterWorkspace from './ParameterWorkspace';
import NodeIdentity from './NodeIdentity';
import './InspectorWorkspace.css';
import { t as $t } from './i18n';

/** 模块定义与选中实例各自保留表单状态，切换检查范围不改变画布选择。 */
export default function InspectorWorkspace({ contextKey, selectionKey, module, node, edge,
  focusModuleKey, modulePanel, selectionPanel, project, viewKey = 'main', viewPath = [], moduleInstance,
  onRenameNode, ...workspaceProps }) {
  const [scope, setScope] = useState(selectionKey ? 'selection' : 'module');
  const id = useId();
  useEffect(() => {
    // 导出定位后的画布选择通知可能晚到；显式的模块定位优先于这类通知。
    setScope(focusModuleKey ? 'module' : selectionKey ? 'selection' : 'module');
  }, [contextKey, selectionKey, focusModuleKey]);

  const active = module ? scope : 'selection';
  const selectionTitle = edge ? $t('连线属性') : $t('组件属性');
  const tabs = [['selection', selectionTitle], ['module', $t('模块属性')]];
  const navigation = module && <div className="inspector-tabs" role="tablist" aria-label={$t("属性范围")}>
    {tabs.map(([key, title], index) => <button key={key} role="tab" type="button"
      id={`${id}-tab-${key}`} aria-controls={`${id}-pane-${key}`}
      aria-selected={active === key} tabIndex={active === key ? 0 : -1}
      onClick={() => setScope(key)} onKeyDown={(event) => {
        if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
        event.preventDefault();
        const next = event.key === 'Home' ? 0 : event.key === 'End' ? 1 : 1 - index;
        setScope(tabs[next][0]);
        event.currentTarget.parentElement.querySelectorAll('[role="tab"]')[next].focus();
      }}><span>{title}</span><small>{key === 'selection' ? edge ? $t('当前连线') : $t('选中节点') : $t('对外定义')}</small></button>)}
  </div>;

  const identityPanel = active === 'selection' ? (node || edge) && <div className="inspector-context selection-context">
    <span className="inspector-scope-label">{edge ? $t('选中的连线') : $t('选中的工程实例')}</span>
    {edge ? <><strong>{edge.source} → {edge.target}</strong><code>{edge.id}</code></>
      : <NodeIdentity node={node} project={project} viewKey={viewKey} path={viewPath}
          onRename={onRenameNode} readOnly={workspaceProps.readOnly || !!module?.read_only} />}
    {!edge && <p>{module
      ? $t("组件定义「{0}」内 · 修改由所有实例共享", [module.name || module.id])
      : $t('主图 · 参数属于当前工程实例')}</p>}
  </div> : module && <div className="inspector-context module-context">
    <span className="inspector-scope-label">{$t("当前组件定义")}{module.read_only ? $t(' · 只读') : ''}</span>
    {moduleInstance ? <NodeIdentity node={{ ...moduleInstance, data: { ...moduleInstance.data, componentName: module.name || module.id } }}
      project={project} viewKey={viewPath[viewPath.length - 2]?.viewKey || 'main'} path={viewPath.slice(0, -1)}
      scope={$t("当前组件定义；工程用途属于进入实例，修改此定义影响所有使用者")} />
      : <><div className="identity-purpose"><span className="identity-key">{$t("工程用途")}</span><strong>{$t("未从实例进入")}</strong></div>
          <div className="identity-component"><span className="identity-key">{$t("组件名称")}</span><span>{module.name || module.id}</span></div>
          <details className="identity-details"><summary>{$t("组件标识")}</summary><code>{$t("组件 ID：")}{module.id}</code></details></>}
  </div>;

  return <ParameterWorkspace {...workspaceProps} navigation={navigation} identityPanel={identityPanel}>
    <section className="inspector-pane" role={module ? 'tabpanel' : undefined}
      id={`${id}-pane-selection`} aria-labelledby={module ? `${id}-tab-selection` : undefined}
      hidden={active !== 'selection'}>
      {selectionPanel}
    </section>
    {module && <section className="inspector-pane" role="tabpanel" id={`${id}-pane-module`}
      aria-labelledby={`${id}-tab-module`} hidden={active !== 'module'}>
      <fieldset className="inspector-module-fields" disabled={!!module.read_only}>
        {typeof modulePanel === 'function' ? modulePanel(active === 'module') : modulePanel}
      </fieldset>
    </section>}
  </ParameterWorkspace>;
}
