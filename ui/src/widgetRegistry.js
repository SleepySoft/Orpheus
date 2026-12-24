/**
 * 参数控件注册表：可插拔 widget 的核心契约。
 *
 * 每个 widget 是一个 React 组件，接收 { schema, value, onChange(id, value), disabled, ctx }；
 * ctx 携带 { dynamicOptions, projectName, nodeData }，nodeData 是被选节点的 data，
 * 自定义控件可读取兄弟参数（如多路交换的 inputs 路数），manifest 无需为此新增配置。
 *
 * 两种接入方式（显式优先于自动匹配，自动匹配优先于类型推断）：
 * 1. 显式：组件 manifest 写 `widget: <name>`；
 * 2. 自动：registerWidget(name, Component, { matches(schema, ctx) })，
 *    未显式声明 widget 的参数按注册顺序尝试 matches，命中即用。
 *
 * 未知 widget 名不报错，由 resolveWidget 返回 null 回退到类型推断——
 * 与后端校验一致：widget 是纯 UI 提示，不影响编译与执行语义。
 */

import { t as $t } from './i18n';
const registry = new Map();

export function registerWidget(name, component, { matches } = {}) {
  registry.set(name, { name, component, matches });
}

/** 当前已注册的全部控件（含内置），供调试与测试枚举。 */
export function registeredWidgets() {
  return [...registry.values()];
}

/** Host device endpoint direction follows component/source, never a mixed list. */
export function deviceOptionsForNode(inventory, nodeData) {
  if (!inventory || Array.isArray(inventory)) return null;
  const component = nodeData?.component;
  const source = nodeData?.params?.source ?? nodeData?.parameters?.find(p => p.id === 'source')?.default ?? 'microphone';
  const direction = component === 'orpheus.builtin.device_out' ? 'playback'
    : component === 'orpheus.builtin.device_in' ? (source === 'loopback' ? 'playback' : source === 'microphone' ? 'capture' : null) : null;
  const options = [{ value: '', label: $t('默认设备') }];
  const append = (kind) => {
    const seen = new Set(options.map(o => o.value));
    for (const item of inventory[kind] || []) {
      if (typeof item.name === 'string' && item.name && !seen.has(item.name)) {
        options.push({ value: item.name, label: `${kind === 'capture' ? $t('采集') : $t('播放')}${$t('：')}${item.name}` });
        seen.add(item.name);
      }
    }
  };
  if (direction) append(direction);
  else if (component !== 'orpheus.builtin.device_in') { append('capture'); append('playback'); }
  return options;
}

/** 把 manifest options（标量或 {value,label}）规整为 {value,label} 列表。 */
export function normalizeOptions(schema, ctx) {
  if (schema.options_source === 'devices') {
    const options = deviceOptionsForNode(ctx?.dynamicOptions?.devices, ctx?.nodeData);
    if (options) return options;
    if (!Array.isArray(ctx?.dynamicOptions?.devices)) return deviceOptionsForNode({}, ctx?.nodeData);
  }
  if (schema.options_source && ctx?.dynamicOptions?.[schema.options_source]) {
    return ctx.dynamicOptions[schema.options_source];
  }
  return (schema.options || []).map((o) =>
    typeof o === 'object' && o !== null ? { value: o.value, label: o.label ?? String(o.value) } : { value: o, label: String(o) }
  );
}

/**
 * 解析参数应使用的自定义控件：
 * 1. schema.widget 显式命名且已注册 → 该控件；
 * 2. 某注册项的 matches(schema, ctx) 首个命中 → 该控件；
 * 3. 都不满足 → null（调用方回退到内置类型推断）。
 */
export function resolveWidget(schema, ctx) {
  if (schema.widget) {
    const entry = registry.get(schema.widget);
    if (entry) return entry.component;
    return null;
  }
  for (const entry of registry.values()) {
    if (entry.matches?.(schema, ctx)) return entry.component;
  }
  return null;
}
