/** 只解释显示身份，不改写 label、组件定义或运行期地址。 */
import { t as $t } from './i18n';
export function nodeIdentity(node, component) {
  const data = node?.data || {};
  const instanceId = node?.id || '';
  const componentId = (data.component || component?.id || '').replace(/^sub:/, '');
  const label = typeof data.label === 'string' ? data.label.trim() : '';
  const purpose = label || instanceId;
  const componentName = component?.name || data.componentName || componentId || $t('未知组件');
  const description = component?.description || data.componentDescription || '';
  return { purpose, instanceId, componentId, componentName, description,
    hasPurpose: !!label && label !== instanceId,
    tooltip: $t("工程用途（label）：{0}{1}\n组件名称（name）：{2}\n实例 ID：{3}\n组件 ID：{4}{5}", [
      purpose, !label || label === instanceId ? $t('（未填写，显示实例 ID）') : '', componentName, instanceId, componentId,
      description ? `\n${$t("功能说明：{0}", [description])}` : '']),
  };
}

/** 无实例上下文的定义视图不能伪造一条工程实例路径。 */
export function nodeReference(project, viewKey, node, path = [], scopeOverride) {
  const identity = nodeIdentity(node);
  const entered = viewKey === 'main' || (path[0]?.viewKey === 'main'
    && path[path.length - 1]?.viewKey === viewKey && path.slice(1).every((item) => item.nodeId));
  const instancePath = entered ? ['main', ...path.slice(1).map((item) => item.nodeId), node.id].join('/') : '';
  const definition = viewKey === 'main' ? $t('主图') : viewKey.replace(/^sub:/, '');
  const scope = scopeOverride || (viewKey === 'main' ? $t('主图实例') : $t('共享组件定义内的节点；修改影响使用该定义的实例'));
  return { instancePath, definition, scope, text: [
    $t("工程：{0}", [project || $t('未打开工程')]), $t("实例路径：{0}", [instancePath || $t('未从工程实例进入')]),
    $t("定义位置：{0} / {1}", [definition, node.id]), $t("工程用途（label）：{0}", [identity.purpose]),
    $t("组件名称（name）：{0}", [identity.componentName]), $t("实例 ID：{0}", [identity.instanceId]),
    $t("组件 ID：{0}", [identity.componentId]), $t("编辑范围：{0}", [scope]),
  ].join('\n') };
}

export function viewEntry(views, path) {
  const last = path[path.length - 1];
  const parent = path[path.length - 2];
  return parent && last?.nodeId
    ? views[parent.viewKey]?.nodes.find((node) => node.id === last.nodeId && node.data.component === last.viewKey) : null;
}
