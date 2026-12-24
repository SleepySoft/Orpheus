import React, { useEffect, useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { collectViewTodos } from './placeholder';
import { TODO_STATUS, TODO_FIELDS } from './TodoPanel';
import './NodeReader.css';
import { nodeIdentity } from './identityUtils';
import { t as $t } from './i18n';

function Markdown({ children }) {
  return <ReactMarkdown remarkPlugins={[remarkGfm]} components={{ a: ({ href, children: text }) =>
    /^(https?:|mailto:)/i.test(href || '')
      ? <a href={href} target="_blank" rel="noreferrer">{text}</a>
      : <span title={href}>{text}</span> }}>{children}</ReactMarkdown>;
}

/** 阅读当前内存中的节点笔记与完整 TODO，不触发保存或改变画布选择。 */
export default function NodeReader({ node, viewKey, note, initialTab = 'notes', todoId,
  ownerDocument = document, onClose }) {
  const [tab, setTab] = useState(initialTab);
  const [fontSize, setFontSize] = useState(16);
  const dialog = useRef(null);
  const close = useRef(onClose);
  close.current = onClose;
  const titleId = useId();
  const panelId = useId();
  const todos = collectViewTodos({ [viewKey]: { nodes: [node] } }, true);
  const identity = nodeIdentity(node);
  const remaining = todos.filter((item) => item.status !== 'done').length;

  useEffect(() => {
    const previous = ownerDocument.activeElement;
    dialog.current.focus();
    const keydown = (event) => {
      if (event.key === 'Escape') {
        event.preventDefault(); event.stopPropagation(); close.current();
      }
      if (event.key === 'Tab') {
        const items = [...dialog.current.querySelectorAll('button:not(:disabled), a[href], [tabindex="0"]')];
        const first = items[0]; const last = items[items.length - 1];
        if (event.shiftKey && (ownerDocument.activeElement === first || ownerDocument.activeElement === dialog.current)) {
          event.preventDefault(); last?.focus();
        } else if (!event.shiftKey && (ownerDocument.activeElement === last || ownerDocument.activeElement === dialog.current)) {
          event.preventDefault(); first?.focus();
        }
      }
    };
    const closeWindow = () => close.current();
    ownerDocument.addEventListener('keydown', keydown, true);
    ownerDocument.defaultView?.addEventListener('beforeunload', closeWindow);
    return () => {
      ownerDocument.removeEventListener('keydown', keydown, true);
      ownerDocument.defaultView?.removeEventListener('beforeunload', closeWindow);
      if (previous?.isConnected) previous.focus();
    };
  }, [ownerDocument]);

  useEffect(() => {
    dialog.current.querySelector('[role="tabpanel"]').scrollTop = 0;
    if (tab !== 'todos' || !todoId) return;
    [...dialog.current.querySelectorAll('[data-todo-id]')]
      .find((item) => item.dataset.todoId === todoId)?.scrollIntoView({ block: 'start' });
  }, [tab, todoId]);

  if (!node) return null;
  return createPortal(<div className="node-reader-backdrop" onMouseDown={(event) => {
    if (event.target === event.currentTarget) onClose();
  }}>
    <section className="node-reader" role="dialog" aria-modal="true" aria-labelledby={titleId}
      ref={dialog} tabIndex={-1} onKeyDown={(event) => event.stopPropagation()}>
      <header className="node-reader-header">
        <div><small>{$t("节点阅读 · 工程用途")}</small><h2 id={titleId} title={identity.purpose}>{identity.purpose}</h2>
          <code title={identity.tooltip}>{$t("组件名称：")}{identity.componentName} {$t("· 实例：")}{viewKey} / {node.id}</code></div>
        <button type="button" onClick={onClose} aria-label={$t("关闭节点阅读")}>{$t("关闭 ×")}</button>
      </header>
      <div className="node-reader-toolbar">
        <div role="tablist" aria-label={$t("节点阅读内容")}>
          {[['notes', $t('节点笔记')], ['todos', $t("TODO（{0} 未完成 / {1}）", [remaining, todos.length])]].map(([key, label], index) =>
            <button key={key} type="button" role="tab" id={`${panelId}-${key}`} aria-controls={panelId}
              aria-selected={tab === key} tabIndex={tab === key ? 0 : -1} onClick={() => setTab(key)}
              onKeyDown={(event) => {
                if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
                event.preventDefault();
                const next = event.key === 'Home' ? 0 : event.key === 'End' ? 1 : 1 - index;
                setTab(next ? 'todos' : 'notes');
                event.currentTarget.parentElement.querySelectorAll('[role="tab"]')[next].focus();
              }}>{label}</button>)}
        </div>
        <div className="node-reader-font">
          <button type="button" aria-label={$t("缩小阅读字号")} disabled={fontSize <= 13} onClick={() => setFontSize(fontSize - 1)}>A−</button>
          <button type="button" aria-label={$t("放大阅读字号")} disabled={fontSize >= 22} onClick={() => setFontSize(fontSize + 1)}>A+</button>
        </div>
      </div>
      <main className="node-reader-body" role="tabpanel" id={panelId} aria-labelledby={`${panelId}-${tab}`}
        tabIndex={0} style={{ fontSize }}>
        {tab === 'notes' ? <article className="node-reader-markdown">
          {note?.trim() ? <Markdown>{note}</Markdown> : <p className="node-reader-empty">{$t("此节点还没有笔记，可在组件属性中添加。")}</p>}
        </article> : <div className="node-reader-todos">
          {!todos.length && <p className="node-reader-empty">{$t("此节点暂无 TODO。")}</p>}
          {todos.map((todo) => <article className={`node-reader-todo ${todo.id === todoId ? 'target' : ''}`}
            key={todo.id} data-todo-id={todo.id}>
            <header><span className={`node-reader-status ${todo.status}`}>{TODO_STATUS[todo.status] || todo.status}</span><code>{todo.id}</code></header>
            <h3>{todo.title || $t('未命名任务')}</h3>
            {todo.synthetic && <p className="node-reader-empty">{$t("自动发现的未实现项；可在组件属性中补充结构化 TODO。")}</p>}
            {Object.entries(TODO_FIELDS).filter(([key]) => key !== 'title' && todo[key]).map(([key, label]) =>
              <section key={key}><h4>{label}</h4><div className="node-reader-markdown"><Markdown>{todo[key]}</Markdown></div></section>)}
          </article>)}
        </div>}
      </main>
      <footer>{$t("阅读当前页面内容，包含尚未保存的编辑 · 按 Esc 关闭")}</footer>
    </section>
  </div>, ownerDocument.body);
}
