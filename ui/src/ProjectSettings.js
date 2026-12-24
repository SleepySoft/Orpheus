import React, { useState, useEffect } from 'react';
import { t as $t } from './i18n';

/**
 * Project-level global settings modal.
 *
 * - sample_rate / block_size: graph compile-time rate and scheduling quantum.
 *   A device source may declare its own sample_rate (device_in/out params)
 *   which overrides the project default; rt_host validates the effective rate
 *   against the device's native formats.
 *
 * - buffer_size: realtime async ring-buffer capacity. Stored in FRAMES (0=auto
 *   = sample_rate/10 ~= 100ms). Configurable two ways, linked by the current
 *   sample rate:
 *     * by frame  : integer frames (the underlying unit).
 *     * by time   : milliseconds; converted to the nearest integer frame.
 *   Only one mode is editable at a time (radio). Editing the active field
 *   recomputes the other. Because frames must be integer, a ms value rounds to
 *   the nearest frame, so frame<->ms round-trips can drift by +/-1 frame.
 */
function fmtMs(frames, sr) {
  const f = parseInt(frames, 10) || 0;
  if (!sr) return '0';
  return String(Math.round((f * 1000 / sr) * 10) / 10);
}
function deriveFrames(ms, sr) {
  const m = parseFloat(ms);
  if (!Number.isFinite(m) || !sr) return 0;
  return Math.round(m * sr / 1000);
}

export default function ProjectSettings({ doc, onSave, onClose, readOnly = false }) {
  const sr0 = parseInt(doc?.sample_rate ?? 48000, 10) || 48000;
  const [sampleRate, setSampleRate] = useState(String(sr0));
  const [blockSize, setBlockSize] = useState(String(doc?.block_size ?? 128));
  const [doubleBank, setDoubleBank] = useState(doc?.double_bank || 'auto');
  const [target, setTarget] = useState(doc?.target || 'auto');
  const [flowMode, setFlowMode] = useState(doc?.flow_mode || 'dataflow');
  const [tasks, setTasks] = useState(() => (
    doc?.tasks?.length ? doc.tasks.map((task) => ({ ...task })) : [{
      id: 'default', name: 'Default', sample_rate: sr0,
      block_size: parseInt(doc?.block_size ?? 128, 10) || 128, priority: 0,
    }]
  ));
  const [clockDomains, setClockDomains] = useState(() => (
    doc?.clock_domains?.map((domain) => ({ ...domain })) || []
  ));
  const [triggerGroups, setTriggerGroups] = useState(() => (
    doc?.trigger_groups?.map((trigger) => ({
      ...trigger,
      membersText: (trigger.members || []).join(', '),
    })) || []
  ));

  const frames0 = parseInt(doc?.buffer_size ?? 0, 10) || 0;
  const autoFrames0 = Math.round(sr0 / 10);
  const [bufAuto, setBufAuto] = useState(frames0 === 0);
  const [bufMode, setBufMode] = useState('frame'); // 'frame' | 'time'
  const [bufFrames, setBufFrames] = useState(String(frames0 === 0 ? autoFrames0 : frames0));
  const [bufMs, setBufMs] = useState(fmtMs(frames0 === 0 ? autoFrames0 : frames0, sr0));
  const [error, setError] = useState('');

  const sr = parseInt(sampleRate, 10) || 48000;

  // block_size in frames -> milliseconds (read-only hint). 3 decimals so power-of-2
  // sizes (128/256/512) do not look like round numbers and the relationship stays clear.
  const blockMs = (() => {
    const bs = parseInt(blockSize, 10);
    if (!Number.isFinite(bs) || bs <= 0 || !sr) return '—';
    return (bs * 1000 / sr).toFixed(3);
  })();

  // when sample rate changes, re-derive the displayed ms (frames is the truth)
  useEffect(() => {
    if (bufAuto) {
      const af = Math.round(sr / 10);
      setBufFrames(String(af));
      setBufMs(fmtMs(af, sr));
    } else {
      setBufMs(fmtMs(bufFrames, sr));
    }
  }, [sampleRate]);

  const onFramesChange = (v) => {
    setBufFrames(v);
    setBufMs(fmtMs(v, sr));
  };
  const onMsChange = (v) => {
    const f = deriveFrames(v, sr);
    setBufFrames(String(f));
    setBufMs(fmtMs(f, sr)); // snap ms to the exact frame equivalent
  };
  const onAutoToggle = (checked) => {
    setBufAuto(checked);
    if (checked) {
      const af = Math.round(sr / 10);
      setBufFrames(String(af));
      setBufMs(fmtMs(af, sr));
    }
  };

  const save = () => {
    if (readOnly) return;
    const srVal = parseInt(sampleRate, 10);
    const bs = parseInt(blockSize, 10);
    if (!Number.isFinite(srVal) || srVal < 1000 || srVal > 192000) {
      setError($t('采样率范围 1000-192000 Hz'));
      return;
    }
    if (!Number.isFinite(bs) || bs < 1 || bs > 8192) {
      setError($t('块长度范围 1-8192'));
      return;
    }
    const buf = bufAuto ? 0 : parseInt(bufFrames, 10);
    if (!bufAuto && (!Number.isFinite(buf) || buf < 1 || buf > 1048576)) {
      setError($t('缓冲帧数范围 1-1048576'));
      return;
    }
    const normalizedTasks = tasks.map((task) => ({
      ...task,
      sample_rate: parseInt(task.sample_rate, 10),
      block_size: parseInt(task.block_size, 10),
      priority: parseInt(task.priority, 10) || 0,
    }));
    if (normalizedTasks.some((task) => !task.id || !Number.isFinite(task.sample_rate)
      || task.sample_rate < 1 || !Number.isFinite(task.block_size) || task.block_size < 1)) {
      setError($t('Task 的采样率和块长度必须为正整数'));
      return;
    }
    const normalizedDomains = clockDomains.map((domain) => ({
      ...domain,
      sample_rate: parseInt(domain.sample_rate, 10),
    }));
    if (normalizedDomains.some((domain) => !domain.id || !Number.isFinite(domain.sample_rate)
      || domain.sample_rate < 1)) {
      setError($t('时钟域必须有 ID 和正整数采样率'));
      return;
    }
    const normalizedTriggers = triggerGroups.map(({ membersText, ...trigger }) => ({
      ...trigger,
      members: membersText.split(',').map((member) => member.trim()).filter(Boolean),
    }));
    if (normalizedTriggers.some((trigger) => !trigger.id || !trigger.clock_domain)) {
      setError($t('触发组必须有 ID 和时钟域'));
      return;
    }
    onSave({
      sample_rate: srVal, block_size: bs, buffer_size: buf,
      double_bank: doubleBank, target, tasks: normalizedTasks,
      ...(doc?.flow_mode || flowMode !== 'dataflow' ? { flow_mode: flowMode } : {}),
      clock_domains: normalizedDomains,
      trigger_groups: normalizedTriggers,
    });
  };

  const updateTask = (index, key, value) => {
    setTasks((current) => current.map((task, i) => (i === index ? { ...task, [key]: value } : task)));
  };

  const addTask = () => {
    let index = tasks.length + 1;
    while (tasks.some((task) => task.id === `task_${index}`)) index += 1;
    setTasks([...tasks, {
      id: `task_${index}`, name: `Task ${index}`, sample_rate: sr,
      block_size: parseInt(blockSize, 10) || 128, priority: 0,
    }]);
  };
  const updateClockDomain = (index, key, value) => {
    setClockDomains((current) => current.map(
      (domain, i) => (i === index ? { ...domain, [key]: value } : domain)
    ));
  };
  const updateTriggerGroup = (index, key, value) => {
    setTriggerGroups((current) => current.map(
      (trigger, i) => (i === index ? { ...trigger, [key]: value } : trigger)
    ));
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" style={{ width: 720, maxWidth: 'calc(100vw - 32px)' }} onClick={(e) => e.stopPropagation()}>
        <h4>{$t("工程设置")}</h4>
        {readOnly && <p role="status">{$t("编辑权已失效；设置草稿仍保留，当前只读。")}</p>}
        <fieldset className="edit-controls" disabled={readOnly}>
        <div className="settings-field">
          <label htmlFor="project-flow-mode">{$t("执行编排")}</label>
          <select id="project-flow-mode" value={flowMode} onChange={(event) => setFlowMode(event.target.value)}>
            <option value="dataflow">{$t("数据流（默认 / 兼容模式）")}</option>
            <option value="task_sequence">{$t("显式驱动")}</option>
          </select>
          <span className="settings-hint">
            {$t("使用触发端口、Step 接点或旧式紫色驱动引脚连接。计算数据链默认传播，解耦端口声明截断。 工具栏可切换连线、标签、不显示；圆点标记驱动归属，点击旧式入口的标签可设置分频/选拍。 后续由组件主动续调，不扫描算法列表。数据线与参数线独立保存。 切回数据流会隐藏显式驱动，所有已有连线均保留。")}
          </span>
        </div>

        <div className="settings-field">
          <label>{$t("采样率 (Hz)")}</label>
          <input type="number" value={sampleRate}
            onChange={(e) => setSampleRate(e.target.value)} />
          <span className="settings-hint">{$t("图形编译期采样率。设备源可声明自身采样率覆盖此默认值，运行时按设备实际能力校验。")}</span>
        </div>

        <div className="settings-field">
          <label>{$t("任务 (Task)")}</label>
          {tasks.map((task, index) => (
            <div className="task-settings-row" key={task.id}>
              <code>{task.id}</code>
              <input value={task.name || ''} aria-label={$t("{0} 名称", [task.id])}
                onChange={(e) => updateTask(index, 'name', e.target.value)} />
              <input type="number" value={task.sample_rate} aria-label={$t("{0} 采样率", [task.id])}
                onChange={(e) => updateTask(index, 'sample_rate', e.target.value)} />
              <input type="number" value={task.block_size} aria-label={$t("{0} 块长度", [task.id])}
                onChange={(e) => updateTask(index, 'block_size', e.target.value)} />
              <input type="number" value={task.priority ?? 0} aria-label={$t("{0} 优先级", [task.id])}
                onChange={(e) => updateTask(index, 'priority', e.target.value)} />
              <input value={task.clock_domain || ''} placeholder="clock domain"
                aria-label={$t("{0} 时钟域", [task.id])}
                onChange={(e) => updateTask(index, 'clock_domain', e.target.value)} />
              <input value={task.trigger_group || ''} placeholder="trigger group"
                aria-label={$t("{0} 触发组", [task.id])}
                onChange={(e) => updateTask(index, 'trigger_group', e.target.value)} />
            </div>
          ))}
          <button type="button" onClick={addTask}>{$t("新增 Task")}</button>
          <span className="settings-hint">{$t("依次为名称、采样率、块长度、优先级、时钟域和触发组。Task ID 创建后保持稳定。")}</span>
          {flowMode === 'task_sequence' && (
            <span className="settings-hint">
              {$t("以上为兼容 Task 模板；任务驱动模式下，每个源（Source）生成独立的逻辑 Task。 task_source 的 frequency_hz 覆盖模板块量子；若设置了正数 period_frames，则以整帧周期为准。实际 Task 频率以编译后的 plan 为准。")}
            </span>
          )}
        </div>

        <div className="settings-field">
          <label>{$t("时钟域 (Clock Domain)")}</label>
          {clockDomains.map((domain, index) => (
            <div className="clock-settings-row" key={`${domain.id}-${index}`}>
              <input value={domain.id} placeholder="audio48"
                aria-label={$t("时钟域 {0} ID", [index + 1])}
                onChange={(e) => updateClockDomain(index, 'id', e.target.value)} />
              <input type="number" value={domain.sample_rate} placeholder="48000"
                aria-label={$t("时钟域 {0} 采样率", [index + 1])}
                onChange={(e) => updateClockDomain(index, 'sample_rate', e.target.value)} />
              <select value={domain.assurance || 'derived'}
                aria-label={$t("时钟域 {0} 保证方式", [index + 1])}
                onChange={(e) => updateClockDomain(index, 'assurance', e.target.value)}>
                <option value="derived">derived</option>
                <option value="user_guaranteed">user_guaranteed</option>
                <option value="measured">measured</option>
              </select>
              <button type="button" onClick={() => setClockDomains(
                (current) => current.filter((_, i) => i !== index)
              )}>{$t("删除")}</button>
            </div>
          ))}
          <button type="button" onClick={() => setClockDomains([
            ...clockDomains,
            { id: `clock_${clockDomains.length + 1}`, sample_rate: sr, assurance: 'derived' },
          ])}>{$t("新增时钟域")}</button>
        </div>

        <div className="settings-field">
          <label>{$t("触发组 (Trigger Group)")}</label>
          {triggerGroups.map((trigger, index) => (
            <div className="trigger-settings-row" key={`${trigger.id}-${index}`}>
              <input value={trigger.id} placeholder="audio_block"
                aria-label={$t("触发组 {0} ID", [index + 1])}
                onChange={(e) => updateTriggerGroup(index, 'id', e.target.value)} />
              <input value={trigger.clock_domain} placeholder="clock domain"
                aria-label={$t("触发组 {0} 时钟域", [index + 1])}
                onChange={(e) => updateTriggerGroup(index, 'clock_domain', e.target.value)} />
              <select value={trigger.dispatch || 'caller'}
                aria-label={$t("触发组 {0} 分发方式", [index + 1])}
                onChange={(e) => updateTriggerGroup(index, 'dispatch', e.target.value)}>
                <option value="caller">caller</option>
                <option value="master">master</option>
              </select>
              <input value={trigger.master || ''} placeholder="master resource"
                aria-label={$t("触发组 {0} 主资源", [index + 1])}
                onChange={(e) => updateTriggerGroup(index, 'master', e.target.value)} />
              <input value={trigger.membersText} placeholder="sport0a_rx, sport0b_rx"
                aria-label={$t("触发组 {0} 成员", [index + 1])}
                onChange={(e) => updateTriggerGroup(index, 'membersText', e.target.value)} />
              <button type="button" onClick={() => setTriggerGroups(
                (current) => current.filter((_, i) => i !== index)
              )}>{$t("删除")}</button>
            </div>
          ))}
          <button type="button" onClick={() => setTriggerGroups([
            ...triggerGroups,
            { id: `trigger_${triggerGroups.length + 1}`, clock_domain: '', dispatch: 'caller', master: '', membersText: '' },
          ])}>{$t("新增触发组")}</button>
        </div>

        <div className="settings-field">
          <label>{$t("块长度 block_size (帧)")}</label>
          <input type="number" value={blockSize}
            onChange={(e) => setBlockSize(e.target.value)} />
          <span className="settings-hint">{$t("图形调度量子，影响延迟与 CPU。设备周期与之解耦（按块分片处理）。当前块 ≈")} {blockMs} {$t("ms（按工程采样率")} {sr} {$t("Hz 换算：ms = 块帧数 / 采样率 × 1000；设备源可覆盖采样率，实际以运行为准）。")}</span>
        </div>

        <div className="settings-field">
          <label>{$t("实时缓冲 buffer_size")}</label>
          <label className="settings-check">
            <input type="checkbox" checked={bufAuto} onChange={(e) => onAutoToggle(e.target.checked)} />
            {$t("自动（= 采样率/10 ≈ 100ms，存储为 0）")}
          </label>
          <div className="buf-row">
            <label className="buf-mode">
              <input type="radio" checked={bufMode === 'frame'} disabled={bufAuto}
                onChange={() => setBufMode('frame')} />{$t("按帧")}
            </label>
            <input type="number" className="buf-input" value={bufFrames}
              disabled={bufAuto || bufMode !== 'frame'}
              onChange={(e) => onFramesChange(e.target.value)} />
            <span className="settings-hint">{$t("帧")}</span>
            <span className="buf-arrow">⇄</span>
            <label className="buf-mode">
              <input type="radio" checked={bufMode === 'time'} disabled={bufAuto}
                onChange={() => setBufMode('time')} />{$t("按时间")}
            </label>
            <input type="number" step="0.1" className="buf-input" value={bufMs}
              disabled={bufAuto || bufMode !== 'time'}
              onChange={(e) => onMsChange(e.target.value)} />
            <span className="settings-hint">ms</span>
          </div>
          <span className="settings-hint">
            {$t("底层以「帧」存储（0=自动=采样率/10≈100ms）。按帧/按时间二选一，按当前采样率联动：编辑一个，另一个自动换算。按时间输入四舍五入到最近整数帧，故帧↔毫秒来回切换可能 ±1 帧偏差（正常）。增大缓冲可容忍更多时钟漂移与调度抖动，但增加延迟。")}
          </span>
        </div>

        <div className="settings-field">
          <label>{$t("目标平台 (target)")}</label>
          <select value={target} onChange={(e) => setTarget(e.target.value)}>
            <option value="auto">{$t("自动（优先 win，整链交集判定）")}</option>
            <option value="win">win{$t("（")}PC/Windows{$t("）")}</option>
            <option value="dsp">{$t("dsp（嵌入式）")}</option>
            <option value="sharc">sharc{$t("（")}ADI SHARC{$t("）")}</option>
            <option value="adsp21593">{$t("adsp21593（SPORT/TDM 生成）")}</option>
          </select>
          <span className="settings-hint">
            {$t("目标平台决定生成代码的宿主形态：win = 可直连声卡运行的 PC 程序；dsp = 嵌入骨架 + platform_io.c 适配模板。 alter 替代组按此激活成员（同组内任意平台只激活一个，未激活成员不参与编译）。")}
          </span>
        </div>

        <div className="settings-field">
          <label>{$t("BULK 双缓冲 (double_bank)")}</label>
          <select value={doubleBank} onChange={(e) => setDoubleBank(e.target.value)}>
            <option value="auto">{$t("自动（按组件声明）")}</option>
            <option value="on">{$t("全部开启（最安全，内存 ×2）")}</option>
            <option value="off">{$t("关闭（直写即时生效，部署省内存）")}</option>
          </select>
          <span className="settings-hint">
            {$t("双 bank = 写影子、块边界原子提交（无毛刺热更新系数）。部署内存紧张时选「关闭」， 所有 BULK 槽改为直写 active、即时生效；自动模式按组件 manifest 的 double_bank 声明。")}
          </span>
        </div>

        </fieldset>
        {error && <div className="modal-error">{error}</div>}
        <div className="modal-actions">
          <button onClick={onClose}>{$t("取消")}</button>
          <button className="primary" onClick={save} disabled={readOnly}>{$t("保存")}</button>
        </div>
      </div>
    </div>
  );
}
