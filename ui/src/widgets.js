import React, { useState } from 'react';
import FileBrowseModal from './FileBrowseModal';
import { PlaceholderPortsWidget } from './TodoPanel';
import { registerWidget, resolveWidget, normalizeOptions } from './widgetRegistry';
import './widgetExtras';
import { t as $t } from './i18n';

/**
 * Widget registry: manifest `widget` hint -> React control component.
 * To customize a parameter's control: register a widget (see widgetRegistry.js
 * and the widgetExtras/ pluggable pack) and declare `widget: <name>` in the
 * component manifest, or provide a `matches(schema, ctx)` predicate for
 * zero-config adaptation. Unknown hints fall back to type inference
 * (float/int -> number, bool -> checkbox, string -> text).
 *
 * Every widget receives: { schema, value, onChange(id, value), disabled, ctx }
 * ctx carries { dynamicOptions, projectName, nodeData }.
 */

export { normalizeOptions };

function NumberWidget({ schema, value, onChange, disabled }) {
  const isInt = schema.type === 'int';
  return (
    <input
      type="number"
      value={value ?? ''}
      step={isInt ? 1 : 'any'}
      min={schema.range?.[0]}
      max={schema.range?.[1]}
      disabled={disabled}
      onChange={(e) => {
        const raw = e.target.value;
        if (raw === '') return onChange(schema.id, isInt ? 0 : 0.0);
        onChange(schema.id, isInt ? parseInt(raw, 10) : parseFloat(raw));
      }}
    />
  );
}

function TextWidget({ schema, value, onChange, disabled }) {
  return (
    <input
      type="text"
      value={value ?? ''}
      disabled={disabled}
      onChange={(e) => onChange(schema.id, e.target.value)}
    />
  );
}

function SliderWidget({ schema, value, onChange, disabled }) {
  const min = schema.range?.[0] ?? 0;
  const max = schema.range?.[1] ?? 1;
  const v = value ?? schema.default ?? min;
  return (
    <div className="slider-widget">
      <input
        type="range"
        min={min}
        max={max}
        step={schema.type === 'int' ? 1 : (max - min) / 200}
        value={v}
        disabled={disabled}
        onChange={(e) =>
          onChange(schema.id, schema.type === 'int' ? parseInt(e.target.value, 10) : parseFloat(e.target.value))
        }
      />
      <span className="slider-value">{typeof v === 'number' ? +v.toFixed(3) : v}</span>
    </div>
  );
}

function SelectWidget({ schema, value, onChange, disabled, ctx }) {
  const options = normalizeOptions(schema, ctx);
  const selected = value ?? schema.default ?? '';
  const device = schema.options_source === 'devices';
  const inventory = ctx?.dynamicOptions?.devices;
  const selectedLabel = options.find(o => String(o.value) === String(selected))?.label ?? String(selected);
  const missing = device && selected !== '' && !options.some(o => String(o.value) === String(selected));
  const warning = inventory?.enumerated && !inventory?.error && !inventory?.loading ? $t('当前设备不存在或与采集源类型不匹配；已保留原选择，请手动选择正确设备。') : $t('设备列表尚不可用；已保留原选择，暂无法确认。');
  const control = (
    <select
      value={selected}
      disabled={disabled}
      aria-invalid={missing || undefined}
      title={device ? selectedLabel : undefined}
      onChange={(e) => {
        const raw = e.target.value;
        const option = options.find((o) => String(o.value) === raw);
        if (device && !option) return;
        onChange(schema.id, option ? option.value : raw);
      }}
    >
      {missing && <option disabled value={String(selected)}>{selected}{$t("（原选择，待核对）")}</option>}
      {options.map((o) => (
        <option key={String(o.value)} value={String(o.value)}>{o.label}</option>
      ))}
    </select>
  );
  if (!device) return control;
  return (
    <div className="device-picker">
    <div className="device-option-row">{control}
    <button type="button" className="device-refresh" disabled={!ctx?.refreshDevices || inventory?.loading} aria-busy={!!inventory?.loading}
      aria-label={$t("刷新音频设备")} title={ctx?.refreshDevices ? $t("重新枚举本机音频设备") : $t("当前页面未连接设备枚举服务")} onClick={() => ctx?.refreshDevices?.(true)}>{$t("↻ 刷新")}</button>
    </div>
    {inventory?.loading && <small role="status">{$t("正在枚举音频设备，保留原选择。")}</small>}
    {inventory?.error && <small role="alert" className="device-option-warning">{$t("刷新设备失败：")}{String(inventory.error)}{$t('。')}{inventory.enumerated ? $t('当前列表是上次成功结果，可能已过期。') : $t('设备列表未取得，不能确认设备可用。')}{$t("请重试。")}</small>}
    {missing && <small role="status" className="device-option-warning">{warning}</small>}
    </div>
  );
}

function CheckboxWidget({ schema, value, onChange, disabled }) {
  return (
    <input
      type="checkbox"
      checked={Boolean(value ?? schema.default)}
      disabled={disabled}
      onChange={(e) => onChange(schema.id, e.target.checked)}
    />
  );
}

function FileWidget({ schema, value, onChange, disabled, ctx }) {
  const [browsing, setBrowsing] = useState(false);
  const ext = schema.file_ext || '.wav';
  return (
    <div className="file-widget">
      <input type="text" value={value ?? ''} readOnly placeholder={$t("（未选择文件）")} disabled={disabled} />
      <button disabled={disabled || !ctx?.projectName} onClick={() => setBrowsing(true)}>
        {$t("浏览…")}
      </button>
      {browsing && (
        <FileBrowseModal
          projectName={ctx.projectName}
          ext={ext}
          onSelect={(path) => {
            onChange(schema.id, path);
            setBrowsing(false);
          }}
          onClose={() => setBrowsing(false)}
        />
      )}
    </div>
  );
}

export const WIDGETS = {
  placeholder_ports: PlaceholderPortsWidget,
  number: NumberWidget,
  text: TextWidget,
  slider: SliderWidget,
  select: SelectWidget,
  checkbox: CheckboxWidget,
  file: FileWidget,
};
Object.entries(WIDGETS).forEach(([name, component]) => registerWidget(name, component));

export function inferWidget(schema) {
  if (schema.widget && WIDGETS[schema.widget]) return schema.widget;
  if (schema.options || schema.options_source) return 'select';
  if (schema.type === 'float' || schema.type === 'int') return 'number';
  if (schema.type === 'bool') return 'checkbox';
  return 'text';
}

/** Render one parameter field using the widget registry. */
export default function ParamField({ schema, value, onChange, ctx, disabled: explicitlyDisabled = false, disabledLabel = $t('只读') }) {
  const custom = resolveWidget(schema, ctx);
  const Widget = custom || WIDGETS[inferWidget(schema)];
  const disabled = explicitlyDisabled || Boolean(schema.readonly) || schema.access === 'read';
  return (
    <div className={`param-field ${disabled ? 'readonly' : ''}${schema.options_source === 'devices' ? ' device-param-field' : ''}`}>
      <label>
        {schema.name || schema.id}
        {schema.unit ? ` (${schema.unit})` : ''}
        {disabled && <span className="readonly-badge">{disabledLabel}</span>}
      </label>
      <Widget schema={schema} value={value} onChange={onChange} disabled={disabled} ctx={ctx} />
    </div>
  );
}
