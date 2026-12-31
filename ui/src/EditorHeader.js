import React, { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import './EditorHeader.css';
import { t as $t, useI18n } from './i18n';

const MENUS = [['project', '工程'], ['edit', '编辑'], ['view', '视图'], ['build', '构建与运行'], ['help', '帮助']];
const PROGRESS = { save: '正在保存工程…', layout: '正在重排当前画布…', compile: '正在检查图…',
  buildComponents: '正在构建所用组件…', generate: '正在生成独立 C 工程…', runGenerated: '正在生成、编译并运行独立工程…',
  refreshPorts: '正在刷新串口列表…', debugMode: '正在保存调试旁路设置…' };

function MenuPanel({ menu, anchor, close, children }) {
  const panel = useRef(null);
  const [position, setPosition] = useState({ top: 0, left: 0, visibility: 'hidden' });
  useLayoutEffect(() => {
    const place = () => {
      const rect = anchor.getBoundingClientRect();
      const width = Math.min(380, window.innerWidth - 24);
      setPosition({ width, top: rect.bottom + 7,
        left: Math.max(12, Math.min(rect.left, window.innerWidth - width - 12)) });
    };
    place();
    window.addEventListener('resize', place);
    return () => window.removeEventListener('resize', place);
  }, [anchor]);
  useEffect(() => {
    const dismiss = (event) => {
      if (!panel.current?.contains(event.target) && !anchor.contains(event.target)) close(false);
    };
    const escape = (event) => {
      if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(true); }
    };
    panel.current?.focus();
    document.addEventListener('pointerdown', dismiss);
    document.addEventListener('keydown', escape, true);
    return () => {
      document.removeEventListener('pointerdown', dismiss);
      document.removeEventListener('keydown', escape, true);
    };
  }, [anchor, close]);
  return createPortal(<section ref={panel} className="header-menu-panel" role="region" tabIndex={-1}
    id={`header-menu-${menu[0]}`} aria-label={$t("{0}菜单", [$t(menu[1])])} style={position}
    onKeyDown={(event) => {
      // 表单保留自己的方向键语义；菜单操作区支持上下键和首尾定位。
      if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)
        || event.target.matches('input, select')) return;
      event.preventDefault();
      const items = [...panel.current.querySelectorAll('button:not(:disabled), a[href], input:not(:disabled), select:not(:disabled)')];
      const index = items.indexOf(document.activeElement);
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1
        : index < 0 ? event.key === 'ArrowUp' ? items.length - 1 : 0
          : (index + (event.key === 'ArrowUp' ? -1 : 1) + items.length) % items.length;
      items[next]?.focus();
    }}>{children}</section>, document.body);
}

function Command({ label, description, reason, shortcut, onClick, danger = false }) {
  const id = useId();
  return <div className="header-command" title={reason || description}>
    <button type="button" disabled={!!reason} onClick={onClick} aria-label={label} aria-describedby={id}
      className={danger ? 'header-command-danger' : ''}>
      <span className="header-command-title">{label}{shortcut && <kbd>{shortcut}</kbd>}</span>
      <small id={id}>{reason || description}</small>
    </button>
  </div>;
}

function MenuGroup({ title, children }) {
  return <div className="header-menu-group"><h2>{title}</h2>{children}</div>;
}

/** 固定两层工具区；状态只更新预留槽位的内容，不增删常驻控件。 */
export default function EditorHeader({ activity, project, projects, examples, editing, canvas, execution, actions,
  hasLesson, status, resolving, diagnostics = [], downloadUrl }) {
  const [open, setOpen] = useState(null);
  const [pending, setPending] = useState('');
  const [failure, setFailure] = useState('');
  const { locale, setLocale, locales } = useI18n();
  const anchors = useRef({});
  const pendingRef = useRef(false);
  useEffect(() => { setOpen(null); }, [project]);
  const { canEdit, leaseStatus, leaseMessage, dirty, notesDirty, saving, autoSave, externalChange } = editing;
  const { selectedCount, nodeCount, hasAlters, ready, arranging, flowMode, driveDisplay, showControlLinks,
    componentDebugAvailable } = canvas;
  const { running, starting, recoveryUnknown, graphMismatch, faulted, buildingComponents, environmentOperation, environment, environmentConfirmed, hasRecording, target, ports, baud, pace, debugMode } = execution;
  const busy = !!pending || saving || arranging || buildingComponents || environmentOperation || starting;
  const noProject = !project ? $t('请先打开工程') : '';
  const readOnly = !canEdit ? $t('当前页面只读，请先接管编辑权') : '';
  const conflict = externalChange ? $t('磁盘文件已更新，请先重新加载并处理未保存内容') : '';
  const idleReason = noProject || readOnly || conflict || (busy ? $t('正在处理操作，请稍候') : '');
  const buildReason = idleReason || (running ? $t('请先停止当前运行会话') : '') || (recoveryUnknown ? $t('运行状态未确认，请先重新加载工程。') : '');
  const transitionReason = readOnly || (running ? $t('请先停止当前运行会话') : '') ||
    (busy ? $t('正在处理操作，请稍候') : '') || (recoveryUnknown ? $t('运行状态未确认，请先重新加载工程。') : '');
  const isSerial = target.startsWith('serial:');
  const close = React.useCallback((focus = false) => {
    setOpen((value) => { if (focus) anchors.current[value]?.focus(); return null; });
  }, []);
  const invoke = async (key, action) => {
    if (pendingRef.current) return;
    pendingRef.current = true;
    setOpen(null); setPending(key); setFailure('');
    try { await action(); } catch (error) { setFailure(error.message || $t('操作失败，请查看输出')); }
    finally { pendingRef.current = false; setPending(''); }
  };
  const command = (label, description, key, reason = '', extra = {}) => <Command
    key={key} label={label} description={description} reason={reason} {...extra}
    onClick={() => invoke(key, actions[key])} />;
  const quick = (label, key, description, reason, className = '') => <button type="button"
    className={`header-quick ${className}`} aria-label={label} disabled={!!reason}
    title={reason || description} onClick={() => invoke(key, actions[key])}>{label}</button>;
  const operation = (graphMismatch ? $t('设计与运行会话的一致性未确认，请停止后重新加载。') + ' · ' : recoveryUnknown ? $t('运行状态未确认，请先重新加载工程。') + ' · ' : '') + (externalChange ? $t('磁盘版本已更新；请从工程菜单重新加载。') : '') + (failure || (pending === 'run' ? isSerial ? $t('正在连接设备…') : $t('正在启动运行…')
    : pending === 'stop' ? $t('正在停止运行…') : $t(PROGRESS[pending]) || status) || $t('从左侧组件库拖入组件开始搭建'));
  const runtimeEnvironment = running && environment
    ? (environmentConfirmed ? $t('实际运行环境：{0}', [environment]) : $t('本次请求环境：{0}（宿主未确认）', [environment]))
    : '';
  const diagnosticText = diagnostics.map((item) => item.message).join($t('；'));
  const interfaceLabel = !project ? $t('接口：未打开工程') : resolving ? $t('接口：解析中') : diagnosticText ? $t('接口：需检查') : $t('接口：已解析');

  return <header className="editor-header">
    <div className="toolbar editor-menubar">
      <h1>Orpheus</h1>
      <nav className="editor-main-menu" aria-label={$t("主菜单")}>
        {MENUS.map(([id, label]) => <button key={id} type="button" ref={(element) => { anchors.current[id] = element; }}
          className="header-menu-trigger" aria-expanded={open === id} aria-controls={open === id ? `header-menu-${id}` : undefined}
          onClick={() => setOpen(open === id ? null : id)} onKeyDown={(event) => {
            if (event.key === 'ArrowDown') { event.preventDefault(); setOpen(id); }
            if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
              event.preventDefault();
              const index = MENUS.findIndex(([key]) => key === id);
              const next = MENUS[(index + (event.key === 'ArrowLeft' ? -1 : 1) + MENUS.length) % MENUS.length][0];
              anchors.current[next]?.focus(); if (open) setOpen(next);
            }
          }}>{$t(label)}<span aria-hidden="true">⌄</span></button>)}
      </nav>
      <div className="header-project-group">
      <select className="header-project" aria-label={$t("当前工程")} title={transitionReason || project || $t('选择要打开的工程')} value={project || ''}
        disabled={!!pending || !!saving || !!running || !!starting || !!environmentOperation || !!recoveryUnknown} onChange={(event) => actions.openProject(event.target.value)}>
        <option value="" disabled>{projects.length ? $t('选择工程…') : $t('无工程')}</option>
        {projects.map((item) => <option key={item.name} value={item.name} title={item.error || item.name}>
          {item.name}{item.error ? $t('（信息读取失败）') : ''}</option>)}
      </select>
      {activity && <label className="ws-target" title={runtimeEnvironment || $t("打开环境即切换运行环境；检查、调试、运行和生成使用同一环境。")}>
        <i className="ws-dot"/>{$t("运行环境")}
        <select aria-label="活动环境" title={activity.blockedReason || activity.name} disabled={!!pending || !activity.editable || !!saving} value={activity.name}
          onChange={e => activity.select(e.target.value)}>
          {activity.names.map(name => <option key={name}>{name}</option>)}
        </select>
      </label>}
      </div>
      <select className="header-language" aria-label={$t('界面语言')} title={$t('切换界面语言')} value={locale}
        onChange={(event) => setLocale(event.target.value)}>
        {locales.map((item) => <option key={item.code} value={item.code}>{item.label}</option>)}
      </select>
      <span className={`edit-lease-status ${canEdit ? 'editing' : 'readonly'}`} role="status" title={leaseMessage}>
        <i aria-hidden="true" />{canEdit ? $t('可编辑') : leaseStatus === 'connecting' ? $t('连接中') : $t('只读')}
      </span>
      <button type="button" className="header-takeover" onClick={actions.takeover}
        disabled={canEdit || ['connecting', 'taking'].includes(leaseStatus) || busy}
        title={canEdit ? $t('当前页面已持有编辑权') : $t('接管编辑权并加载磁盘版本；当前页面的未保存内容不会合并')}>{$t("接管并刷新")}</button>
    </div>
    <div className="editor-commandbar" role="group" aria-label={$t("常用操作")}>
      <div className="header-canvas-actions">
        {quick($t('保存'), 'save', $t('保存当前工程图与布局（Ctrl+S）'), idleReason || (!dirty ? $t('没有需要保存的工程图修改') : ''))}
        <label className="header-autosave" title={readOnly || $t('编辑工程后自动保存；节点笔记另有独立自动保存')}>
          <input type="checkbox" aria-label={$t("自动保存")} checked={autoSave} disabled={!canEdit}
            onChange={(event) => actions.autoSave(event.target.checked)} />{$t("自动保存")}
        </label>
        <span className="header-divider" />
        {quick($t('自动排布'), 'layout', $t('重排当前画布节点，不改变接线或执行顺序'), noProject || conflict || (busy ? $t('正在处理操作，请稍候') : '')
          || (!ready ? $t('等待画布节点就绪') : '') || (nodeCount < 2 ? $t('至少需要两个节点') : ''))}
        {quick($t('参数总览'), 'parameters', $t('按树形浏览全工程参数、探针与 Buffer；支持参数导入导出'), noProject)}
        {quick($t('时钟树'), 'clockTree', $t('查看编译确认的分发源、驱动分支和分频'), noProject, 'clock-tree-entry')}
        <span className="header-selection" title={$t("Ctrl+点击多选；编辑菜单提供包装、替代组和删除")}>{$t("已选")} {selectedCount} {$t("个")}</span>
      </div>
      <div className="header-run-actions">
        <label className="header-endpoint"><span>{$t("访问端点")}</span>
          <select className="rt-target" aria-label={$t("访问端点")} value={target} title={$t("本机执行，或通过串口访问已部署设备；串口不是另一种执行实现")}
            disabled={!!(idleReason || running)} onFocus={actions.refreshPorts} onChange={(event) => actions.target(event.target.value)}>
            <option value="local">{$t("本机")}</option>
            {isSerial && !ports.some((item) => `serial:${item.device}` === target)
              && <option value={target}>{target.slice(7)}{$t("（未发现）")}</option>}
            {ports.map((item) => <option key={item.device} value={`serial:${item.device}`}>{item.device} {$t("串口")}</option>)}
          </select>
        </label>
        {quick($t('调音数据'), 'tuning', $t('导入、选择和导出实际 Runtime 调音数据'), noProject)}
        {pace && !isSerial && <span className="header-pace-mode" title={$t('仅普通运行按现实时间推进，独立 C 工程仍离线验证')}>{$t('实时推进')}</span>}
        {quick($t('▶ 运行'), 'run', isSerial ? $t('连接已部署设备并开始调音会话，不下载或生成固件') : pace
          ? $t('普通运行：主动推进的图将按现实时间执行，可实时观察并停止')
          : $t('保存工程，检查并构建所用组件，再通过动态 Runtime 执行'), buildReason, 'primary')}
        {quick($t('■ 停止'), 'stop', $t('停止当前运行或设备调音会话'), noProject || readOnly || (!running ? $t('当前没有运行会话') : '') || (pending ? $t('正在处理操作，请稍候') : ''), 'stop')}
      </div>
    </div>
    <div className="statusbar editor-statusbar" role="group" aria-label={$t("工程状态")}>
      <span className={`header-save-state ${dirty || notesDirty ? 'dirty' : ''}`} title={$t("工程图和节点笔记的保存状态；节点笔记独立自动保存")}>
        {!project ? $t('— 无工程') : saving ? $t('保存中') : dirty ? $t('● 未保存') : notesDirty ? $t('● 笔记待保存') : $t('✓ 已保存')}</span>
      <span className="status" role="status" title={[runtimeEnvironment, operation].filter(Boolean).join(" · ")}>{runtimeEnvironment && <strong className="header-runtime-environment" data-confirmed={!!environmentConfirmed}>{runtimeEnvironment} · </strong>}{operation}</span>
      <button type="button" className={`header-reload ${externalChange ? 'conflict' : ''}`}
        disabled={!externalChange || busy} style={{ visibility: externalChange ? 'visible' : 'hidden' }}
        onClick={actions.reload} title={$t("磁盘版本发生变化；确认放弃本页未保存内容后重新加载")}>{$t("重新加载磁盘版本")}</button>
      <span className="header-interface-state" title={diagnosticText || $t('端口签名自动解析，无需先编译或运行')}>{interfaceLabel}</span>
      <span className={`header-run-state ${running ? 'running' : ''}`} title={runtimeEnvironment || (faulted && running ? $t('组件初始化失败，保留只读 Bridge 诊断连接') : running ? $t('当前运行或设备调音会话正在进行') : busy ? $t('正在处理操作') : $t('当前没有运行会话'))}>
        {faulted && running ? $t('● 诊断连接') : running ? $t('● 会话运行中') : busy ? $t('◌ 操作处理中') : $t('○ 待机')}</span>
    </div>
    {open && <MenuPanel menu={MENUS.find(([id]) => id === open)} anchor={anchors.current[open]} close={close}>
      {open === 'project' && <>
        <MenuGroup title={$t("工程文件")}>
          {command($t('新建工程'), $t('在 workspace 下建立新的目录工程'), 'create', transitionReason)}
          <label className="header-menu-field">{$t("导入示例")}
            <select aria-label={$t("导入示例")} value="" disabled={!!transitionReason} onChange={(event) => {
              if (event.target.value) invoke('importExample', () => actions.importExample(event.target.value));
            }}><option value="">{$t("选择示例…")}</option>{examples.map((name) => <option key={name} value={name}>{name}</option>)}</select>
            <small>{$t("复制示例为可编辑工程，保留原始示例。")}</small>
          </label>
          {command($t('导入模型'), $t('从本机 YAML / JSON 文件导入模型声明'), 'importModel', transitionReason)}
        </MenuGroup>
        <MenuGroup title={$t("工程配置")}>
          {command($t('工程设置'), $t('采样率、块长、目标平台与工程运行配置'), 'settings', buildReason)}
          {command($t('重新加载磁盘版本'), $t('确认后放弃本页未保存的工程和节点笔记，读取磁盘版本'), 'reload', noProject || (running ? $t('请先停止当前运行会话') : '') || (busy ? $t('正在处理操作，请稍候') : ''))}
        </MenuGroup>
      </>}
      {open === 'edit' && <>
        <MenuGroup title={$t("组件与模块")}>
          {command($t('包装为子组件'), $t('把选中节点组织为模块，自动推导边界端口'), 'wrap', buildReason || (!selectedCount ? $t('先在画布选择至少一个节点') : ''))}
          {command($t('新建子组件'), $t('建立空模块，在内部添加节点并定义对外端口'), 'createSub', buildReason)}
        </MenuGroup>
        <MenuGroup title={$t("平台替代组")}>
          {command($t('设为替代组'), $t('同组节点占同一逻辑槽位，按目标平台激活一个成员'), 'makeAlter', buildReason || (selectedCount < 2 ? $t('Ctrl+点击选择至少两个节点') : ''))}
          {command($t('解除替代组'), $t('解除选中节点所在的整个替代组'), 'clearAlter', buildReason || (!hasAlters ? $t('先选择一个已有替代组成员') : ''))}
        </MenuGroup>
        <MenuGroup title={$t("删除")}>
          {command($t('删除选中'), $t('删除选中节点及其连线'), 'delete', buildReason || (!selectedCount ? $t('先选择要删除的节点') : ''), { shortcut: 'Delete', danger: true })}
        </MenuGroup>
      </>}
      {open === 'view' && <>
        <MenuGroup title={$t("窗口与布局")}>
          {command($t('组件库'), $t('显示或收起左侧工程导航'), 'palette')}
          {command($t('属性侧栏'), $t('显示或收起选中节点／当前模块的属性检查'), 'inspector')}
          {command($t('参数总览'), $t('全工程参数、探针与 Buffer 的树形浏览和导入导出'), 'parameters', noProject)}
          {command($t('时钟树'), $t('按 Task 查看驱动源、分频、选拍与分发；不改执行行为'), 'clockTree', noProject)}
        </MenuGroup>
        <MenuGroup title={$t("画布显示（不修改执行行为）")}>
          <label className="header-menu-check"><input type="checkbox" aria-label={$t("控制链路")} checked={showControlLinks}
            onChange={(event) => actions.controlLinks(event.target.checked)} />{$t("控制链路")}
            <small>{$t("显示可见参数的控制连接，橙色方块表示可连接端点。")}</small></label>
          <label className="header-menu-field">{$t("驱动连线显示")}
            <select aria-label={$t("驱动连线显示")} value={driveDisplay} disabled={flowMode !== 'task_sequence'}
              onChange={(event) => actions.driveDisplay(event.target.value)}>
              <option value="wires">{$t("连线")}</option><option value="labels">{$t("标签")}</option><option value="hidden">{$t("不显示")}</option>
            </select><small>{flowMode === 'task_sequence' ? $t('切换连线或标签，不改变执行顺序。') : $t('工程设置启用显式驱动后可用。')}</small>
          </label>
        </MenuGroup>
      </>}
      {open === 'build' && <>
        <MenuGroup title={$t("调音数据")}>
          {command($t('调音数据'), $t('选择下次启动使用的调音组，准备并导出实际快照'), 'tuning', noProject)}
        </MenuGroup>
        <MenuGroup title={$t("音频调试")}>
          {actions.modelBench && command('模型工作台', '按活动环境预设录制模型端口、任务和探针，逐拍查看波形', 'modelBench',
            buildReason || (dirty ? $t('请先保存工程') : '') || (isSerial ? $t('仅支持本机离线') : ''))}
          {actions.observation && command($t('连续观测'), $t('本机离线观测，或实时推进中按固定目标录波并回看'), 'observation', hasRecording ? noProject : buildReason || (dirty ? $t('请先保存工程') : '') || (isSerial ? $t('仅支持本机离线') : ''))}
          {command($t('音频调试工作台'), $t('选择观察点、断点和单步。独立会话，不启动普通播放。'), 'debugWorkspace',
            buildReason || (dirty ? $t('请先保存工程') : '') || (isSerial ? $t('调试工作台仅支持本机') : ''))}
          {command($t('单组件调试'), $t('复制所选节点到临时测试图，不改变原工程。'), 'debugComponent',
            buildReason || (dirty ? $t('请先保存工程') : '') || (isSerial ? $t('调试工作台仅支持本机') : '')
              || (!componentDebugAvailable ? $t('请在主图选中一个组件') : ''))}
        </MenuGroup>
        <MenuGroup title={$t("检查与动态组件")}>
          {command($t('检查图'), $t('编译图并生成执行计划；不编译组件 C/C++ 源码'), 'compile', idleReason)}
          {command($t('构建所用组件'), $t('按内容哈希构建本机动态库，包含工程私有组件；不启动运行'), 'buildComponents', buildReason)}
        </MenuGroup>
        <MenuGroup title={$t("独立 C 工程")}>
          {command($t('应用模板'), $t('选择平台应用外壳、调音组并导出源码或独立程序'), 'applicationTemplate', buildReason)}
          {command($t('生成独立 C 工程'), $t('导出整张图与组件源码，可用于嵌入式部署；不启动运行'), 'generate', buildReason)}
          {command($t('生成并编译运行（离线验证）'), $t('生成独立工程，用本机工具链尽快完成验证，不受实时推进选项控制'), 'runGenerated', buildReason || (isSerial ? $t('此操作使用本机工具链，请先把访问端点切回本机') : ''))}
          <div className="header-command"><a aria-label={$t("下载工程 ZIP")} className={!project ? 'disabled' : ''}
            href={project ? downloadUrl : undefined} aria-disabled={!project} download onClick={(event) => {
              if (!project) event.preventDefault(); else close();
            }}><span className="header-command-title">{$t("下载工程 ZIP")}</span><small>{$t("下载当前工程包；生成代码可在生成结果区另行下载。")}</small></a></div>
        </MenuGroup>
        <MenuGroup title={$t("运行选项")}>
          <label className="header-menu-check"><input type="checkbox" aria-label={$t("按现实时间推进")} checked={pace}
            disabled={!!buildReason || isSerial} onChange={(event) => actions.pace(event.target.checked)} />{$t("按现实时间推进")}
            <small>{$t("仅对顶部 ▶ 运行生效，可实时观察并停止；设备节拍仍由设备驱动。独立 C 工程始终离线验证。")}</small></label>
          <label className="header-menu-check"><input type="checkbox" aria-label={$t("调试旁路")} checked={debugMode} disabled={!!buildReason}
            onChange={(event) => invoke('debugMode', () => actions.debugMode(event.target.checked))} />{$t("调试旁路")}
            <small>{$t("忽略孤立节点和无有效时钟的残留流；保留链路仍做完整校验。修改后立即保存工程。")}</small></label>
          <label className="header-menu-field">{$t("串口波特率")}
            <input type="number" aria-label={$t("串口波特率")} min="1" value={baud} disabled={!!buildReason || !isSerial}
              onChange={(event) => actions.baud(parseInt(event.target.value, 10) || 921600)} />
            <small>{isSerial ? $t('需与已部署设备的串口设置一致。') : $t('选择串口访问端点后可设置。')}</small>
          </label>
          {command($t('刷新串口列表'), $t('重新检测本机可用串口，不连接或重启设备'), 'refreshPorts', noProject)}
        </MenuGroup>
      </>}
      {open === 'help' && <>
        <MenuGroup title={$t("入门顺序")}>
          <p className="header-menu-help">{$t("从左侧拖入组件 → 连线与调参 → 检查图 → 运行。双击模块进入内部；点击节点的 ‹/› 阅读代码和声明。")}</p>
          {command($t('工程教学'), $t('查看当前工程的教学步骤并执行结构检查'), 'lesson', hasLesson ? '' : $t('当前工程未附带教学步骤'))}
        </MenuGroup>
        <MenuGroup title={$t("操作提示")}>
          <dl className="header-shortcuts"><dt>{$t("平移画布")}</dt><dd>{$t("左键拖拽空白处")}</dd><dt>{$t("多选节点")}</dt><dd>{$t("Ctrl+点击／拖拽圈选")}</dd>
            <dt>{$t("复制／粘贴")}</dt><dd>Ctrl+C / Ctrl+V</dd><dt>{$t("保存工程")}</dt><dd>Ctrl+S</dd><dt>{$t("关闭菜单／弹窗")}</dt><dd>Esc</dd></dl>
        </MenuGroup>
        <MenuGroup title={$t("区分三个动作")}><p className="header-menu-help">{$t("检查图产生执行计划；构建组件产生动态库；生成独立 C 工程导出可独立编译的源码。单个组件的生成／构建在组件资源浏览器中进行。")}</p></MenuGroup>
      </>}
    </MenuPanel>}
  </header>;
}
