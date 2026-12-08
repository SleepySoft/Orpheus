const root = { viewKey: 'main' };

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
