/** 只解释显示身份，不改写 label、组件定义或运行期地址。 */
export function nodeIdentity(node, component) {
  const data = node?.data || {};
  const instanceId = node?.id || '';
  const componentId = (data.component || component?.id || '').replace(/^sub:/, '');
  const label = typeof data.label === 'string' ? data.label.trim() : '';
  const purpose = label || instanceId;
  const componentName = component?.name || data.componentName || componentId || '未知组件';
  const description = component?.description || data.componentDescription || '';
  return { purpose, instanceId, componentId, componentName, description,
    hasPurpose: !!label && label !== instanceId,
    tooltip: `工程用途（label）：${purpose}${!label || label === instanceId ? '（未填写，显示实例 ID）' : ''}\n组件名称（name）：${componentName}\n实例 ID：${instanceId}\n组件 ID：${componentId}${description ? `\n功能说明：${description}` : ''}`,
  };
}

/** 无实例上下文的定义视图不能伪造一条工程实例路径。 */
export function nodeReference(project, viewKey, node, path = [], scopeOverride) {
  const identity = nodeIdentity(node);
  const entered = viewKey === 'main' || (path[0]?.viewKey === 'main'
    && path[path.length - 1]?.viewKey === viewKey && path.slice(1).every((item) => item.nodeId));
  const instancePath = entered ? ['main', ...path.slice(1).map((item) => item.nodeId), node.id].join('/') : '';
  const definition = viewKey === 'main' ? '主图' : viewKey.replace(/^sub:/, '');
  const scope = scopeOverride || (viewKey === 'main' ? '主图实例' : '共享组件定义内的节点；修改影响使用该定义的实例');
  return { instancePath, definition, scope, text: [
    `工程：${project || '未打开工程'}`, `实例路径：${instancePath || '未从工程实例进入'}`,
    `定义位置：${definition} / ${node.id}`, `工程用途（label）：${identity.purpose}`,
    `组件名称（name）：${identity.componentName}`, `实例 ID：${identity.instanceId}`,
    `组件 ID：${identity.componentId}`, `编辑范围：${scope}`,
  ].join('\n') };
}

export function viewEntry(views, path) {
  const last = path[path.length - 1];
  const parent = path[path.length - 2];
  return parent && last?.nodeId
    ? views[parent.viewKey]?.nodes.find((node) => node.id === last.nodeId && node.data.component === last.viewKey) : null;
}
