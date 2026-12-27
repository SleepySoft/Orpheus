import React from 'react';
import { t as $t } from './i18n';

// 风格仅控制画布呈现；不进入工程文档，不改变组件或接口契约。
export const CANVAS_STYLES = [
  { id: 'classic', name: '经典', description: '完整卡片与多行端口签名', minWidth: 260, minHeight: 120 },
  { id: 'compact', name: '紧凑', description: '收紧卡片与端口，悬停查看完整规格', minWidth: 224, minHeight: 72 },
  { id: 'minimal', name: '极简', description: '突出用途、连线与异常，按需展开侧栏', minWidth: 168, minHeight: 48 },
];
export const CANVAS_STYLE_KEY = 'orpheus.canvasStyle';
export const resolveCanvasStyle = (id) => CANVAS_STYLES.find((style) => style.id === id) || CANVAS_STYLES[0];
export const CanvasStyleContext = React.createContext(CANVAS_STYLES[0]);

export function readCanvasStyle() {
  try { return resolveCanvasStyle(localStorage.getItem(CANVAS_STYLE_KEY)).id; }
  catch (_) { return CANVAS_STYLES[0].id; }
}

export function CanvasStylePicker({ value, onChange }) {
  return <label className="canvas-style-picker nodrag nopan" title={$t("极简模式默认收起侧栏，悬停端口查看完整规格")}>
    <span>{$t("图形风格")}</span>
    <select aria-label={$t("画布图形风格")} value={value} onChange={(event) => onChange(event.target.value)}>
      {CANVAS_STYLES.map((style) => <option key={style.id} value={style.id}>{$t(style.name)}</option>)}
    </select>
  </label>;
}
