import React from 'react';
import { registerWidget, normalizeOptions } from '../widgetRegistry';
import { t as $t } from '../i18n';

/**
 * 分段选择器：N 选 1 参数的扁平呈现。比下拉框更直观——所有选项带文字平铺，
 * 一次点击完成选择，当前项高亮。适合 2–4 个选项的枚举参数（如方向、模式）。
 *
 * 接入方式：
 * - 零配置：manifest 有 2–4 个静态 options 的参数自动命中 matches；
 * - 显式：manifest 写 `widget: segmented`。
 * options 缺失时回退为普通下拉框。
 */
function SegmentedWidget({ schema, value, onChange, disabled, ctx }) {
  const options = normalizeOptions(schema, ctx);
  if (!options.length) {
    return (
      <select value={value ?? schema.default ?? ''} disabled={disabled}
        onChange={(e) => onChange(schema.id, e.target.value)}>
        <option value="">{$t("（未声明选项）")}</option>
      </select>
    );
  }
  const current = value ?? schema.default;
  return (
    <div className="segmented-widget" role="group" aria-label={schema.name || schema.id}>
      {options.map((o) => {
        const active = String(current) === String(o.value);
        return (
          <button key={String(o.value)} type="button" disabled={disabled}
            aria-pressed={active} className={active ? 'active' : ''}
            onClick={() => onChange(schema.id, o.value)}>
            {o.label}
          </button>
        );
      })}
    </div>
  );
}

registerWidget('segmented', SegmentedWidget, {
  matches: (schema) => !schema.options_source
    && (schema.options || []).length >= 2 && (schema.options || []).length <= 4,
});
