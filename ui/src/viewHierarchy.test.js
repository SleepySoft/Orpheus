import { resolveViewPath } from './viewHierarchy';

const node = (id, component) => ({ id, data: { component } });
const views = {
  main: { nodes: [node('a', 'sub:outer'), node('b', 'sub:outer')] },
  'sub:outer': { nodes: [node('child', 'sub:inner')] },
  'sub:inner': { nodes: [] },
  'sub:unused': { nodes: [node('loop', 'sub:unused')] },
};

test('保留实际进入的实例路径；删除实例后重找有效路径', () => {
  const trail = [{ viewKey: 'main' }, { viewKey: 'sub:outer', nodeId: 'b' },
    { viewKey: 'sub:inner', nodeId: 'child' }];
  expect(resolveViewPath(views, 'sub:inner', trail)).toEqual(trail);
  const edited = { ...views, main: { nodes: [views.main.nodes[0]] } };
  expect(resolveViewPath(edited, 'sub:inner', trail)).toEqual([
    trail[0], { viewKey: 'sub:outer', nodeId: 'a' }, trail[2],
  ]);
});

test('未实例化的定义不伪造主图路径', () => {
  expect(resolveViewPath(views, 'sub:unused')).toEqual([{ viewKey: 'sub:unused' }]);
});
