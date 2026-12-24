import React, { useEffect, useMemo, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import Prism from 'prismjs';
import 'prismjs/components/prism-c';
import 'prismjs/components/prism-cpp';
import 'prismjs/components/prism-yaml';
import 'prismjs/components/prism-json';
import 'prismjs/components/prism-python';
import 'prismjs/components/prism-cmake';
import 'prismjs/components/prism-markdown';
import * as api from './api';
import './ComponentResources.css';
import ComponentLifecycle from './ComponentLifecycle';
import { nodeIdentity } from './identityUtils';
import { t as $t, useLocale } from './i18n';

const GROUPS = ['源码', '声明', '说明', '生成代码', '构建', '实例'];

// 一次解析整个文件，保持跨行注释的语法状态；由 React 转义所有代码文本。
export function codeLines(content, language) {
  const lines = [[]];
  const walk = (value, classes = '') => {
    if (Array.isArray(value)) return value.forEach((part) => walk(part, classes));
    if (typeof value !== 'string') return walk(value.content, `${classes} token ${value.type}`);
    value.split('\n').forEach((part, index) => {
      if (index) lines.push([]);
      if (part) lines[lines.length - 1].push({ text: part, classes });
    });
  };
  const text = content.replace(/\r\n?/g, '\n');
  walk(Prism.languages[language] ? Prism.tokenize(text, Prism.languages[language]) : text);
  return lines;
}

export default function ComponentResources({ componentId, project, component, inlineDeclaration,
  instance, onClose, readOnly = false, onComponentGenerated }) {
  const locale = useLocale();
  const [catalog, setCatalog] = useState(null);
  const [selected, setSelected] = useState(null);
  const [file, setFile] = useState(null);
  const [error, setError] = useState('');
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState('');
  const [matchIndex, setMatchIndex] = useState(0);
  const [wrap, setWrap] = useState(false);
  const [fontSize, setFontSize] = useState(13);
  const [preview, setPreview] = useState(true);
  const [copied, setCopied] = useState('');
  const [resourceRevision, setResourceRevision] = useState(0);
  const dialog = useRef(null);
  const search = useRef(null);
  const lineRefs = useRef([]);
  const resourceContext = useRef('');
  const close = useRef(onClose);
  close.current = onClose;
  const virtual = useMemo(() => {
    const result = {};
    if (inlineDeclaration) result['画布声明.json'] = JSON.stringify(inlineDeclaration, null, 2);
    if (instance) result['实例参数.json'] = JSON.stringify(instance, null, 2);
    return result;
  }, [inlineDeclaration, instance]);

  useEffect(() => {
    const previous = document.activeElement;
    dialog.current?.focus();
    const onKey = (event) => {
      if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close.current(); }
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'f') {
        event.preventDefault(); event.stopPropagation(); search.current?.focus();
      }
      if (event.key === 'Tab') {
        const items = [...dialog.current.querySelectorAll('button:not(:disabled), input, [tabindex="0"]')];
        const first = items[0]; const last = items[items.length - 1];
        if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog.current)) {
          event.preventDefault(); last?.focus();
        } else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
      }
    };
    document.addEventListener('keydown', onKey, true);
    return () => { document.removeEventListener('keydown', onKey, true); previous?.focus?.(); };
  }, []);

  useEffect(() => {
    let active = true;
    const key = JSON.stringify([componentId, project]);
    if (resourceContext.current !== key) { setCatalog(null); setSelected(null); setFile(null); }
    resourceContext.current = key; setError('');
    api.getComponentResources(componentId.replace(/^sub:/, ''), project).then((data) => {
      if (!active) return;
      const instanceFiles = instance ? [{ path: '实例参数.json', group: '实例', language: 'json', readable: true, virtual: true }] : [];
      setCatalog({ ...data, files: [...data.files, ...instanceFiles] });
      const preferred = data.files.find((item) => item.path === 'user/algorithm.c')
        || data.files.find((item) => item.group === '源码')
        || data.files.find((item) => item.path === 'component.yaml')
        || data.files.find((item) => item.group === '声明') || data.files[0];
      setSelected((previous) => [...data.files, ...instanceFiles].find((item) => item.path === previous?.path && !!item.virtual === !!previous?.virtual) || preferred || null);
    }).catch((failure) => {
      if (!active) return;
      if (failure?.response?.status === 404 && inlineDeclaration) {
        const files = Object.keys(virtual).map((path) => ({ path, language: 'json', readable: true, virtual: true,
          group: path === '实例参数.json' ? '实例' : '声明' }));
        setCatalog({ name: component?.name || componentId, origin: '当前画布 · 内嵌声明', files });
        setSelected(files[0]);
      } else setError(api.errorDetail(failure));
    });
    return () => { active = false; };
  }, [componentId, project, component?.name, inlineDeclaration, instance, virtual, resourceRevision, locale]);

  useEffect(() => {
    if (!selected) return undefined;
    let active = true;
    setFile(null); setError(''); setCopied(''); setQuery('');
    if (selected.virtual && Object.prototype.hasOwnProperty.call(virtual, selected.path)) {
      setFile({ ...selected, content: virtual[selected.path] });
    } else {
      api.getComponentResources(componentId.replace(/^sub:/, ''), project, selected.path)
        .then((data) => { if (active) setFile(data); })
        .catch((failure) => { if (active) setError(api.errorDetail(failure)); });
    }
    return () => { active = false; };
  }, [selected, componentId, project, virtual]);

  const lines = useMemo(() => codeLines(file?.content || '', file?.language), [file]);
  const matches = useMemo(() => query ? lines.flatMap((segments, index) =>
    segments.map((part) => part.text).join('').toLowerCase().includes(query.toLowerCase()) ? [index] : []) : [], [lines, query]);
  const matchedLines = useMemo(() => new Set(matches), [matches]);
  useEffect(() => setMatchIndex(0), [query, selected]);
  useEffect(() => {
    if (query && matches.length) lineRefs.current[matches[matchIndex % matches.length]]?.scrollIntoView?.({ block: 'center' });
  }, [query, matches, matchIndex, preview]);
  const markdown = file?.language === 'markdown' && preview && !query;
  const chooseGroup = (group) => {
    const candidates = (catalog?.files || []).filter((item) => item.group === group);
    const base = group === '声明' ? 'component.yaml' : group === '说明' ? 'README.md' : null;
    const next = (base && candidates.find((item) => item.path === base)) || candidates[0];
    if (next) { setFilter(''); setSelected(next); }
  };
  const copy = async () => {
    try { await navigator.clipboard.writeText(file.content); setCopied($t('已复制')); }
    catch (_) { setCopied($t('复制失败，请选择文本复制')); }
  };

  const resourceName = catalog?.name || component?.name || componentId;
  const resourceTitle = instance ? $t("工程用途：{0}", [nodeIdentity({ id: instance.id, data: instance }).purpose]) : $t("组件名称：{0}", [resourceName]);
  const resourceDetails = instance
    ? $t("组件名称：{0} · 实例 ID：{1} · 组件 ID：{2}", [resourceName, instance.id, componentId.replace(/^sub:/, '')])
    : $t("组件 ID：{0}", [componentId.replace(/^sub:/, '')]);
  return <div className="modal-backdrop resources-backdrop" onMouseDown={(event) => {
    if (event.target === event.currentTarget) onClose();
  }}>
    <section ref={dialog} className="component-resources" role="dialog" aria-modal="true"
      aria-label={$t("组件资源浏览器")} tabIndex={-1} onKeyDown={(event) => event.stopPropagation()}>
      <header className="resources-heading">
        <div><span className="resources-eyebrow">{readOnly ? $t('组件资源 · 只读查看') : $t('组件资源 · 浏览与构建')}</span>
          <h2 title={resourceTitle}>{resourceTitle}</h2>
          <p title={resourceDetails}>{resourceDetails}</p></div>
        <span className="resources-origin">{$t(catalog?.origin || '正在读取')}</span>
        <button onClick={onClose} aria-label={$t("关闭资源浏览器")} className="resources-close">×</button>
      </header>
      {catalog && catalog.origin !== '当前画布 · 内嵌声明' && <ComponentLifecycle componentId={componentId.replace(/^sub:/, '')}
        project={project} readOnly={readOnly} onGenerated={async () => {
          setResourceRevision((value) => value + 1);
          await onComponentGenerated?.(componentId.replace(/^sub:/, ''), project);
        }} />}
      <nav className="resources-tabs" aria-label={$t("资源类型")}>
        {GROUPS.filter((group) => catalog?.files.some((item) => item.group === group)).map((group) =>
          <button key={group} aria-pressed={selected?.group === group} onClick={() => chooseGroup(group)}>{$t(group)}</button>)}
      </nav>
      <div className="resources-body">
        <aside className="resources-sidebar" aria-label={$t("组件文件")}>
          <input aria-label={$t("筛选文件")} placeholder={$t("筛选文件…")} value={filter} onChange={(event) => setFilter(event.target.value)} />
          {!catalog && !error && <p role="status">{$t("正在读取资源目录…")}</p>}
          {catalog && !catalog.files.some((item) => item.group === '源码') && <p>{$t("此组件未附带手写源码，可阅读声明和说明。")}</p>}
          {catalog?.files.length === 0 && <p>{$t("该组件没有可浏览的文本资源。")}</p>}
          {GROUPS.map((group) => {
            const files = catalog?.files.filter((item) => item.group === group && item.path.toLowerCase().includes(filter.toLowerCase())) || [];
            return files.length > 0 && <div className="resource-group" key={group}>
              <h3>{$t(group)}<span>{files.length}</span></h3>
              {files.map((item) => <button key={item.path} title={item.path}
                aria-current={selected?.path === item.path ? 'true' : undefined}
                onClick={() => setSelected(item)}>
                <span className="resource-file-icon">{item.language === 'markdown' ? $t('文') : item.language === 'yaml' ? 'Y' : '‹/›'}</span>
                <span>{item.group === '生成代码' ? item.path.replace(/^generated\//, '') : item.path}</span>
              </button>)}
            </div>;
          })}
          {catalog && filter && !catalog.files.some((item) => item.path.toLowerCase().includes(filter.toLowerCase())) && <p>{$t("没有匹配的文件。")}</p>}
        </aside>
        <main className="resources-main">
          <div className="resource-toolbar">
            <strong title={selected?.path}>{selected?.path || $t('选择资源')}</strong>
            {file?.language === 'markdown' && <button onClick={() => setPreview(!preview)}>{preview ? $t('原文') : $t('预览')}</button>}
            <button aria-label={$t("缩小字号")} disabled={fontSize <= 11} onClick={() => setFontSize(fontSize - 1)}>A−</button>
            <button aria-label={$t("放大字号")} disabled={fontSize >= 20} onClick={() => setFontSize(fontSize + 1)}>A+</button>
            <label><input type="checkbox" checked={wrap} onChange={(event) => setWrap(event.target.checked)} />{$t("自动换行")}</label>
            <button disabled={!selected} onClick={() => setResourceRevision((value) => value + 1)}>{$t("刷新文件")}</button>
            <button disabled={!file} onClick={copy}>{copied || $t('复制')}</button>
          </div>
          <div className="resource-search">
            <input ref={search} aria-label={$t("查找文件内容")} placeholder={$t("查找文件内容  Ctrl+F")} value={query} onChange={(event) => setQuery(event.target.value)} />
            <span>{query ? $t("{0} / {1} 匹配行", [matches.length ? matchIndex % matches.length + 1 : 0, matches.length]) : 'UTF-8'}</span>
            <button aria-label={$t("上一个匹配")} disabled={!matches.length} onClick={() => setMatchIndex((matchIndex + matches.length - 1) % matches.length)}>↑</button>
            <button aria-label={$t("下一个匹配")} disabled={!matches.length} onClick={() => setMatchIndex((matchIndex + 1) % matches.length)}>↓</button>
          </div>
          {error && <div className="resource-message resource-error" role="alert">{error}</div>}
          {!file && !error && <div className="resource-message" role="status">{selected ? $t('正在读取文件…') : $t('选择左侧文件开始阅读')}</div>}
          {file && (markdown ? <article className="readme-content resource-markdown">
            <ReactMarkdown remarkPlugins={[remarkGfm]} components={{ a: ({ href, children }) => {
              if (/^(https?:|mailto:)/i.test(href || '')) return <a href={href} target="_blank" rel="noreferrer">{children}</a>;
              const parts = selected.path.split('/').slice(0, -1);
              (href || '').split('#')[0].split('/').forEach((part) => {
                if (part === '..') parts.pop(); else if (part && part !== '.') parts.push(part);
              });
              const entry = catalog.files.find((item) => item.path === parts.join('/'));
              return entry ? <a href={href} onClick={(event) => { event.preventDefault(); setSelected(entry); }}>{children}</a>
                : <span title={$t("链接目标不在此组件资源中")}>{children}</span>;
            } }}>{file.content}</ReactMarkdown>
          </article> : <div className={`resource-code ${wrap ? 'wrap' : ''}`} tabIndex={0} aria-label={$t("文件代码")} style={{ fontSize }}>
            {lines.map((segments, index) => <div key={index} ref={(element) => { lineRefs.current[index] = element; }}
              className={`resource-code-line ${matchedLines.has(index) ? 'matched' : ''} ${query && matches[matchIndex % matches.length] === index ? 'current' : ''}`}>
              <span className="resource-line-number" aria-hidden="true">{index + 1}</span>
              <code>{segments.length ? segments.map((segment, part) => <span className={segment.classes} key={part}>{segment.text}</span>) : '\n'}</code>
            </div>)}
          </div>)}
          <footer className="resource-status"><span>{file?.language?.toUpperCase() || $t('资源')} · {file ? $t("{0} 行", [lines.length]) : '—'}</span>
            <span>{selected?.group === '生成代码' ? $t('由声明生成 · 算法实现请查看源码') : selected?.group === '实例' ? $t('当前画布实例参数 · 不改变组件默认值')
              : readOnly ? $t('只读浏览 · 不修改组件或工程') : $t('阅读区只读 · 生成与构建请使用上方操作')}</span></footer>
        </main>
      </div>
    </section>
  </div>;
}
