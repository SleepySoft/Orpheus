const root = { viewKey: 'main' };

// 时钟树按编译作用域保存窗口状态，而非按当前查看的节点定义。
// 只有显式进入/定位留下的实例链才可将子图归到模型；单独打开的组件不猜模型。
export function clockPreviewScope(activeView, modelIds, rememberedPath, environment) {
  const candidates = [activeView, ...[...(rememberedPath || [])].reverse().map(item => item.viewKey)];
  const modelView = candidates.find(key => key?.startsWith('sub:') && modelIds.has(key.slice(4)));
  return modelView ? { rootView: modelView, modelId: modelView.slice(4), key: modelView }
    : { rootView: 'main', modelId: null, key: environment ? 'env:' + environment : 'main' };
}

/** 只收起标签，不改定义、图内容或已记住的实例路径。 */
export function retainChainTabs(openTabs, path) {
  const chain = new Set(['main', ...path.map(({ viewKey }) => viewKey)]);
  return openTabs.filter((key) => chain.has(key));
}

export function resolveViewPath(views, target, remembered) {
  if (target === 'main') return [root];
  if (remembered?.[remembered.length - 1]?.viewKey === target && remembered.every(({ viewKey, nodeId }, index) =>
    views[viewKey] && (index === 0 || views[remembered[index - 1].viewKey]?.nodes.some(
      (node) => node.id === nodeId && node.data.component === viewKey
    )))) return remembered;

  const queue = [[root]];
  const seen = new Set(['main']);
  for (const path of queue) {
    for (const node of views[path[path.length - 1].viewKey]?.nodes || []) {
      const viewKey = node.data.component;
      if (!views[viewKey] || seen.has(viewKey)) continue;
      const next = [...path, { viewKey, nodeId: node.id }];
      if (viewKey === target) return next;
      seen.add(viewKey);
      queue.push(next);
    }
  }
  return [{ viewKey: target }];
}
