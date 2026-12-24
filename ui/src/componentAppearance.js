// 归属依据目录返回的元数据；历史 builtin ID 也可能属于工程组件。
import { t as $t } from './i18n';
export function componentTone(component, catalogById = {}) {
  const definition = component?.sub ? catalogById[component.id.replace(/^sub:/, '')] : component;
  if (!definition) return component?.sub ? 'project' : 'unknown';
  return definition.project_local || definition.user_owned ? 'project' : 'common';
}

export const componentOriginLabel = (tone) => tone === 'project' ? $t('工程 / 自定义组件')
  : tone === 'common' ? $t('通用组件') : $t('归属未知');
