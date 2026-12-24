import React, { useState } from 'react';
import { t as $t } from './i18n';

export const MACRO_NAME = /^[A-Za-z_][A-Za-z0-9_]*$/;
export function macroActive(condition, definitions) {
  if (!condition) return true;
  return condition.startsWith('!') ? !definitions.has(condition.slice(1)) : definitions.has(condition);
}
export function activeDefinitions(doc) {
  return new Set(doc?.compile_configs?.[doc?.active_compile_config]?.defines || []);
}
export function mutuallyExclusive(a, b) {
  return !!a && !!b && (a === '!' + b || b === '!' + a);
}
export function exclusiveCandidates(a, b, configs = {}) {
  if (mutuallyExclusive(a,b)) return true;
  const values=Object.values(configs);
  return !!a && !!b && values.length > 0 && values.every(c=>{
    const definitions=new Set(c.defines || []);
    return !(macroActive(a,definitions) && macroActive(b,definitions));
  });
}
export function visibleForMacro(condition, mode, doc) {
  if (mode === 'all' || !Object.keys(doc?.compile_configs || {}).length) return true;
  if (mode.startsWith('macro:') && !Object.hasOwn(doc?.compile_macros || {}, mode.slice(6))) return true;
  if (mode === 'effective') return macroActive(condition, activeDefinitions(doc));
  if (mode === 'always') return !condition;
  return (condition || '').replace(/^!/, '') === mode.slice(6);
}
export default function CompileMacroControls({ doc, disabled, selectedCount, selectedCondition,
  onAssign, onConfigure, viewMode, setViewMode, definitionReadOnly, usedMacros = [] }) {
  const names = Object.keys(doc?.compile_macros || {});
  const configs = Object.keys(doc?.compile_configs || {});
  const [editing, setEditing] = useState(false);
  const [macroText, setMacroText] = useState('');
  const [configText, setConfigText] = useState('');
  const [error, setError] = useState('');
  const begin = () => {
    setMacroText(names.join(', '));
    setConfigText(configs.map(n => n + ': ' + (doc.compile_configs[n].defines || []).join(', ')).join('\n') || 'default: ');
    setError(''); setEditing(true);
  };
  const save = () => {
    const macros = macroText.split(/[\s,]+/).filter(Boolean);
    if (new Set(macros).size !== macros.length || macros.some(n => !MACRO_NAME.test(n))) {
      setError($t('宏名非法或重复')); return;
    }
    const next = Object.create(null);
    for (const line of configText.split('\n').filter(l => l.trim())) {
      const m = line.match(/^\s*([^:]+):\s*(.*)$/);
      if (!m || !m[1].trim() || Object.prototype.hasOwnProperty.call(next, m[1].trim())) {
        setError($t('配置格式应为唯一配置名: 宏, 宏')); return;
      }
      const defs = m[2].split(/[\s,]+/).filter(Boolean);
      if (new Set(defs).size !== defs.length || defs.some(n => !macros.includes(n))) {
        setError($t('配置中宏未定义或重复')); return;
      }
      next[m[1].trim()] = { defines: defs };
    }
    if (!Object.keys(next).length) { setError($t('至少需要一个编译配置')); return; }
    const removed = names.filter(n => !macros.includes(n) && usedMacros.includes(n));
    if (removed.length) {
      setError($t('请先删除节点对该宏的引用: {0}', [removed.join(', ')]));
      // Registration removal is deliberately conservative until all imported graphs can be checked by this UI.
      return;
    }
    onConfigure({ compile_macros: Object.fromEntries(macros.map(n => [n, doc?.compile_macros?.[n] || {}])),
      compile_configs: next,
      active_compile_config: Object.prototype.hasOwnProperty.call(next, doc?.active_compile_config) ? doc.active_compile_config : Object.keys(next)[0] });
    setEditing(false);
  };
  return <section className="compile-macro-controls" aria-label={$t('编译宏')}
    style={{display:'flex', alignItems:'center', gap:8, padding:'4px 8px', flexWrap:'wrap', borderBottom:'1px solid var(--border, #ccc)'}}>
    <button onClick={begin} disabled={disabled}>{$t('编译宏配置')}</button>
    {!!configs.length && <>
      <label>{$t('编译配置')} <select aria-label={$t('编译配置')} disabled={disabled}
        value={doc.active_compile_config} onChange={e => onConfigure({active_compile_config: e.target.value})}>
        {configs.map(n => <option key={n}>{n}</option>)}
      </select></label>
      <small>{[...activeDefinitions(doc)].join(', ') || '∅'}</small>
      <label>{$t('显示')} <select aria-label={$t('宏显示过滤')} value={viewMode} onChange={e=>setViewMode(e.target.value)}>
        <option value="all">{$t('全量')}</option><option value="effective">{$t('当前有效')}</option>
        <option value="always">{$t('始终参与')}</option>
        {names.map(n => <option key={n} value={'macro:'+n}>{n} / !{n}</option>)}
      </select></label>
      {selectedCount > 0 && <label>{$t('编译宏')} ({selectedCount}) <select aria-label={$t('节点编译宏')}
        value={selectedCondition ?? '__mixed'} disabled={disabled || definitionReadOnly}
        onChange={e=>onAssign(e.target.value)}>
        {selectedCondition == null && <option value="__mixed" disabled>{$t('多个条件')}</option>}
        <option value="">{$t('始终参与')}</option>
        {names.flatMap(n => [<option key={n} value={n}>{n}</option>, <option key={'!'+n} value={'!'+n}>!{n}</option>])}
        {selectedCondition && selectedCondition !== '__mixed' && !names.includes(selectedCondition.replace(/^!/,'')) &&
          <option disabled value={selectedCondition}>{selectedCondition} ({$t('未定义')})</option>}
      </select></label>}
    </>}
    {editing && <div role="dialog" aria-label={$t('编译宏配置')} style={{padding:10, border:'1px solid #999',display:'grid',gap:6}}>
      <label>{$t('注册宏（逗号分隔）')} <input aria-label={$t('注册宏')} value={macroText} onChange={e=>setMacroText(e.target.value)}/></label>
      <label>{$t('命名配置（每行 配置名: 宏, 宏）')} <textarea aria-label={$t('命名配置')} rows={4} value={configText} onChange={e=>setConfigText(e.target.value)}/></label>
      {error && <small role="alert">{error}</small>}
      <div><button type="button" disabled={disabled} onClick={save}>{$t('保存配置')}</button> <button type="button" onClick={()=>setEditing(false)}>{$t('取消')}</button></div>
    </div>}
  </section>;
}
