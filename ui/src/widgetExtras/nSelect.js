import React from 'react';
import { registerWidget } from '../widgetRegistry';
import { t as $t } from '../i18n';

/**
 * 多路交换直选面板：把 n_way_mux 的「选择输入」从数字框变成 in1..inN 的
 * 直选按钮阵列——当前路高亮，点哪路选哪路，路数随 inputs 参数实时变化。
 *
 * 零配置接入：matches 按组件 ID + 参数 ID 命中，manifest 不需要任何新增字段；
 * 路数读取兄弟参数 inputs（ctx.nodeData.params.inputs），钳到 1..32。
 */
function NSelectWidget({ schema, value, onChange, disabled, ctx }) {
  const raw = parseInt(ctx?.nodeData?.params?.inputs, 10);
  const inputs = Number.isFinite(raw) ? Math.min(32, Math.max(1, raw)) : 2;
  const current = Number(value ?? schema.default ?? 1);
  return (
    <div className="n-select-widget" role="group" aria-label={schema.name || schema.id}>
      {Array.from({ length: inputs }, (_, i) => i + 1).map((n) => (
        <button key={n} type="button" disabled={disabled}
          aria-pressed={current === n} className={`n-select-cell${current === n ? ' active' : ''}`}
          title={$t("选择第 {0} 路输入", [n])}
          onClick={() => onChange(schema.id, n)}>
          in{n}
        </button>
      ))}
    </div>
  );
}

registerWidget('n_select', NSelectWidget, {
  matches: (schema, ctx) => ctx?.nodeData?.component === 'orpheus.builtin.n_way_mux'
    && schema.id === 'select' && schema.type === 'int',
});
