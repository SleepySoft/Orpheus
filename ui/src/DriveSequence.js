import React, { useState } from 'react';

export default function DriveSequence({ sequence, readOnly }) {
  const { steps, expanded, toggle, targets, add, move, remove } = sequence;
  const [target, setTarget] = useState('');
  const [dragged, setDragged] = useState(null);
  return (
    <section className="drive-sequence nodrag nopan nowheel" aria-label="顺序调用">
      <div className="drive-sequence-heading">
        <strong>顺序调用 · {steps.length} 步</strong>
        {steps.length > 0 && <button type="button" aria-pressed={expanded} onClick={toggle}>
          {expanded ? '收起驱动线' : '展开驱动线'}
        </button>}
      </div>
      <small>按编号同步调用，上一项返回后再执行下一项。</small>
      {steps.length > 0 && <ol>
        {steps.map((step, index) => (
          <li key={step.id} draggable={!readOnly}
            onDragStart={(event) => {
              event.dataTransfer.setData('text/plain', step.id);
              event.dataTransfer.effectAllowed = 'move';
              setDragged(step.id);
            }}
            onDragEnd={() => setDragged(null)}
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
            <span className="drive-sequence-index">{index + 1}</span>
            <span className="drive-sequence-target" title={step.endpoint}>{step.label}</span>
            {!readOnly && <div className="drive-sequence-buttons">
              <button type="button" aria-label={`上移 ${step.label}`} disabled={index === 0}
                onClick={() => move(step.id, steps[index - 1].id)}>↑</button>
              <button type="button" aria-label={`下移 ${step.label}`} disabled={index === steps.length - 1}
                onClick={() => move(step.id, steps[index + 1].id)}>↓</button>
              <button type="button" aria-label={`移除 ${step.label}`}
                onClick={() => remove(step.id)}>×</button>
            </div>}
          </li>
        ))}
      </ol>}
      {!readOnly && <div className="drive-sequence-add">
        <select aria-label="调用目标" value={targets.some((item) => item.endpoint === target) ? target : ''}
          onChange={(event) => setTarget(event.target.value)}>
          <option value="">{targets.length ? '选择处理入口' : '没有可添加的处理入口'}</option>
          {targets.map((item) => <option key={item.endpoint} value={item.endpoint}>{item.label}</option>)}
        </select>
        <button type="button" disabled={!targets.some((item) => item.endpoint === target)}
          onClick={() => { add(target); setTarget(''); }}>添加</button>
      </div>}
    </section>
  );
}
