import React, { useCallback, useEffect, useRef, useState } from 'react';
import * as api from './api';

/** 每次操作带上用户看到的内容指纹；检测到外部修改时只刷新，不自动重试写操作。 */
export default function ComponentLifecycle({ componentId, project, readOnly, onGenerated }) {
  const [status, setStatus] = useState(null);
  const [busy, setBusy] = useState('');
  const [message, setMessage] = useState('');
  const sequence = useRef(0);
  const mounted = useRef(false);
  const busyRef = useRef(false);
  const refresh = useCallback(async () => {
    if (busyRef.current) return;
    const ticket = ++sequence.current;
    try {
      const next = await api.getComponentLifecycle(componentId, project);
      if (mounted.current && ticket === sequence.current) setStatus(next);
    } catch (error) {
      if (mounted.current && ticket === sequence.current) {
        setStatus(null); setMessage(`检查失败：${api.errorDetail(error)}`);
      }
    }
  }, [componentId, project]);
  useEffect(() => {
    mounted.current = true;
    setStatus(null); setMessage(''); refresh();
    const check = () => { if (document.visibilityState !== 'hidden') refresh(); };
    const timer = setInterval(check, 5000);
    window.addEventListener('focus', check);
    return () => { mounted.current = false; ++sequence.current; clearInterval(timer); window.removeEventListener('focus', check); };
  }, [refresh]);

  const perform = async (operation) => {
    if (!status || readOnly || busyRef.current) return;
    busyRef.current = true; ++sequence.current; setBusy(operation); setMessage('');
    try {
      const result = await api.runComponentAction(componentId, project, operation, status.hash);
      if (!mounted.current) return;
      setStatus(result.status);
      setMessage({ validate: '声明校验通过', generate: '组件代码已生成，手写算法保留；下一步可构建组件。', build: '组件构建完成，产物已与当前内容哈希绑定。' }[operation]);
      if (operation === 'generate') {
        setBusy('refresh');
        try { await onGenerated?.(); }
        catch (error) { if (mounted.current) setMessage(`代码已生成；界面刷新失败，请刷新页面：${api.errorDetail(error)}`); }
      }
    } catch (error) {
      if (mounted.current) setMessage(`操作未完成：${api.errorDetail(error)}`);
    } finally {
      busyRef.current = false;
      if (mounted.current) { setBusy(''); refresh(); }
    }
  };
  return <section className="resource-lifecycle" aria-label="组件生成与构建">
    <div className="lifecycle-states">
      <span className={status?.generation.current ? 'current' : 'outdated'} title={status?.generation.message}>
        生成：{status ? !status.generation.supported ? '无需生成' : status.generation.current ? '最新' : '待生成' : '检查中'}</span>
      <span className={status?.build.current ? 'current' : 'outdated'} title={status?.build.message}>
        构建：{status ? !status.build.supported ? '无需构建' : status.build.current ? '最新' : '待构建' : '检查中'}</span>
      {status && <code title={`SHA-256 内容指纹：${status.hash}`}>SHA-256 {status.hash.slice(0, 12)}</code>}
    </div>
    <div className="lifecycle-actions">
      <button onClick={refresh} disabled={!!busy}>刷新状态</button>
      <button onClick={() => perform('validate')} disabled={!!busy || readOnly || !status}>校验声明</button>
      <button onClick={() => perform('generate')} disabled={!!busy || readOnly || !status?.can_generate}
        title="从磁盘声明生成 ABI 壳和构建配置，保留已有 user 算法">生成组件代码</button>
      <button onClick={() => perform('build')} disabled={!!busy || readOnly || !status?.can_build}
        title={status?.build.message}>构建组件</button>
    </div>
    {busy && <p role="status">{busy === 'build' ? '正在构建组件，请稍候…' : busy === 'generate' ? '正在生成组件代码…' : busy === 'refresh' ? '代码已生成，正在刷新组件信息…' : '正在校验声明…'}</p>}
    {status && !status.validation.ok && <p className="lifecycle-diagnostic">{status.validation.message}</p>}
    {status?.validation.ok && status.generation.supported && !status.generation.current && <p className="lifecycle-diagnostic">{status.generation.message}</p>}
    {status?.can_build && !status.build.current && <p className="lifecycle-diagnostic">{status.build.message}</p>}
    {message && <pre role="status">{message}</pre>}
    {readOnly && <small>只读：可查看状态，接管编辑后才能生成或构建。</small>}
  </section>;
}
