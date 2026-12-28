import React, { useState } from 'react';
import { collectViewTodos, newTodo, PLACEHOLDER_ID, placeholderPorts, DEFAULT_INTERFACE } from './placeholder';
import { t as $t } from './i18n';

export const TODO_STATUS = { pending: '待处理', in_progress: '进行中', blocked: '阻塞', done: '已完成' };
export const TODO_FIELDS = {
  title: '任务', source_ref: '源码索引（相对路径、符号或索引 ID）', source_hash: '源版本 / SHA-256',
  intent: '意图 / 预期行为', next_step: '下一步（从哪里继续、做什么）',
  acceptance: '验收条件 / 测试证据', blocker: '阻塞原因与解阻条件',
};

export function NodeTodos({ todos = [], onChange, isPlaceholder, readOnly }) {
  return (
    <details className="node-notes-section">
      <summary>TODO{$t("（{0} 未完成）", [todos.filter((todo) => todo.status !== 'done').length])}</summary>
      {isPlaceholder && <p className="muted">{$t("仅为可运行骨架，不代表算法实现。请填写源码索引、下一步和验收条件。")}</p>}
      {readOnly && <p className="muted">{$t("公共子图定义只读；请在工程实例记录 TODO，或复制为工程私有定义后编辑。")}</p>}
      {todos.map((todo, index) => {
        const change = (key, value) => onChange(todos.map((item, i) => i === index ? { ...item, [key]: value } : item));
        return (
          <fieldset key={todo.id} className="todo-item" disabled={readOnly}>
            <legend>{todo.id}</legend>
            <label>{$t("状态")}
              <select value={todo.status} onChange={(event) => change('status', event.target.value)}>
                {Object.entries(TODO_STATUS).map(([value, name]) => <option key={value} value={value}>{$t(name)}</option>)}
              </select>
            </label>
            {Object.entries(TODO_FIELDS).map(([key, name]) => (
              <label key={key}>{$t(name)}
                <textarea rows={key === 'title' ? 1 : 2} value={todo[key] || ''}
                  onChange={(event) => change(key, event.target.value)} />
              </label>
            ))}
            <button onClick={() => onChange(todos.filter((_, i) => i !== index))}>{$t("删除此 TODO")}</button>
          </fieldset>
        );
      })}
      <button disabled={readOnly} onClick={() => onChange([...todos, newTodo(todos)])}>{$t("＋ 添加 TODO")}</button>
    </details>
  );
}

export function PlaceholderPortsWidget({ schema, value, onChange, disabled }) {
  const [errorText, setErrorText] = useState('');
  let ports;
  try {
    ports = placeholderPorts(value ?? DEFAULT_INTERFACE);
  } catch (error) {
    return <p role="alert">{error.message}{$t("；请在工程 YAML 中修正接口。")}</p>;
  }
  const save = (next) => onChange(schema.id, JSON.stringify(next.map(({ id, direction, channels }) => ({ id, direction, channels }))));
  const add = (direction) => {
    let index = 0;
    const prefix = direction === 'input' ? 'in' : 'out';
    while (ports.some((port) => port.id === `${prefix}${index}`)) index += 1;
    save([...ports, { id: `${prefix}${index}`, direction, channels: 2 }]);
  };
  return (
    <div className="placeholder-ports">
      <p className="muted">{$t("同 Task、f32 音频；各端口独立通道数。修改接口后请同步检查输出路由。")}</p>
      {ports.map((port, index) => (
        <div key={index} className="placeholder-port-row">
          <span>{port.direction === 'input' ? $t('输入') : $t('输出')}</span>
          <input aria-label={$t("端口 {0} 名称", [index])} value={port.id} disabled={disabled}
            onChange={(event) => {
              const id = event.target.value;
              if (/^[A-Za-z_][A-Za-z0-9_]*$/.test(id) && !ports.some((p, i) => i !== index && p.id === id)) {
                setErrorText('');
                save(ports.map((p, i) => i === index ? { ...p, id } : p));
              } else {
                setErrorText($t('端口名须唯一，以字母/下划线开头，后接字母、数字或下划线'));
              }
            }} />
          <input aria-label={$t("端口 {0} 通道数", [index])} type="number" min={1} max={64} value={port.channels} disabled={disabled}
            onChange={(event) => {
              const channels = Number(event.target.value);
              if (Number.isInteger(channels) && channels >= 1 && channels <= 64) {
                setErrorText('');
                save(ports.map((p, i) => i === index ? { ...p, channels } : p));
              } else {
                setErrorText($t('通道数必须是 1 至 64 的整数'));
              }
            }} />
          <button disabled={disabled || ports.length === 1} onClick={() => save(ports.filter((_, i) => i !== index))}>×</button>
        </div>
      ))}
      {errorText && <p role="alert">{errorText}</p>}
      <button disabled={disabled || ports.filter((p) => p.direction === 'input').length >= 32} onClick={() => add('input')}>{$t("＋ 输入")}</button>
      <button disabled={disabled || ports.filter((p) => p.direction === 'output').length >= 32} onClick={() => add('output')}>{$t("＋ 输出")}</button>
    </div>
  );
}

export default function TodoPanel({ views, onLocate, onRead }) {
  const [includeDone, setIncludeDone] = useState(false);
  const [includeUnused, setIncludeUnused] = useState(false);
  const [query, setQuery] = useState('');
  const allItems = collectViewTodos(views, includeDone);
  const scoped = includeUnused ? allItems : collectViewTodos(views, includeDone, false);
  const unusedCount = allItems.length - scoped.length;
  const search = query.trim().toLowerCase();
  const items = scoped.filter(todo => !search || [todo.title, todo.location, todo.component, todo.source_ref,
    todo.next_step, todo.blocker, todo.status, TODO_STATUS[todo.status], $t(TODO_STATUS[todo.status] || "")]
    .some(field => String(field || "").toLowerCase().includes(search)));
  return (
    <div className="sidebar todo-panel" role="region" aria-label={$t("工程 TODO")}>
      <div className="todo-panel-header">
        <header className="side-summary" title={$t("共享定义只列一次，包含尚未保存的编辑")}>
          <strong>{$t("工程 TODO")}</strong><small>{$t("{0} 阻塞", [scoped.filter(t => t.status === "blocked").length])}</small>
        </header>
        <input className="side-query" type="search" placeholder={$t("搜索待办、状态或位置")} aria-label={$t("搜索待办")}
          value={query} onChange={e => setQuery(e.target.value)} />
        <div className="todo-filters">
        <label><input type="checkbox" checked={includeDone} onChange={(event) => setIncludeDone(event.target.checked)} /> {$t("显示已完成")}</label>
        <label><input type="checkbox" checked={includeUnused} onChange={(event) => setIncludeUnused(event.target.checked)} /> {$t("包含未使用子图")}</label>
        </div>
        <p>{$t("未完成")} {items.filter((todo) => todo.status !== 'done').length} {$t("/ 当前显示")} {items.length}</p>
        {!includeUnused && unusedCount > 0 && <p className="muted">{$t("另有")} {unusedCount} {$t("条未使用子图记录未显示。")}</p>}
      </div>
      <div className="todo-panel-list">
        {items.map((todo) => (
          <div key={todo.location} className="todo-item" data-status={todo.status}>
            <strong><span>{$t(TODO_STATUS[todo.status])}</span>{todo.title}</strong>
            <div className="todo-actions">
            <button title={todo.location} onClick={() => onLocate(todo.view, todo.node)}>{todo.location}</button>
            {onRead && <button type="button" onClick={(event) => onRead(todo.view, todo.node, 'todos', todo.id, event.currentTarget.ownerDocument)}>{$t("弹窗阅读")}</button>}
            </div>
            {todo.source_ref && <p>{$t("索引：")}{todo.source_ref}</p>}
            {todo.next_step && <p>{$t("下一步：")}{todo.next_step}</p>}
            {todo.blocker && <p role="alert">{$t("阻塞：")}{todo.blocker}</p>}
            {todo.synthetic && <p className="muted">{$t("自动发现的未实现项；请选择节点补充结构化 TODO。")}</p>}
          </div>
        ))}
        {!items.length && <p className="side-empty">{search ? $t('没有匹配的待办') : $t("当前范围无 TODO。")}</p>}
      </div>
    </div>
  );
}

export const isRunnablePlaceholder = (node) => node?.data.component === PLACEHOLDER_ID;
