import React, { useState } from 'react';
import { Handle, Position } from 'reactflow';
import { t as $t } from './i18n';

export const driveStepLabel = (order) => `Step ${String(order).padStart(2, '0')}`;
export const ADD_DRIVE_STEP = 'sequence:add';

export default function DriveSequence({ sequence, readOnly }) {
  const { steps, targets, add, move, remove } = sequence;
  const [target, setTarget] = useState('');
  const [dragged, setDragged] = useState(null);
  return (
    <section className="drive-sequence nowheel" aria-label={$t("顺序调用")}>
      <div className="drive-sequence-heading">
        <strong>{$t("顺序调用 ·")} {steps.length} {$t("步")}</strong>
      </div>
      <small>{$t("按编号同步调用，上一项返回后再执行下一项。")}</small>
      {!readOnly && <small className="drive-sequence-hint">{$t("拖右侧圆点连线；拖 Step 标签排序。")}</small>}
      {steps.length > 0 && <ol>
        {steps.map((step, index) => (
          <li key={step.id} title={step.label}
            onKeyDown={(event) => {
              if (readOnly || event.target !== event.currentTarget) return;
              const offset = event.key === 'ArrowUp' ? -1 : event.key === 'ArrowDown' ? 1 : 0;
              if (offset && steps[index + offset]) {
                event.preventDefault();
                event.stopPropagation();
                move(step.id, steps[index + offset].id);
              }
            }}
            tabIndex={readOnly ? undefined : 0}
            onDragOver={(event) => {
              if (!dragged || readOnly) return;
              event.preventDefault();
              event.stopPropagation();
            }}
            onDrop={(event) => {
              if (!dragged || readOnly) return;
              event.preventDefault();
              event.stopPropagation();
              move(dragged, step.id);
              setDragged(null);
            }}>
            {!readOnly && <button type="button" className="nodrag nopan" aria-label={$t("移除 {0}", [step.label])}
              onClick={() => remove(step.id)}>×</button>}
            <span className="drive-step-tag nodrag nopan" aria-label={`${driveStepLabel(index + 1)}${$t('：')}${step.label}`}
              draggable={!readOnly}
              onDragStart={(event) => {
                event.dataTransfer.setData('text/plain', step.id);
                event.dataTransfer.effectAllowed = 'move';
                setDragged(step.id);
              }}
              onDragEnd={() => setDragged(null)}>
              {driveStepLabel(index + 1)}
            </span>
            <span className="drive-sequence-destination">{step.label}</span>
            <Handle type="source" position={Position.Right} id={step.id}
              className="drive-step-handle" isConnectable={!readOnly}
              title={$t("拖到另一节点的处理入口以改接")} />
          </li>
        ))}
      </ol>}
      {!readOnly && <div className="drive-sequence-add">
        <select className="nodrag nopan" aria-label={$t("调用目标")} value={targets.some((item) => item.endpoint === target) ? target : ''}
          onChange={(event) => setTarget(event.target.value)}>
          <option value="">{targets.length ? $t('选择处理入口') : $t('没有可添加的处理入口')}</option>
          {targets.map((item) => <option key={item.endpoint} value={item.endpoint}>{item.label}</option>)}
        </select>
        <button type="button" className="nodrag nopan" disabled={!targets.some((item) => item.endpoint === target)}
          onClick={() => { add(target); setTarget(''); }}>{$t("添加")}</button>
        <Handle type="source" position={Position.Right} id={ADD_DRIVE_STEP}
          className="drive-step-handle" title={$t("拖到处理入口以新增 Step")} />
      </div>}
    </section>
  );
}
