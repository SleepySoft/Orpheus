import { componentTone } from './componentAppearance';

test('按实际归属区分颜色，不根据 builtin 前缀或是否复合组件猜测', () => {
  expect(componentTone({ id: 'orpheus.builtin.fade', project_local: true })).toBe('project');
  expect(componentTone({ id: 'custom.filter', user_owned: true })).toBe('project');
  expect(componentTone({ id: 'vendor.shared', project_local: false })).toBe('common');
  expect(componentTone({ id: 'sub:shared', sub: true }, {
    shared: { id: 'shared', project_local: false },
  })).toBe('common');
  expect(componentTone({ id: 'sub:module', sub: true })).toBe('project');
  expect(componentTone(undefined)).toBe('unknown');
});
