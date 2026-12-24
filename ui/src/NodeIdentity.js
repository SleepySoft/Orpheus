import React, { useEffect, useState } from 'react';
import { nodeIdentity, nodeReference } from './identityUtils';
import './NodeIdentity.css';
import { t as $t } from './i18n';

export function IdentityLines({ node, component, className = '' }) {
  const identity = nodeIdentity(node, component);
  return <div className={`identity-lines ${className}`} title={identity.tooltip}>
    <div className="identity-purpose"><span className="identity-key">{$t("工程用途")}</span><strong title={identity.purpose}>{identity.purpose}</strong></div>
    <div className="identity-component"><span className="identity-key">{$t("组件名称")}</span><span title={identity.componentName}>{identity.componentName}</span></div>
  </div>;
}

/** 身份读取和复制在写控件的禁用区域之外，旁观页面也可准确引用节点。 */
export default function NodeIdentity({ node, project, viewKey = 'main', path = [], onRename, readOnly = false, scope }) {
  const identity = nodeIdentity(node);
  const reference = nodeReference(project, viewKey, node, path, scope);
  const [message, setMessage] = useState('');
  useEffect(() => { setMessage(''); }, [reference.text]);
  const field = (label, value) => <label className="identity-field"><span>{label}</span>
    <input aria-label={label} value={value} title={value} readOnly onFocus={(event) => event.currentTarget.select()} /></label>;
  const copy = async (event) => {
    const doc = event.currentTarget.ownerDocument;
    try {
      if (doc.defaultView.navigator.clipboard?.writeText) await doc.defaultView.navigator.clipboard.writeText(reference.text);
      else {
        const previous = doc.activeElement;
        const textarea = doc.createElement('textarea');
        textarea.value = reference.text; textarea.style.cssText = 'position:fixed;opacity:0;pointer-events:none';
        doc.body.appendChild(textarea);
        try { textarea.select(); if (!doc.execCommand('copy')) throw new Error($t('无法访问剪贴板')); }
        finally { textarea.remove(); previous?.focus(); }
      }
      setMessage($t('已复制用途、组件和实例定位信息'));
    } catch (_) { setMessage($t('复制失败，请展开标识后选择文本复制')); }
  };
  return <div className="node-identity" aria-label={$t("实例身份")}>
    <IdentityLines node={node} />
    {identity.description && <p className="identity-description" title={identity.description}>{$t("功能：")}{identity.description}</p>}
    <div className="identity-actions">
      {onRename && <button type="button" onClick={(event) => onRename(node.id, event.currentTarget.ownerDocument.defaultView)} disabled={readOnly}
        title={$t("编辑此实例在工程中的用途；实例 ID 和组件定义保持原值")}>{$t("编辑工程用途")}</button>}
      <button type="button" onClick={copy}>{$t("复制讨论引用")}</button>
    </div>
    <span className="identity-copy-status" role="status">{message || '\u00a0'}</span>
    <details className="identity-details" key={`${viewKey}/${node.id}`}>
      <summary>{$t("标识与引用")}</summary>
      {field($t('工程用途（label）'), identity.purpose)}
      {field($t('组件名称（name）'), identity.componentName)}
      {field($t('实例 ID'), identity.instanceId)}
      {field($t('组件 ID'), identity.componentId)}
      {field($t('实例路径'), reference.instancePath || $t('未从工程实例进入'))}
      <p>{reference.scope}</p>
    </details>
  </div>;
}
