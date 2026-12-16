import { nodeFaults, faultInstanceLabel, EMPTY_FAULTS, mergeRuntimeSnapshot } from './runtimeFaults';
import RuntimeFaultPanel from './RuntimeFaultPanel';
import DebugWorkspace, { ScalarValueEditor } from './DebugWorkspace';
import { sourcePick } from './audioDebugModel';
import { DebugMarker, useDebugCanvas } from './DebugGraph';
import React, { useState, useCallback, useEffect, useLayoutEffect, useMemo, useRef } from 'react';
import ReactFlow, {
  Background,
  Controls,
  MiniMap,
  addEdge,
  applyNodeChanges,
  applyEdgeChanges,
  ReactFlowProvider,
  useReactFlow,
  useNodesInitialized,
} from 'reactflow';
import 'reactflow/dist/style.css';

import './App.css';
import './CanvasStyles.css';
import './ComponentAppearance.css';
import { componentTone } from './componentAppearance';
import { CanvasStyleContext, CanvasStylePicker, CANVAS_STYLE_KEY, readCanvasStyle, resolveCanvasStyle } from './canvasStyles';
import * as api from './api';
import usePortInterfaces, { resolvedNodeInterfaces } from './usePortInterfaces';
import useEditLease from './useEditLease';
import {
  docToViewsAsync,
  viewsToDoc,
  mergedCatalog,
  subCatalogEntry,
  defaultParams,
  resolvePorts,
  resolveShape,
  shapeText,
  shapeEquals,
  isControlHandle,
  AUTO_PARAMETER_HANDLE,
  isParameterValueSource,
  scalarParameterHandle,
  ctlParamId,
  isSubRef,
  subIdOf,
  subViewKey,
  isDriveHandle,
  DRIVE_IN,
  DRIVE_OUT,
  isDriveEdge,
  validateDriveConnection,
  copyFlowSelection,
  pasteFlowSelection,
  reconnectDriveEdge,
  driveMembershipsForViews,
  projectDriveEdgesForView,
  driveSequenceSteps,
  reorderDriveSequence,
  driveSequenceTargets,
  removeFlowEdgesForNodes,
} from './graphUtils';
import { historyReturnLanes, layoutCanvas, sameLayoutInput } from './canvasLayout';
import OrpheusNode from './OrpheusNode';
import AudioEdge, { audioEdgeError } from './AudioEdge';
import ControlEdge from './ControlEdge';
import DriveEdge from './DriveEdge';
import { ADD_DRIVE_STEP } from './DriveSequence';
import SignalLegend from './SignalLegend';
import ParamPanel from './ParamPanel';
import InspectorWorkspace from './InspectorWorkspace';
import SignalLabelPanel from './SignalLabelPanel';
import ParamBrowser from './ParamBrowser';
import Palette from './Palette';
import SourceComponentDialog from './SourceComponentDialog';
import ProjectTree from './ProjectTree';
import { resolveViewPath, retainChainTabs } from './viewHierarchy';
import ViewNavigation from './ViewNavigation';
import SubPortsPanel from './SubPortsPanel';
import ProjectSettings from './ProjectSettings';
import LessonPanel from './LessonPanel';
import { NodeActionsContext } from './NodeActionsContext';
import ComponentResources from './ComponentResources';
import NotesPanel from './NotesPanel';
import AlterGroupOverlay from './AlterGroupOverlay';
import TodoPanel from './TodoPanel';
import NodeReader from './NodeReader';
import EditorHeader from './EditorHeader';
import { viewEntry } from './identityUtils';
import { PLACEHOLDER_ID, newTodo } from './placeholder';
import ProjectLoading from './ProjectLoading';
import { interfaceState, canEditDesignParameter, validateTriggerConnection } from './interfaceModel';

const nodeTypes = { orpheus: OrpheusNode };
const edgeTypes = { audio: AudioEdge, control: ControlEdge, drive: DriveEdge };
const AUTOSAVE_DELAY_MS = 1500;
const EMPTY_VIEW = { nodes: [], edges: [] };

function withoutLocalSlots(document, removed) {
  if (!document?.graph_parameter_slots) return document;
  const slots = Object.fromEntries(Object.entries(document.graph_parameter_slots)
    .filter(([address]) => !removed.has(address.split(':')[0])));
  return { ...document, graph_parameter_slots: slots };
}

/** 控制目标允许的更新策略（restart_required 参数禁止作为控制目标）。 */
const CONTROL_TARGET_POLICIES = ['immediate', 'smoothed', 'block_boundary'];

/** 控制 handle（ctl:<paramId>）→ { node, schema, shape }；节点或参数缺失返回 null。 */
function controlEndpointInfo(nodes, nodeId, handleId) {
  const node = nodes.find((n) => n.id === nodeId);
  if (!node) return null;
  const schema = (node.data.parameters || []).find((p) => p.id === ctlParamId(handleId));
  if (!schema) return null;
  const shape = resolveShape(schema.shape || [], node.data.params, {
    parameters: node.data.parameters,
  });
  return { node, schema, shape };
}

/** 控制连接静态校验：返回 null 表示可连，否则返回中文拒绝原因。 */
function validateControlConnection(nodes, params) {
  const src = controlEndpointInfo(nodes, params.source, params.sourceHandle);
  const dst = controlEndpointInfo(nodes, params.target, params.targetHandle);
  if (!src) return `控制源参数不存在：${params.source}:${ctlParamId(params.sourceHandle)}`;
  if (!dst) return `目标参数不存在：${params.target}:${ctlParamId(params.targetHandle)}`;
  if (!src.schema.control_source)
    return `参数 ${params.source}:${src.schema.id} 未声明 control_source，不能作为控制源`;
  if (src.schema.access === 'write') return `控制源 ${src.schema.id} 仅允许写入，不能读取`;
  if (!dst.schema.bindable)
    return `参数 ${params.target}:${dst.schema.id} 未声明 bindable，不能作为控制目标`;
  if (!canEditDesignParameter(dst.schema, dst.node.data)) return `目标参数 ${dst.schema.id} 不允许直接写入，不能作为控制目标`;
  if (dst.schema.affects_signature)
    return `目标参数 ${dst.schema.id} 影响端口签名（affects_signature），不能作为控制目标`;
  if (!CONTROL_TARGET_POLICIES.includes(dst.schema.update_policy))
    return `目标参数 ${dst.schema.id} 的更新策略为 ${dst.schema.update_policy || '未声明'}，控制目标仅支持 immediate/smoothed/block_boundary`;
  if (src.schema.type !== dst.schema.type)
    return `类型不匹配：${src.schema.type} → ${dst.schema.type}`;
  if (src.shape === null || dst.shape === null)
    return `形状求值失败：${shapeText(src.shape)} → ${shapeText(dst.shape)}`;
  if (!shapeEquals(src.shape, dst.shape))
    return `形状不匹配：${shapeText(src.shape)} → ${shapeText(dst.shape)}`;
  return null;
}

const uniqueNodeId = (existing, base) => {
  const ids = new Set(existing.map((n) => n.id));
  let id = base;
  let n = 1;
  while (ids.has(id)) id = `${base}_${++n}`;
  return id;
};

/** 节点删除后清理其他节点 alters 中的悬空引用（保持组内声明对称）。 */
const stripAlters = (nodes, gone) =>
  nodes.map((n) =>
    (n.data.alters || []).some((a) => gone.has(a))
      ? { ...n, data: { ...n.data, alters: (n.data.alters || []).filter((a) => !gone.has(a)) } }
      : n
  );

/** 节点端口签名（方向:引脚 id 排序拼接）——替代组接口一致性轻量提示用。 */
const portSetSignature = (ports) =>
  ports
    .map((p) => `${p.direction}:${p.id}`)
    .sort()
    .join('|');

function Editor() {
  const editLease = useEditLease();
  const { canEditRef } = editLease;
  const [catalog, setCatalog] = useState([]);
  const [projects, setProjects] = useState([]);
  const [examples, setExamples] = useState([]);
  const [current, setCurrent] = useState(null); // current project name
  const [doc, setDoc] = useState(null); // last saved/loaded document
  const [views, setViews] = useState({ main: EMPTY_VIEW });
  const [subsMeta, setSubsMeta] = useState([]);
  const [openTabs, setOpenTabs] = useState(['main']);
  const [activeView, setActiveView] = useState('main');
  const [viewPaths, setViewPaths] = useState({});
  const [selectedId, setSelectedId] = useState(null);
  const [edgeInspection, setEdgeInspection] = useState(null);
  const [selectedIds, setSelectedIds] = useState([]);
  const [paceRun, setPaceRun] = useState(false);
  const [rtTarget, setRtTarget] = useState('local'); // 'local' | 'serial:<port>'
  const [serialPorts, setSerialPorts] = useState([]);
  const [serialBaud, setSerialBaud] = useState(921600);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [externalChange, setExternalChange] = useState(false);
  const [loading, setLoading] = useState(() => ({
    stage: 'bootstrap', name: null, startedAt: Date.now(), completed: 0, total: 3,
  }));
  const loadControllerRef = useRef(null);
  const [autoSave, setAutoSave] = useState(true);
  const [showSettings, setShowSettings] = useState(false);
  const [sourceComponentProject, setSourceComponentProject] = useState(null);
  const clipboardRef = useRef(null);
  const pasteCountRef = useRef(0);
  const [showParams, setShowParams] = useState(false);
  const [debug, setDebug] = useState(null);
  const [recordingDock, setRecordingDock] = useState(null);
  // 仅冻结工程编辑。保留调试所需的编辑租约，绝不把只读画布当作失去租约。
  const canEdit = editLease.canEdit && !debug;
  const debugging = !!debug;
  const [showLesson, setShowLesson] = useState(false);
  const [lessonResult, setLessonResult] = useState(null);
  const [lessonChecking, setLessonChecking] = useState(false);
  const [resourceRequest, setResourceRequest] = useState(null);
  const [componentSchemaRevision, setComponentSchemaRevision] = useState(0);
  const currentProjectRef = useRef(current);
  currentProjectRef.current = current;
  const [nodeNotes, setNodeNotes] = useState({});
  const [nodeReading, setNodeReading] = useState(null);
  const [nodeNotesDirty, setNodeNotesDirty] = useState(false);
  const [documentVersion, setDocumentVersion] = useState(0);
  const [leftTab, setLeftTab] = useState('palette'); // 'palette' | 'tree' | 'notes'
  const [leftOpen, setLeftOpen] = useState(true);   // 组件库
  const [leftWidth, setLeftWidth] = useState(() => {
    try {
      const v = parseInt(localStorage.getItem('orpheus.leftWidth') || '', 10);
      if (Number.isFinite(v)) return Math.min(480, Math.max(160, v));
    } catch (e) {
      /* ignore */
    }
    return 200;
  });
  const [rightOpen, setRightOpen] = useState(true); // 参数面板/子组件面板
  const [driveDisplay, setDriveDisplay] = useState('labels');
  const [canvasStyleId, setCanvasStyleId] = useState(readCanvasStyle);
  const canvasStyle = resolveCanvasStyle(canvasStyleId);
  const changeCanvasStyle = (id) => {
    const style = resolveCanvasStyle(id);
    setCanvasStyleId(style.id);
    try { localStorage.setItem(CANVAS_STYLE_KEY, style.id); } catch (_) { /* 本地存储不可用时仍可切换。 */ }
  };
  const [highlightedExport, setHighlightedExport] = useState(null);
  // 「控制链路」显示开关（持久化）：关闭时控制 handle/控制边完全不渲染
  const [showControlLinks, setShowControlLinks] = useState(() => {
    try {
      return localStorage.getItem('orpheus.showControlLinks') === '1';
    } catch (e) {
      return false;
    }
  });
  const distillFileRef = useRef(null);
  const [status, setStatus] = useState('未连接后端');
  const [logs, setLogs] = useState([]); // 控制台历史：[{id, title, lines, time}]
  const logSeq = useRef(0);
  // setLog 保留原有调用形态：传条目追加到控制台历史；传 null 清空历史。
  const setLog = useCallback((entry) => {
    if (entry === null) { setLogs([]); return; }
    logSeq.current += 1;
    setLogs((prev) => [...prev.slice(-49), { ...entry, id: logSeq.current, time: new Date() }]);
    setBottomTab('console');
    setLogCollapsed(false);
  }, []);
  const [bottomTab, setBottomTab] = useState('console'); // console | outputs
  const [outputs, setOutputs] = useState([]);
  const [generatedInfo, setGeneratedInfo] = useState(null); // {path, url} 生成工程位置与下载链接
  const [idMap, setIdMap] = useState([]); // 编译响应携带的数据点 ID 表（0x ID / 用途/形式/类型）
  const [deviceOptions, setDeviceOptions] = useState([{ value: '', label: '默认设备' }]);
  const [rt, setRt] = useState({ running: false, logs: [], probes: {} });
  const [logCollapsed, setLogCollapsed] = useState(false);
  const [logHeight, setLogHeight] = useState(180);
const { screenToFlowPosition, getNode, getZoom, setCenter, fitBounds } = useReactFlow();

  // drag the log panel header vertically to resize it
  const onLogDragStart = useCallback(
    (e) => {
      e.preventDefault();
      const startY = e.clientY;
      const startH = logHeight;
      const onMove = (ev) =>
        setLogHeight(Math.min(window.innerHeight * 0.6, Math.max(80, startH + (startY - ev.clientY))));
      const onUp = () => {
        window.removeEventListener('mousemove', onMove);
        window.removeEventListener('mouseup', onUp);
      };
      window.addEventListener('mousemove', onMove);
      window.addEventListener('mouseup', onUp);
    },
    [logHeight]
  );

  const rtRef = useRef(rt);
  const rtPollEpochRef = useRef(0);
  rtRef.current = rt;

  const paramCtx = useMemo(
    () => ({ projectName: current, dynamicOptions: { devices: deviceOptions } }),
    [current, deviceOptions]
  );

  const dirtyRef = useRef(dirty);
  dirtyRef.current = dirty;
  const pendingSaveRef = useRef(Promise.resolve());
  const snapshotRef = useRef(null);
  const saveBusyRef = useRef(false);
  const layoutPendingRef = useRef(0);
  const draggingRef = useRef(false);
  const dragPositionsRef = useRef(new Map());

  const fullCatalog = useMemo(() => mergedCatalog(catalog, subsMeta), [catalog, subsMeta]);
  const catalogById = useMemo(
    () => Object.fromEntries(fullCatalog.map((c) => [c.id, c])),
    [fullCatalog]
  );
  const view = views[activeView] || EMPTY_VIEW;
  const viewPath = useMemo(
    () => resolveViewPath(views, activeView, viewPaths[activeView]), [views, activeView, viewPaths]
  );
  const flowMode = doc?.flow_mode || 'dataflow';
  const nodesInitialized = useNodesInitialized();
  const initializedViewRef = useRef('');
  const activeSubId = activeView === 'main' ? null : subIdOf(activeView);
  const activeSub = activeSubId ? subsMeta.find((s) => s.id === activeSubId) : null;
  const interfaceDocument = useMemo(() => doc ? viewsToDoc(views, subsMeta, doc) : null,
    [views, subsMeta, doc]);
  const portInterfaces = usePortInterfaces(current, interfaceDocument, activeView, componentSchemaRevision);

  // Stable key for per-node notes: main graph uses node id; subcomponent views
  // use "sub:<subId>/<nodeId>" to avoid collisions when the same id appears in
  // multiple subgraphs.
  const nodeNoteKey = (viewKey, nodeId) =>
    viewKey === 'main' ? nodeId : `${viewKey}/${nodeId}`;

  const updateView = useCallback((key, updater) => {
    setViews((prev) => ({ ...prev, [key]: updater(prev[key] || EMPTY_VIEW) }));
  }, []);

  useEffect(() => {
    const viewKey = `${current || 'empty'}:${activeView}`;
    if (debug?.component || !nodesInitialized || !view.nodes.length || initializedViewRef.current === viewKey) return;
    initializedViewRef.current = viewKey;
    updateView(activeView, (currentView) => ({
      ...currentView,
      nodes: currentView.nodes.map((node) => ({ ...node })),
    }));
  }, [activeView, current, debug?.component, nodesInitialized, updateView, view.nodes.length]);

  // ---------------------------------------------------------- data loading

  const refreshProjects = useCallback(async () => {
    try {
      setProjects(await api.listProjects());
    } catch (e) {
      setStatus(`后端连接失败: ${api.errorDetail(e)}`);
    }
  }, []);

  const startLoading = useCallback((name, stage = 'fetch') => {
    loadControllerRef.current?.abort();
    const controller = new AbortController();
    loadControllerRef.current = controller;
    setLoading({ name, stage, startedAt: Date.now(), completed: 0, total: stage === 'bootstrap' ? 3 : 2 });
    return controller;
  }, []);

  const reportLoading = useCallback((controller, progress) => {
    if (loadControllerRef.current !== controller || controller.signal.aborted) return;
    setLoading((previous) => previous ? { ...previous, ...progress } : previous);
  }, []);

  const failLoading = useCallback((controller, message) => {
    if (loadControllerRef.current !== controller || controller.signal.aborted) return;
    controller.abort();
    loadControllerRef.current = null;
    setLoading(null);
    setStatus(message);
  }, []);

  const loadDocument = useCallback(async (name, document, comps, controller, notes, revision, preserveView) => {
    const { views: v, subsMeta: sm } = await docToViewsAsync(document, comps, {
      signal: controller.signal,
      onProgress: (progress) => reportLoading(controller, { stage: 'convert', ...progress }),
    });
    if (loadControllerRef.current !== controller || controller.signal.aborted) return;
    snapshotRef.current = { name, revision };
    dragPositionsRef.current.clear();
    draggingRef.current = false;
    setExternalChange(false);
    setCatalog(comps);
    setCurrent(name);
    setDoc(document);
    setViews(v);
    setSubsMeta(sm);
    setOpenTabs((tabs) => preserveView ? tabs.filter((key) => v[key]) : ['main']);
    setActiveView((key) => preserveView && v[key] ? key : 'main');
    if (!preserveView) setViewPaths({});
    setSelectedId(null);
    setSelectedIds([]);
    setDirty(false);
    setNodeNotesDirty(false);
    setShowSettings(false);
    setSourceComponentProject(null);
    setShowParams(false);
    if (!preserveView) setDocumentVersion((version) => version + 1);
    setNodeNotes(notes.notes || {});
    setNodeReading(null);
    if (!preserveView) {
      setOutputs([]);
      setGeneratedInfo(null);
      setIdMap([]);
      setLog(null);
      setRt({ running: false, logs: [], probes: {} });
    }
    reportLoading(controller, { stage: 'render', nodeCount: v.main.nodes.length });
  }, [reportLoading]);

  const fetchProject = useCallback(async (name, controller, preserveView = false) => {
    reportLoading(controller, { name, stage: 'fetch', completed: 0, total: 3 });
    let completed = 0;
    const received = (value) => {
      reportLoading(controller, { completed: ++completed });
      return value;
    };
    const config = { signal: controller.signal };
    const [{ document, revision }, projectComponents, notes] = await Promise.all([
      api.getProjectSnapshot(name, config).then(received),
      api.listProjectComponents(name, config).then(received),
      api.getNodeNotes(name, config).then(received),
    ]);
    await loadDocument(name, document, projectComponents, controller, notes, revision, preserveView);
  }, [loadDocument, reportLoading]);

  const openProject = useCallback(
    async (name) => {
      const controller = startLoading(name);
      try {
        if (canEditRef.current && current && current !== name && rt.running) {
          await api.rtStop(current);
        }
        await fetchProject(name, controller);
      } catch (e) {
        failLoading(controller, `打开工程失败: ${api.errorDetail(e)}`);
      }
    },
    [current, fetchProject, failLoading, rt.running, startLoading, canEditRef]
  );

  useEffect(() => {
    const controller = startLoading(null, 'bootstrap');
    (async () => {
      try {
        let completed = 0;
        const received = (value) => {
          reportLoading(controller, { completed: ++completed });
          return value;
        };
        const config = { signal: controller.signal };
        const [comps, projs, exs] = await Promise.all([
          api.listComponents(config).then(received),
          api.listProjects(config).then(received),
          api.listExamples(config).then(received),
        ]);
        if (controller.signal.aborted) return;
        setCatalog(comps);
        setProjects(projs);
        setExamples(exs);
        setStatus('后端已连接');
        // best-effort device enumeration (needs rt_host built)
        api
          .listDevices()
          .then((d) => {
            const opts = [{ value: '', label: '默认设备' }];
            for (const x of d.capture || []) {
              opts.push({ value: x.name, label: `采集：${x.name}` });
            }
            for (const x of d.playback || []) {
              opts.push({ value: x.name, label: `播放：${x.name}` });
            }
            setDeviceOptions(opts);
          })
          .catch(() => {});
        if (projs.length > 0) {
          await fetchProject(projs[0].name, controller);
        } else {
          loadControllerRef.current = null;
          setLoading(null);
        }
      } catch (e) {
        failLoading(controller, `后端连接失败: ${api.errorDetail(e)}（请先运行 orpheus-cli serve）`);
      }
    })();
    return () => controller.abort();
  }, [failLoading, fetchProject, reportLoading, startLoading]);

  useEffect(() => () => loadControllerRef.current?.abort(), []);

  const reloadCurrent = useCallback(async () => {
    if (!current || loadControllerRef.current || saveBusyRef.current || layoutPendingRef.current) return;
    const controller = startLoading(current);
    try {
      await fetchProject(current, controller, true);
    } catch (error) {
      failLoading(controller, `重新加载失败: ${api.errorDetail(error)}`);
    }
  }, [current, startLoading, fetchProject, failLoading]);

  useEffect(() => {
    if (!current || loading || externalChange) return undefined;
    const controller = new AbortController();
    let checking = false;
    const timer = setInterval(async () => {
      if (checking || loadControllerRef.current || saveBusyRef.current
          || layoutPendingRef.current || draggingRef.current) return;
      checking = true;
      const snapshot = snapshotRef.current;
      try {
        const { revision } = await api.getProjectRevision(current, { signal: controller.signal });
        if (controller.signal.aborted || snapshot !== snapshotRef.current
            || loadControllerRef.current || saveBusyRef.current || layoutPendingRef.current
            || draggingRef.current || revision === snapshot?.revision) return;
        if (debugging || dirtyRef.current || nodeNotesDirty) {
          setExternalChange(true);
          setStatus('检测到磁盘更新，已暂停自动保存；当前草稿仍保留。');
        } else {
          await reloadCurrent();
        }
      } catch (error) {
        if (!controller.signal.aborted) setStatus(`检查工程更新失败: ${api.errorDetail(error)}`);
      } finally {
        checking = false;
      }
    }, 1500);
    return () => { controller.abort(); clearInterval(timer); };
  }, [current, loading, externalChange, nodeNotesDirty, reloadCurrent, debugging]);

  useEffect(() => {
    if (loading?.stage !== 'render' || (view.nodes.length && !nodesInitialized)) return undefined;
    const controller = loadControllerRef.current;
    let frame = requestAnimationFrame(() => {
      frame = requestAnimationFrame(() => {
        if (loadControllerRef.current !== controller || controller.signal.aborted) return;
        loadControllerRef.current = null;
        setLoading(null);
        setStatus(`已打开工程 ${current}`);
      });
    });
    return () => cancelAnimationFrame(frame);
  }, [current, loading, nodesInitialized, view.nodes.length]);

  // reflect note presence on React Flow nodes (used for the 📝 badge)
  useEffect(() => {
    setViews((prev) => {
      const next = {};
      let changed = false;
      for (const [key, v] of Object.entries(prev)) {
        const nodes = v.nodes.map((nd) => {
          const hasNote = !!nodeNotes[nodeNoteKey(key, nd.id)];
          if (nd.data?.hasNote === hasNote) return nd;
          changed = true;
          return { ...nd, data: { ...nd.data, hasNote } };
        });
        next[key] = { ...v, nodes };
      }
      return changed ? next : prev;
    });
  }, [nodeNotes, nodeNoteKey]);

  // poll realtime session status (logs + probe values) while it is running
  useEffect(() => {
    if (!rt.running || rt.stopping || !current) return undefined;
    let cancelled = false;
    let polling = false;
    const epoch = rtPollEpochRef.current;
    const timer = setInterval(async () => {
      if (polling) return;
      polling = true;
      try {
        const s = await api.rtStatus(current);
        if (cancelled || epoch !== rtPollEpochRef.current) return;
        // process just died while we thought it was running: surface the reason
        if (!s.running && rtRef.current.running) {
          setLogCollapsed(false);
          setLog({
            title: s.exit_code === 0 ? '实时会话已结束' : `实时进程异常退出 (code ${s.exit_code})`,
            lines: (s.logs || []).slice(-20),
          });
          setStatus(
            s.exit_code === 0 ? '实时会话已结束' : `实时进程异常退出 (code ${s.exit_code})，原因见日志`
          );
          // 离线实时播放结束后刷新产物列表（wav_out 在宿主退出时落盘）
          api
            .listProjectFiles(current)
            .then((files) => {
              const outs = (files || []).filter((f) => (f.path || '').startsWith('outputs/'));
              if (outs.length) setOutputs(outs.map((f) => f.path));
            })
            .catch(() => {});
        }
        setRt((previous) => mergeRuntimeSnapshot(previous, s));
        if (Object.keys(s.probes || {}).length > 0) {
          setViews((prev) => {
            const next = {};
            for (const [key, v] of Object.entries(prev)) {
              next[key] = {
                ...v,
                nodes: v.nodes.map((nd) =>
                  s.probes[nd.id] ? { ...nd, data: { ...nd.data, probe: s.probes[nd.id] } } : nd
                ),
              };
            }
            return next;
          });
        }
      } catch {
        /* ignore transient poll errors */
      } finally {
        polling = false;
      }
    }, 250);
    return () => { cancelled = true; clearInterval(timer); };
  }, [rt.running, rt.stopping, current]);

  // keep sub-instance node ports in sync with subcomponent definitions
  useEffect(() => {
    setViews((prev) => {
      const next = {};
      for (const [key, v] of Object.entries(prev)) {
        next[key] = {
          ...v,
          nodes: v.nodes.map((n) => {
            if (!isSubRef(n.data.component)) return n;
            const sub = subsMeta.find((s) => s.id === subIdOf(n.data.component));
            if (!sub) return n;
            return {
              ...n,
              data: {
                ...n.data,
                ports: resolvePorts(subCatalogEntry(sub), n.data.params),
              },
            };
          }),
        };
      }
      return next;
    });
  }, [subsMeta]);

  // ---------------------------------------------------------- save

  const persistDocument = useCallback(async (document) => {
    if (!canEditRef.current || !current || externalChange || saveBusyRef.current
        || loadControllerRef.current) return false;
    saveBusyRef.current = true;
    setSaving(true);
    try {
      setDoc(document);
      setDirty(false);
      dirtyRef.current = false;
      const token = api.getEditToken();
      const request = pendingSaveRef.current
        .catch(() => {})
        .then(async () => {
          const snapshot = snapshotRef.current;
          if (snapshot?.name !== current || !snapshot.revision) throw new Error('缺少工程版本，请重新加载。');
          const result = await api.saveProject(current, document, snapshot.revision, token);
          if (snapshotRef.current === snapshot) snapshotRef.current = { ...snapshot, revision: result.revision };
        });
      pendingSaveRef.current = request;
      await request;
      setStatus(`已保存 ${current} · ${new Date().toLocaleTimeString()}`);
      return true;
    } catch (e) {
      if (e.response?.status === 412) setExternalChange(true);
      setDirty(true);
      dirtyRef.current = true;
      setStatus(`保存失败: ${api.errorDetail(e)}`);
      return false;
    } finally {
      saveBusyRef.current = false;
      setSaving(false);
    }
  }, [current, externalChange, canEditRef]);

  const doSave = useCallback(() => doc && persistDocument(viewsToDoc(views, subsMeta, doc)),
    [doc, persistDocument, views, subsMeta]);

  // debounced auto-save: fire 1.5s after the last edit while dirty
  useEffect(() => {
    if (!canEdit || !dirty || !autoSave || !current || loading || externalChange || saving) return undefined;
    const timer = setTimeout(doSave, AUTOSAVE_DELAY_MS);
    return () => clearTimeout(timer);
  }, [canEdit, dirty, autoSave, current, doSave, loading, externalChange, saving]);

  // debounced auto-save for per-node notes sidecar
  useEffect(() => {
    if (!canEdit || !nodeNotesDirty || !current || loading || externalChange) return undefined;
    const timer = setTimeout(async () => {
      const token = api.getEditToken();
      try {
        await api.saveNodeNotes(current, nodeNotes);
        if (token && token === api.getEditToken()) setNodeNotesDirty(false);
      } catch (e) {
        if (token === api.getEditToken()) setStatus(`节点笔记保存失败: ${api.errorDetail(e)}`);
      }
    }, AUTOSAVE_DELAY_MS);
    return () => clearTimeout(timer);
  }, [canEdit, nodeNotesDirty, current, nodeNotes, loading, externalChange]);

  // Ctrl+S
  useEffect(() => {
    const onKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 's') {
        e.preventDefault();
        if (!debugging) doSave();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [doSave, debugging]);

  // ---------------------------------------------------------- editing

  const savePositions = useCallback((positions) => {
    if (!current || !Object.keys(positions).length) return;
    layoutPendingRef.current += 1;
    const request = pendingSaveRef.current.catch(() => {}).then(async () => {
      const result = await api.saveCanvasPositions(current, activeView, positions);
      const snapshot = snapshotRef.current;
      if (snapshot?.name === current && snapshot.revision === result.previous_revision) {
        snapshotRef.current = { ...snapshot, revision: result.revision };
      }
    });
    pendingSaveRef.current = request;
    request.catch((error) => setStatus(`布局未保存: ${api.errorDetail(error)}`))
      .finally(() => { layoutPendingRef.current -= 1; });
  }, [current, activeView]);

  const saveViewPositions = useCallback((moved) => {
    const graph = activeView === 'main' ? doc?.graph
      : doc?.subcomponents?.find((sub) => subViewKey(sub.id) === activeView)?.graph;
    const existing = new Map(graph?.nodes.map((node) => [node.id, node.component]));
    const positions = {};
    for (const { id, position } of moved) {
      const component = existing.get(id)
        ?? (activeView === 'main' && doc?.bridges?.some((bridge) => bridge.id === id) ? '@bridge' : null);
      if (component && position) {
        positions[id] = { component, position: { x: Math.round(position.x), y: Math.round(position.y) } };
      }
    }
    savePositions(positions);
  }, [activeView, doc, savePositions]);

  const [arranging, setArranging] = useState(false);
  const layoutContextRef = useRef(null);
  useLayoutEffect(() => {
    layoutContextRef.current = { current, activeView, view, blocked: loading || saving || externalChange };
    return () => { layoutContextRef.current = null; };
  }, [activeView, current, externalChange, loading, saving, view]);

  const autoLayout = useCallback(async () => {
    if (!current || arranging || loading || saving || externalChange || draggingRef.current || !nodesInitialized) return;
    const measured = view.nodes.map((node) => getNode(node.id));
    if (measured.some((node) => !node?.width || !node.height)) {
      setStatus('节点尺寸尚未就绪，暂不能自动排布。');
      return;
    }
    const sized = view.nodes.map((node, index) => ({
      ...node, width: measured[index].width, height: measured[index].height,
    }));
    const onSamePage = () => layoutContextRef.current?.current === current
      && layoutContextRef.current.activeView === activeView;
    setArranging(true);
    try {
      const { positions, bounds } = await layoutCanvas(sized, view.edges);
      if (!onSamePage()) return;
      if (layoutContextRef.current.blocked || draggingRef.current
        || !sameLayoutInput(view, layoutContextRef.current.view)) {
        setStatus('画布已变化，本次自动排布已取消。');
        return;
      }
      const moved = view.nodes.flatMap(({ id, position }) => {
        const next = positions.get(id);
        return next.x === position.x && next.y === position.y ? [] : [{ id, position: next }];
      });
      if (moved.length) {
        updateView(activeView, (v) => ({
          ...v,
          nodes: v.nodes.map((node) => ({ ...node, position: positions.get(node.id) ?? node.position })),
        }));
        saveViewPositions(moved);
      }
      fitBounds(bounds, { padding: 0.12 });
    } catch (error) {
      if (onSamePage()) setStatus(`自动排布失败: ${api.errorDetail(error)}`);
    } finally {
      if (layoutContextRef.current) setArranging(false);
    }
  }, [activeView, arranging, current, externalChange, fitBounds, getNode, loading, nodesInitialized, saveViewPositions,
    saving, updateView, view]);

  const onNodesChange = useCallback(
    (changes) => {
      if (debugging) changes = changes.filter((c) => c.type === 'select' || c.type === 'dimensions');
      else if (!canEditRef.current) changes = changes.filter((change) => ['select', 'dimensions', 'position'].includes(change.type));
      if (!changes.length) return;
      const removed = changes.filter((c) => c.type === 'remove').map((c) => c.id);
      updateView(activeView, (v) => {
        const gone = new Set(removed);
        let nodes = applyNodeChanges(changes, v.nodes);
        if (gone.size) nodes = stripAlters(nodes, gone);
        return {
          nodes,
          edges: gone.size
            ? removeFlowEdgesForNodes(v.nodes, v.edges, gone)
            : v.edges,
        };
      });
      if (removed.length) {
        if (activeView === 'main') setDoc((previous) => withoutLocalSlots(previous, new Set(removed)));
        setSelectedIds((ids) => ids.filter((id) => !removed.includes(id)));
        if (removed.includes(selectedId)) setSelectedId(null);
        setDirty(true);
      }
      if (changes.some((c) => c.type === 'add')) setDirty(true);
      const moved = changes.filter((c) => c.type === 'position');
      if (!moved.length) return;
      draggingRef.current = moved.some((change) => change.dragging);
      if (draggingRef.current) {
        for (const change of moved) {
          if (change.position) dragPositionsRef.current.set(change.id, change.position);
        }
        return;
      }
      saveViewPositions(moved.map((change) => {
        const position = change.position || dragPositionsRef.current.get(change.id);
        dragPositionsRef.current.delete(change.id);
        return { id: change.id, position };
      }));
    },
    [activeView, selectedId, updateView, canEditRef, saveViewPositions, debugging]
  );

  /** 显式删除选中节点（多选/单选通用；连边一并清理）。 */
  const deleteSelected = useCallback(() => {
    if (!canEditRef.current) return;
    const ids = selectedIds.filter((id) => view.nodes.some((n) => n.id === id));
    if (!ids.length) return;
    const gone = new Set(ids);
    updateView(activeView, (v) => ({
      nodes: stripAlters(
        v.nodes.filter((n) => !ids.includes(n.id)),
        gone
      ),
      edges: removeFlowEdgesForNodes(v.nodes, v.edges, gone),
    }));
    setSelectedIds([]);
    setSelectedId(null);
    setDirty(true);
  }, [selectedIds, view, activeView, updateView, canEditRef]);

  /** 设为替代组：合并选中节点已有的 alter 组与新选中集合，组内成员互相声明。 */
  const makeAlterGroup = useCallback(() => {
    const selected = new Set(selectedIds.filter((id) => view.nodes.some((n) => n.id === id)));
    if (selected.size < 2) return;
    // 并集 = 选中节点 ∪ 它们已有组的全部成员（支持把新节点并入已有组）
    const union = new Set(selected);
    for (const n of view.nodes) {
      if (selected.has(n.id)) {
        for (const a of n.data.alters || []) union.add(a);
      }
    }
    const members = view.nodes.filter((n) => union.has(n.id));
    if (members.length < 2) return;
    // 轻量提示：组内组件端口集合应一致（后端编译时是最终裁判，此处仅提示不阻止）
    const resolved = members.map((node) => portInterfaces?.nodes?.[node.id]);
    if (resolved.every((node) => node?.status === 'resolved')
      && resolved.some((node) => portSetSignature(node.ports) !== portSetSignature(resolved[0].ports))) {
      window.alert('提示：选中节点的接口（端口集合）不一致，编译将报错。\n仍已设为替代组，请确认各成员组件端口一致。');
    }
    const ids = members.map((n) => n.id).sort();
    updateView(activeView, (v) => ({
      ...v,
      nodes: v.nodes.map((n) =>
        union.has(n.id)
          ? { ...n, data: { ...n.data, alters: ids.filter((id) => id !== n.id) } }
          : n
      ),
    }));
    setDirty(true);
    setStatus(`已设替代组（${ids.length} 个成员）：${ids.join('、')}`);
  }, [selectedIds, view, activeView, updateView, portInterfaces]);

  /** 解除替代组：清空选中节点所在组的全部成员 alters（组内未选中成员一并清，保持对称）。 */
  const clearAlterGroup = useCallback(() => {
    const selected = new Set(selectedIds.filter((id) => view.nodes.some((n) => n.id === id)));
    const clearIds = new Set();
    for (const n of view.nodes) {
      if (selected.has(n.id) && (n.data.alters || []).length) {
        clearIds.add(n.id);
        for (const a of n.data.alters) clearIds.add(a);
      }
    }
    if (!clearIds.size) return;
    updateView(activeView, (v) => ({
      ...v,
      nodes: v.nodes.map((n) =>
        clearIds.has(n.id) ? { ...n, data: { ...n.data, alters: [] } } : n
      ),
    }));
    setDirty(true);
    setStatus(`已解除替代组（${clearIds.size} 个成员）`);
  }, [selectedIds, view, activeView, updateView]);

  const onEdgesChange = useCallback(
    (changes) => {
      if (debugging || !canEditRef.current) changes = changes.filter((change) => change.type === 'select');
      updateView(activeView, (v) => ({ ...v, edges: applyEdgeChanges(changes, v.edges) }));
      if (changes.some((c) => ['remove', 'add'].includes(c.type))) setDirty(true);
    },
    [activeView, updateView, canEditRef, debugging]
  );

  useEffect(() => {
    if (debugging) return undefined;
    const onKey = (event) => {
      if (!(event.ctrlKey || event.metaKey) || event.altKey || !current) return;
      if (event.target?.closest?.('input, textarea, select, [contenteditable="true"]')) return;
      const selection = window.getSelection();
      if (selection && !selection.isCollapsed && selection.toString()) return;
      const key = event.key.toLowerCase();
      if (key === 'c' && selectedIds.length) {
        event.preventDefault();
        clipboardRef.current = copyFlowSelection(view, selectedIds);
        pasteCountRef.current = 0;
        setStatus(`已复制 ${clipboardRef.current.nodes.length} 个节点及内部连线`);
      } else if (key === 'v' && clipboardRef.current?.nodes.length) {
        if (!canEditRef.current) return;
        event.preventDefault();
        pasteCountRef.current += 1;
        const pasted = pasteFlowSelection(view, clipboardRef.current, pasteCountRef.current * 40);
        updateView(activeView, () => pasted);
        const ids = pasted.nodes.filter((node) => node.selected).map((node) => node.id);
        setSelectedIds(ids);
        setSelectedId(ids.length === 1 ? ids[0] : null);
        setDirty(true);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [activeView, current, selectedIds, updateView, view, canEditRef, debugging]);

  const [connectingStep, setConnectingStep] = useState(null);
  const onConnect = useCallback(
    (params, replacedEdge = null) => {
      if (!canEditRef.current) return;
      const sequence = getNode(params.source)?.data.driveSequence;
      const step = sequence?.steps.find(({ id }) => id === params.sourceHandle);
      if (sequence && (step || params.sourceHandle === ADD_DRIVE_STEP)) {
        if (activeSub?.read_only) return;
        const previous = view.edges.find((edge) => edge.id === step?.id);
        if (previous?.target === params.target && previous.targetHandle === params.targetHandle) return;
        const nodes = view.nodes.map((node) => getNode(node.id) || node);
        const allowed = driveSequenceTargets(nodes, view.edges.filter((edge) => edge !== previous), params.source)
          .some(({ node, port }) => node === params.target && port === params.targetHandle);
        if (!allowed) {
          setStatus('未连接 Step：请选择未被驱动且不会形成循环的处理入口');
          return;
        }
        const edge = {
          ...params, sourceHandle: 'out', type: 'drive',
          id: `ed-${params.source}:out-${params.target}:${params.targetHandle}`,
        };
        updateView(activeView, (v) => ({ ...v, edges: previous
          ? v.edges.map((item) => item.id === previous.id ? { ...item, ...edge } : item)
          : addEdge(edge, v.edges) }));
        setDirty(true);
        return;
      }
      const remainingEdges = view.edges.filter((edge) => edge.id !== replacedEdge?.id);
      const replaceOrAdd = (edge) => updateView(activeView, (v) => ({
        ...v,
        edges: addEdge(edge, v.edges.filter((existing) => existing.id !== replacedEdge?.id)),
      }));
      if (isDriveHandle(params.sourceHandle) || isDriveHandle(params.targetHandle)) {
        const error = validateDriveConnection(view.nodes, remainingEdges, params, flowMode);
        if (error) {
          setStatus(`执行连接被拒绝：${error}`);
          return;
        }
        replaceOrAdd(reconnectDriveEdge(replacedEdge, params));
        setDirty(true);
        setStatus('已连接驱动入口；后续沿计算数据链传播，声明边界截断');
        return;
      }
      // 控制引脚只能连控制引脚，音频引脚只能连音频引脚（交叉拒绝）
      const srcCtl = isControlHandle(params.sourceHandle);
      const dstCtl = isControlHandle(params.targetHandle);
      if (srcCtl !== dstCtl) {
        setStatus('控制引脚只能与控制引脚相连（不能与音频引脚交叉连接）');
        return;
      }
      // an input pin may be driven by exactly one wire（控制目标引脚同样独占）
      const occupied = remainingEdges.some(
        (e) => e.target === params.target && e.targetHandle === params.targetHandle
      );
      if (occupied) {
        setStatus(`输入引脚 ${params.target}:${params.targetHandle} 已有连线（先删除原连线）`);
        return;
      }
      if (srcCtl) {
        if (params.sourceHandle === AUTO_PARAMETER_HANDLE) {
          const sourceNode = view.nodes.find((node) => node.id === params.source);
          const target = controlEndpointInfo(view.nodes, params.target, params.targetHandle);
          const inferred = scalarParameterHandle(target?.schema.type);
          if (!isParameterValueSource(sourceNode?.data.component) || !inferred) {
            setStatus('自动参数输出仅支持浮点、整数或布尔标量');
            return;
          }
          params = { ...params, sourceHandle: inferred };
        }
        // 控制连接：control_source → bindable，类型/形状/更新策略静态校验
        const err = validateControlConnection(view.nodes, params);
        if (err) {
          setStatus(`控制连接被拒绝：${err}`);
          return;
        }
        const id = `ec-${params.source}:${ctlParamId(params.sourceHandle)}-${params.target}:${ctlParamId(params.targetHandle)}`;
        replaceOrAdd({ ...params, id, type: 'control' });
      } else {
        const error = validateTriggerConnection(view.nodes, params);
        if (error) {
          setStatus(`接口连接被拒绝：${error}`);
          return;
        }
        replaceOrAdd(params);
      }
      setDirty(true);
    },
    [activeView, activeSub?.read_only, getNode, updateView, view.edges, view.nodes, flowMode, canEditRef]
  );

  const onConnectStart = useCallback((_event, connection) => {
    const sequence = getNode(connection.nodeId)?.data.driveSequence;
    if (connection.handleType === 'source' && sequence && (connection.handleId === ADD_DRIVE_STEP
      || sequence.steps.some(({ id }) => id === connection.handleId))) setConnectingStep(connection);
  }, [getNode]);

  const onConnectEnd = useCallback(() => {
    setConnectingStep(null);
  }, []);

  const onDragOver = useCallback((event) => {
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
  }, []);

  const onDrop = useCallback(
    (event) => {
      event.preventDefault();
      if (!canEditRef.current) return;
      const componentId = event.dataTransfer.getData('application/orpheus-component');
      const comp = catalogById[componentId];
      if (!comp) return;
      if (comp.bridge_config && activeView !== 'main') {
        setStatus('访问桥属于工程部署配置，只能放在主图');
        return;
      }
      if (componentId === activeView) {
        setStatus('子组件不能包含自身');
        return;
      }
      const short = isSubRef(componentId) ? subIdOf(componentId) : componentId.split('.').pop();
      const id = uniqueNodeId(view.nodes, short);
      const params = defaultParams(comp);
      if (['orpheus.builtin.task_source', 'orpheus.builtin.buffer_source'].includes(componentId)
        && flowMode !== 'task_sequence') {
        setDoc((previous) => ({ ...previous, flow_mode: 'task_sequence' }));
        setStatus('已启用显式驱动：按接口的驱动入口和编号出口连线');
      }
      const position = screenToFlowPosition({ x: event.clientX, y: event.clientY });
      updateView(activeView, (v) => ({
        ...v,
        nodes: [
          ...v.nodes.map((node) => ({ ...node, selected: false })),
          {
            id,
            type: 'orpheus',
            selected: true,
            position,
            data: {
              label: id,
              component: componentId,
              params,
              task: doc?.tasks?.[0]?.id || 'default',
              clockSource: !!comp.clock_source,
              declaredInterfaces: !!comp.declared_interfaces,
              ports: resolvePorts(comp, params),
              manifestPorts: comp.ports || [],
              parameters: comp.parameters || [],
              bulkSlots: comp.bulk_slots || [],
              platforms: comp.platforms || [],
              bridgeConfig: !!comp.bridge_config,
              packageType: comp.package_type || 'source',
              todos: componentId === PLACEHOLDER_ID ? [newTodo()] : [],
            },
          },
        ],
      }));
      setSelectedId(id);
      setSelectedIds([id]);
      setDirty(true);
    },
    [catalogById, activeView, view.nodes, screenToFlowPosition, updateView, doc, flowMode, canEditRef]
  );

  const onParamChange = useCallback(
    (paramId, value) => {
      if (!canEditRef.current) return;
      const editedNode = view.nodes.find((nd) => nd.id === selectedId);
      const schema = editedNode?.data.parameters?.find((p) => p.id === paramId);
      if (schema && !canEditDesignParameter(schema, editedNode.data)) return;
      // live-push to the running realtime session (unless recompile is required)
      if (rtRef.current.running && current && selectedId) {
        const node = view.nodes.find((nd) => nd.id === selectedId);
        const schema = (node?.data.parameters || []).find((p) => p.id === paramId);
        if (schema && schema.update_policy !== 'restart_required') {
          api.rtSetParam(current, selectedId, paramId, value).catch(() => {});
        } else if (schema) {
          setStatus(`参数 ${paramId} 需重新编译，实时会话中不生效`);
        }
      }
      updateView(activeView, (v) => {
        const nodes = v.nodes.map((nd) => {
          if (nd.id !== selectedId) return nd;
          const params = { ...nd.data.params, [paramId]: value };
          // recompute pins: signature-affecting params (e.g. channels) change port count
          const comp = catalogById[nd.data.component];
          const ports = comp ? resolvePorts(comp, params) : nd.data.ports;
          return { ...nd, data: { ...nd.data, params, ports } };
        });
        // prune edges whose handle no longer exists on the edited node
        // （控制边 handle 为 ctl:<paramId>，不在 ports 列表里：跳过剪线，形状失配改由标红保留）
        const edited = nodes.find((n) => n.id === selectedId);
        const valid = new Set((edited?.data.ports || []).map((p) => p.id));
        const edges = v.edges.filter(
          (e) =>
            e.type === 'control' || isDriveEdge(e) ||
            (!(e.source === selectedId && !valid.has(e.sourceHandle)) &&
              !(e.target === selectedId && !valid.has(e.targetHandle)))
        );
        return { nodes, edges };
      });
      setDirty(true);
    },
    [activeView, selectedId, updateView, catalogById, canEditRef]
  );

  const onTaskChange = useCallback((nodeId, taskId) => {
    if (!canEditRef.current) return;
    updateView(activeView, (currentView) => ({
      ...currentView,
      nodes: currentView.nodes.map((node) => (
        node.id === nodeId ? { ...node, data: { ...node.data, task: taskId } } : node
      )),
    }));
    setDirty(true);
  }, [activeView, updateView, canEditRef]);

  const onTodosChange = useCallback((todos) => {
    if (!canEditRef.current) return;
    updateView(activeView, (currentView) => ({
      ...currentView,
      nodes: currentView.nodes.map((node) => node.id === selectedId
        ? { ...node, data: { ...node.data, todos } } : node),
    }));
    setDirty(true);
  }, [activeView, selectedId, updateView, canEditRef]);

  /** 参数面板专用：更新任意视图（主图/子组件标签）里某节点的参数，并在实时会话中即时推送。 */
  const onNodeParamChange = useCallback(
    (viewKey, nodeId, paramId, value, flatId) => {
      if (!canEditRef.current) return;
      const nd = (views[viewKey] && views[viewKey].nodes.find((n) => n.id === nodeId)) || null;
      const schema = (nd && nd.data.parameters || []).find((p) => p.id === paramId);
      if (schema && !canEditDesignParameter(schema, nd.data)) return;
      if (rtRef.current.running && current && schema) {
        if (schema.update_policy !== 'restart_required') {
          api.rtSetParam(current, flatId || nodeId, paramId, value).catch(() => {});
        } else {
          setStatus(`参数 ${paramId} 需重新编译，实时会话中不生效`);
        }
      }
      updateView(viewKey, (v) => {
        const nodes = v.nodes.map((n) => {
          if (n.id !== nodeId) return n;
          const params = { ...n.data.params, [paramId]: value };
          const comp = catalogById[n.data.component];
          const ports = comp ? resolvePorts(comp, params) : n.data.ports;
          return { ...n, data: { ...n.data, params, ports } };
        });
        const edited = nodes.find((n) => n.id === nodeId);
        const valid = new Set((edited && edited.data.ports || []).map((p) => p.id));
        // 同上：控制边不参与按端口的剪线（失配标红保留）
        const edges = v.edges.filter(
          (e) =>
            e.type === 'control' || isDriveEdge(e) ||
            (!(e.source === nodeId && !valid.has(e.sourceHandle)) &&
              !(e.target === nodeId && !valid.has(e.targetHandle)))
        );
        return { nodes, edges };
      });
      setDirty(true);
    },
    [views, current, updateView, catalogById, canEditRef]
  );

  const onComponentGenerated = useCallback(async (componentId, projectName) => {
    const components = await (projectName ? api.listProjectComponents(projectName) : api.listComponents());
    if (currentProjectRef.current !== projectName) return;
    const component = components.find((entry) => entry.id === componentId);
    setCatalog(components);
    if (component) setViews((previous) => Object.fromEntries(Object.entries(previous).map(([key, value]) => [key, {
      ...value, nodes: value.nodes.map((node) => node.data.component !== componentId ? node : {
        ...node, data: { ...node.data, missing: false,
          parameters: component.parameters || [], bulkSlots: component.bulk_slots || [],
          manifestPorts: component.ports || [], ports: resolvePorts(component, node.data.params),
          clockSource: !!component.clock_source, declaredInterfaces: !!component.declared_interfaces,
          packageType: component.package_type || 'source', blockers: component.blockers || [],
          platforms: component.platforms || [],
        },
      }),
    }])));
    setComponentSchemaRevision((version) => version + 1);
    setStatus('已刷新组件声明；现有实例参数、位置和连线保留，请检查变化后的接口。');
  }, []);

  /** 组件库与节点共用只读资源浏览器，实例附带当前参数。 */
  const handleShowResources = useCallback((componentId, instance = null) => {
    const id = componentId.replace(/^sub:/, '');
    const snapshot = doc ? viewsToDoc(views, subsMeta, doc) : null;
    const inlineDeclaration = snapshot?.subcomponents?.find((sub) => sub.id === id);
    setResourceRequest({ componentId, project: current,
      component: catalogById[componentId] || catalogById[id], inlineDeclaration, instance });
  }, [catalogById, current, doc, views, subsMeta]);

  /** 更新某个节点的实例笔记（保存在 node-notes.json，不写入 project.yaml）。 */
  const handleNodeNoteChange = useCallback(
    (viewKey, nodeId, text) => {
      if (!canEditRef.current) return;
      const key = nodeNoteKey(viewKey, nodeId);
      setNodeNotes((prev) => {
        const next = { ...prev };
        if (text && text.trim()) {
          next[key] = text;
        } else {
          delete next[key];
        }
        return next;
      });
      setNodeNotesDirty(true);
    },
    [nodeNoteKey, canEditRef]
  );

  const openNodeReading = useCallback((viewKey, nodeId, tab = 'notes', todoId = null, ownerDocument = document) => {
    setNodeReading({ project: current, viewKey, nodeId, tab, todoId, ownerDocument });
  }, [current]);

  /** 参数面板导入：把值写回各视图节点参数（含 Bulk 数组回写字符串），并在实时会话中推送非重启参数。 */
  const onImportApply = useCallback(
    (items) => {
      if (!canEditRef.current || !items.length) return;
      setViews((prev) => {
        const next = {};
        for (const [key, v] of Object.entries(prev)) {
          next[key] = {
            ...v,
            nodes: v.nodes.map((nd) => {
              const item = items.find((it) => it.viewKey === key && it.nodeId === nd.id);
              if (!item) return nd;
              const params = { ...nd.data.params };
              const allowed = (id) => nd.data.parameters?.some((p) => p.id === id && canEditDesignParameter(p, nd.data));
              for (const [k, val] of Object.entries(item.values || {})) {
                if (allowed(k)) params[k] = val;
              }
              for (const [k, arr] of Object.entries(item.bulk || {})) {
                if (allowed(k)) params[k] = Array.isArray(arr) ? arr.join(', ') : String(arr);
              }
              const comp = catalogById[nd.data.component];
              return {
                ...nd,
                data: { ...nd.data, params, ports: comp ? resolvePorts(comp, params) : nd.data.ports },
              };
            }),
          };
        }
        return next;
      });
      setDirty(true);
      if (rtRef.current.running && current) {
        for (const item of items) {
          for (const [k, val] of Object.entries(item.values || {})) {
            const nd = (views[item.viewKey] && views[item.viewKey].nodes.find((n) => n.id === item.nodeId)) || null;
            const schema = (nd && nd.data.parameters || []).find((p) => p.id === k);
            if (schema && canEditDesignParameter(schema, nd.data) && schema.update_policy !== 'restart_required') {
              api.rtSetParam(current, item.flatId, k, val).catch(() => {});
            }
          }
        }
      }
      setStatus(`已导入 ${items.length} 个节点的参数（含 Bulk 数据）`);
    },
    [views, current, catalogById, canEditRef]
  );

  const activateView = useCallback((viewKey, path) => {
    setHighlightedExport(null);
    if (path) setViewPaths((previous) => ({ ...previous, [viewKey]: path }));
    setOpenTabs((tabs) => tabs.includes(viewKey) ? tabs : [...tabs, viewKey]);
    setActiveView(viewKey);
    setSelectedId(null);
    setSelectedIds([]);
  }, []);

  const debugCanvas = useDebugCanvas({
    debug, setDebug, current, activeView: debug?.component ? 'main' : activeView, activateView, ready: nodesInitialized, canEdit: editLease.canEdit,
    path: viewPaths[activeView] === viewPath ? viewPath : null, externalChange,
  });

  const onLocateParam = useCallback(
    (viewKey, nodeId) => {
      activateView(viewKey);
      setSelectedId(nodeId);
      setShowParams(false);
    },
    [activateView]
  );

  /** 工程树定位：切到节点所在视图并选中该节点。 */
  const onLocateNode = useCallback((viewKey, nodeId, path) => {
    updateView(viewKey, (currentView) => ({
      ...currentView,
      nodes: currentView.nodes.map((node) => ({ ...node, selected: node.id === nodeId })),
    }));
    activateView(viewKey, path);
    setSelectedId(nodeId);
    setSelectedIds([nodeId]);
    setRightOpen(true);
  }, [activateView, updateView]);

  /** 左侧栏拖拽调宽：mousedown 后跟随鼠标移动，clamp 160..480，宽度持久化。 */
  useEffect(() => {
    try {
      localStorage.setItem('orpheus.leftWidth', String(leftWidth));
    } catch (e) {
      /* ignore */
    }
  }, [leftWidth]);

  // 控制链路显示开关持久化
  useEffect(() => {
    try {
      localStorage.setItem('orpheus.showControlLinks', showControlLinks ? '1' : '0');
    } catch (e) {
      /* ignore */
    }
  }, [showControlLinks]);

  const onLeftResizeStart = useCallback(
    (e) => {
      e.preventDefault();
      const startX = e.clientX;
      const startW = leftWidth;
      const onMove = (ev) => {
        setLeftWidth(Math.min(480, Math.max(160, startW + (ev.clientX - startX))));
      };
      const onUp = () => {
        document.removeEventListener('mousemove', onMove);
        document.removeEventListener('mouseup', onUp);
        document.body.style.cursor = '';
        document.body.style.userSelect = '';
      };
      document.addEventListener('mousemove', onMove);
      document.addEventListener('mouseup', onUp);
      document.body.style.cursor = 'col-resize';
      document.body.style.userSelect = 'none';
    },
    [leftWidth]
  );

  /** 参数面板：把数值数组写入实时会话的 BULK 槽（如 biquad_bank 系数）。 */
  const onWriteBulk = useCallback(
    async (flatId, key, values) => {
      if (!current || !rtRef.current.running) {
        setStatus('实时会话未运行，无法写入 Bulk 槽');
        return;
      }
      try {
        await api.rtWriteBulk(current, flatId, key, values);
        setStatus(`Bulk ${key} 已写入 ${flatId}（${values.length} 个值）`);
      } catch (e) {
        setStatus(`Bulk 写入失败: ${api.errorDetail(e)}`);
      }
    },
    [current]
  );

  /** 参数面板：按 32 位数据 ID 查询内存（内存透明），需实时会话运行。 */
  const onResolve = useCallback(
    async (nodeId, id) => {
      if (!current || !rtRef.current.running) {
        setStatus('实时会话未运行，无法解析地址');
        return;
      }
      try {
        const r = await api.rtResolve(current, id);
        setStatus(
          `ID 0x${id.toString(16).toUpperCase()} → ${r.node || ''} ${r.key || ''}：` +
            `${r.kind}/${r.form}，count=${r.count}，${r.byte_size} B，` +
            `base=${r.base} offset=${r.offset}`
        );
      } catch (e) {
        setStatus(`解析失败: ${api.errorDetail(e)}`);
      }
    },
    [current]
  );

  /** 参数面板：按 ID 读回 BULK active bank（高速大块读回）。 */
  const onReadBulk = useCallback(
    async (nodeId, id) => {
      if (!current || !rtRef.current.running) {
        setStatus('实时会话未运行，无法读回 Bulk');
        return;
      }
      try {
        const r = await api.rtReadBulkById(current, id);
        const vals = r.values || [];
        setStatus(
          `Bulk 0x${id.toString(16).toUpperCase()} 读回 ${vals.length} 个值：` +
            vals.slice(0, 8).join(', ') +
            (vals.length > 8 ? ', …' : '')
        );
      } catch (e) {
        setStatus(`Bulk 读回失败: ${api.errorDetail(e)}`);
      }
    },
    [current]
  );

  /** 预设保存在工程文档顶层 `presets` 字段，随正常保存流程持久化。 */
  const onSavePreset = useCallback((name, snapshot) => {
    setDoc((d) => {
      const base = d || {};
      const list = [...(base.presets || []).filter((x) => x.name !== name)];
      return { ...base, presets: [...list, { ...snapshot, name }] };
    });
    setDirty(true);
    setStatus(`已保存预设 ${name}`);
  }, []);

  const onDeletePreset = useCallback((name) => {
    setDoc((d) => {
      const base = d || {};
      return { ...base, presets: (base.presets || []).filter((x) => x.name !== name) };
    });
    setDirty(true);
    setStatus(`已删除预设 ${name}`);
  }, []);

  const onDeleteNode = useCallback(
    (nodeId) => {
      const gone = new Set([nodeId]);
      if (activeView === 'main') setDoc((previous) => withoutLocalSlots(previous, gone));
      updateView(activeView, (v) => ({
        nodes: stripAlters(
          v.nodes.filter((nd) => nd.id !== nodeId),
          gone
        ),
        edges: removeFlowEdgesForNodes(v.nodes, v.edges, gone),
      }));
      setSelectedId(null);
      setDirty(true);
    },
    [activeView, updateView]
  );

  const onNodeDoubleClick = useCallback(
    (_, node) => {
      const key = node.data.component;
      if (!isSubRef(key) || !views[key]) return;
      if (debugging && activeView !== 'main' && viewPaths[activeView] !== viewPath) {
        setStatus('请从主图逐层进入复合实例。');
        return;
      }
      activateView(key, [...viewPath, { viewKey: key, nodeId: node.id }]);
    },
    [activateView, viewPath, views, debugging, activeView, viewPaths]
  );

  const closeTab = useCallback(
    (key) => {
      setOpenTabs((tabs) => tabs.filter((t) => t !== key));
      if (activeView === key) activateView('main');
    },
    [activeView, activateView]
  );

  // ---------------------------------------------------------- subcomponents

  const promptSubId = useCallback(() => {
    const name = window.prompt('复合组件 id（如 company.product.module）:');
    if (!name) return null;
    const id = name.trim();
    if (!/^[a-z0-9_]+(\.[a-z0-9_]+)+$/.test(id)) {
      setStatus(`非法组件 id: ${id}（需要至少两段小写命名空间）`);
      return null;
    }
    if (subsMeta.some((s) => s.id === id)) {
      setStatus(`子组件已存在: ${id}`);
      return null;
    }
    return id;
  }, [subsMeta]);

  const createSub = useCallback(() => {
    const id = promptSubId();
    if (!id) return;
    setSubsMeta((prev) => [...prev, { id, name: id, description: '', ports: [], public_parameters: [] }]);
    setViews((prev) => ({ ...prev, [subViewKey(id)]: EMPTY_VIEW }));
    setOpenTabs((tabs) => [...tabs, subViewKey(id)]);
    setActiveView(subViewKey(id));
    setDirty(true);
  }, [promptSubId]);

  const wrapSelection = useCallback(() => {
    const S = new Set(selectedIds.filter((id) => view.nodes.some((n) => n.id === id)));
    if (S.size === 0) {
      setStatus('请先在当前视图中选择要包装的节点');
      return;
    }
    if (activeView === 'main' && Object.keys(doc?.graph_parameter_slots || {}).some((address) => S.has(address.split(':')[0]))) {
      setStatus('请先移除本地图参数槽，再包装为子组件');
      return;
    }
    if (view.edges.some((edge) => isDriveEdge(edge) && (S.has(edge.source) || S.has(edge.target)))) {
      setStatus('当前阶段不支持将含执行连线的节点包装为子组件，请先显式移除相关执行连线');
      return;
    }
    const subId = promptSubId();
    if (!subId) return;

    const internalNodes = view.nodes.filter((n) => S.has(n.id));
    // 控制边只在主图视图层存在，不参与包装（避免被带入子组件视图后丢失）
    const internalEdges = view.edges.filter(
      (e) => e.type !== 'control' && S.has(e.source) && S.has(e.target)
    );
    const boundaryIn = view.edges.filter(
      (e) => e.type !== 'control' && !S.has(e.source) && S.has(e.target)
    );
    const boundaryOut = view.edges.filter(
      (e) => e.type !== 'control' && S.has(e.source) && !S.has(e.target)
    );

    const ports = [];
    const inPortOf = {};
    for (const e of boundaryIn) {
      const key = `${e.target}:${e.targetHandle}`;
      if (!inPortOf[key]) {
        const pid = `in${Object.keys(inPortOf).length + 1}`;
        inPortOf[key] = pid;
        ports.push({ id: pid, direction: 'input', maps_to: key });
      }
    }
    const outPortOf = {};
    for (const e of boundaryOut) {
      const key = `${e.source}:${e.sourceHandle}`;
      if (!outPortOf[key]) {
        const pid = `out${Object.keys(outPortOf).length + 1}`;
        outPortOf[key] = pid;
        ports.push({ id: pid, direction: 'output', maps_to: key });
      }
    }

    const cx = internalNodes.reduce((s, n) => s + n.position.x, 0) / internalNodes.length;
    const cy = internalNodes.reduce((s, n) => s + n.position.y, 0) / internalNodes.length;
    const instanceId = uniqueNodeId(
      view.nodes.filter((n) => !S.has(n.id)),
      subId
    );

    setSubsMeta((prev) => [...prev, {
      id: subId, name: subId, description: '', ports, public_parameters: [],
    }]);
    setViews((prev) => ({
      ...prev,
      [activeView]: {
        nodes: [
          ...prev[activeView].nodes.filter((n) => !S.has(n.id)),
          {
            id: instanceId,
            type: 'orpheus',
            position: { x: cx, y: cy },
            data: {
              label: instanceId,
              component: subViewKey(subId),
              params: {},
              ports: ports.map((p) => ({ id: p.id, direction: p.direction })),
              parameters: [],
            },
          },
        ],
        edges: [
          // 控制边全部留在主图（节点被包进子组件后可能悬空，由用户自行删除）
          ...prev[activeView].edges.filter(
            (e) => e.type === 'control' || (!S.has(e.source) && !S.has(e.target))
          ),
          ...boundaryIn.map((e) => ({
            ...e,
            id: `e-${e.source}:${e.sourceHandle}-${instanceId}:${inPortOf[`${e.target}:${e.targetHandle}`]}`,
            target: instanceId,
            targetHandle: inPortOf[`${e.target}:${e.targetHandle}`],
          })),
          ...boundaryOut.map((e) => ({
            ...e,
            id: `e-${instanceId}:${outPortOf[`${e.source}:${e.sourceHandle}`]}-${e.target}:${e.targetHandle}`,
            source: instanceId,
            sourceHandle: outPortOf[`${e.source}:${e.sourceHandle}`],
          })),
        ],
      },
      [subViewKey(subId)]: { nodes: internalNodes, edges: internalEdges },
    }));
    activateView(subViewKey(subId), [...viewPath, { viewKey: subViewKey(subId), nodeId: instanceId }]);
    setDirty(true);
    setStatus(`已包装为子组件 ${subId}（${ports.length} 个端口）`);
  }, [selectedIds, view, activeView, doc?.graph_parameter_slots, promptSubId, activateView, viewPath]);

  const deleteSub = useCallback(
    (subComponentId) => {
      const id = subIdOf(subComponentId);
      const used = Object.values(views).some((v) =>
        v.nodes.some((n) => n.data.component === subComponentId)
      );
      if (used) {
        setStatus(`子组件 ${id} 仍被实例引用，无法删除`);
        return;
      }
      if (!window.confirm(`确认删除工程子组件「${id}」？此操作不可撤销。`)) return;
      setSubsMeta((prev) => prev.filter((s) => s.id !== id));
      setViews((prev) => {
        const next = { ...prev };
        delete next[subComponentId];
        return next;
      });
      closeTab(subComponentId);
      setDirty(true);
    },
    [views, closeTab]
  );

  /** 编辑工程用途（label）；实例 ID 和组件定义保持不变。 */
  const onRenameNode = useCallback(
    (nodeId, ownerWindow = window) => {
      if (!canEditRef.current || activeSub?.read_only) return;
      const nd = view.nodes.find((n) => n.id === nodeId);
      if (!nd) return;
      const name = ownerWindow.prompt('工程用途（label）：说明这个实例在工程中负责什么，如“参考信号时间对齐”。留空恢复显示实例 ID。', nd.data.label === nd.id ? '' : nd.data.label || '');
      if (name === null) return;
      updateView(activeView, (v) => ({
        ...v,
        nodes: v.nodes.map((n) =>
          n.id === nodeId ? { ...n, data: { ...n.data, label: name.trim() || nodeId } } : n
        ),
      }));
      setDirty(true);
    },
    [activeView, view, updateView, canEditRef, activeSub]
  );

  /** 自定义组件管理：删除（确认） / 提升为公共库（之后不可直接删除）。 */
  const onDeleteComponent = useCallback(
    async (componentId) => {
      if (!window.confirm(`确认删除自定义组件「${componentId}」？将移除其源码目录，此操作不可撤销。`)) return;
      try {
        await api.deleteComponent(componentId);
        setCatalog(await (current ? api.listProjectComponents(current) : api.listComponents()));
        setStatus(`已删除自定义组件 ${componentId}`);
      } catch (e) {
        setStatus(`删除组件失败: ${api.errorDetail(e)}`);
      }
    },
    [current]
  );

  const onPromoteComponent = useCallback(
    async (componentId) => {
      if (!window.confirm(`确认把「${componentId}」提升为公共库组件？提升后不能再从界面删除。`)) return;
      try {
        await api.promoteComponent(componentId);
        setCatalog(await (current ? api.listProjectComponents(current) : api.listComponents()));
        setStatus(`已提升为公共库组件 ${componentId}`);
      } catch (e) {
        setStatus(`提升组件失败: ${api.errorDetail(e)}`);
      }
    },
    [current]
  );

  const addSubPort = useCallback(
    (direction, mapsTo) => {
      if (!activeSub) return;
      const prefix = direction === 'input' ? 'in' : 'out';
      let i = 0;
      let pid;
      do {
        pid = `${prefix}${++i}`;
      } while (activeSub.ports.some((p) => p.id === pid));
      setSubsMeta((prev) =>
        prev.map((s) =>
          s.id === activeSub.id ? { ...s, ports: [...s.ports, { id: pid, direction, maps_to: mapsTo }] } : s
        )
      );
      setDirty(true);
    },
    [activeSub]
  );

  const removeSubPort = useCallback(
    (portId, confirmationWindow = window) => {
      if (!activeSub || activeSub.read_only || !canEditRef.current) return;
      const port = activeSub.ports.find((item) => item.id === portId);
      if (!port) return;
      const key = subViewKey(activeSub.id);
      const used = Object.entries(views).some(
        ([vk, v]) =>
          vk !== key &&
          v.edges.some((e) => {
            const srcNode = v.nodes.find((n) => n.id === e.source);
            const dstNode = v.nodes.find((n) => n.id === e.target);
            return (
              (srcNode?.data.component === key && e.sourceHandle === portId) ||
              (dstNode?.data.component === key && e.targetHandle === portId)
            );
          })
      );
      if (used) {
        setStatus(`端口 ${portId} 仍被实例连接引用，无法删除`);
        return;
      }
      if (!confirmationWindow.confirm(`确认删除模块「${activeSub.name || activeSub.id}」的导出端口「${portId}」？\n内部映射：${port.maps_to}\n此修改将影响使用该模块定义的所有实例，内部组件端口会保留。`)) return;
      setSubsMeta((prev) =>
        prev.map((s) =>
          s.id === activeSub.id ? { ...s, ports: s.ports.filter((p) => p.id !== portId) } : s
        )
      );
      setHighlightedExport((previous) => previous?.subId === activeSub.id
        && previous.kind === 'audio' && previous.id === portId ? null : previous);
      setDirty(true);
    },
    [activeSub, views, canEditRef]
  );

  const syncSubParameters = useCallback((subId, publicParameters) => {
    const componentId = subViewKey(subId);
    const schemas = publicParameters.map((parameter) => ({
      ...parameter,
      ...(parameter.direction === 'input'
        ? { update_policy: parameter.update_policy || 'immediate' }
        : { readback: true }),
    }));
    setViews((current) => Object.fromEntries(Object.entries(current).map(([key, currentView]) => [
      key,
      {
        ...currentView,
        nodes: currentView.nodes.map((node) => {
          if (node.data.component !== componentId) return node;
          const params = { ...node.data.params };
          for (const parameter of publicParameters) {
            if (parameter.direction === 'input' && params[parameter.id] === undefined
                && parameter.default !== undefined) {
              params[parameter.id] = parameter.default;
            }
          }
          for (const key of Object.keys(params)) {
            if (!publicParameters.some((parameter) => parameter.id === key)) delete params[key];
          }
          return { ...node, data: { ...node.data, parameters: schemas, params } };
        }),
      },
    ])));
  }, []);

  const addSubParameter = useCallback((direction, mapsTo, schema) => {
    if (!activeSub) return;
    const base = schema.id || mapsTo.split(':').pop() || (direction === 'input' ? 'input' : 'output');
    let id = base;
    let suffix = 2;
    while ((activeSub.public_parameters || []).some((parameter) => parameter.id === id)) {
      id = `${base}_${suffix++}`;
    }
    const parameter = {
      ...schema,
      id,
      direction,
      maps_to: mapsTo,
      name: schema.name || id,
      type: schema.type || 'float',
      ...(schema.default !== undefined ? { default: schema.default } : {}),
      ...(schema.shape?.length ? { shape: schema.shape } : {}),
      ...(schema.update_policy ? { update_policy: schema.update_policy } : {}),
      ...(schema.access ? { access: schema.access } : {}),
      ...(schema.bindable ? { bindable: true } : {}),
      ...(schema.control_source ? { control_source: true } : {}),
    };
    const next = [...(activeSub.public_parameters || []), parameter];
    setSubsMeta((current) => current.map((sub) => (
      sub.id === activeSub.id ? { ...sub, public_parameters: next } : sub
    )));
    syncSubParameters(activeSub.id, next);
    setDirty(true);
  }, [activeSub, syncSubParameters]);

  const removeSubParameter = useCallback((parameterId, confirmationWindow = window) => {
    if (!activeSub || activeSub.read_only || !canEditRef.current) return;
    const parameter = (activeSub.public_parameters || []).find((item) => item.id === parameterId);
    if (!parameter) return;
    const componentId = subViewKey(activeSub.id);
    const used = Object.values(views).some((currentView) => currentView.edges.some((edge) => {
      if (edge.type !== 'control') return false;
      const source = currentView.nodes.find((node) => node.id === edge.source);
      const target = currentView.nodes.find((node) => node.id === edge.target);
      return (source?.data.component === componentId && ctlParamId(edge.sourceHandle) === parameterId)
        || (target?.data.component === componentId && ctlParamId(edge.targetHandle) === parameterId);
    }));
    if (used) {
      setStatus(`公开参数 ${parameterId} 仍被控制链路引用，无法删除`);
      return;
    }
    if (!confirmationWindow.confirm(`确认删除模块「${activeSub.name || activeSub.id}」的公开参数「${parameterId}」？\n内部映射：${parameter.maps_to}\n此修改将影响使用该模块定义的所有实例及其参数覆盖，内部组件参数会保留。`)) return;
    const next = (activeSub.public_parameters || []).filter((parameter) => parameter.id !== parameterId);
    setSubsMeta((current) => current.map((sub) => (
      sub.id === activeSub.id ? { ...sub, public_parameters: next } : sub
    )));
    syncSubParameters(activeSub.id, next);
    setHighlightedExport((previous) => previous?.subId === activeSub.id
      && previous.kind === 'control' && previous.id === parameterId ? null : previous);
    setDirty(true);
  }, [activeSub, syncSubParameters, views, canEditRef]);

  // ---------------------------------------------------------- actions

  const ensureSaved = useCallback(async () => {
    await pendingSaveRef.current.catch(() => {});
    if (dirtyRef.current) await doSave();
  }, [doSave]);

  const setDebugMode = useCallback(async (enabled) => {
    if (doc && await persistDocument(viewsToDoc(views, subsMeta, { ...doc, debug_mode: enabled }))) {
      setStatus(enabled ? '已开启并保存调试旁路' : '已关闭并保存调试旁路');
    }
  }, [doc, views, subsMeta, persistDocument]);

  const [buildingComponents, setBuildingComponents] = useState(false);
  // 后台任务进度（构建/生成等）：{title, text, done, total}
  const [jobProgress, setJobProgress] = useState(null);
  const runProjectJob = useCallback(async (operation, onTick, extra) => {
    const { job_id, title } = await api.startProjectJob(current, operation, extra);
    for (;;) {
      await new Promise((resolve) => setTimeout(resolve, 500));
      const job = await api.getJob(job_id);
      if (onTick) onTick(job);
      if (job.state === 'done') return { title, result: job.result };
      if (job.state === 'error') throw new Error(`${title}失败：${job.error}`);
    }
  }, [current]);
  const doBuildComponents = useCallback(async () => {
    if (!current || buildingComponents || jobProgress || !canEditRef.current) return;
    setBuildingComponents(true);
    setLogCollapsed(false);
    setBottomTab('console');
    try {
      await ensureSaved();
      if (dirtyRef.current) throw new Error('工程尚未保存，请处理保存失败或外部变更后重试');
      const { result } = await runProjectJob('build-components', (job) => {
        const [done, total] = job.progress || [];
        setJobProgress({
          title: job.title,
          text: job.steps[job.steps.length - 1] || '准备中…',
          done, total,
        });
        setStatus(`${job.title}：${job.steps[job.steps.length - 1] || '准备中…'}${total ? `（${done}/${total}）` : ''}`);
      });
      setStatus(result.message);
      setLog({ title: '组件构建结果', lines: [result.message, ...(result.built || []), ...(result.warnings || [])] });
    } catch (error) {
      setStatus(`组件构建失败：${api.errorDetail(error)}`);
      setLog({ title: '组件构建错误', lines: [api.errorDetail(error)] });
    } finally { setBuildingComponents(false); setJobProgress(null); }
  }, [current, buildingComponents, jobProgress, runProjectJob, ensureSaved]);

  const doCompile = useCallback(async () => {
    if (!current) return;
    await ensureSaved();
    try {
      const r = await api.compileProject(current);
      const ignored = r.ignored_nodes || [];
      setStatus(`图检查通过: ${r.nodes} 节点, ${r.buffers} 个缓冲区${ignored.length ? `，调试旁路跳过 ${ignored.length} 个节点` : ''}${r.warnings?.length ? '，警告：含未实现占位模块' : ''}`);
      setLog({
        title: '图检查结果',
        lines: [
          `执行顺序: ${r.execution_order.join(' → ')}`,
          ...(r.warnings || []),
          ignored.length ? `调试旁路跳过: ${ignored.join(', ')}` : null,
          r.plan_path,
        ].filter(Boolean),
      });
      // annotate nodes with compiled rate info (time-tree badges)
      if (r.node_rates) {
        setViews((prev) => {
          const next = {};
          for (const [key, v] of Object.entries(prev)) {
            next[key] = {
              ...v,
              nodes: v.nodes.map((nd) =>
                r.node_rates[nd.id]
                  ? { ...nd, data: { ...nd.data, rate: r.node_rates[nd.id] } }
                  : nd
              ),
            };
          }
          return next;
        });
      }
      if (r.id_map) setIdMap(r.id_map);
    } catch (e) {
      setStatus('图检查失败');
      setLog({ title: '图检查错误', lines: [api.errorDetail(e)] });
    }
  }, [current, ensureSaved]);

  const checkLesson = useCallback(async () => {
    if (!current || !doc?.lesson) return;
    setLessonChecking(true);
    try {
      await ensureSaved();
      const result = await api.checkLesson(current);
      setLessonResult(result);
      setStatus(result.passed
        ? `教学检查通过：${result.passed_count}/${result.total}`
        : `教学检查：${result.passed_count}/${result.total} 通过`);
    } catch (error) {
      setStatus(`教学检查失败: ${api.errorDetail(error)}`);
    } finally {
      setLessonChecking(false);
    }
  }, [current, doc, ensureSaved]);

  const refreshSerialPorts = useCallback(async () => {
    try {
      const r = await api.getLinkPorts();
      setSerialPorts(r.ports || []);
    } catch {
      setSerialPorts([]);
    }
  }, []);

  // 打开工程时预取一次串口列表（下拉 focus / ↻ 按钮也会刷新）
  useEffect(() => {
    if (current) refreshSerialPorts();
  }, [current, refreshSerialPorts]);

  const doRun = useCallback(async () => {
    if (!current) return;
    await ensureSaved();
    // 串口目标：不启动本地宿主，直接对远程设备开控制会话
    if (rtTarget.startsWith('serial:')) {
      const port = rtTarget.slice('serial:'.length);
      setStatus('连接串口设备…');
      try {
        await api.rtStart(current, { target: 'serial', port, baud: serialBaud });
        setRt({ running: true, logs: [], probes: {} });
        setStatus(`串口会话已连接 ${port} @${serialBaud}（远程设备调音中）`);
      } catch (e) {
        setStatus('串口连接失败');
        setLog({ title: '串口连接错误', lines: [api.errorDetail(e)] });
      }
      return;
    }
    setStatus('运行中…');
    try {
      const { result: r } = await runProjectJob('run', (job) => {
        const [done, total] = job.progress || [];
        setJobProgress({
          title: job.title,
          text: job.steps[job.steps.length - 1] || '准备中…',
          done, total,
        });
        setStatus(`${job.title}：${job.steps[job.steps.length - 1] || '准备中…'}${total ? `（${done}/${total}）` : ''}`);
      }, { pace: paceRun });
      const ignoredSuffix = (r.ignored_nodes?.length
        ? `，调试旁路跳过 ${r.ignored_nodes.length} 个节点`
        : '') + (r.warnings?.length ? '，警告：含未实现占位模块' : '');
      if (r.mode === 'realtime' || r.mode === 'offline_live') {
        // device graph: base host started a realtime session
        setRt({ running: true, logs: [], probes: {} });
        setStatus(
          r.mode === 'offline_live'
            ? `离线实时播放中（按真实时长，可观察进度/曲线）${ignoredSuffix}`
            : `实时运行中（含设备组件，调参数即时生效）${ignoredSuffix}`
        );
        return;
      }
      setStatus(r.status === 'ok' ? `运行成功${ignoredSuffix}` : `运行失败 (exit ${r.returncode})`);
      setOutputs(r.outputs || []);
      if (r.faults) setRt(mergeRuntimeSnapshot({ logs: [], probes: {} }, { ...r, probes: {} }, true));
      // inject probe readback values into node bodies (e.g. level meters)
      if (r.probes?.length) {
        const byNode = {};
        for (const p of r.probes) {
          (byNode[p.node] = byNode[p.node] || {})[p.param] = p.value;
        }
        setViews((prev) => {
          const next = {};
          for (const [key, v] of Object.entries(prev)) {
            next[key] = {
              ...v,
              nodes: v.nodes.map((nd) =>
                byNode[nd.id] ? { ...nd, data: { ...nd.data, probe: byNode[nd.id] } } : nd
              ),
            };
          }
          return next;
        });
      }
      setLog({
        title: '运行输出',
        lines: [
          r.built_components?.length ? `新构建组件: ${r.built_components.join(', ')}` : null,
          ...(r.warnings || []),
          r.ignored_nodes?.length ? `调试旁路跳过: ${r.ignored_nodes.join(', ')}` : null,
          r.stdout,
          r.stderr ? `stderr:\n${r.stderr}` : null,
        ].filter(Boolean),
      });
    } catch (e) {
      setStatus('运行失败');
      setLog({ title: '运行错误', lines: [api.errorDetail(e)] });
    } finally { setJobProgress(null); }
  }, [current, ensureSaved, paceRun, rtTarget, serialBaud, runProjectJob]);

  const doRunGenerated = useCallback(async () => {
    if (!current) return;
    await ensureSaved();
    setStatus('生成代码并构建中…');
    try {
      const { result: r } = await runProjectJob('run-generated', (job) => {
        const [done, total] = job.progress || [];
        setJobProgress({
          title: job.title,
          text: job.steps[job.steps.length - 1] || '准备中…',
          done, total,
        });
        setStatus(`${job.title}：${job.steps[job.steps.length - 1] || '准备中…'}${total ? `（${done}/${total}）` : ''}`);
      });
      const ignoredSuffix = (r.ignored_nodes?.length
        ? `，调试旁路跳过 ${r.ignored_nodes.length} 个节点`
        : '') + (r.warnings?.length ? '，警告：含未实现占位模块' : '');
      if (r.generated_path) {
        setGeneratedInfo({
          path: r.generated_path,
          url: api.downloadGeneratedUrl(current),
        });
      }
      if (r.mode === 'realtime') {
        setRt({ running: true, logs: [], probes: {} });
        setStatus(`编译后实时运行中（通过 Bridge 调参）${ignoredSuffix}`);
        return;
      }
      setStatus(
        r.status === 'ok'
          ? `编译后运行成功（${r.blocks} 块）${ignoredSuffix}`
          : `编译后运行失败 (exit ${r.returncode})`
      );
      setOutputs(r.outputs || []);
      if (r.faults) setRt(mergeRuntimeSnapshot({ logs: [], probes: {} }, { ...r, probes: {} }, true));
      setLog({
        title: '编译后运行输出',
        lines: [
          ...(r.warnings || []),
          r.ignored_nodes?.length ? `调试旁路跳过: ${r.ignored_nodes.join(', ')}` : null,
          r.stdout,
          r.stderr ? `stderr:\n${r.stderr}` : null,
        ].filter(Boolean),
      });
    } catch (e) {
      setStatus('编译后运行失败');
      setLog({ title: '编译后运行错误', lines: [api.errorDetail(e)] });
    } finally { setJobProgress(null); }
  }, [current, ensureSaved, runProjectJob]);

  const doGenerate = useCallback(async () => {
    if (!current || jobProgress) return;
    await ensureSaved();
    setLogCollapsed(false);
    setBottomTab('console');
    try {
      const { result: r } = await runProjectJob('generate', (job) => {
        setJobProgress({ title: job.title, text: job.steps[job.steps.length - 1] || '准备中…' });
        setStatus(`${job.title}：${job.steps[job.steps.length - 1] || '准备中…'}`);
      });
      setStatus(`已生成独立 C 工程：${r.generated_dir}${r.ignored_nodes?.length ? `（调试旁路跳过 ${r.ignored_nodes.length} 个节点）` : ''}${r.warnings?.length ? '，警告：含未实现占位模块' : ''}`);
      setGeneratedInfo({
        path: r.generated_path,
        url: api.downloadGeneratedUrl(current),
      });
      setBottomTab('outputs');
      setLog({
        title: '生成结果',
        lines: [
          ...(r.warnings || []),
          `生成目录（工程目录下）: ${r.generated_path}`,
          r.ignored_nodes?.length ? `调试旁路跳过: ${r.ignored_nodes.join(', ')}` : null,
          '嵌入部署：改 src/platform_io.c 的 USER CODE 段接入实际 DMA/编解码器后，按目标工具链交叉编译。',
          `PC 冒烟运行默认块数: ${r.blocks_default}`,
        ].filter(Boolean),
      });
    } catch (e) {
      setStatus(`生成失败: ${api.errorDetail(e)}`);
      setLog({ title: '生成错误', lines: [api.errorDetail(e)] });
    } finally { setJobProgress(null); }
  }, [current, jobProgress, runProjectJob, ensureSaved]);

  const doRtStop = useCallback(async () => {
    if (!current) return;
    rtPollEpochRef.current += 1;
    setRt((previous) => ({ ...previous, stopping: true }));
    try {
      const s = await api.rtStop(current);
      if (currentProjectRef.current !== current) return;
      setRt((previous) => mergeRuntimeSnapshot(previous, s, true));
      setStatus('实时会话已停止');
    } catch (e) {
      if (currentProjectRef.current !== current) return;
      setRt((previous) => ({ ...previous, stopping: false, faultFinalComplete: false,
        faultFinalError: '停止未完成，保留已见记录' }));
      setStatus(`停止失败: ${api.errorDetail(e)}`);
    }
  }, [current]);

  const doCreate = useCallback(async () => {
    const name = window.prompt('新工程路径（相对 workspace，可用 / 分隔目录，如 仓库/工程）:');
    if (!name) return;
    try {
      await api.createProject(name);
      await refreshProjects();
      openProject(name);
    } catch (e) {
      setStatus(`创建失败: ${api.errorDetail(e)}`);
    }
  }, [refreshProjects, openProject]);

  const doImportExample = useCallback(
    async (example) => {
      if (!example) return;
      const name = window.prompt('导入为工程名称:', example);
      if (!name) return;
      try {
        await api.createProject(name, example);
        await refreshProjects();
        openProject(name);
      } catch (e) {
        setStatus(`导入失败: ${api.errorDetail(e)}`);
      }
    },
    [refreshProjects, openProject]
  );

  const onDistillFile = useCallback(
    async (e) => {
      const f = e.target.files && e.target.files[0];
      e.target.value = '';
      if (!f) return;
      const text = await f.text();
      const suggested = f.name
        .replace(/\.[^.]+$/, '')
        .replace(/[^A-Za-z0-9_-]+/g, '_')
        .replace(/^_+|_+$/g, '');
      const name = window.prompt('导入为新工程名称:', suggested || 'distilled_model');
      if (!name) return;
      try {
        await api.importDistilled(name, text);
        await refreshProjects();
        openProject(name);
        setStatus(`已导入蒸馏模型 ${name}`);
      } catch (err) {
        setStatus(`导入失败: ${api.errorDetail(err)}`);
      }
    },
    [refreshProjects, openProject]
  );

  // ---------------------------------------------------------- render


  const inspectEdge = useCallback((id) => {
    setEdgeInspection({ project: current, view: activeView, id });
    setRightOpen(true);
  }, [current, activeView]);
  const activeEdgeInspection = edgeInspection?.project === current && edgeInspection?.view === activeView
    ? edgeInspection : null;

  const sequenceNodes = useMemo(() => {
    if (flowMode !== 'task_sequence') return [];
    return view.nodes.filter((node) => node.data.component === 'orpheus.builtin.trigger_divider'
      && Number(node.data.params?.factor ?? 2) === 1);
  }, [flowMode, view.nodes]);
  const sequenceEdges = useMemo(() => {
    const entries = new Map();
    for (const node of sequenceNodes) {
      driveSequenceSteps(view.edges, node.id).forEach((edge, index) => {
        entries.set(edge.id, { order: index + 1, sourceLabel: node.data.label });
      });
    }
    return entries;
  }, [sequenceNodes, view.edges]);

  // 已连接接口始终可见；形状失配标红保留，显露不改变连线与驱动。
  const displayEdges = useMemo(
    () => {
      const connections = new Map((portInterfaces?.connections || [])
        .map((edge) => [`${edge.from}->${edge.to}`, edge]));
      const tagCounts = new Map();
      const nodePorts = new Map(view.nodes.map((node) =>
        [node.id, resolvedNodeInterfaces(node.data, portInterfaces, node.id).ports || []]));
      const nodeLabels = new Map(view.nodes.map((node) => [node.id, node.data.label]));
      const feedbackLanes = historyReturnLanes(view.nodes, view.edges);
      let driveNumber = 0;
      const nextTagSlot = (side, node, handle) => {
        const key = JSON.stringify([side, node, handle]);
        const slot = tagCounts.get(key) || 0;
        tagCounts.set(key, slot + 1);
        return slot;
      };
      return projectDriveEdgesForView(view.nodes, view.edges)
        .flatMap((e) => {
          const sequence = sequenceEdges.get(e.id);
          const explicit = isDriveEdge(e);
          const trigger = flowMode === 'task_sequence' && e.type !== 'control'
            && nodePorts.get(e.source)?.some((p) => p.id === e.sourceHandle && p.type === 'trigger')
            && nodePorts.get(e.target)?.some((p) => p.id === e.targetHandle && p.type === 'trigger');
          if (explicit || trigger) {
            if (flowMode !== 'task_sequence' || driveDisplay === 'hidden') return [];
            return {
              ...e, type: 'drive',
              ...(sequence ? { sourceHandle: e.id, updatable: false, selectable: false } : {}),
              data: {
                ...e.data,
                sequence,
                display: driveDisplay,
                labelNumber: sequence ? undefined : ++driveNumber,
                sourceLabel: nodeLabels.get(e.source),
                targetLabel: nodeLabels.get(e.target),
                sourceSlot: sequence ? 0 : nextTagSlot('drive-out', e.source, e.sourceHandle),
                targetSlot: nextTagSlot('drive-in', e.target, e.targetHandle),
                ...(canEdit && !activeSub?.read_only && explicit && e.sourceHandle === DRIVE_OUT
                  ? { onTimingChange: (timing) => {
                    updateView(activeView, (currentView) => ({
                      ...currentView,
                      edges: currentView.edges.map((edge) => edge.id === e.id || e.data?.entryEdgeIds?.includes(edge.id)
                        ? { ...edge, data: { ...edge.data, ...timing } } : edge),
                    }));
                    setDirty(true);
                  } } : {}),
              },
            };
          }
          if (e.type !== 'control') return {
            ...e, type: 'audio',
            data: {
              ...e.data,
              ...connections.get(`${e.source}:${e.sourceHandle}->${e.target}:${e.targetHandle}`),
              feedbackLane: feedbackLanes.get(e.id),
              inspectLabel: () => inspectEdge(e.id),
              ...(e.data?.signalLabel ? {
                sourceTagSlot: nextTagSlot('out', e.source, e.sourceHandle),
                targetTagSlot: nextTagSlot('in', e.target, e.targetHandle),
              } : {}),
              labelSelected: activeEdgeInspection?.id === e.id,
              showLabelWire: activeEdgeInspection?.id === e.id && activeEdgeInspection?.showWire,
            },
          };
          const src = controlEndpointInfo(view.nodes, e.source, e.sourceHandle);
          const dst = controlEndpointInfo(view.nodes, e.target, e.targetHandle);
          const mismatch = !src || !dst || !shapeEquals(src.shape, dst.shape);
          return {
            ...e,
            data: { srcShape: src?.shape ?? null, dstShape: dst?.shape ?? null, mismatch },
          };
        });
    },
    [canEdit, view.edges, view.nodes, flowMode, activeView, activeSub, updateView, portInterfaces,
      inspectEdge, activeEdgeInspection, sequenceEdges, driveDisplay]
  );

  const viewMemberships = useMemo(() => driveMembershipsForViews(views, flowMode),
    [views, flowMode]);
  const memberships = viewMemberships[activeView] || {};
  const activeRuntimeFaults = useMemo(() => {
    const active = rt.running ? (rt.faults || []).filter((fault) => fault.flags) : [];
    return active.length ? active : EMPTY_FAULTS;
  }, [rt.running, rt.faults]);
  const displayNodes = useMemo(() => {
    const focusedExport = highlightedExport && activeSub && highlightedExport.subId === activeSub.id
      ? (highlightedExport.kind === 'audio' ? activeSub.ports : activeSub.public_parameters || [])
        .find((item) => item.id === highlightedExport.id) : null;
    const separator = focusedExport?.maps_to?.indexOf(':') ?? -1;
    const focusedNode = separator > 0 ? focusedExport.maps_to.slice(0, separator) : null;
    const focusedEndpoint = separator > 0 ? focusedExport.maps_to.slice(separator + 1) : null;
    const audioByNode = {};
    const controlByNode = {};
    const addExport = (table, exported) => {
      const separator = exported.maps_to?.indexOf(':') ?? -1;
      if (separator < 1) return;
      const nodeId = exported.maps_to.slice(0, separator);
      const endpointId = exported.maps_to.slice(separator + 1);
      if (!table[nodeId]) table[nodeId] = {};
      table[nodeId][endpointId] = { id: exported.id, direction: exported.direction };
    };
    (activeSub?.ports || []).forEach((port) => addExport(audioByNode, port));
    (activeSub?.public_parameters || []).forEach((parameter) => addExport(controlByNode, parameter));
    return view.nodes.map((node) => {
      const decorated = {
        ...node,
        data: {
          ...node.data,
          editorReadOnly: !canEdit,
          runtimeFaults: nodeFaults(activeRuntimeFaults, node.id, activeView, viewPath,
            catalogById[node.data.component]?.package_type === 'composite' || node.data.packageType === 'composite' || node.data.component?.startsWith('sub:')),
          componentName: catalogById[node.data.component]?.name,
          componentOrigin: componentTone(catalogById[node.data.component], catalogById),
          componentDescription: catalogById[node.data.component]?.description,
          ...resolvedNodeInterfaces(node.data, portInterfaces, node.id),
          flowMode,
          driveMemberships: driveDisplay === 'hidden' ? [] : memberships[node.id],
          exportSubId: activeSub?.id,
          exportedAudioPorts: audioByNode[node.id] || {},
          exportedControlParameters: controlByNode[node.id] || {},
          highlightedEndpoint: node.id === focusedNode ? {
            kind: highlightedExport.kind, id: focusedEndpoint, nonce: highlightedExport.nonce,
          } : null,
        },
      };
      decorated.data.interfaces = interfaceState(decorated, view.edges);
      return decorated;
    });
  }, [canEdit, activeSub, highlightedExport, view.nodes, view.edges, flowMode, memberships, portInterfaces, driveDisplay, catalogById, activeRuntimeFaults, activeView, viewPath]);

  const stepTargets = connectingStep && sequenceNodes.some(({ id }) => id === connectingStep.nodeId)
    ? driveSequenceTargets(displayNodes, view.edges.filter(({ id }) => id !== connectingStep.handleId), connectingStep.nodeId)
    : [];
  const canvasNodes = sequenceNodes.length ? displayNodes.map((node) => {
    const candidatePorts = stepTargets.filter((target) => target.node === node.id).map(({ port }) => port);
    if (!sequenceNodes.some((sequence) => sequence.id === node.id)) {
      return candidatePorts.length ? { ...node, data: { ...node.data, stepCandidatePorts: candidatePorts } } : node;
    }
    const editable = canEdit && !activeSub?.read_only;
    const targets = editable ? driveSequenceTargets(displayNodes, view.edges, node.id) : [];
    const change = (edit) => {
      if (!editable || !canEditRef.current) return;
      updateView(activeView, (v) => ({ ...v, edges: edit(v.edges) }));
      setDirty(true);
    };
    const steps = driveSequenceSteps(view.edges, node.id).map((edge) => ({
      id: edge.id,
      label: `${displayNodes.find((target) => target.id === edge.target)?.data.label || edge.target} · ${edge.targetHandle}`,
    }));
    return { ...node, data: { ...node.data, stepCandidatePorts: candidatePorts, editorReadOnly: !editable, driveSequence: {
      steps,
      targets,
      move: (step, target) => change((edges) => reorderDriveSequence(edges, node.id, step, target)),
      remove: (id) => change((edges) => edges.filter((edge) => edge.id !== id)),
      add: (endpoint) => {
        const target = targets.find((item) => item.endpoint === endpoint);
        if (!target) { setStatus('未添加调用：请选择可用的处理入口'); return; }
        change((edges) => addEdge({
          id: `ed-${node.id}:out-${endpoint}`, type: 'drive',
          source: node.id, sourceHandle: 'out', target: target.node, targetHandle: target.port,
        }, edges));
      },
    } } };
  }) : displayNodes;
  const previewNodes = debug ? (debug.component ? debug.views.main.nodes : canvasNodes).map(debugCanvas.preview) : canvasNodes;
  const debugNodes = debug ? previewNodes.map((node) => debugCanvas.decorate(node, onNodeDoubleClick)) : null;

  const selectedNode = displayNodes.find((node) => node.id === selectedId) || null;
  const localSlots = selectedNode && activeView === 'main'
    ? Object.entries(doc?.graph_parameter_slots || {}).filter(([endpoint]) => endpoint.startsWith(`${selectedNode.id}:`)) : [];
  const isSlotConnected = (port) => view.edges.some((edge) => edge.type !== 'control'
    && edge.target === selectedNode?.id && edge.targetHandle === port);
  const addableSlots = selectedNode && activeView === 'main' && flowMode === 'task_sequence'
    ? (selectedNode.data.ports || []).filter((p) => p.direction === 'input' && p.type === 'bulk' && p.timing === 'latest'
      && p.optional && !p.process && p.channels === 1 && p.block_size === 1 && ['f32', 'i32'].includes(p.sample_format)
      && !isSlotConnected(p.id) && !localSlots.some(([address]) => address === `${selectedNode.id}:${p.id}`)) : [];
  const writeLocalSlot = (address, value) => {
    if (!canEditRef.current || externalChange) return;
    setDoc((previous) => {
      const slots = { ...previous.graph_parameter_slots };
      if (value === undefined) delete slots[address];
      else slots[address] = value;
      return { ...previous, graph_parameter_slots: slots };
    });
    setDirty(true);
  };
  const readingNode = nodeReading && nodeReading.project === current
    ? views[nodeReading.viewKey]?.nodes.find((node) => node.id === nodeReading.nodeId) : null;
  const inspectedEdge = activeEdgeInspection
    ? displayEdges.find((edge) => edge.id === activeEdgeInspection.id) : null;
  const editSignalLabel = (label) => {
    if (!canEdit || activeSub?.read_only || label === (inspectedEdge.data?.signalLabel || '')) return;
    updateView(activeView, (v) => ({ ...v, edges: v.edges.map((e) => e.id === inspectedEdge.id
      ? { ...e, data: { ...e.data, signalLabel: label } } : e) }));
    setDirty(true);
  };
  const jumpToEdgeEnd = (id) => {
    const node = getNode(id);
    if (!node) return;
    setCenter(node.position.x + (node.width || 0) / 2, node.position.y + (node.height || 0) / 2,
      { zoom: getZoom(), duration: 200 });
  };
  const edgeError = inspectedEdge?.type === 'audio' ? audioEdgeError(inspectedEdge.data)
    : inspectedEdge?.type === 'control' && inspectedEdge.data?.mismatch
      ? `控制端口形状不匹配：${JSON.stringify(inspectedEdge.data.srcShape) ?? '未解析'} → `
        + `${JSON.stringify(inspectedEdge.data.dstShape) ?? '未解析'}` : null;
  const onInterfaceChange = (field, id, exposed) => {
    updateView(activeView, (currentView) => ({
      ...currentView,
      nodes: currentView.nodes.map((node) => {
        if (node.id !== selectedId) return node;
        const previous = node.data.interfaceUi || {};
        const values = new Set(previous[field] || []);
        if (exposed) values.add(id); else values.delete(id);
        return { ...node, data: { ...node.data,
          interfaceUi: { ...previous, [field]: [...values] } } };
      }),
    }));
    setDirty(true);
  };

  const revealSubExport = useCallback((subId, kind, id) => {
    const viewKey = subViewKey(subId);
    setOpenTabs((tabs) => (tabs.includes(viewKey) ? tabs : [...tabs, viewKey]));
    setActiveView(viewKey);
    setRightOpen(true);
    setHighlightedExport({ subId, kind, id, nonce: Date.now() });
    setStatus(`已定位子组件 ${subId} 的${kind === 'audio' ? '音频端口' : '公开参数'} ${id}`);
  }, []);

  const locateSubExport = useCallback((kind, id) => {
    if (!activeSub) return;
    const exported = (kind === 'audio' ? activeSub.ports : activeSub.public_parameters || [])
      .find((item) => item.id === id);
    const separator = exported?.maps_to?.indexOf(':') ?? -1;
    const node = separator > 0 ? getNode(exported.maps_to.slice(0, separator)) : null;
    if (!node) {
      setStatus(`无法定位内部映射：${exported?.maps_to || id}`);
      return;
    }
    revealSubExport(activeSub.id, kind, id);
    setCenter(node.position.x + (node.width || 0) / 2, node.position.y + (node.height || 0) / 2,
      { zoom: Math.max(getZoom(), 0.75), duration: 200 });
  }, [activeSub, getNode, getZoom, revealSubExport, setCenter]);

  const takeControl = async () => {
    if (!window.confirm('接管将使其他页面变为只读，并重新加载最新工程。当前页面及参数/笔记中的未保存修改不会合并，请先复制需要保留的内容。')) return;
    const controller = startLoading(current);
    try {
      await pendingSaveRef.current.catch(() => {});
      await editLease.takeover(async () => {
        await refreshProjects();
        if (current) await fetchProject(current, controller);
        else {
          controller.abort();
          loadControllerRef.current = null;
          setLoading(null);
        }
      });
    } catch (error) {
      failLoading(controller, `接管失败：${api.errorDetail(error)}`);
    }
  };

  return (
    <>
    <div className={debugging ? 'app debugging' : 'app'} aria-busy={!!loading} inert={loading ? '' : undefined}>
      {!debug && <EditorHeader project={current} projects={projects} examples={examples}
        editing={{ canEdit, leaseStatus: editLease.status, leaseMessage: editLease.message,
          dirty, notesDirty: nodeNotesDirty, saving, autoSave, externalChange }}
        canvas={{ selectedCount: selectedIds.length, nodeCount: view.nodes.length,
          hasAlters: selectedIds.some((id) => (view.nodes.find((node) => node.id === id)?.data.alters || []).length > 0),
          ready: nodesInitialized && !loading, arranging, flowMode, driveDisplay, showControlLinks,
          componentDebugAvailable: activeView === 'main' && selectedIds.length === 1 && !!selectedNode }}
        execution={{ running: rt.running, faulted: rt.endpointFaulted, buildingComponents, target: rtTarget, ports: serialPorts,
          baud: serialBaud, pace: paceRun, debugMode: !!doc?.debug_mode }}
        hasLesson={!!doc?.lesson} status={status}
        resolving={!!(current && interfaceDocument && !portInterfaces)} diagnostics={portInterfaces?.diagnostics || []}
        downloadUrl={current ? api.downloadUrl(current) : undefined}
        actions={{ openProject, create: doCreate, importExample: doImportExample,
          importModel: () => distillFileRef.current?.click(),
          save: doSave, autoSave: setAutoSave, layout: autoLayout, parameters: () => setShowParams(true),
          wrap: wrapSelection, createSub, makeAlter: makeAlterGroup, clearAlter: clearAlterGroup, delete: deleteSelected,
          settings: () => setShowSettings(true), palette: () => setLeftOpen((value) => !value),
          inspector: () => setRightOpen((value) => !value), controlLinks: setShowControlLinks,
          driveDisplay: setDriveDisplay, debugMode: setDebugMode,
          debugWorkspace: () => {
            if (!snapshotRef.current?.revision || snapshotRef.current.name !== current || dirtyRef.current
                || layoutPendingRef.current || saveBusyRef.current || draggingRef.current) {
              setStatus('请先等待工程和布局保存完成，再进入音频调试。');
              return;
            }
            setDebug({ project: current, revision: snapshotRef.current.revision, views,
              pick: sourcePick(debugCanvas.prefix, selectedNode) });
          },
          debugComponent: async () => {
            const snapshot = snapshotRef.current;
            if (!selectedNode || activeView !== 'main' || selectedIds.length !== 1) throw new Error('请在主图选中一个组件。');
            if (!snapshot?.revision || snapshot.name !== current || dirtyRef.current
                || layoutPendingRef.current || saveBusyRef.current || draggingRef.current) {
              throw new Error('请先等待工程和布局保存完成，再进入单组件调试。');
            }
            try {
              const { document, project_revision: revision } =
                await api.debugComponentPreview(current, selectedNode.id);
              const { views: fixture } = await docToViewsAsync(document, catalog);
              if (snapshotRef.current !== snapshot || revision !== snapshot.revision || dirtyRef.current) {
                throw new Error('准备期间工程已变化，请重新打开单组件调试。');
              }
              setDebug({ project: current, revision, views: fixture, component: { node: selectedNode.id },
                pick: sourcePick([], { id: 'component_under_test' }) });
            } catch (error) {
              throw new Error(api.errorDetail(error));
            }
          },
          target: setRtTarget, refreshPorts: refreshSerialPorts, baud: setSerialBaud, pace: setPaceRun,
          run: doRun, stop: doRtStop, compile: doCompile, buildComponents: doBuildComponents,
          generate: doGenerate, runGenerated: doRunGenerated,
          lesson: () => { setLessonResult(null); setShowLesson(true); }, takeover: takeControl,
          reload: () => {
            if (window.confirm('重新加载将放弃此页面未保存的工程和节点笔记。')) reloadCurrent();
          },
        }} />}
      {/* 文件框常驻，避免菜单关闭后丢失文件选择的 change 事件。 */}
      <input ref={distillFileRef} type="file" accept=".yaml,.yml,.json" hidden onChange={onDistillFile} />
      {!debug?.component && <ViewNavigation current={current} views={views} openTabs={openTabs} activeView={activeView}
        viewPaths={viewPaths} viewPath={viewPath} catalogById={catalogById} subsMeta={subsMeta}
        onActivate={activateView} onClose={closeTab}
        onRetainChain={() => setOpenTabs((tabs) => retainChainTabs(tabs, viewPath))} />}
      <div className="main">
        {!debug && <button
          className="side-toggle side-toggle-left"
          onClick={() => setLeftOpen((v) => !v)}
          title={leftOpen ? '收起组件库' : '展开组件库'}
        >
          {leftOpen ? '«' : '»'}
        </button>}
        {!debug && leftOpen && (
          <>
          <div className="side-panel side-panel-left" style={{ width: leftWidth }}>
            <div className="side-panel-header">
              <span>工程导航</span>
              <button className="side-collapse" onClick={() => setLeftOpen(false)} title="收起组件库">
                « 收起
              </button>
            </div>
            <div className="side-tabs">
              <button className={leftTab === 'todos' ? 'active' : ''} onClick={() => setLeftTab('todos')}>
                TODO
              </button>
              <button
                className={leftTab === 'palette' ? 'active' : ''}
                onClick={() => setLeftTab('palette')}
                title="全局组件库与工程子组件"
              >
                组件库
              </button>
              <button
                className={leftTab === 'tree' ? 'active' : ''}
                onClick={() => setLeftTab('tree')}
                title="工程结构树：按层级浏览/定位节点"
              >
                工程树
              </button>
              <button
                className={leftTab === 'notes' ? 'active' : ''}
                onClick={() => setLeftTab('notes')}
                title="工程笔记（workspace/<工程>/notes.md）"
              >
                笔记
              </button>
            </div>
            {leftTab === 'palette' && (
              <Palette readOnly={!canEdit}
                onCreateSource={current ? async () => {
                  if (await doSave()) setSourceComponentProject(current);
                } : null}
                components={catalog}
                subsMeta={subsMeta}
                onDeleteSub={deleteSub}
                onDeleteComponent={onDeleteComponent}
                onPromoteComponent={onPromoteComponent}
                onShowResources={handleShowResources}
              />
            )}
            {leftTab === 'tree' && (
              <ProjectTree
                doc={doc}
                views={views}
                subsMeta={subsMeta}
                catalogById={catalogById}
                activeView={activeView}
                activePath={viewPath}
                onLocate={onLocateNode}
                onOpenView={activateView}
              />
            )}
            {leftTab === 'notes' && (
              <NotesPanel
                key={`${current}:${documentVersion}`}
                readOnly={!canEdit}
                projectName={current}
                views={views}
                nodeNotes={nodeNotes}
                onNodeNoteChange={handleNodeNoteChange}
                onRead={openNodeReading}
              />
            )}
            {leftTab === 'todos' && <TodoPanel views={views} onLocate={onLocateNode} onRead={openNodeReading} />}
          </div>
          <div className="side-resizer" onMouseDown={onLeftResizeStart} title="拖拽调整宽度" />
          </>
        )}
        {sourceComponentProject && <SourceComponentDialog
          key={sourceComponentProject}
          project={sourceComponentProject}
          readOnly={!canEdit}
          onClose={() => setSourceComponentProject(null)}
          onRegistered={async (report) => {
            const components = await api.listProjectComponents(sourceComponentProject);
            if (!canEditRef.current) throw new Error('编辑权已失效，请接管并刷新');
            setDoc((previous) => ({ ...previous, imports: report.imports }));
            setCatalog(components);
            setStatus(`已注册源码组件 ${report.component.name}`);
          }}
        />}
        <div className={`canvas canvas-style-${canvasStyle.id} ${showControlLinks ? 'control-links-visible' : ''}`} onDrop={debug ? undefined : onDrop} onDragOver={debug ? undefined : onDragOver}>
          {!debug && <CanvasStylePicker value={canvasStyle.id} onChange={changeCanvasStyle} />}
          <SignalLegend flowMode={flowMode} showControlLinks={showControlLinks} driveDisplay={driveDisplay} />
          <CanvasStyleContext.Provider value={canvasStyle}>
          <NodeActionsContext.Provider value={{ showResources: handleShowResources,
            showControlLinks, revealSubExport: debug ? () => {} : revealSubExport,
            showNodeReading: (nodeId, tab, ownerDocument) => openNodeReading(activeView, nodeId, tab, null, ownerDocument),
            driveEditable: canEdit && flowMode === 'task_sequence' && !activeSub?.read_only }}>
            <ReactFlow
            key={`${current || 'empty'}:${debug?.component ? 'component-debug' : activeView}`}
            nodes={debugNodes ? debugNodes.map(({ node }) => node) : canvasNodes}
            edges={debug ? (debug.component ? debug.views.main.edges : displayEdges).map(debugCanvas.decorateEdge) : displayEdges}
            onNodesChange={debug ? (changes) => {
              debugCanvas.moveNodes(changes);
              if (!debug.component) onNodesChange(changes); // 原图调试只接收尺寸和选择
            } : onNodesChange}
            onEdgesChange={onEdgesChange}
            onConnect={debug ? undefined : onConnect}
            onConnectStart={debug ? undefined : onConnectStart}
            onConnectEnd={debug ? undefined : onConnectEnd}
            onEdgeUpdate={debug ? undefined : (edge, params) => onConnect(params, edge)}
            onNodeClick={(_, node) => {
              if (debug?.component) { debugCanvas.pick(node); return; }
              setHighlightedExport(null); setEdgeInspection(null); setSelectedId(node.id);
              if (debug) debugCanvas.pick(node);
            }}
            onEdgeClick={(_, edge) => {
              if (debug?.component) return;
              setHighlightedExport(null);
              if (edge.type === 'audio'
                || (edge.type === 'control' && edge.data?.mismatch)) {
                inspectEdge(edge.id);
              } else {
                setEdgeInspection(null);
              }
            }}
            onNodeDoubleClick={onNodeDoubleClick}
            onPaneClick={() => {
              if (debug?.component) return;
              setHighlightedExport(null); setEdgeInspection(null); setSelectedId(null);
            }}
            onSelectionChange={({ nodes: sn }) => {
              if (debug?.component) return;
              const ids = (sn || []).map((n) => n.id);
              setSelectedIds(ids);
              // 视觉选中同步参数面板：某些内部元素（如监控节点 ⤢）会吞掉 click，
              // 但 React Flow 的视觉选中仍发生——用 selection 保证 selectedId 一致。
              if (ids.length === 1) setSelectedId(ids[0]);
              else if (ids.length === 0) setSelectedId(null);
            }}
            nodeTypes={nodeTypes}
            edgeTypes={edgeTypes}
            nodesDraggable
            zoomOnDoubleClick={!debugging}
            elevateNodesOnSelect={!debugging}
            nodesConnectable={canEdit}
            edgesUpdatable={canEdit}
            deleteKeyCode={canEdit ? ['Delete', 'Backspace'] : null}
            selectionKeyCode="Control"
            multiSelectionKeyCode="Control"
            minZoom={0.02}
            fitView
          >
            <Background />
            <Controls showInteractive={!debugging} />
            <MiniMap />
            {debugNodes?.map(({ node, marker }) => marker && <DebugMarker key={node.id} id={node.id} marker={marker} />)}
          </ReactFlow>
          <AlterGroupOverlay nodes={debug ? previewNodes : displayNodes} />
          </NodeActionsContext.Provider>
          </CanvasStyleContext.Provider>
        </div>
        {debug ? <DebugWorkspace project={debug.project} canEdit={editLease.canEdit}
          graph={debugCanvas.graph} recordingDock={recordingDock} onClose={() => setDebug(null)} /> : <>
        <InspectorWorkspace open={rightOpen} onOpenChange={setRightOpen} readOnly={!canEdit}
          contextKey={`${current}/${activeView}`} selectionKey={inspectedEdge ? `edge:${inspectedEdge.id}` : selectedNode?.id}
          module={activeSub} node={selectedNode} edge={inspectedEdge}
          project={current} viewKey={activeView} viewPath={viewPath} moduleInstance={viewEntry(views, viewPath)}
          onRenameNode={onRenameNode}
          focusModuleKey={highlightedExport?.subId === activeSub?.id ? highlightedExport?.nonce : null}
          modulePanel={activeSub && ((visible) => (
              <SubPortsPanel
                visible={visible}
                key={activeSub.id}
                sub={activeSub}
                viewNodes={displayNodes}
                onAddPort={addSubPort}
                onRemovePort={removeSubPort}
                onAddParameter={addSubParameter}
                onRemoveParameter={removeSubParameter}
                onSelectExport={locateSubExport}
                highlightedExport={highlightedExport?.subId === activeSub.id ? highlightedExport : null}
              />
          ))}
          selectionPanel={<>
            {inspectedEdge?.type === 'audio' && (
              <SignalLabelPanel key={JSON.stringify([current, activeView, inspectedEdge.id])}
                edge={inspectedEdge} editable={canEdit && !activeSub?.read_only}
                showWire={!!activeEdgeInspection.showWire} onJump={jumpToEdgeEnd} onChange={editSignalLabel}
                onToggleWire={() => setEdgeInspection((previous) => ({ ...previous, showWire: !previous.showWire }))} />
            )}
            {edgeError && (
              <section aria-label="连线错误" role="status">
                <h4>连线错误</h4>
                <p>{inspectedEdge.source}:{inspectedEdge.sourceHandle} → {inspectedEdge.target}:{inspectedEdge.targetHandle}</p>
                <p style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{edgeError}</p>
              </section>
            )}
            {!inspectedEdge && <ParamPanel
              node={selectedNode}
              viewKey={activeView}
              heading={!activeSub}
              onParamChange={onParamChange}
              onTodosChange={onTodosChange}
              todosReadOnly={!!activeSub?.read_only}
              onNodeNoteChange={handleNodeNoteChange}
              nodeNotes={nodeNotes}
              onRead={openNodeReading}
              onDeleteNode={onDeleteNode}
              tasks={doc?.tasks || []}
              onTaskChange={onTaskChange}
              flowMode={flowMode}
              ctx={paramCtx}
              onInterfaceChange={onInterfaceChange}
            />}
            {!inspectedEdge && (localSlots.length > 0 || addableSlots.length > 0) && <section aria-label="图参数槽">
              <h4>图参数槽初值</h4>
              {addableSlots.map((p) => <div key={p.id}>
                <button disabled={!canEdit || externalChange}
                  onClick={() => writeLocalSlot(`${selectedNode.id}:${p.id}`, 0)}>添加本地值 · {p.id}</button>
                {p.sample_format === 'i32' && <button disabled={!canEdit || externalChange}
                  onClick={() => writeLocalSlot(`${selectedNode.id}:${p.id}`, false)}>添加开关 · {p.id}</button>}
              </div>)}
              {localSlots.map(([endpoint, value]) => {
                const port = endpoint.slice(selectedNode.id.length + 1);
                const connected = isSlotConnected(port);
                return <ScalarValueEditor key={`${current}:${endpoint}:${value}`} param={endpoint} label={port}
                  initial={value} valueLabel={connected ? '断线后恢复的本地初值' : '工程初值'}
                  disabled={!canEdit || externalChange || connected}
                  kind={selectedNode.data.ports?.find((p) => p.id === port)?.sample_format === 'i32' ? 'int' : 'float'}
                  apply={(address, next) => {
                    if (!connected) writeLocalSlot(address, next);
                  }}>
                  <button type="button" disabled={!canEdit || externalChange}
                    onClick={() => writeLocalSlot(endpoint, undefined)}>移除本地值</button>
                </ScalarValueEditor>;
              })}
            </section>}
          </>}
        />
        <button
          className="side-toggle side-toggle-right"
          onClick={() => setRightOpen((v) => !v)}
          title={rightOpen ? '收起参数面板' : '展开参数面板'}
        >
          {rightOpen ? '»' : '«'}
        </button>
        </>}
      </div>
      {debug && <div ref={setRecordingDock} />}
      {showSettings && doc && (
        <ProjectSettings
          doc={doc}
          readOnly={!canEdit}
          onClose={() => setShowSettings(false)}
          onSave={(fields) => {
            setDoc({ ...doc, ...fields });
            setDirty(true);
            setShowSettings(false);
          }}
        />
      )}
      {showLesson && doc?.lesson && (
        <LessonPanel
          lesson={doc.lesson}
          result={lessonResult}
          checking={lessonChecking}
          onCheck={checkLesson}
          onClose={() => setShowLesson(false)}
        />
      )}
      {showParams && doc && (
        <ParamBrowser
          readOnly={!canEdit}
          projectName={current}
          views={views}
          catalogById={catalogById}
          rt={rt}
          ctx={paramCtx}
          onNodeParamChange={onNodeParamChange}
          onImportApply={onImportApply}
          onWriteBulk={onWriteBulk}
          idMap={idMap}
          onResolve={onResolve}
          onReadBulk={onReadBulk}
          presets={doc.presets || []}
          onSavePreset={onSavePreset}
          onDeletePreset={onDeletePreset}
          onLocate={onLocateParam}
          onClose={() => setShowParams(false)}
        />
      )}
      {resourceRequest && <ComponentResources {...resourceRequest} readOnly={!!debug || !canEdit} onComponentGenerated={onComponentGenerated} onClose={() => setResourceRequest(null)} />}
      {nodeReading && readingNode && <NodeReader
        key={JSON.stringify([nodeReading.project, nodeReading.viewKey, nodeReading.nodeId, nodeReading.tab, nodeReading.todoId])}
        node={{ ...readingNode, data: { ...readingNode.data, componentName: catalogById[readingNode.data.component]?.name } }}
        viewKey={nodeReading.viewKey} note={nodeNotes[nodeNoteKey(nodeReading.viewKey, nodeReading.nodeId)] || ''}
        initialTab={nodeReading.tab} todoId={nodeReading.todoId} ownerDocument={nodeReading.ownerDocument}
        onClose={() => setNodeReading(null)} />}
      {!debug && (logs.length > 0 || outputs.length > 0 || generatedInfo || rt.logs.length > 0 || rt.running || jobProgress || rt.faultFinalComplete === false || rt.faults?.some((f) => f.flags || f.count)) && (
        <div className={`bottombar ${logCollapsed ? 'collapsed' : ''}`}>
          <div
            className="bottombar-header"
            onMouseDown={onLogDragStart}
            title="拖拽调整高度"
          >
            <div className="bottombar-tabs" onMouseDown={(e) => e.stopPropagation()}>
              <button
                className={`bottombar-tab ${bottomTab === 'console' ? 'active' : ''}`}
                onClick={() => { setBottomTab('console'); setLogCollapsed(false); }}
              >
                控制台{logs.length > 0 ? ` (${logs.length})` : ''}
              </button>
              <button
                className={`bottombar-tab ${bottomTab === 'outputs' ? 'active' : ''}`}
                onClick={() => { setBottomTab('outputs'); setLogCollapsed(false); }}
              >
                产物{(outputs.length > 0 || generatedInfo) ? ` (${outputs.length + (generatedInfo ? 1 : 0)})` : ''}
              </button>
              {(jobProgress || rt.running) && (
                <span className="bottombar-activity">
                  <span className="bottombar-spinner" />
                  {jobProgress
                    ? `${jobProgress.title}：${jobProgress.text}${jobProgress.total ? `（${jobProgress.done}/${jobProgress.total}）` : ''}`
                    : '运行中…'}
                </span>
              )}
            </div>
            <span className="bottombar-title" />
            <button
              className="bottombar-toggle"
              onMouseDown={(e) => e.stopPropagation()}
              onClick={() => setLogCollapsed((c) => !c)}
            >
              {logCollapsed ? '展开 ▲' : '收起 ▼'}
            </button>
          </div>
          {!logCollapsed && bottomTab === 'console' && (
            <div className="bottombar-body" style={{ height: logHeight }}>
              {(buildingComponents || rt.running || rt.logs.length > 0 || rt.faultFinalComplete === false || rt.faults?.some((f) => f.flags || f.count)) && (
                <div className="log">
                  <strong>实时日志</strong>
                  <RuntimeFaultPanel labelFor={(fault) => faultInstanceLabel(views, fault.node)} connected={rt.running} startFailed={rt.endpointFaulted} supported={rt.faultSupported} ready={rt.faultReady} error={rt.faultError} faults={rt.faults} finalComplete={rt.faultFinalComplete} finalError={rt.faultFinalError}
                    onClear={canEdit && !rt.endpointFaulted && !rt.stopping && rt.sessionId ? (fault) => api.rtClearFault(current, fault.index, fault.generation, rt.sessionId)
                      .then(() => setStatus('已请求清除错误，下次处理时按版本校验；历史记录保留'))
                      .catch((error) => setStatus(`清除请求失败：${error.message}`)) : undefined} />
                  {(() => {
                    const rb = rt.probes && rt.probes["__host__"] && rt.probes["__host__"].rb;
                    if (!rb) return null;
                    if (!rb.bridge) {
                      return <div className="rb-gauge"><span className="rb-text">设备时钟模式（单一设备，无环形缓冲水位）</span></div>;
                    }
                    const pct = rb.capacity > 0 ? Math.round((rb.level / rb.capacity) * 100) : 0;
                    if (rb.primed === false) {
                      return (
                        <div className="rb-gauge" title="正在预充：播放暂输出静音，等待采集填满缓冲水位后再开始。持续不完成=采集未供数(loopback目标未播放/采集设备异常)。">
                          <span className="rb-label">预充中</span>
                          <div className="rb-bar"><div className="rb-fill" style={{ width: pct + "%", background: "#4dabf7" }} /></div>
                          <span className="rb-text">正在预充缓冲… {rb.level}/{rb.capacity} 帧 ({pct}%) · 等待采集供数</span>
                        </div>
                      );
                    }
                    const color = pct < 10 || pct > 90 ? "#e03131" : pct < 25 || pct > 75 ? "#f59f00" : "#2f9e44";
                    const warn = pct < 10 || pct > 90 ? "rb-alert" : "";
                    return (
                      <div className="rb-gauge" title="缓冲水位：持续偏低=采集供数不足(欠载)，持续偏高=采集过快(溢出)">
                        <span className="rb-label">缓冲水位</span>
                        <div className="rb-bar"><div className="rb-fill" style={{ width: pct + "%", background: color }} /></div>
                        <span className={"rb-text " + warn}>{rb.level}/{rb.capacity} 帧 ({pct}%) · 欠载 {rb.underruns} · 溢出 {rb.overruns}</span>
                      </div>
                    );
                  })()}
                  <pre>{rt.logs.slice(-100).join('\n') || '（等待日志…）'}</pre>
                </div>
              )}
              {logs.map((entry) => (
                <div className="log" key={entry.id}>
                  <div className="log-entry-header">
                    <strong>{entry.title}</strong>
                    <span className="muted log-entry-time">{entry.time.toLocaleTimeString()}</span>
                  </div>
                  {entry.lines.map((line, i) => (
                    <pre key={i}>{line}</pre>
                  ))}
                </div>
              ))}
              {logs.length > 0 && (
                <div className="log-entry-footer">
                  <button className="bottombar-tab" onClick={() => setLogs([])}>清空控制台</button>
                </div>
              )}
            </div>
          )}
          {!logCollapsed && bottomTab === 'outputs' && (
            <div className="bottombar-body" style={{ height: logHeight }}>
              {outputs.length > 0 && (
                <div className="outputs">
                  <strong>产物</strong>
                  {outputs.map((o) => (
                    <div key={o} className="output-item">
                      <a href={api.projectFileUrl(current, o)} target="_blank" rel="noreferrer">
                        {o}
                      </a>
                      {o.endsWith('.wav') && <audio controls src={api.projectFileUrl(current, o)} />}
                    </div>
                  ))}
                </div>
              )}
              {generatedInfo && (
                <div className="outputs">
                  <strong>生成工程</strong>
                  <div className="output-item">
                    <span className="muted">{generatedInfo.path}（工程目录下）</span>
                    <a href={generatedInfo.url} download>
                      下载生成代码 (zip)
                    </a>
                  </div>
                </div>
              )}
              {outputs.length === 0 && !generatedInfo && <div className="muted" style={{ padding: 8 }}>暂无产物；运行离线图后在此查看输出文件。</div>}
            </div>
          )}
        </div>
      )}
    </div>
    {loading && <ProjectLoading progress={loading} />}
    </>
  );
}

export default function App() {
  return (
    <ReactFlowProvider>
      <Editor />
    </ReactFlowProvider>
  );
}
