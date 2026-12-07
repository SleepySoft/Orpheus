import React from 'react';

export default function SignalLabelPanel({ edge, editable, showWire, onJump, onChange, onToggleWire }) {
  const label = edge.data?.signalLabel || '';
  const submit = (event) => {
    event.preventDefault();
    const input = event.currentTarget.elements.namedItem('signal-name');
    const name = input.value.trim();
    if (!name) {
      input.setCustomValidity('请输入标签名称');
      input.reportValidity();
      return;
    }
    onChange(name);
  };
  return (
    <section className="signal-inspector" aria-label="连线标签">
      <header className="signal-inspector-header">
        <h4>连线标签</h4>
        <span className="signal-inspector-mode">{label ? '标签对' : '实线'}{!editable && ' · 只读'}</span>
      </header>
      <div className="signal-inspector-route">
        {[
          ['out', '来源', edge.source, edge.sourceHandle],
          ['in', '去向', edge.target, edge.targetHandle],
        ].map(([side, text, node, port]) => (
          <button key={side} type="button" className={`signal-inspector-end signal-${side}`}
            aria-label={`跳到${text}`} title={`${node}:${port}`} onClick={() => onJump(node)}>
            <span className="signal-tag-direction">{side === 'out' ? '出' : '入'}</span>
            <code>{node}:{port}</code>
            <span aria-hidden="true">↗</span>
          </button>
        ))}
      </div>
      {editable ? (
        <form key={label} className="signal-inspector-form" onSubmit={submit}>
          <label>
            标签名称
            <input name="signal-name" defaultValue={label || edge.sourceHandle} required maxLength={80}
              onChange={(event) => event.currentTarget.setCustomValidity('')} />
          </label>
          <button type="submit" className="signal-inspector-primary">{label ? '修改标签' : '转为标签'}</button>
        </form>
      ) : label && <div className="signal-inspector-label">{label}</div>}
      {label && (
        <div className="signal-inspector-actions">
          <button type="button" aria-pressed={showWire} onClick={onToggleWire}>
            {showWire ? '隐藏临时连线' : '临时显示连线'}
          </button>
          {editable && <button type="button" onClick={() => onChange('')}>恢复实线</button>}
        </div>
      )}
    </section>
  );
}
