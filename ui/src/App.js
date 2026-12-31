import { nodeFaults, faultInstanceLabel, EMPTY_FAULTS, mergeRuntimeSnapshot } from './runtimeFaults';
import RuntimeConsole from './RuntimeConsole';
import { useRuntimeConsole } from './runtimeConsoleState';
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
import useDeviceInventory from './useDeviceInventory';
import {
  docToViews,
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
  localCallGroups, reorderLocalCallGroup, callOutletKey, physicalDriveHandle,
  driveSequenceTargets,
  removeFlowEdgesForNodes,
  manualNodeSizes,
} from './graphUtils';
import { historyReturnLanes, layoutCanvas, sameLayoutInput } from './canvasLayout';
import OrpheusNode from './OrpheusNode';
import { tracePort } from './portTrace';
import PortTraceOverlay from './PortTraceOverlay';
import AudioEdge, { audioEdgeError } from './AudioEdge';
import ControlEdge from './ControlEdge';
import DriveEdge from './DriveEdge';
import SignalLegend from './SignalLegend';
import GraphTiming, { timingForView, timingEdgeIndex, timingSummary } from './GraphTiming';
import ClockTree, { resolveClockAddress } from './ClockTree';
import useClockTimingPreview from './useClockTimingPreview';
import ParamPanel from './ParamPanel';
import InspectorWorkspace from './InspectorWorkspace';
import SignalLabelPanel from './SignalLabelPanel';
import ParamBrowser from './ParamBrowser';
import Palette from './Palette';
import SourceComponentDialog from './SourceComponentDialog';
import ProjectTree from './ProjectTree';
import { clockPreviewScope, resolveViewPath, retainChainTabs } from './viewHierarchy';
import ViewNavigation from './ViewNavigation';
import WorkspaceNavigator, { PageTabs } from './WorkspaceNavigator';
import { environmentKey, isEnvironment, environmentOf, pageList, environmentNames, editEnvironment,
  executionDocument, rememberPages, restorePages } from './workspacePages';
import CompileMacroControls, { activeDefinitions, macroActive, exclusiveCandidates, visibleForMacro } from './CompileMacroControls';
import ModelDriveTree from './ModelDriveTree';
import ModelPortPanel, { ModelPortNode, PortEditor } from './ModelPortPanel';
import { endpointOptions, environmentName, modelNodeId, placementPolicy, portProjection, staleBindings, switchEnvironment, withoutPort } from './modelPorts';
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
import TuningDataDialog from './TuningDataDialog';
import ObservationDialog from './ObservationDialog';
import ApplicationTemplateDialog from './ApplicationTemplateDialog';
import { viewEntry } from './identityUtils';
import { PLACEHOLDER_ID, newTodo } from './placeholder';
import ProjectLoading from './ProjectLoading';
import { liveTarget, parameterAddress, targetKind, runtimeAddress, matchesRuntimeValue, sendLiveParameter } from './liveParameter';
import { interfaceState, initialInterfaceUi, updateInterfaceUi, canEditDesignParameter, validateTriggerConnection } from './interfaceModel';
import { t as $t, useLocale } from './i18n';

const nodeTypes = { orpheus: OrpheusNode, modelPort: ModelPortNode };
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
  if (!src) return $t("控制源参数不存在：{0}:{1}", [params.source, ctlParamId(params.sourceHandle)]);
  if (!dst) return $t("目标参数不存在：{0}:{1}", [params.target, ctlParamId(params.targetHandle)]);
  if (!src.schema.control_source)
    return $t("参数 {0}:{1} 未声明 control_source，不能作为控制源", [params.source, src.schema.id]);
  if (src.schema.access === 'write') return $t("控制源 {0} 仅允许写入，不能读取", [src.schema.id]);
  if (!dst.schema.bindable)
    return $t("参数 {0}:{1} 未声明 bindable，不能作为控制目标", [params.target, dst.schema.id]);
  if (!canEditDesignParameter(dst.schema, dst.node.data)) return $t("目标参数 {0} 不允许直接写入，不能作为控制目标", [dst.schema.id]);
  if (dst.schema.affects_signature)
    return $t("目标参数 {0} 影响端口签名（affects_signature），不能作为控制目标", [dst.schema.id]);
  if (!CONTROL_TARGET_POLICIES.includes(dst.schema.update_policy))
    return $t("目标参数 {0} 的更新策略为 {1}，控制目标仅支持 immediate/smoothed/block_boundary", [dst.schema.id, dst.schema.update_policy || $t('未声明')]);
  if (src.schema.type !== dst.schema.type)
    return $t("类型不匹配：{0} → {1}", [src.schema.type, dst.schema.type]);
  if (src.shape === null || dst.shape === null)
    return $t("形状求值失败：{0} → {1}", [shapeText(src.shape), shapeText(dst.shape)]);
  if (!shapeEquals(src.shape, dst.shape))
    return $t("形状不匹配：{0} → {1}", [shapeText(src.shape), shapeText(dst.shape)]);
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
  const locale = useLocale();
  const editLease = useEditLease();
  const { canEditRef } = editLease;
  const [catalog, setCatalog] = useState([]);
  const [projects, setProjects] = useState([]);
  const [examples, setExamples] = useState([]);
  const [current, setCurrent] = useState(null); // current project name
  const [doc, setDoc] = useState(null); // last saved/loaded document
  const [views, setViews] = useState({ main: EMPTY_VIEW });
  const [subsMeta, setSubsMeta] = useState([]);
  // 视图 main 对应编辑器当前装入的环境，运行目标单独选择。
  const [environmentOperation, setEnvironmentOperation] = useState(false);
  const environmentOperationRef = useRef(false);
  const withEnvironmentLock = useCallback(async action => {
    if (environmentOperationRef.current) throw new Error($t('正在执行工程操作，请稍候'));
    if (rtRef.current.recoveryUnknown) throw new Error($t('运行状态未确认，请先重新加载工程。'));
    environmentOperationRef.current = true;
    setEnvironmentOperation(true);
    try { return await action(); }
    finally { environmentOperationRef.current = false; setEnvironmentOperation(false); }
  }, []);
  const [openTabs, setOpenTabs] = useState(['main']);
  const [activeView, setActiveView] = useState('main');
  const [viewPaths, setViewPaths] = useState({});
  const [selectedId, setSelectedId] = useState(null);
  const [edgeInspection, setEdgeInspection] = useState(null);
  const [selectedIds, setSelectedIds] = useState([]);
  const [macroView, setMacroView] = useState('all');
  useEffect(() => setMacroView('all'), [current]);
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
  const [showClockTree, setShowClockTree] = useState(false);
  const [releaseUndo, setReleaseUndo] = useState(null);
  const [releasePreview, setReleasePreview] = useState(null);
  const [releaseSaveError, setReleaseSaveError] = useState(null);
  const releasePreviewRef = useRef(null);
  releasePreviewRef.current = releasePreview;
  const [clockLocate, setClockLocate] = useState(null);
  const [sourceComponentProject, setSourceComponentProject] = useState(null);
  const clipboardRef = useRef(null);
  const pasteCountRef = useRef(0);
  const [showParams, setShowParams] = useState(false);
  const [tuningProject, setTuningProject] = useState(null);
  const [observationProject, setObservationProject] = useState(null);
  const [lastRecording, setLastRecording] = useState(null);
  const [applicationProject, setApplicationProject] = useState(null);
  const [debug, setDebug] = useState(null);
  const [recordingDock, setRecordingDock] = useState(null);
  const [pipelineDock, setPipelineDock] = useState(null);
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
  const localeRef = useRef(locale);
  // 语言切换后重新拉取本地化组件目录，并把新名称/说明同步到现有节点数据（不改参数与连线）。
  useEffect(() => {
    if (localeRef.current === locale) return undefined;
    localeRef.current = locale;
    let active = true;
    const controller = new AbortController();
    (async () => {
      try {
        const components = await (current
          ? api.listProjectComponents(current, { signal: controller.signal })
          : api.listComponents({ signal: controller.signal }));
        if (!active) return;
        setCatalog(components);
        const byId = Object.fromEntries(components.map((component) => [component.id, component]));
        setViews((previous) => Object.fromEntries(Object.entries(previous).map(([key, view]) => [key, {
          ...view,
          nodes: (view?.nodes || []).map((node) => {
            if (isSubRef(node.data.component)) return node;
            const comp = byId[node.data.component];
            if (!comp) return node;
            return { ...node, data: { ...node.data,
              missing: false,
              parameters: comp.parameters || [],
              bulkSlots: comp.bulk_slots || [],
              manifestPorts: comp.ports || [],
              ports: resolvePorts(comp, node.data.params),
              clockSource: !!comp.clock_source,
              declaredInterfaces: !!comp.declared_interfaces,
              packageType: comp.package_type || 'source',
              blockers: comp.blockers || [],
              platforms: comp.platforms || [],
            } };
          }),
        }])));
        setComponentSchemaRevision((version) => version + 1);
      } catch (error) {
        // 刷新失败保留原目录，不打断当前编辑。
      }
    })();
    return () => { active = false; controller.abort(); };
  }, [locale, current]);
  const [nodeNotes, setNodeNotes] = useState({});
  const [nodeReading, setNodeReading] = useState(null);
  const [nodeNotesDirty, setNodeNotesDirty] = useState(false);
  const [documentVersion, setDocumentVersion] = useState(0);
  const [leftTab, setLeftTab] = useState('palette');
  const [canvasStyleId, setCanvasStyleId] = useState(readCanvasStyle);
  const minimal = canvasStyleId === 'minimal';
  const savedPanels = useRef({ left: minimal, right: minimal, collapsed: !minimal });
  const [leftOpen, setLeftOpen] = useState(!minimal);   // 组件库
  const [leftWidth, setLeftWidth] = useState(() => {
    try {
      const v = parseInt(localStorage.getItem('orpheus.leftWidth') || '', 10);
      if (Number.isFinite(v)) return Math.min(480, Math.max(160, v));
    } catch (e) {
      /* ignore */
    }
    return 200;
  });
  const [rightOpen, setRightOpen] = useState(!minimal); // 参数面板/子组件面板
  const [compiledTiming, setCompiledTiming] = useState(null);
  const [driveDisplay, setDriveDisplay] = useState('labels');
  // 调试页保留实时控件与时序信息。
  const canvasStyle = resolveCanvasStyle(debugging && minimal ? 'compact' : canvasStyleId);
  const changeCanvasStyle = (id) => {
    const style = resolveCanvasStyle(id);
    // 极简与常规画布分别记住本次会话的面板状态，切换不动工程布局。
    if ((style.id === 'minimal') !== minimal) {
      const previous = savedPanels.current;
      savedPanels.current = { left: leftOpen, right: rightOpen, collapsed: logCollapsed };
      setLeftOpen(previous.left);
      setRightOpen(previous.right);
      setLogCollapsed(previous.collapsed);
    }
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
  const [status, setStatus] = useState($t('未连接后端'));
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
  const { inventory: deviceOptions, refresh: refreshDevices } = useDeviceInventory(api.listDevices);
  const [rt, setRt] = useState({ running: false, logs: [], probes: {} });
  const [runtimeConsole, clearRuntimeConsole] = useRuntimeConsole(current + ':' + documentVersion, rt);
  const [logCollapsed, setLogCollapsed] = useState(minimal);
  const [logHeight, setLogHeight] = useState(180);
  const { screenToFlowPosition, getNode, getZoom, setCenter, fitBounds, fitView } = useReactFlow();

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
  useEffect(() => {
    if (current && rt.observation?.run_id) setLastRecording({ project: current, recording: rt.observation });
  }, [current, rt.observation]);
  const withProjectTransition = useCallback(async action => {
    if (rtRef.current.running || rtRef.current.starting || rtRef.current.stopping || environmentOperationRef.current) {
      setStatus($t('运行或工程操作期间不能切换工程，请先停止或等待完成。'));
      return false;
    }
    if (rtRef.current.recoveryUnknown) {
      setStatus($t('运行状态未确认，请先重新加载工程。'));
      return false;
    }
    return withEnvironmentLock(action);
  }, [withEnvironmentLock]);


  const paramCtx = useMemo(
    () => ({ projectName: current, dynamicOptions: { devices: deviceOptions }, refreshDevices }),
    [current, deviceOptions, refreshDevices]
  );

  const dirtyRef = useRef(dirty);
  dirtyRef.current = dirty;
  const pendingSaveRef = useRef(Promise.resolve());
  const snapshotRef = useRef(null);
  const saveBusyRef = useRef(false);
  const layoutPendingRef = useRef(0);
  const draggingRef = useRef(false);
  const dragPositionsRef = useRef(new Map());
  const resizeChangesRef = useRef(new Set());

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
  const previousMinimal = useRef(minimal);
  useEffect(() => {
    if (previousMinimal.current === minimal) return;
    previousMinimal.current = minimal;
    // 等待侧栏收放与节点重新测量，再调整视口，不改变节点坐标。
    let frame = requestAnimationFrame(() => {
      frame = requestAnimationFrame(() => fitView({ padding: 0.09, maxZoom: 1.25 }));
    });
    return () => cancelAnimationFrame(frame);
  }, [minimal, fitView]);
  const initializedViewRef = useRef('');
  const [portCanvas, setPortCanvas] = useState({});
  const portDrag = useRef(new Map());
  const [portEdit, setPortEdit] = useState(null);
  useEffect(() => {
    setPortEdit(null);
    setPortCanvas({});
    portDrag.current.clear();
  }, [activeView, current]);
  const activeSubId = activeView === 'main' ? null : subIdOf(activeView);
  const activeSub = activeSubId ? subsMeta.find((s) => s.id === activeSubId) : null;
  const policy = useMemo(() => placementPolicy(doc, subsMeta, activeView, catalogById, views),
    [doc, subsMeta, activeView, catalogById, views]);
  const stale = useMemo(() => policy.environmentContext ? staleBindings(subsMeta, view, policy.ids) : [],
    [policy, subsMeta, view]);
  const interfaceDocument = useMemo(() => doc ? viewsToDoc(views, subsMeta, doc) : null,
    [views, subsMeta, doc]);
  const editorEnv = policy.separated ? environmentName(doc) : null;
  // The environment shown by the document is the single execution selection.
  const activeEnv = editorEnv;
  const editorPage = policy.environment ? environmentKey(editorEnv) : activeView;
  // 切换工程时重置导航；同一工程内切换画布保持用户当前侧栏。
  useEffect(() => {
    setLeftTab(tab => tab === 'project' ? 'palette' : tab);
  }, [current, policy.separated]);
  const pages = policy.separated ? pageList(doc, subsMeta, policy.ids) : [];
  const runtimeDocument = useMemo(() => activeEnv ? executionDocument(interfaceDocument, activeEnv) : interfaceDocument,
    [activeEnv, interfaceDocument]);
  const editingActive = !rt.running || (!rt.graphMismatch && (!rt.execution?.environment || rt.execution.environment === editorEnv));
  const structureEditable = canEdit && !rt.running && !rt.starting && !rt.stopping && !environmentOperation && !externalChange && !rt.recoveryUnknown;
  const structureGuardRef = useRef(null);
  structureGuardRef.current = () => {
    if (!canEditRef.current) return false;
    if (rtRef.current.running || rtRef.current.starting || rtRef.current.stopping || environmentOperationRef.current || rtRef.current.recoveryUnknown || externalChange) {
      setStatus($t('当前运行或构建期间锁定图结构；仍可查看、移动布局和调整已声明的实时参数。'));
      return false;
    }
    return true;
  };
  const editingActiveRef = useRef(editingActive);
  editingActiveRef.current = editingActive;
  useEffect(() => {
    if (policy.separated && current && !loading && !debug) {
      rememberPages(current, { page: editorPage, editor: editorEnv, tabs: openTabs });
    }
  }, [current, policy.separated, editorPage, editorEnv, openTabs, loading, debug]);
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
    const viewKey = `${current || 'empty'}:${editorPage}`;
    if (debug?.component || !nodesInitialized || !view.nodes.length || initializedViewRef.current === viewKey) return;
    initializedViewRef.current = viewKey;
    updateView(activeView, (currentView) => ({
      ...currentView,
      nodes: currentView.nodes.map((node) => ({ ...node })),
    }));
  }, [editorPage, activeView, current, debug?.component, nodesInitialized, updateView, view.nodes.length]);

  // ---------------------------------------------------------- data loading

  const refreshProjects = useCallback(async () => {
    try {
      setProjects(await api.listProjects());
    } catch (e) {
      setStatus($t("后端连接失败: {0}", [api.errorDetail(e)]));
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

  const loadDocument = useCallback(async (name, document, comps, controller, notes, revision, preserveView, runtimeSnapshot) => {
    const structured = !!document.models || document.subcomponents?.some(s => s.ports?.some(p => p.model_port));
    const restored = structured ? restorePages(name, document) : null;
    const draft = restored?.document || document;
    const { views: v, subsMeta: sm } = await docToViewsAsync(draft, comps, {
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
    try { sessionStorage.setItem('orpheus.current-project', name); } catch {}
    setDoc(draft);
    setViews(v);
    setSubsMeta(sm);
    setOpenTabs((tabs) => restored ? restored.tabs : preserveView ? tabs.filter((key) => v[key]) : ['main']);
    setActiveView((key) => restored ? (isEnvironment(restored.page) ? 'main' : restored.page)
      : preserveView && v[key] ? key : 'main');
    if (!preserveView) setViewPaths({});
    setSelectedId(null);
    setSelectedIds([]);
    setDirty(false);
    setNodeNotesDirty(false);
    setShowSettings(false);
    setShowClockTree(false);
    setReleaseUndo(null);
    setReleasePreview(null);
    setReleaseSaveError(null);
    setClockLocate(null);
    setSourceComponentProject(null);
    setShowParams(false);
    setTuningProject(null);
    setApplicationProject(null);
    if (!preserveView) setDocumentVersion((version) => version + 1);
    setNodeNotes(notes.notes || {});
    setNodeReading(null);
    if (!preserveView) {
      setLastRecording(runtimeSnapshot?.observation?.run_id ? { project: name, recording: runtimeSnapshot.observation } : null);
      setOutputs([]);
      setGeneratedInfo(null);
      setIdMap([]);
      setLog(null);
      setRt({ running: false, logs: [], probes: {} });
    }
    if (runtimeSnapshot?.running || runtimeSnapshot?.starting) {
      const actual = runtimeSnapshot.execution?.environment;
      const mismatch = (structured && (!actual || actual !== environmentName(document))) || runtimeSnapshot.execution?.project_revision !== revision;
      setRt({ ...mergeRuntimeSnapshot({ running: false, logs: [], probes: {} }, runtimeSnapshot),
        graphMismatch: runtimeSnapshot.running && mismatch, recovering: !!runtimeSnapshot.starting });
      setLogCollapsed(false);
    } else if (runtimeSnapshot?.recoveryUnknown) {
      setRt({ running: false, logs: [], probes: {}, recoveryUnknown: true });
    } else if (preserveView) {
      setRt(previous => ({ ...previous, recoveryUnknown: false }));
    }
    reportLoading(controller, { stage: 'render', nodeCount: v.main.nodes.length });
  }, [reportLoading]);

  const fetchProject = useCallback(async (name, controller, preserveView = false) => {
    reportLoading(controller, { name, stage: 'fetch', completed: 0, total: 4 });
    let completed = 0;
    const received = (value) => {
      reportLoading(controller, { completed: ++completed });
      return value;
    };
    const config = { signal: controller.signal };
    const [{ document, revision }, projectComponents, notes, runtimeSnapshot] = await Promise.all([
      api.getProjectSnapshot(name, config).then(received),
      api.listProjectComponents(name, config).then(received),
      api.getNodeNotes(name, config).then(received),
      api.rtStatus(name, config).catch(() => ({ recoveryUnknown: true })).then(received),
    ]);
    await loadDocument(name, document, projectComponents, controller, notes, revision, preserveView, runtimeSnapshot);
  }, [loadDocument, reportLoading]);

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
        setStatus($t('后端已连接'));
        if (projs.length > 0) {
          let recent;
          try { recent = sessionStorage.getItem('orpheus.current-project'); } catch {}
          await fetchProject(projs.find(p => p.name === recent)?.name || projs[0].name, controller);
        } else {
          loadControllerRef.current = null;
          setLoading(null);
        }
      } catch (e) {
        failLoading(controller, $t("后端连接失败: {0}（请先运行 orpheus-cli serve）", [api.errorDetail(e)]));
      }
    })();
    return () => controller.abort();
  }, [failLoading, fetchProject, reportLoading, startLoading]);

  useEffect(() => () => loadControllerRef.current?.abort(), []);

  const reloadCurrent = useCallback(async () => {
    if (!current || loadControllerRef.current || saveBusyRef.current || layoutPendingRef.current) return;
    if (rtRef.current.running || rtRef.current.starting || rtRef.current.stopping || environmentOperationRef.current) {
      setStatus($t('运行或工程操作期间不能重新加载工程，请先停止或等待完成。'));
      return;
    }
    const controller = startLoading(current);
    try {
      await fetchProject(current, controller, true);
    } catch (error) {
      failLoading(controller, $t("重新加载失败: {0}", [api.errorDetail(error)]));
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
        if (debugging || dirtyRef.current || nodeNotesDirty || rtRef.current.running || rtRef.current.stopping || environmentOperationRef.current) {
          setExternalChange(true);
          if (rtRef.current.running) setRt(previous => ({ ...previous, graphMismatch: true }));
          setStatus($t('检测到磁盘更新，已暂停自动保存；当前草稿仍保留。'));
        } else {
          await reloadCurrent();
        }
      } catch (error) {
        if (!controller.signal.aborted) setStatus($t("检查工程更新失败: {0}", [api.errorDetail(error)]));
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
        setStatus(rtRef.current.recoveryUnknown ? $t('运行状态未确认，请先重新加载工程。')
          : rtRef.current.graphMismatch ? $t('无法确认当前设计版本与运行会话一致，请停止后重新加载。')
          : $t("已打开工程 {0}", [current]));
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
    if (!(rt.running || rt.starting) || rt.stopping || !current) return undefined;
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
          setStatus(
            s.exit_code == null ? $t('实时会话已断开，退出状态未确认') : s.exit_code === 0 ? $t('实时会话已结束') : $t("实时进程异常退出 (code {0})，原因见日志", [s.exit_code])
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
        const recovering = rtRef.current.recovering;
        const mismatch = !!(recovering && s.running && ((editorEnv && (!s.execution?.environment || s.execution.environment !== editorEnv)) || s.execution?.project_revision !== snapshotRef.current?.revision));
        if (recovering && !s.starting && !s.running) setStatus($t('已结束工程启动或批处理，未取得运行会话。'));
        else if (recovering && s.running) setStatus(mismatch
          ? $t('无法确认当前设计版本与运行会话一致，请停止后重新加载。')
          : $t('已恢复正在运行的会话。'));
        setRt(previous => ({ ...mergeRuntimeSnapshot(previous, s),
          graphMismatch: previous.graphMismatch || mismatch, recovering: previous.recovering && !!s.starting }));
        if (!mismatch && editingActiveRef.current && (Object.keys(s.probes || {}).length > 0 || Object.keys(s.probe_meta || {}).length > 0)) {
          setViews((prev) => {
            const next = {};
            for (const [key, v] of Object.entries(prev)) {
              next[key] = {
                ...v,
                nodes: v.nodes.map((nd) =>
                  (s.probes?.[nd.id] || s.probe_meta?.[nd.id]) ? { ...nd, data: { ...nd.data, probe: s.probes?.[nd.id] || nd.data.probe, probeMeta: s.probe_meta?.[nd.id], probeSession: s.session_id } } : nd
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
  }, [rt.running, rt.starting, rt.stopping, current, editorEnv]);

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
    const preview = releasePreviewRef.current;
    const previewMatches = preview?.snapshot === snapshotRef.current
      && preview.documentKey === JSON.stringify(document);
    if (previewMatches) setReleaseSaveError(null);
    try {
      setDoc(document);
      setDirty(false);
      dirtyRef.current = false;
      const token = api.getEditToken();
      const request = pendingSaveRef.current
        .catch(() => {})
        .then(async () => {
          const snapshot = snapshotRef.current;
          if (snapshot?.name !== current || !snapshot.revision) throw new Error($t('缺少工程版本，请重新加载。'));
          const result = await api.saveProject(current, executionDocument(document, activeEnv ? environmentName(document) : null), snapshot.revision, token);
          if (snapshotRef.current === snapshot) {
            const saved = { ...snapshot, revision: result.revision };
            snapshotRef.current = saved;
            if (previewMatches && preview.snapshot === snapshot) {
              setCompiledTiming({ snapshot: saved, timing: { ...preview.timing, project_revision: saved.revision } });
              setReleasePreview((previous) => previous === preview ? null : previous);
            }
          }
        });
      pendingSaveRef.current = request;
      await request;
      setStatus($t("已保存 {0} · {1}", [current, new Date().toLocaleTimeString()]));
      return true;
    } catch (e) {
      if (e.response?.status === 412) setExternalChange(true);
      else if (previewMatches) setReleaseSaveError({ preview, detail: api.errorDetail(e) });
      setDirty(true);
      dirtyRef.current = true;
      setStatus($t("保存失败: {0}", [api.errorDetail(e)]));
      return false;
    } finally {
      saveBusyRef.current = false;
      setSaving(false);
    }
  }, [current, externalChange, canEditRef, activeEnv]);

  const doSave = useCallback(() => doc && persistDocument(viewsToDoc(views, subsMeta, doc)),
    [doc, persistDocument, views, subsMeta]);

  // debounced auto-save: fire 1.5s after the last edit while dirty
  useEffect(() => {
    if (!canEdit || !dirty || !autoSave || !current || loading || externalChange || saving || environmentOperation || rt.starting) return undefined;
    const timer = setTimeout(doSave, AUTOSAVE_DELAY_MS);
    return () => clearTimeout(timer);
  }, [canEdit, dirty, autoSave, current, doSave, loading, externalChange, saving, environmentOperation, rt.starting]);

  // debounced auto-save for per-node notes sidecar
  useEffect(() => {
    if (!canEdit || !nodeNotesDirty || !current || loading || externalChange) return undefined;
    const timer = setTimeout(async () => {
      const token = api.getEditToken();
      try {
        await api.saveNodeNotes(current, nodeNotes);
        if (token && token === api.getEditToken()) setNodeNotesDirty(false);
      } catch (e) {
        if (token === api.getEditToken()) setStatus($t("节点笔记保存失败: {0}", [api.errorDetail(e)]));
      }
    }, AUTOSAVE_DELAY_MS);
    return () => clearTimeout(timer);
  }, [canEdit, nodeNotesDirty, current, nodeNotes, loading, externalChange]);

  // Ctrl+S
  useEffect(() => {
    const onKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 's') {
        e.preventDefault();
        if (environmentOperationRef.current || rtRef.current.starting) return;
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
    request.catch((error) => setStatus($t("布局未保存: {0}", [api.errorDetail(error)])))
      .finally(() => { layoutPendingRef.current -= 1; });
  }, [current, activeView]);

  const saveViewPositions = useCallback((moved) => {
    // 新环境尚未保存时，布局接口仍指向上一次保存的主图。
    if (activeView === 'main' && editorEnv) {
      // 非活动页不走仅识别运行图的旧布局补丁。
      if (canEditRef.current && moved.some(m => m.position)) setDirty(true);
      return;
    }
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
  }, [activeView, doc, savePositions, editorEnv, canEditRef]);

  const [arranging, setArranging] = useState(false);
  const layoutContextRef = useRef(null);
  useLayoutEffect(() => {
    layoutContextRef.current = { current, activeView, editorPage, view, blocked: loading || saving || externalChange };
    return () => { layoutContextRef.current = null; };
  }, [activeView, editorPage, current, externalChange, loading, saving, view]);

  const autoLayout = useCallback(async () => {
    if (!current || arranging || loading || saving || externalChange || draggingRef.current || !nodesInitialized) return;
    const measured = view.nodes.map((node) => getNode(node.id));
    if (measured.some((node) => !node?.width || !node.height)) {
      setStatus($t('节点尺寸尚未就绪，暂不能自动排布。'));
      return;
    }
    const sized = view.nodes.map((node, index) => ({
      ...node, width: measured[index].width, height: measured[index].height,
    }));
    const onSamePage = () => layoutContextRef.current?.current === current
      && layoutContextRef.current.editorPage === editorPage;
    setArranging(true);
    try {
      const { positions, bounds } = await layoutCanvas(sized, view.edges);
      if (!onSamePage()) return;
      if (layoutContextRef.current.blocked || draggingRef.current
        || !sameLayoutInput(view, layoutContextRef.current.view)) {
        setStatus($t('画布已变化，本次自动排布已取消。'));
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
      if (onSamePage()) setStatus($t("自动排布失败: {0}", [api.errorDetail(error)]));
    } finally {
      if (layoutContextRef.current) setArranging(false);
    }
  }, [activeView, editorPage, arranging, current, externalChange, fitBounds, getNode, loading, nodesInitialized, saveViewPositions,
    saving, updateView, view]);

  const onNodesChange = useCallback(
    (changes) => {
      if (debugging) changes = changes.filter((c) => c.type === 'select' || c.type === 'dimensions');
      else if (changes.some(change => !['select', 'dimensions', 'position'].includes(change.type)) && !structureGuardRef.current())
        changes = changes.filter(change => ['select', 'dimensions', 'position'].includes(change.type));
      if (!changes.length) return;
      const removed = changes.filter((c) => c.type === 'remove').map((c) => c.id);
      updateView(activeView, (v) => {
        const gone = new Set(removed);
        let nodes = applyNodeChanges(changes, v.nodes);
        if (!debugging && canEditRef.current) nodes = manualNodeSizes(nodes, changes);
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
      // A resizer publishes dimensions with updateStyle, then a distinct end
      // event. Persist exactly that manual action, not automatic measurements.
      if (!debugging && canEditRef.current) {
        for (const change of changes) {
          if (change.type !== 'dimensions') continue;
          const key = JSON.stringify([current, activeView, change.id]);
          if (change.updateStyle && change.dimensions) resizeChangesRef.current.add(key);
          if (change.resizing === false && resizeChangesRef.current.delete(key)) setDirty(true);
        }
      }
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
    [activeView, selectedId, updateView, canEditRef, saveViewPositions, debugging, current]
  );

  /** 显式删除选中节点（多选/单选通用；连边一并清理）。 */
  const deleteSelected = useCallback(() => {
      if (!structureGuardRef.current()) return;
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
      if (!structureGuardRef.current()) return;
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
      window.alert($t('提示：选中节点的接口（端口集合）不一致，编译将报错。\n仍已设为替代组，请确认各成员组件端口一致。'));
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
    setStatus($t("已设替代组（{0} 个成员）：{1}", [ids.length, ids.join($t('、'))]));
  }, [selectedIds, view, activeView, updateView, portInterfaces]);

  /** 解除替代组：清空选中节点所在组的全部成员 alters（组内未选中成员一并清，保持对称）。 */
  const clearAlterGroup = useCallback(() => {
      if (!structureGuardRef.current()) return;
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
    setStatus($t("已解除替代组（{0} 个成员）", [clearIds.size]));
  }, [selectedIds, view, activeView, updateView]);

  const onEdgesChange = useCallback(
    (changes) => {
      if (debugging || (changes.some(change => change.type !== 'select') && !structureGuardRef.current())) changes = changes.filter(change => change.type === 'select');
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
        setStatus($t("已复制 {0} 个节点及内部连线", [clipboardRef.current.nodes.length]));
      } else if (key === 'v' && clipboardRef.current?.nodes.length) {
        if (!structureGuardRef.current()) return;
        event.preventDefault();
        if (activeSub?.read_only || clipboardRef.current.nodes.some(n => !policy.allows(n.data.component))) {
          setStatus('无法粘贴，请检查组件所属画布和编辑权限');
          return;
        }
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
  }, [activeView, current, selectedIds, updateView, view, canEditRef, debugging, policy, activeSub]);

  const explicitCallDrag = useRef(false);
  const [explicitCallSource,setExplicitCallSource]=useState(null);
  const onConnect = useCallback(
    (params, replacedEdge = null) => {
      if (!structureGuardRef.current()) return;
      if (!canEditRef.current) return;
      if (params.source?.startsWith('@port/') || params.target?.startsWith('@port/')) return;
      const remainingEdges = view.edges.filter((edge) => edge.id !== replacedEdge?.id);
      const previous = view.edges.find(edge=>edge.id===replacedEdge?.id);
      const persistent = previous?.data ? {...previous.data} : {};
      if(previous&&(previous.source!==params.source||previous.sourceHandle!==params.sourceHandle)) delete persistent.call_order;
      const replaceOrAdd = (edge) => updateView(activeView, (v) => ({
        ...v,
        edges: addEdge({...edge,...(Object.keys(persistent).length||edge.data?{data:{...persistent,...edge.data}}:{})},
          v.edges.filter((existing) => existing.id !== replacedEdge?.id)),
      }));
      if (isDriveHandle(params.sourceHandle) || isDriveHandle(params.targetHandle)) {
        const error = validateDriveConnection(view.nodes, remainingEdges, params, flowMode);
        if (error) {
          setStatus($t("执行连接被拒绝：{0}", [error]));
          return;
        }
        replaceOrAdd(reconnectDriveEdge(previous?{...previous,data:persistent}:null, params));
        setDirty(true);
        setStatus($t('已连接驱动入口；后续沿计算数据链传播，声明边界截断'));
        return;
      }
      // Alt-drag an actual declared drive output to create an explicit
      // call-only edge (rather than silently coercing incompatible payloads).
      const explicitNamed = explicitCallDrag.current || (previous && isDriveEdge(previous));
      if (explicitNamed && !isControlHandle(params.sourceHandle) && !isControlHandle(params.targetHandle)) {
        const nodes=view.nodes.map(node=>getNode(node.id)||node);
        const source=nodes.find(node=>node.id===params.source)?.data.ports?.find(p=>p.id===params.sourceHandle);
        const allowed=flowMode==='task_sequence'&&source?.drive_port_no!==undefined&&
          driveSequenceTargets(nodes,remainingEdges,params.source).some(({node,port})=>node===params.target&&port===params.targetHandle);
        if(!allowed || activeSub?.read_only){setStatus($t('显式调用连接被拒绝：请选择真实驱动出口和未被调用的处理入口'));return;}
        replaceOrAdd({...params,type:'drive',id:`ed-${params.source}:${params.sourceHandle}-${params.target}:${params.targetHandle}`});
        setDirty(true);return;
      }
      // 控制引脚只能连控制引脚，音频引脚只能连音频引脚（交叉拒绝）
      const srcCtl = isControlHandle(params.sourceHandle);
      const dstCtl = isControlHandle(params.targetHandle);
      if (srcCtl !== dstCtl) {
        setStatus($t('控制引脚只能与控制引脚相连（不能与音频引脚交叉连接）'));
        return;
      }
      // an input pin may be driven by exactly one wire（控制目标引脚同样独占）
      const conditionOf = id => view.nodes.find(n=>n.id===id)?.data.compileCondition;
      const occupied = remainingEdges.some(
        (e) => e.target === params.target && e.targetHandle === params.targetHandle
          && !exclusiveCandidates(conditionOf(e.source), conditionOf(params.source), doc?.compile_configs)
      );
      if (occupied) {
        setStatus($t("输入引脚 {0}:{1} 已有连线（先删除原连线）", [params.target, params.targetHandle]));
        return;
      }
      if (srcCtl) {
        if (params.sourceHandle === AUTO_PARAMETER_HANDLE) {
          const sourceNode = view.nodes.find((node) => node.id === params.source);
          const target = controlEndpointInfo(view.nodes, params.target, params.targetHandle);
          const inferred = scalarParameterHandle(target?.schema.type);
          if (!isParameterValueSource(sourceNode?.data.component) || !inferred) {
            setStatus($t('自动参数输出仅支持浮点、整数或布尔标量'));
            return;
          }
          params = { ...params, sourceHandle: inferred };
        }
        // 控制连接：control_source → bindable，类型/形状/更新策略静态校验
        const err = validateControlConnection(view.nodes, params);
        if (err) {
          setStatus($t("控制连接被拒绝：{0}", [err]));
          return;
        }
        const id = `ec-${params.source}:${ctlParamId(params.sourceHandle)}-${params.target}:${ctlParamId(params.targetHandle)}`;
        replaceOrAdd({ ...params, id, type: 'control' });
      } else {
        const error = validateTriggerConnection(view.nodes, params, remainingEdges);
        if (error) {
          setStatus($t("接口连接被拒绝：{0}", [error]));
          return;
        }
        replaceOrAdd(params);
      }
      setDirty(true);
    },
    [activeView, activeSub?.read_only, getNode, updateView, view.edges, view.nodes, flowMode, canEditRef, doc?.compile_configs]
  );

  const onConnectStart = useCallback((event, connection) => {
    explicitCallDrag.current=connection.handleType==='source'&&!!event.altKey;
    setExplicitCallSource(explicitCallDrag.current?connection.nodeId:null);
  }, []);
  const onConnectEnd = useCallback(() => {
    explicitCallDrag.current=false;
    setExplicitCallSource(null);
  }, []);

  const onDragOver = useCallback((event) => {
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
  }, []);

  const onDrop = useCallback(
    (event) => {
      if (!structureGuardRef.current()) return;
      event.preventDefault();
      if (!canEditRef.current) return;
      const componentId = event.dataTransfer.getData('application/orpheus-component');
      const comp = catalogById[componentId];
      if (!comp) return;
      if (activeSub?.read_only || !policy.allows(componentId)) {
        setStatus(activeSub?.read_only ? $t('当前组件只读') : $t('组件与当前画布的归属或部署约束不兼容'));
        return;
      }
      if (comp.bridge_config && activeView !== 'main') {
        setStatus($t('访问桥属于工程部署配置，只能放在主图'));
        return;
      }
      if (componentId === activeView) {
        setStatus($t('子组件不能包含自身'));
        return;
      }
      const short = isSubRef(componentId) ? subIdOf(componentId) : componentId.split('.').pop();
      const id = uniqueNodeId(view.nodes, short);
      const params = defaultParams(comp);
      if ((['orpheus.builtin.task_source', 'orpheus.builtin.buffer_source'].includes(componentId)
        || (policy.environmentContext && isSubRef(componentId) && policy.ids.has(subIdOf(componentId)))) && flowMode !== 'task_sequence') {
        setDoc((previous) => ({ ...previous, flow_mode: 'task_sequence' }));
        setStatus($t('已启用显式驱动：按接口的驱动入口和编号出口连线'));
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
              interfaceUi: initialInterfaceUi(),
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
    [catalogById, activeView, view.nodes, screenToFlowPosition, updateView, doc, flowMode, canEditRef, activeSub, policy]
  );

  const [runtimeValues, setRuntimeValues] = useState(null);
  const runtimeReadSequence = useRef(0);
  const readRuntimeParameters = useCallback(async (targets, sessionId = rtRef.current.sessionId) => {
    if (!current || !sessionId || !rtRef.current.running || !editingActiveRef.current
        || rtRef.current.sessionId !== sessionId) return {};
    const seq = ++runtimeReadSequence.current;
    const unique = [...new Map(targets.map(t => [runtimeAddress(t.origin || t), t])).values()];
    const active = () => currentProjectRef.current === current && rtRef.current.running
      && rtRef.current.sessionId === sessionId && editingActiveRef.current;
    const results = {}, origins = {};
    for (let i = 0; i < unique.length && active(); i += 64) {
      const batch = unique.slice(i, i + 64);
      let entries;
      try {
        const reply = await api.rtReadParameters(current, batch.map(t => t.origin || {node:t.node,key:t.key}), sessionId);
        if (!active() || reply?.session_id !== sessionId) return {};
        entries = reply.entries;
        if (!Array.isArray(entries)) throw Error('missing runtime readback');
      } catch (error) {
        entries = batch.map(t => ({ ...(t.origin || t), error: api.errorDetail(error) }));
      }
      for (const target of batch) {
        const key = runtimeAddress(target);
        const origin = target.origin || target;
        const entry = entries.find(e => e.node === origin.node && e.key === origin.key);
        const sameLeaf = entry && entry.canonical_node === target.node && entry.canonical_key === target.key;
        const result = { target, seq, ...(sameLeaf && !entry.error && Number.isInteger(entry.id)
          && Object.prototype.hasOwnProperty.call(entry, 'value')
          ? { value: entry.value, id: entry.id, kind: entry.kind, ready: true }
          : { error: entry?.error || $t('宿主参数映射未确认'), ready: false }) };
        results[key] = result;
        origins[runtimeAddress(origin)] = result;
      }
    }
    if (!active()) return {};
    setRuntimeValues(prev => {
      const sameSession = prev?.project === current && prev?.sessionId === sessionId;
      const values = sameSession ? { ...prev.values } : {};
      const verifiedOrigins = sameSession ? { ...prev.origins } : {};
      Object.entries(origins).forEach(([key, entry]) => {
        if (!verifiedOrigins[key] || entry.seq >= verifiedOrigins[key].seq) verifiedOrigins[key] = entry;
        const leaf = runtimeAddress(entry.target);
        if (entry.ready && (!values[leaf] || entry.seq >= values[leaf].seq)) values[leaf] = entry;
      });
      return { project: current, sessionId, values, origins: verifiedOrigins };
    });
    return results;
  }, [current]);
  const liveSequence = useRef(0);
  const pushLive = useCallback(async (edits) => {
    const { running, sessionId, stopping, endpointFaulted } = rtRef.current;
    if (!edits.length || !running || !current || stopping || environmentOperationRef.current || externalChange) return false;
    if (!editingActiveRef.current) {
      setStatus($t('无法确认当前设计版本与运行会话一致，请停止后重新加载。'));
      return false;
    }
    const epoch = rtPollEpochRef.current;
    const sequence = ++liveSequence.current;
    const active = state => epoch === rtPollEpochRef.current && state.running
      && !state.stopping && state.sessionId === sessionId && editingActiveRef.current;
    const report = liveMessage => setRt(prev =>
      sequence === liveSequence.current && active(prev) ? { ...prev, liveMessage } : prev);
    // Validate every local address before transmitting any of a batch.
    let targets;
    try {
      if (!sessionId || endpointFaulted) throw Error($t('运行会话尚未建立或已故障'));
      targets = edits.map(edit => ({ ...edit,
        target: parameterAddress(views, edit.viewKey, edit.nodeId, edit.key, edit.flatId, edit.trail, true),
        kind: targetKind(views, edit.viewKey, edit.nodeId, edit.key, edit.flatId, edit.trail) }));
    } catch (error) {
      report($t('未执行实时写入：{0}', [api.errorDetail(error)]));
      return false;
    }
    report($t('等待宿主确认参数写入…'));
    const failures = [];
    let confirmed;
    for (const { target, value, kind } of targets) {
      if (!active(rtRef.current)) return false;
      const address = target.node + '.' + target.key;
      try {
        await sendLiveParameter(api.rtSetParam, current, target.origin, value, sessionId);
        // A successful bridge ACK is transport admission, not proof that the
        // next block applied the setting. Confirm the concrete native value.
        if (kind !== 'command') {
          let actual;
          for (let attempt = 0; attempt < 12 && active(rtRef.current); ++attempt) {
            actual = (await readRuntimeParameters([target], sessionId))[runtimeAddress(target)];
            if (actual?.ready && matchesRuntimeValue(actual.value, value)) break;
            await new Promise(resolve => setTimeout(resolve, 75));
          }
          if (!active(rtRef.current) || !actual?.ready || !matchesRuntimeValue(actual.value, value))
            throw Error($t('宿主未确认实际生效值：{0}', [String(actual?.value ?? actual?.error ?? '—')]));
          confirmed = address + ' = ' + actual.value;
        } else confirmed = address + ' ' + $t('命令已接收');
      } catch (error) { failures.push(address + ' · ' + (error.response?.data?.detail || error.message)); }
    }
    const summary = edits.length > 1 ? $t("宿主已确认 {0}/{1} 项", [edits.length - failures.length, edits.length]) : '';
    report(failures.length ? $t('未确认写入 ') + failures[0] + ' ' + summary : summary || $t('宿主已确认 ') + confirmed);
    return failures.length === 0 && active(rtRef.current);
  }, [current, views, externalChange, readRuntimeParameters]);

  const onParamChange = useCallback(
    async (paramId, value) => {
      if (!canEditRef.current) return;
      const editedNode = view.nodes.find((nd) => nd.id === selectedId);
      const schema = editedNode?.data.parameters?.find((p) => p.id === paramId);
      if (schema && !canEditDesignParameter(schema, editedNode.data)) return;
      const live = rtRef.current.running;
      if (live) {
        await pushLive([{ viewKey: activeView, nodeId: selectedId, key: paramId, value, trail: viewPaths[activeView] }]);
        return; // a live instance edit must never alter a shared definition
      } else if (!structureGuardRef.current()) return;
      updateView(activeView, (v) => {
        const nodes = v.nodes.map((nd) => {
          if (nd.id !== selectedId) return nd;
          const params = { ...nd.data.params, [paramId]: value };
          // recompute pins: signature-affecting params (e.g. channels) change port count
          const comp = catalogById[nd.data.component];
          const ports = !live && comp ? resolvePorts(comp, params) : nd.data.ports;
          return { ...nd, data: { ...nd.data, params, ports } };
        });
        // prune edges whose handle no longer exists on the edited node
        // （控制边 handle 为 ctl:<paramId>，不在 ports 列表里：跳过剪线，形状失配改由标红保留）
        const edited = nodes.find((n) => n.id === selectedId);
        const valid = new Set((edited?.data.ports || []).map((p) => p.id));
        const edges = live ? v.edges : v.edges.filter(
          (e) =>
            e.type === 'control' || isDriveEdge(e) ||
            (!(e.source === selectedId && !valid.has(e.sourceHandle)) &&
              !(e.target === selectedId && !valid.has(e.targetHandle)))
        );
        return { nodes, edges };
      });
      setDirty(true);
    },
    [activeView, selectedId, updateView, catalogById, canEditRef, view.nodes, pushLive, viewPaths]
  );

  const onTaskChange = useCallback((nodeId, taskId) => {
      if (!structureGuardRef.current()) return;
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
    async (viewKey, nodeId, paramId, value, flatId) => {
      if (!canEditRef.current) return;
      const nd = (views[viewKey] && views[viewKey].nodes.find((n) => n.id === nodeId)) || null;
      const schema = (nd && nd.data.parameters || []).find((p) => p.id === paramId);
      if (schema && !canEditDesignParameter(schema, nd.data)) return;
      const live = rtRef.current.running;
      if (live) {
        await pushLive([{ viewKey, nodeId, key: paramId, value, flatId }]);
        return;
      } else if (!structureGuardRef.current()) return;
      updateView(viewKey, (v) => {
        const nodes = v.nodes.map((n) => {
          if (n.id !== nodeId) return n;
          const params = { ...n.data.params, [paramId]: value };
          const comp = catalogById[n.data.component];
          const ports = !live && comp ? resolvePorts(comp, params) : n.data.ports;
          return { ...n, data: { ...n.data, params, ports } };
        });
        const edited = nodes.find((n) => n.id === nodeId);
        const valid = new Set((edited && edited.data.ports || []).map((p) => p.id));
        // 同上：控制边不参与按端口的剪线（失配标红保留）
        const edges = live ? v.edges : v.edges.filter(
          (e) =>
            e.type === 'control' || isDriveEdge(e) ||
            (!(e.source === nodeId && !valid.has(e.sourceHandle)) &&
              !(e.target === nodeId && !valid.has(e.targetHandle)))
        );
        return { nodes, edges };
      });
      setDirty(true);
    },
    [views, pushLive, updateView, catalogById, canEditRef]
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
    setStatus($t('已刷新组件声明；现有实例参数、位置和连线保留，请检查变化后的接口。'));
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
    async (items) => {
      if (!canEditRef.current || !items.length) return;
      const live = rtRef.current.running;
      if (live) {
        if (items.some(item => Object.keys(item.bulk || {}).length)) {
          setStatus($t('运行期间参数批量导入仅支持实时标量；批量调音请使用调音数据机制。'));
          return;
        }
        const edits = items.flatMap(item => Object.entries(item.values || {}).map(([key, value]) =>
          ({ viewKey: item.viewKey, nodeId: item.nodeId, flatId: item.flatId, key, value })));
        await pushLive(edits);
        return;
      } else if (!structureGuardRef.current()) return;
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
                data: { ...nd.data, params, ports: !live && comp ? resolvePorts(comp, params) : nd.data.ports },
              };
            }),
          };
        }
        return next;
      });
      setDirty(true);
      setStatus($t("已导入 {0} 个节点的参数（含 Bulk 数据）", [items.length]));
    },
    [catalogById, canEditRef, pushLive]
  );

  const activateView = useCallback((viewKey, path) => {
    setHighlightedExport(null);
    if (path) setViewPaths((previous) => ({ ...previous, [viewKey]: path }));
    const key = viewKey === 'main' && editorEnv ? environmentKey(editorEnv) : viewKey;
    setOpenTabs((tabs) => tabs.includes(key) ? tabs : [...tabs, key]);
    setActiveView(viewKey);
    setSelectedId(null);
    setSelectedIds([]);
  }, [editorEnv]);

  const [portTrace, setPortTrace] = useState(null);
  const [portTraceFocus, setPortTraceFocus] = useState(null);
  const traceTimer = useRef(null);
  const clearPortTraceTimer = () => clearTimeout(traceTimer.current);
  const closePortTrace = useCallback(() => { clearTimeout(traceTimer.current); setPortTrace(null); setPortTraceFocus(null); }, []);
  const dismissPortPreview = useCallback(() => {
    clearTimeout(traceTimer.current);
    setPortTrace(prev => prev?.pinned ? prev : null);
  }, []);
  // 切页时原端口会卸载，浏览器不一定派发离开事件。固定追踪仍可跨页定位。
  useEffect(dismissPortPreview, [editorPage, dismissPortPreview]);
  const leavePortTrace = () => {
    clearPortTraceTimer();
    traceTimer.current = setTimeout(() => setPortTrace(prev => prev?.pinned ? prev : null), 250);
  };
  useEffect(() => { closePortTrace(); return () => clearTimeout(traceTimer.current); }, [current, closePortTrace]);
  const hoverPortTrace = (id, port, rect, pin = false) => {
    clearPortTraceTimer();
    if (debug?.component || (activeView !== 'main' && viewPaths[activeView] !== viewPath)) { leavePortTrace(); return; }
    if (portTrace?.pinned && !pin) return;
    const show = () => {
      const routes = tracePort(views, subsMeta, viewPath, id, port.id, port.direction);
      setPortTrace(prev => prev?.pinned && !pin ? prev : {
        project: current, origin: { trail: viewPath, node: id, port: port.id }, rect, routes,
        direction: port.direction, type: port.type, pinned: pin,
      });
    };
    // 同层与跨层统一预览。略过指针扫过端口的瞬间，点击固定则立即响应。
    if (pin) show();
    else traceTimer.current = setTimeout(show, 220);
  };
  const jumpPortTrace = (a) => {
    if (portTrace?.project !== current) return;
    const target = resolveClockAddress(views, [...a.trail.slice(1).map(p=>p.nodeId), a.node]);
    if (!target) return;
    if (!(views[target.viewKey]?.nodes.find(n=>n.id===target.leaf)?.data.ports || []).some(p=>p.id===a.port)) return;
    activateView(target.viewKey, target.trail);
    setPortTraceFocus({viewKey:target.viewKey,trail:target.trail,node:target.leaf,port:a.port,project:current});
    setClockLocate({...target,project:current});
  };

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
  const selectLocatedNode = useCallback((viewKey, nodeId, trail) => {
    updateView(viewKey, (currentView) => ({
      ...currentView,
      nodes: currentView.nodes.map((node) => ({ ...node, selected: node.id === nodeId })),
      edges: currentView.edges.map((edge) => edge.selected ? { ...edge, selected: false } : edge),
    }));
    setHighlightedExport(null);
    setEdgeInspection(null);
    setSelectedId(nodeId);
    setSelectedIds([nodeId]);
    setRightOpen(true);
    setViewPaths(previous => ({ ...previous, [viewKey]: trail }));
    setClockLocate({ viewKey, leaf: nodeId, trail, project: current });
  }, [current, updateView]);

  const onLocateNode = useCallback((viewKey, nodeId, path) => {
    if (!views[viewKey]?.nodes.some(node => node.id === nodeId)) return;
    const trail = resolveViewPath(views, viewKey, path || viewPaths[viewKey]);
    activateView(viewKey, trail);
    selectLocatedNode(viewKey, nodeId, trail);
  }, [activateView, selectLocatedNode, viewPaths, views]);

  const locateClockNode = (path) => {
    const address = resolveClockAddress(views, path, clockScope.rootView);
    if (!address) return;
    setShowClockTree(false);
    onLocateNode(address.viewKey, address.leaf, address.trail);
  };
  useEffect(() => {
    if (!clockLocate || clockLocate.project !== current || !nodesInitialized || activeView !== clockLocate.viewKey
        || viewPaths[activeView] !== clockLocate.trail) return;
    let frame = requestAnimationFrame(() => { frame = requestAnimationFrame(() => {
      const target = getNode(clockLocate.leaf);
      if (target) setCenter(target.position.x + (target.width || 0) / 2,
        target.position.y + (target.height || 0) / 2, { zoom: Math.max(getZoom(), 0.75), duration: 180 });
      setClockLocate(null);
    }); });
    return () => cancelAnimationFrame(frame);
  }, [activeView, clockLocate, current, getNode, getZoom, nodesInitialized, setCenter, viewPaths]);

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
    async (flatId, key, values, expectedSessionId) => {
      if (!current || !rtRef.current.running || rtRef.current.starting || rtRef.current.stopping || !editingActiveRef.current) {
        setStatus($t('实时会话未运行，无法写入 Bulk 槽'));
        return;
      }
      try {
        const sessionId = rtRef.current.sessionId;
        if (!sessionId || expectedSessionId !== sessionId) throw Error($t('运行会话已变化，请重新选择写入数据。'));
        await api.rtWriteBulk(current, flatId, key, values, sessionId);
        setStatus($t("Bulk {0} 已写入 {1}（{2} 个值）", [key, flatId, values.length]));
      } catch (e) {
        setStatus($t("Bulk 写入失败: {0}", [api.errorDetail(e)]));
      }
    },
    [current]
  );

  /** 参数面板：按 32 位数据 ID 查询内存（内存透明），需实时会话运行。 */
  const onResolve = useCallback(
    async (nodeId, id) => {
      if (!current || !rtRef.current.running || rtRef.current.starting || rtRef.current.stopping || !editingActiveRef.current) {
        setStatus($t('实时会话未运行，无法解析地址'));
        return;
      }
      try {
        const r = await api.rtResolve(current, id);
        setStatus(
          `ID 0x${id.toString(16).toUpperCase()} → ${r.node || ''} ${r.key || ''}${$t('：')}` +
            `${r.kind}/${r.form}${$t('，')}count=${r.count}${$t('，')}${r.byte_size} B${$t('，')}` +
            `base=${r.base} offset=${r.offset}`
        );
      } catch (e) {
        setStatus($t("解析失败: {0}", [api.errorDetail(e)]));
      }
    },
    [current]
  );

  /** 参数面板：按 ID 读回 BULK active bank（高速大块读回）。 */
  const onReadBulk = useCallback(
    async (nodeId, id) => {
      if (!current || !rtRef.current.running || rtRef.current.starting || rtRef.current.stopping || !editingActiveRef.current) {
        setStatus($t('实时会话未运行，无法读回 Bulk'));
        return;
      }
      try {
        const r = await api.rtReadBulkById(current, id);
        const vals = r.values || [];
        setStatus(
          $t("Bulk 0x{0} 读回 {1} 个值：", [id.toString(16).toUpperCase(), vals.length]) +
            vals.slice(0, 8).join(', ') +
            (vals.length > 8 ? ', …' : '')
        );
      } catch (e) {
        setStatus($t("Bulk 读回失败: {0}", [api.errorDetail(e)]));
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
    setStatus($t("已保存预设 {0}", [name]));
  }, []);

  const onDeletePreset = useCallback((name) => {
    setDoc((d) => {
      const base = d || {};
      return { ...base, presets: (base.presets || []).filter((x) => x.name !== name) };
    });
    setDirty(true);
    setStatus($t("已删除预设 {0}", [name]));
  }, []);

  const onDeleteNode = useCallback(
    (nodeId) => {
      if (!structureGuardRef.current()) return;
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
      if ((debugging || rtRef.current.running) && activeView !== 'main' && viewPaths[activeView] !== viewPath) {
        setStatus($t('请从主图逐层进入复合实例。'));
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

  const promptSubId = useCallback((model = false) => {
    const name = window.prompt(model ? '模型 ID（例如 company.product.model）' : $t('复合组件 id（如 company.product.module）:'));
    if (!name) return null;
    const id = name.trim();
    if (!/^[a-z0-9_]+(\.[a-z0-9_]+)+$/.test(id)) {
      setStatus($t("非法组件 id: {0}（需要至少两段小写命名空间）", [id]));
      return null;
    }
    if (subsMeta.some((s) => s.id === id)) {
      setStatus($t("子组件已存在: {0}", [id]));
      return null;
    }
    return id;
  }, [subsMeta]);

  const createSub = useCallback((asModel = false, requestedId) => {
      if (!structureGuardRef.current()) return;
    const id = requestedId || promptSubId(asModel === true);
    if (!id) return;
    setSubsMeta((prev) => [...prev, { id, name: id, description: '', ports: [], public_parameters: [] }]);
    if (asModel === true) setDoc(d => ({ ...d, models: [...(d.models || []), id] }));
    setSelectedId(null);
    setSelectedIds([]);
    setViews((prev) => ({ ...prev, [subViewKey(id)]: EMPTY_VIEW }));
    setOpenTabs((tabs) => [...tabs, subViewKey(id)]);
    setActiveView(subViewKey(id));
    // 新模型创建后才主动打开组件库；单纯导航不改变侧栏。
    if (asModel === true) setLeftTab('palette');
    setDirty(true);
  }, [promptSubId]);

  const wrapSelection = useCallback(() => {
      if (!structureGuardRef.current()) return;
    const S = new Set(selectedIds.filter((id) => view.nodes.some((n) => n.id === id)));
    if (S.size === 0) {
      setStatus($t('请先在当前视图中选择要包装的节点'));
      return;
    }
    if (policy.environmentContext && view.nodes.some(n => S.has(n.id) &&
        (catalogById[n.data.component]?.bridge_config || (isSubRef(n.data.component) && policy.ids.has(subIdOf(n.data.component)))))) {
      setStatus($t('请保留模型实例和部署桥，选择普通外围组件进行封装'));
      return;
    }
    if (activeView === 'main' && Object.keys(doc?.graph_parameter_slots || {}).some((address) => S.has(address.split(':')[0]))) {
      setStatus($t('请先移除本地图参数槽，再包装为子组件'));
      return;
    }
    if (view.edges.some((edge) => isDriveEdge(edge) && (S.has(edge.source) || S.has(edge.target)))) {
      setStatus($t('当前阶段不支持将含执行连线的节点包装为子组件，请先显式移除相关执行连线'));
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
    setStatus($t("已包装为子组件 {0}（{1} 个端口）", [subId, ports.length]));
  }, [selectedIds, view, activeView, doc?.graph_parameter_slots, promptSubId, activateView, viewPath, policy, catalogById]);

  const deleteSub = useCallback(
    (subComponentId, confirmed = false) => {
      if (!structureGuardRef.current()) return;
      const id = subIdOf(subComponentId);
      const used = (doc?.environments || []).some(e => e.settings.graph.nodes.some(n => n.component === id))
        || Object.values(views).some((v) =>
        v.nodes.some((n) => n.data.component === subComponentId)
      );
      if (used) {
        setStatus($t("子组件 {0} 仍被实例引用，无法删除", [id]));
        return '仍有实例引用该定义，请先从对应画布移除实例';
      }
      if (!confirmed && !window.confirm($t("确认删除工程子组件「{0}」？此操作不可撤销。", [id]))) return;
      setSubsMeta((prev) => prev.filter((s) => s.id !== id));
      setViews((prev) => {
        const next = { ...prev };
        delete next[subComponentId];
        return next;
      });
      setDoc(d => d.models ? { ...d, models: d.models.filter(key => key !== id) } : d);
      closeTab(subComponentId);
      setDirty(true);
    },
    [views, closeTab, doc?.environments]
  );

  /** 编辑工程用途（label）；实例 ID 和组件定义保持不变。 */
  const onRenameNode = useCallback(
    (nodeId, ownerWindow = window) => {
      if (!canEditRef.current || activeSub?.read_only) return;
      const nd = view.nodes.find((n) => n.id === nodeId);
      if (!nd) return;
      const name = ownerWindow.prompt($t('工程用途（label）：说明这个实例在工程中负责什么，如“参考信号时间对齐”。留空恢复显示实例 ID。'), nd.data.label === nd.id ? '' : nd.data.label || '');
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
      if (!structureGuardRef.current()) return;
      if (!window.confirm($t("确认删除自定义组件「{0}」？将移除其源码目录，此操作不可撤销。", [componentId]))) return;
      try {
        await api.deleteComponent(componentId);
        setCatalog(await (current ? api.listProjectComponents(current) : api.listComponents()));
        setStatus($t("已删除自定义组件 {0}", [componentId]));
      } catch (e) {
        setStatus($t("删除组件失败: {0}", [api.errorDetail(e)]));
      }
    },
    [current]
  );

  const onPromoteComponent = useCallback(
    async (componentId) => {
      if (!structureGuardRef.current()) return;
      if (!window.confirm($t("确认把「{0}」提升为公共库组件？提升后不能再从界面删除。", [componentId]))) return;
      try {
        await api.promoteComponent(componentId);
        setCatalog(await (current ? api.listProjectComponents(current) : api.listComponents()));
        setStatus($t("已提升为公共库组件 {0}", [componentId]));
      } catch (e) {
        setStatus($t("提升组件失败: {0}", [api.errorDetail(e)]));
      }
    },
    [current]
  );

  const addSubPort = useCallback(
    (direction, mapsTo) => {
      if (!structureGuardRef.current()) return;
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

  const changeSubPortRole = useCallback((portId, uiRole) => {
    if (!activeSub || activeSub.read_only || !canEditRef.current) return;
    setSubsMeta((prev) => prev.map((sub) => sub.id !== activeSub.id ? sub : { ...sub,
      ports: sub.ports.map((port) => port.id === portId ? { ...port, ui_role: uiRole } : port),
    }));
    setDirty(true);
  }, [activeSub]);

  const removeSubPort = useCallback(
    (portId, confirmationWindow = window) => {
      if (!structureGuardRef.current()) return;
      if (!activeSub || activeSub.read_only || !canEditRef.current) return;
      const port = activeSub.ports.find((item) => item.id === portId);
      if (!port) return;
      const key = subViewKey(activeSub.id);
      const used = Object.entries(views).some(
        ([vk, v]) =>
          vk !== key && !(port.model_port && vk === 'main') &&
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
        setStatus($t("端口 {0} 仍被实例连接引用，无法删除", [portId]));
        return;
      }
      if (port.model_port && !confirmationWindow.confirm(
        '删除模型端口 ' + port.id + '？将移除模型内对应的驱动依赖。各环境原有接线会保留为待重接。')) return;
      if (!port.model_port && !confirmationWindow.confirm($t("确认删除模块「{0}」的导出端口「{1}」？\n内部映射：{2}\n此修改将影响使用该模块定义的所有实例，内部组件端口会保留。", [activeSub.name || activeSub.id, portId, port.maps_to]))) return;
      setSubsMeta((prev) =>
        prev.map((s) =>
          s.id === activeSub.id ? { ...s, ports: withoutPort(s.ports, portId) } : s
        )
      );
      if (port.model_port) {
        const id = modelNodeId(port.id);
        portDrag.current.delete(id);
        setPortCanvas(prev => {
          const next = { ...prev };
          delete next[id];
          return next;
        });
        setSelectedId(prev => prev === id ? null : prev);
        setSelectedIds(prev => prev.filter(key => key !== id));
      }
      setHighlightedExport((previous) => previous?.subId === activeSub.id
        && previous.kind === 'audio' && previous.id === portId ? null : previous);
      setDirty(true);
    },
    [activeSub, views, canEditRef]
  );

  const syncSubParameters = useCallback((subId, publicParameters) => {
    const componentId = subViewKey(subId);
    const schemas = subCatalogEntry({ id: subId, public_parameters: publicParameters }).parameters;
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
      if (!structureGuardRef.current()) return;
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
      if (!structureGuardRef.current()) return;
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
      setStatus($t("公开参数 {0} 仍被控制链路引用，无法删除", [parameterId]));
      return;
    }
    if (!confirmationWindow.confirm($t("确认删除模块「{0}」的公开参数「{1}」？\n内部映射：{2}\n此修改将影响使用该模块定义的所有实例及其参数覆盖，内部组件参数会保留。", [activeSub.name || activeSub.id, parameterId, parameter.maps_to]))) return;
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
    if (dirtyRef.current && !(await doSave())) throw new Error('工程尚未保存，请检查保存错误');
    if (dirtyRef.current) throw new Error('工程仍在修改，请先保存');
  }, [doSave]);

  const openProject = useCallback(async (name, internal = false) => {
    const open = async () => {
      if (canEditRef.current && editorEnv && current !== name) {
        try { await ensureSaved(); }
        catch (error) { setStatus('未切换工程：' + api.errorDetail(error)); return false; }
      }
      const controller = startLoading(name);
      try { await fetchProject(name, controller); return true; }
      catch (e) { failLoading(controller, $t("打开工程失败: {0}", [api.errorDetail(e)])); return false; }
    };
    if (internal) {
      if (rtRef.current.running || rtRef.current.starting || rtRef.current.stopping) {
        setStatus($t('运行或工程操作期间不能切换工程，请先停止或等待完成。'));
        return false;
      }
      return open();
    }
    return withProjectTransition(open);
  }, [current, fetchProject, failLoading, startLoading, canEditRef, editorEnv, ensureSaved, withProjectTransition]);

  const setDebugMode = useCallback(async (enabled) => {
    const updated = { ...runtimeDocument, debug_mode: enabled };
    if (doc && await persistDocument(editorEnv ? switchEnvironment(updated, editorEnv) : updated)) {
      setStatus(enabled ? $t('已开启并保存调试旁路') : $t('已关闭并保存调试旁路'));
    }
  }, [doc, runtimeDocument, editorEnv, persistDocument]);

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
      if (job.state === 'error') throw new Error($t("{0}失败：{1}", [title, job.error]));
    }
  }, [current]);
  const doObservationRun = useCallback(async (observation, paced = false) => {
    if (!canEditRef.current || !current || jobProgress || rt.running || dirtyRef.current ||
        (snapshotRef.current?.revision !== observation.revision)) throw new Error($t('工程尚未保存或版本已变化，请刷新观测端口。'));
    setJobProgress({ title: $t('连续观测'), text: $t('准备中…') });
    try {
      const { result } = await runProjectJob('run', (job) => {
        const [done, total] = job.progress || [];
        setJobProgress({ title: job.title, text: job.steps[job.steps.length - 1] || $t('准备中…'), done, total });
      }, { pace: paced, observation });
      if (paced) {
        if (result.mode !== 'offline_live') throw Error($t('宿主未返回实时录波会话。'));
        setRt({ running: true, logs: [], probes: {}, observation: result.observation,
          sessionId: result.session_id || result.tuning?.live?.session_id,
          execution: result.execution || { mode: result.mode }, requestedEnvironment: activeEnv });
        if (!result.observation?.run_id) throw Error($t('宿主已启动，但未返回录波记录；可以停止当前运行。'));
        setLastRecording({project:current, recording:result.observation});
        setStatus($t('实时录波已启动，关闭窗口不会停止运行。'));
        setLogCollapsed(false);
      } else setOutputs(result.outputs || []);
      setLog({ title: $t('运行输出'), lines: [result.stdout, result.stderr].filter(Boolean) });
      return result;
    } finally { setJobProgress(null); }
  }, [current, jobProgress, rt.running, runProjectJob, activeEnv]);
  const doBuildComponents = useCallback(async () => {
    if (!current || buildingComponents || jobProgress || !canEditRef.current) return;
    setBuildingComponents(true);
    setLogCollapsed(false);
    setBottomTab('console');
    try {
      await ensureSaved();
      if (dirtyRef.current) throw new Error($t('工程尚未保存，请处理保存失败或外部变更后重试'));
      const { result } = await runProjectJob('build-components', (job) => {
        const [done, total] = job.progress || [];
        setJobProgress({
          title: job.title,
          text: job.steps[job.steps.length - 1] || $t('准备中…'),
          done, total,
        });
        setStatus(`${job.title}${$t('：')}${job.steps[job.steps.length - 1] || $t('准备中…')}${total ? `${$t('（')}${done}/${total}${$t('）')}` : ''}`);
      });
      setStatus(result.message);
      setLog({ title: $t('组件构建结果'), lines: [result.message, ...(result.built || []), ...(result.warnings || [])] });
    } catch (error) {
      setStatus($t("组件构建失败：{0}", [api.errorDetail(error)]));
      setLog({ title: $t('组件构建错误'), lines: [api.errorDetail(error)] });
    } finally { setBuildingComponents(false); setJobProgress(null); }
  }, [current, buildingComponents, jobProgress, runProjectJob, ensureSaved]);

  const doCompile = useCallback(async () => {
    if (!current) return;
    await ensureSaved();
    const snapshot = snapshotRef.current;
    setCompiledTiming(null);
    try {
      if (dirtyRef.current) throw new Error($t('先保存工程再检查时序。'));
      const r = await api.compileProject(current);
      const ignored = r.ignored_nodes || [];
      setStatus($t("图检查通过: {0} 节点, {1} 个缓冲区{2}{3}", [r.nodes, r.buffers,
        ignored.length ? $t("，调试旁路跳过 {0} 个节点", [ignored.length]) : '',
        r.warnings?.length ? $t('，有警告，详见输出') : '']));
      setLog({
        title: $t('图检查结果'),
        lines: [
          $t("编译顺序（不代表实际调用）: {0}", [r.execution_order.join(' → ')]),
          ...(r.warnings || []),
          ignored.length ? $t("调试旁路跳过: {0}", [ignored.join(', ')]) : null,
          r.plan_path,
        ].filter(Boolean),
      });
      const checkLogId = logSeq.current;
      // annotate nodes with compiled rate info (time-tree badges)
      if (editingActiveRef.current && r.node_rates) {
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
      try {
        const timing = await api.getProjectTiming(current);
        if (snapshot === snapshotRef.current && snapshot?.name === current && !dirtyRef.current
            && (!timing.project_revision || timing.project_revision === snapshot.revision)) {
          setCompiledTiming({ snapshot, timing });
          const lines = timingSummary(timing);
          setLogs((previous) => previous.map((entry) => entry.id === checkLogId
            ? { ...entry, lines: [...lines, ...entry.lines] } : entry));
        }
      } catch (timingError) {
        if (snapshot === snapshotRef.current)
          setStatus($t("图检查通过，时序视图未生成：{0}", [api.errorDetail(timingError)]));
      }
    } catch (e) {
      setStatus($t('图检查失败'));
      setLog({ title: $t('图检查错误'), lines: [api.errorDetail(e)] });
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
        ? $t("教学检查通过：{0}/{1}", [result.passed_count, result.total])
        : $t("教学检查：{0}/{1} 通过", [result.passed_count, result.total]));
    } catch (error) {
      setStatus($t("教学检查失败: {0}", [api.errorDetail(error)]));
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
      setStatus($t('连接串口设备…'));
      try {
        await api.rtStart(current, { target: 'serial', port, baud: serialBaud });
        setRt({ running: true, logs: [], probes: {}, execution: { mode: 'serial' }, requestedEnvironment: activeEnv });
        setStatus($t("串口会话已连接 {0} @{1}（远程设备调音中）", [port, serialBaud]));
      } catch (e) {
        setStatus($t('串口连接失败'));
        setLog({ title: $t('串口连接错误'), lines: [api.errorDetail(e)] });
      }
      return;
    }
    setStatus($t('运行中…'));
    try {
      const { result: r } = await runProjectJob('run', (job) => {
        const [done, total] = job.progress || [];
        setJobProgress({
          title: job.title,
          text: job.steps[job.steps.length - 1] || $t('准备中…'),
          done, total,
        });
        setStatus(`${job.title}${$t('：')}${job.steps[job.steps.length - 1] || $t('准备中…')}${total ? `${$t('（')}${done}/${total}${$t('）')}` : ''}`);
      }, { pace: paceRun });
      const ignoredSuffix = (r.ignored_nodes?.length
        ? $t("，调试旁路跳过 {0} 个节点", [r.ignored_nodes.length])
        : '') + (r.warnings?.length ? $t('，有警告，详见运行输出') : '');
      const executionNote = r.execution_note ? $t('执行说明：') + r.execution_note : '';
      const tuningNote = r.tuning?.last_application?.status === 'loaded' ? $t('调音组已实际加载')
        : r.tuning?.last_application?.status === 'failed' ? $t('调音加载失败，请查看调音数据') : '';
      const runSuffix = ignoredSuffix + (tuningNote ? ' · ' + tuningNote : '') + (executionNote ? ' · ' + executionNote : '');
      if (r.mode === 'realtime' || r.mode === 'offline_live') {
        // device graph: base host started a realtime session
        setRt({ running: true, logs: [], probes: {}, sessionId: r.session_id || r.tuning?.live?.session_id, execution: r.execution || { mode: r.mode }, requestedEnvironment: activeEnv });
        setStatus(
          r.mode === 'offline_live'
            ? $t("离线实时播放中（按真实时长，可观察进度/曲线）{0}", [runSuffix])
            : $t("实时运行中（含设备组件，调参数即时生效）{0}", [runSuffix])
        );
        if (executionNote || r.warnings?.length) setLog({
          title: $t('运行输出'), lines: [executionNote, ...(r.warnings || [])].filter(Boolean),
        });
        return;
      }
      setStatus(r.status === 'ok' ? $t("运行成功{0}", [runSuffix]) : $t("运行失败 (exit {0})", [r.returncode]));
      setOutputs(r.outputs || []);
      if (r.faults) setRt(mergeRuntimeSnapshot({ logs: [], probes: {} }, { ...r, probes: {} }, true));
      // inject probe readback values into node bodies (e.g. level meters)
      if (editingActiveRef.current && r.probes?.length) {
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
        title: $t('运行输出'),
        lines: [
          r.built_components?.length ? $t("新构建组件: {0}", [r.built_components.join(', ')]) : null,
          executionNote,
          ...(r.warnings || []),
          r.ignored_nodes?.length ? $t("调试旁路跳过: {0}", [r.ignored_nodes.join(', ')]) : null,
          r.stdout,
          r.stderr ? `stderr:\n${r.stderr}` : null,
        ].filter(Boolean),
      });
    } catch (e) {
      setStatus($t('运行失败'));
      setLog({ title: $t('运行错误'), lines: [api.errorDetail(e)] });
    } finally { setJobProgress(null); }
  }, [current, ensureSaved, paceRun, rtTarget, serialBaud, runProjectJob, activeEnv]);

  const doRunGenerated = useCallback(async () => {
    if (!current) return;
    await ensureSaved();
    setStatus($t('生成代码并构建中…'));
    try {
      const { result: r } = await runProjectJob('run-generated', (job) => {
        const [done, total] = job.progress || [];
        setJobProgress({
          title: job.title,
          text: job.steps[job.steps.length - 1] || $t('准备中…'),
          done, total,
        });
        setStatus(`${job.title}${$t('：')}${job.steps[job.steps.length - 1] || $t('准备中…')}${total ? `${$t('（')}${done}/${total}${$t('）')}` : ''}`);
      });
      const ignoredSuffix = (r.ignored_nodes?.length
        ? $t("，调试旁路跳过 {0} 个节点", [r.ignored_nodes.length])
        : '') + (r.warnings?.length ? $t('，有警告，详见输出') : '');
      if (r.generated_path) {
        setGeneratedInfo({
          path: r.generated_path,
          url: api.downloadGeneratedUrl(current),
        });
      }
      if (r.mode === 'realtime') {
        setRt({ running: true, logs: [], probes: {}, sessionId: r.session_id || r.tuning?.live?.session_id, execution: r.execution || { mode: r.mode }, requestedEnvironment: activeEnv });
        setStatus($t("编译后实时运行中（通过 Bridge 调参）{0}", [ignoredSuffix]));
        return;
      }
      setStatus(
        r.status === 'ok'
          ? $t("编译后运行成功（{0} 块）{1}", [r.blocks, ignoredSuffix])
          : $t("编译后运行失败 (exit {0})", [r.returncode])
      );
      setOutputs(r.outputs || []);
      if (r.faults) setRt(mergeRuntimeSnapshot({ logs: [], probes: {} }, { ...r, probes: {} }, true));
      setLog({
        title: $t('编译后运行输出'),
        lines: [
          ...(r.warnings || []),
          r.ignored_nodes?.length ? $t("调试旁路跳过: {0}", [r.ignored_nodes.join(', ')]) : null,
          r.stdout,
          r.stderr ? `stderr:\n${r.stderr}` : null,
        ].filter(Boolean),
      });
    } catch (e) {
      setStatus($t('编译后运行失败'));
      setLog({ title: $t('编译后运行错误'), lines: [api.errorDetail(e)] });
    } finally { setJobProgress(null); }
  }, [current, ensureSaved, runProjectJob, activeEnv]);

  const doGenerate = useCallback(async () => {
    if (!current || jobProgress) return;
    await ensureSaved();
    setLogCollapsed(false);
    setBottomTab('console');
    try {
      const { result: r } = await runProjectJob('generate', (job) => {
        setJobProgress({ title: job.title, text: job.steps[job.steps.length - 1] || $t('准备中…') });
        setStatus(`${job.title}${$t('：')}${job.steps[job.steps.length - 1] || $t('准备中…')}`);
      });
      setStatus($t("已生成独立 C 工程：{0}{1}{2}", [r.generated_dir,
        r.ignored_nodes?.length ? $t("（调试旁路跳过 {0} 个节点）", [r.ignored_nodes.length]) : '',
        r.warnings?.length ? $t('，有警告，详见输出') : '']));
      setGeneratedInfo({
        path: r.generated_path,
        url: api.downloadGeneratedUrl(current),
      });
      setBottomTab('outputs');
      setLog({
        title: $t('生成结果'),
        lines: [
          ...(r.warnings || []),
          $t("生成目录（工程目录下）: {0}", [r.generated_path]),
          r.ignored_nodes?.length ? $t("调试旁路跳过: {0}", [r.ignored_nodes.join(', ')]) : null,
          $t('嵌入部署：改 src/platform_io.c 的 USER CODE 段接入实际 DMA/编解码器后，按目标工具链交叉编译。'),
          $t("PC 冒烟运行默认块数: {0}", [r.blocks_default]),
        ].filter(Boolean),
      });
    } catch (e) {
      setStatus($t("生成失败: {0}", [api.errorDetail(e)]));
      setLog({ title: $t('生成错误'), lines: [api.errorDetail(e)] });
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
      setStatus($t('实时会话已停止'));
    } catch (e) {
      if (currentProjectRef.current !== current) return;
      setRt((previous) => ({ ...previous, stopping: false, faultFinalComplete: false,
        faultFinalError: $t('停止未完成，保留已见记录') }));
      setStatus($t("停止失败: {0}", [api.errorDetail(e)]));
    }
  }, [current]);

  const doCreate = useCallback(() => withProjectTransition(async () => {
    const name = window.prompt($t('新工程路径（相对于 workspace。可用 / 分隔目录，如 实验/项目）：'));
    if (!name) return;
    try {
      await api.createProject(name);
      await refreshProjects();
      await openProject(name, true);
    } catch (e) { setStatus($t("新建失败: {0}", [api.errorDetail(e)])); }
  }), [refreshProjects, openProject, withProjectTransition]);

  const doImportExample = useCallback(example => withProjectTransition(async () => {
    if (!example) return;
    const name = window.prompt($t('导入为工程名:'), example);
    if (!name) return;
    try {
      await api.createProject(name, example);
      await refreshProjects();
      await openProject(name, true);
    } catch (e) { setStatus($t("导入失败: {0}", [api.errorDetail(e)])); }
  }), [refreshProjects, openProject, withProjectTransition]);

  const onDistillFile = useCallback(e => {
    const f = e.target.files && e.target.files[0];
    e.target.value = '';
    if (!f) return;
    return withProjectTransition(async () => {
      const text = await f.text();
      const suggested = f.name.replace(/\.[^.]+$/, '').replace(/[^A-Za-z0-9_-]+/g, '_').replace(/^_+|_+$/g, '');
      const name = window.prompt($t('导入为新工程名:'), suggested || 'distilled_model');
      if (!name) return;
      try {
        await api.importDistilled(name, text);
        await refreshProjects();
        await openProject(name, true);
        setStatus($t("已导入模型 {0}", [name]));
      } catch (err) { setStatus($t("导入失败: {0}", [api.errorDetail(err)])); }
    });
  }, [refreshProjects, openProject, withProjectTransition]);

  // ---------------------------------------------------------- render


  const inspectEdge = useCallback((id) => {
    setEdgeInspection({ project: current, view: activeView, id });
    setRightOpen(true);
  }, [current, activeView]);
  const activeEdgeInspection = edgeInspection?.project === current && edgeInspection?.view === activeView
    ? edgeInspection : null;

  const graphTiming = editingActive && !dirty && !saving && !externalChange && compiledTiming?.snapshot === snapshotRef.current
    ? compiledTiming?.timing : null;
  const clockDraftKey = releasePreview && doc && !externalChange && releasePreview.snapshot === snapshotRef.current
    ? JSON.stringify(viewsToDoc(views, subsMeta, doc)) : null;
  const clockDraftMatches = clockDraftKey !== null && clockDraftKey === releasePreview?.documentKey;
  const verifiedClockTiming = clockDraftMatches ? releasePreview.timing : graphTiming;
  // 保留关闭前的草稿键；同一工程重新打开可立即复用预览，变更后的键不会命中。
  const ordinaryClockDraftKey = useMemo(() => dirty && doc ? JSON.stringify(viewsToDoc(views, subsMeta, doc)) : null,
    [dirty, doc, views, subsMeta]);
  const clockScope = clockPreviewScope(activeView, policy.ids,
    viewPaths[activeView] === viewPath ? viewPath : null, editorEnv);
  const clockModel = clockScope.modelId ? subsMeta.find(s => s.id === clockScope.modelId) : null;
  const modelOnly = !!clockModel;
  const clockPreview = useClockTimingPreview({ open: showClockTree && !debug, project: current, modelId: clockModel?.id ?? null,
    snapshot: snapshotRef.current, blocked: !doc || loading || saving || externalChange,
    existing: !modelOnly && editingActive ? verifiedClockTiming : null,
    draftKey: modelOnly || editingActive ? ordinaryClockDraftKey : JSON.stringify(interfaceDocument) });
  const clockTiming = clockPreview.timing;
  const editableClockTiming = verifiedClockTiming || (!dirty ? clockTiming : null);
  const releaseContextRef = useRef(null);
  releaseContextRef.current = { doc, views, subsMeta, current, externalChange, running: rt.running, buildingComponents };
  const editClockRelease = async (route, signal) => {
    if (!canEditRef.current || !doc || !editableClockTiming || externalChange || rt.running || saving || buildingComponents) return false;
    const before = doc.task_release_routes;
    const next = { ...doc };
    if (route) {
      if (editableClockTiming.clock_tree_capabilities?.instance_task_release !== true
          || before?.some((binding) => binding.id === route.id)) return false;
      next.task_release_routes = [...(before || []), route];
    } else {
      if (releaseUndo?.project !== current) return false;
      if (releaseUndo.before === undefined) delete next.task_release_routes;
      else next.task_release_routes = releaseUndo.before;
    }
    const snapshot = snapshotRef.current;
    const draft = viewsToDoc(views, subsMeta, next);
    const startKey = JSON.stringify(viewsToDoc(views, subsMeta, doc));
    let verified;
    try {
      verified = await api.getProjectTiming(current, { document: draft, signal });
    } catch (error) {
      if (signal?.aborted) return false;
      throw new Error(api.errorDetail(error));
    }
    if (signal?.aborted) return false;
    const latest = releaseContextRef.current;
    if (snapshot !== snapshotRef.current || latest.doc !== doc || latest.current !== current
        || saveBusyRef.current || !canEditRef.current || loadControllerRef.current
        || latest.externalChange || latest.running || latest.buildingComponents
        || startKey !== JSON.stringify(viewsToDoc(latest.views, latest.subsMeta, latest.doc))) {
      throw new Error($t('工程已变化，重新打开时钟树后再试。'));
    }
    const expectedIds = (next.task_release_routes || []).map((binding) => binding.id).sort();
    const verifiedIds = verified.task_release_routes?.map((binding) => binding.id).sort();
    if (!verifiedIds || JSON.stringify(expectedIds) !== JSON.stringify(verifiedIds)) {
      throw new Error($t('时序检查未确认此次修改，工程未修改。'));
    }
    setDoc(next);
    setReleasePreview({ snapshot, documentKey: JSON.stringify(draft), timing: verified });
    setReleaseSaveError(null);
    setReleaseUndo(route ? { before, project: current } : null);
    setStatus(route ? $t('Task 绑定已验证，尚未保存。') : $t('已撤销 Task 绑定，尚未保存。'));
    dirtyRef.current = true;
    setDirty(true);
    return true;
  };
  const timingNodes = useMemo(() => timingForView(graphTiming, activeView === 'main' ? [] : viewPaths[activeView] === viewPath ? viewPath : null),
    [graphTiming, activeView, viewPaths, viewPath]);
  const timingEdges = useMemo(() => timingEdgeIndex(timingNodes), [timingNodes]);

  const localCalls = useMemo(() => {
    if(flowMode!=='task_sequence') return {groups:new Map(),byEdge:new Map()};
    const resolved=new Set(), blocked=new Set(), inactive=new Set();
    const definitions=activeDefinitions(doc);
    const nodes=view.nodes.map(node=>{
      const candidate=resolvedNodeInterfaces(node.data,portInterfaces,node.id);
      if(candidate.portResolution?.status==='resolved') resolved.add(node.id);
      if(!macroActive(node.data.compileCondition,definitions)||!visibleForMacro(node.data.compileCondition,macroView,doc))inactive.add(node.id);
      if(isSubRef(node.data.component)||node.data.packageType==='composite'||catalogById[node.data.component]?.package_type==='composite') for(const p of candidate.ports||[]) {
        if(p.direction==='output') blocked.add(callOutletKey(node.id,p.id));
      }
      return {...node,data:{...node.data,ports:candidate.ports||[]}};
    });
    // Internal outputs exposed by a composite may also call targets in its
    // parent, so they are never a complete local reorder group.
    for(const p of activeSub?.ports||[]) if(p.direction==='output'&&typeof p.maps_to==='string'){
      const [node,port]=p.maps_to.split(':');if(node&&port)blocked.add(callOutletKey(node,port));
    }
    return localCallGroups(nodes,view.edges,{resolvedIds:resolved,blockedOutlets:blocked,inactiveNodes:inactive});
  },[flowMode,view.nodes,view.edges,portInterfaces,doc,activeSub,macroView,catalogById]);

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
          const local = localCalls.byEdge.get(e.id);
          const timingDispatch = timingEdges.get(JSON.stringify([e.source, physicalDriveHandle(e.sourceHandle), e.target, physicalDriveHandle(e.targetHandle)]));
          const ordinal = local?.show===false?null:timingDispatch?.ordinal??local?.row.ordinal;
          const localOrder = ordinal==null?null:{ordinal,verified:!!timingDispatch};

          const explicit = isDriveEdge(e);
          const trigger = flowMode === 'task_sequence' && e.type !== 'control'
            && nodePorts.get(e.source)?.some((p) => p.id === e.sourceHandle && p.type === 'trigger')
            && nodePorts.get(e.target)?.some((p) => p.id === e.targetHandle && p.type === 'trigger');
          if (explicit || trigger) {
            // Exact explicit override of a pure trigger is one visible call.
            // An ordinary payload wire is never suppressed by this rule.
            if(trigger&&!explicit&&local?.show===false)return [];
            if (flowMode !== 'task_sequence' || driveDisplay === 'hidden') return [];
            return {
              ...e, type: 'drive',
              data: {
                ...e.data,
                timingDispatch, localOrder, inspectCallOrder:()=>inspectEdge(e.id),
                logicalSourceHandle: e.sourceHandle,
                display: driveDisplay,
                labelNumber: ++driveNumber,
                sourceLabel: nodeLabels.get(e.source),
                targetLabel: nodeLabels.get(e.target),
                sourceSlot: local?.group.editable&&localOrder?localOrder.ordinal-1:nextTagSlot('drive-out', e.source, e.sourceHandle),
                targetSlot: nextTagSlot('drive-in', e.target, e.targetHandle),
                ...(structureEditable && !activeSub?.read_only && explicit && e.sourceHandle === DRIVE_OUT
                  ? { onTimingChange: (timing) => {
                    if (!structureGuardRef.current()) return;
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
              timingDispatch, localOrder, inspectCallOrder:()=>inspectEdge(e.id),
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
    [canEdit, structureEditable, view.edges, view.nodes, flowMode, activeView, activeSub, updateView, portInterfaces,
      inspectEdge, activeEdgeInspection, localCalls, driveDisplay, timingEdges]
  );

  const viewMemberships = useMemo(() => driveMembershipsForViews(views, flowMode),
    [views, flowMode, locale]);
  const memberships = viewMemberships[activeView] || {};
  const activeRuntimeFaults = useMemo(() => {
    if (!editingActive) return EMPTY_FAULTS;
    const active = rt.running ? (rt.faults || []).filter((fault) => fault.flags) : [];
    return active.length ? active : EMPTY_FAULTS;
  }, [rt.running, rt.faults, editingActive]);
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
          probeRunning: !!rt.running && editingActive,
          currentProbeSession: rt.sessionId,
          runtimeFaults: nodeFaults(activeRuntimeFaults, node.id, activeView, viewPath,
            catalogById[node.data.component]?.package_type === 'composite' || node.data.packageType === 'composite' || node.data.component?.startsWith('sub:')),
          triggerCadence: catalogById[node.data.component]?.trigger_cadence,
          componentName: catalogById[node.data.component]?.name,
          componentOrigin: componentTone(catalogById[node.data.component], catalogById),
          componentDescription: catalogById[node.data.component]?.description,
          ...resolvedNodeInterfaces(node.data, portInterfaces, node.id),
          flowMode,
          graphTiming: timingNodes.get(node.id),
          driveMemberships: driveDisplay === 'hidden' ? [] : memberships[node.id],
          exportSubId: activeSub?.id,
          exportedAudioPorts: audioByNode[node.id] || {},
          exportedControlParameters: controlByNode[node.id] || {},
          highlightedEndpoint: node.id === focusedNode ? {
            kind: highlightedExport.kind, id: focusedEndpoint, nonce: highlightedExport.nonce,
          } : portTraceFocus?.project === current && portTraceFocus.viewKey === activeView
            && portTraceFocus.node === node.id && JSON.stringify(portTraceFocus.trail) === JSON.stringify(viewPath)
            ? { kind: 'audio', id: portTraceFocus.port } : null,
        },
      };
      if (policy.environmentContext && isSubRef(node.data.component) && policy.ids.has(subIdOf(node.data.component))) {
        const allowed = new Set((catalogById[node.data.component]?.ports || []).filter(p => p.model_port).map(p => p.id));
        // Restrict ports to the declared model boundary, not its explicitly
        // published parameters. The latter are typed instance settings/probes.
        decorated.data.ports = decorated.data.ports.filter(p => allowed.has(p.id));
      }
      decorated.data.interfaces = interfaceState(decorated, view.edges);
      return decorated;
    });
  }, [canEdit, rt.running, rt.sessionId, editingActive, activeSub, highlightedExport, view.nodes, view.edges, flowMode, memberships, portInterfaces, driveDisplay, catalogById, activeRuntimeFaults, activeView, viewPath, timingNodes, portTraceFocus, current, policy]);

  const explicitTargets=explicitCallSource?driveSequenceTargets(displayNodes,view.edges,explicitCallSource):[];
  const canvasNodes = explicitCallSource ? displayNodes.map(node=>{
    const candidatePorts=explicitTargets.filter(target=>target.node===node.id).map(target=>target.port);
    return candidatePorts.length?{...node,data:{...node.data,stepCandidatePorts:candidatePorts}}:node;
  }):displayNodes;
  const macroDefs = activeDefinitions(doc);
  const macroCanvasNodes = canvasNodes.map(n => ({ ...n,
    hidden: !visibleForMacro(n.data.compileCondition, debug ? 'effective' : macroView, doc),
    selected: visibleForMacro(n.data.compileCondition, debug ? 'effective' : macroView, doc) && n.selected,
    data: { ...n.data, macroInactive: !macroActive(n.data.compileCondition, macroDefs) } }));
  const macroHiddenNodes = new Set(macroCanvasNodes.filter(n=>n.hidden).map(n=>n.id));
  const staleIds = new Set(stale.map(e => e.id));
  const macroCanvasEdges = displayEdges.filter(e => !staleIds.has(e.id)).map(e=>({ ...e, hidden: macroHiddenNodes.has(e.source) || macroHiddenNodes.has(e.target) }));
  const previewNodes = debug ? (debug.component ? debug.views.main.nodes : macroCanvasNodes).map(debugCanvas.preview) : macroCanvasNodes;
  const debugNodes = debug ? previewNodes.map((node) => debugCanvas.decorate(node, onNodeDoubleClick)) : null;

  const canLiveEdit = (viewKey,nodeId,paramId,flatId,trail) => {
    if (!rt.running || rt.starting || rt.stopping || !editingActive || !canEdit || !rt.sessionId || rt.endpointFaulted || externalChange || environmentOperation) return false;
    try { liveTarget(views, viewKey, nodeId, paramId, flatId, trail); return true; } catch { return false; }
  };
  const portEditable = structureEditable && !activeSub?.read_only;
  const projected = portProjection(activeSub, macroCanvasNodes, portEditable);
  const saveModelPort = port => {
    if (!activeSub || !portEditable || !structureGuardRef.current()) return;
    setSubsMeta(prev => prev.map(s => s.id !== activeSub.id ? s : { ...s,
      ports: s.ports.some(p => p.id === port.id) ? s.ports.map(p => p.id === port.id ? port : p) : [...s.ports, port],
    }));
    if (!policy.separated) {
      setOpenTabs(tabs => tabs.map(key => key === 'main' ? environmentKey(environmentName(doc)) : key));
    }
    if (!doc.models?.includes(activeSub.id)) {
      setDoc(d => ({ ...d, models: [...(d.models || []), activeSub.id] }));
    }
    setDirty(true);
  };
  // 端口和普通节点共用 React Flow 的选择、尺寸与位置事件。
  // 拖动中只更新画布，松手后再一次性写回定义，避免每帧重新解析全部模型接口。
  for (const n of projected.nodes) Object.assign(n, portCanvas[n.id]);
  const projectedChanges = changes => {
    const ports = changes.filter(c => c.id?.startsWith('@port/'));
    if (ports.length) {
      const positions = new Map();
      const patches = {};
      for (const c of ports) {
        const patch = patches[c.id] ||= {};
        if (c.type === 'dimensions' && c.dimensions) Object.assign(patch, c.dimensions);
        if (c.type === 'select') patch.selected = c.selected;
        if (!canEdit || activeSub?.read_only) continue;
        const port = projected.nodes.find(n => n.id === c.id)?.data;
        if (!port) continue;
        if (c.type === 'remove' && portEditable) removeSubPort(port.id);
        if (c.type !== 'position') continue;
        if (c.position) portDrag.current.set(c.id, c.position);
        const position = portDrag.current.get(c.id);
        if (position && !c.dragging) {
          positions.set(port.id, position);
          portDrag.current.delete(c.id);
        }
        patch.dragging = !!c.dragging;
        patch.position = c.dragging ? position : null;
      }
      setPortCanvas(prev => {
        const next = { ...prev };
        for (const [id, patch] of Object.entries(patches)) {
          next[id] = { ...prev[id], ...patch };
          if (!next[id].position) delete next[id].position;
        }
        return next;
      });
      if (positions.size) {
        setSubsMeta(prev => prev.map(sub => sub.id !== activeSub.id ? sub : { ...sub,
          ports: sub.ports.map(p => positions.has(p.id)
            ? { ...p, model_port: { ...p.model_port, position: positions.get(p.id) } } : p),
        }));
        setDirty(true);
      }
    }
    onNodesChange(changes.filter(c => !c.id?.startsWith('@port/')));
  };
  const connectPort = params => {
    if (!structureGuardRef.current()) return;
    const from = projected.nodes.find(n => n.id === params.source);
    const to = projected.nodes.find(n => n.id === params.target);
    if (!from && !to) return onConnect(params);
    const p = (from || to).data;
    const maps_to = from ? params.target + ':' + params.targetHandle : params.source + ':' + params.sourceHandle;
    if (!endpointOptions(view.nodes, p.direction, p.type).some(o => o.id === maps_to)
      || activeSub.ports.some(other => other.id !== p.id && other.maps_to === maps_to)) {
      setStatus('请选择同类型且尚未公开的内部引脚');
      return;
    }
    saveModelPort({ ...p, maps_to });
  };
  const managePages = canEdit && !saving && !loading && !rt.running && !rt.starting && !rt.stopping && !jobProgress
    && !buildingComponents && !externalChange && !environmentOperation && !rt.recoveryUnknown;
  const environmentBlocked = () => {
    if (rtRef.current.running || rtRef.current.starting || rtRef.current.stopping) return $t('运行期间不能切换环境，请先停止当前会话。');
    if (rtRef.current.recoveryUnknown) return $t('运行状态未确认，请先重新加载工程。');
    if (environmentOperationRef.current || environmentOperation || jobProgress || buildingComponents)
      return $t('工程操作进行中，暂不能切换环境。');
    if (saveBusyRef.current || saving || loading) return $t('保存或加载进行中，请稍候再切换环境。');
    if (!canEdit || externalChange) return $t('当前工程不可编辑，无法切换运行环境。');
    return '';
  };
  const invalidateEnvironmentResult = () => {
    setCompiledTiming(null);
    setOutputs([]);
    setGeneratedInfo(null);
    setIdMap([]);
    setRt({ running: false, logs: [], probes: {} });
  };
  const changeEnvironment = (next) => {
    const name = environmentName(next);
    const blocked = environmentBlocked();
    if (blocked) { setStatus(blocked); return false; }
    const switched = name !== editorEnv;
    const main = docToViews(next, catalog).views.main;
    setViews(prev => ({ ...prev, main }));
    setDoc(next);
    setSelectedId(null);
    setSelectedIds([]);
    setViewPaths({});
    setEdgeInspection(null);
    setDirty(true);
    dirtyRef.current = true;
    if (policy.separated) {
      const key = environmentKey(name);
      setOpenTabs(tabs => tabs.includes(key) ? tabs : [...tabs, key]);
      setActiveView('main');
      setHighlightedExport(null);
    }
    if (switched) {
      invalidateEnvironmentResult();
      setStatus($t('运行环境已切换为 {0}，保存或运行时将写入工程。', [name]));
    }
    return true;
  };
  const openPage = key => {
    if (key === editorPage) return true;
    if (!isEnvironment(key)) {
      activateView(key);
      return true;
    }
    const name = environmentOf(key);
    if (!environmentNames(doc).includes(name)) return false;
    if (name !== editorEnv) {
      if (!changeEnvironment(switchEnvironment(interfaceDocument, name))) return false;
    } else {
      setOpenTabs(tabs => tabs.includes(key) ? tabs : [...tabs, key]);
      setHighlightedExport(null);
      setActiveView('main');
      setSelectedId(null);
      setSelectedIds([]);
    }
    return true;
  };
  const selectRunEnvironment = name => openPage(environmentKey(name));
  const locateWorkspaceNode = (key, nodeId) => {
    if (!isEnvironment(key)) {
      onLocateNode(key, nodeId);
      return;
    }
    const target = switchEnvironment(interfaceDocument, environmentOf(key));
    if (!target.graph?.nodes?.some(node => node.id === nodeId) || !openPage(key)) return;
    selectLocatedNode('main', nodeId, resolveViewPath(views, 'main'));
  };
  const closePage = key => {
    if (openTabs.length <= 1) return;
    const remaining = openTabs.filter(t => t !== key);
    if (key === editorPage) {
      const preferred = remaining[Math.max(0, openTabs.indexOf(key) - 1)];
      const next = [preferred, ...remaining].find(k => !isEnvironment(k) || environmentOf(k) === editorEnv || !environmentBlocked());
      if (!next) { setStatus(environmentBlocked()); return; }
      if (!openPage(next)) return;
    }
    setOpenTabs(tabs => tabs.filter(t => t !== key));
  };
  const managePage = (action, kind, item, name) => {
    if (!managePages) return '运行或构建期间不能修改页面';
    if (!name && action !== 'delete') return '名称不能为空';
    if (kind === 'model') {
      if (action === 'new') {
        if (!/^[a-z0-9_]+(\.[a-z0-9_]+)+$/.test(name)) return '请输入分段模型 ID，例如 demo.amp';
        if (catalogById[name] || views[subViewKey(name)]) return '模型或组件 ID 已存在';
        createSub(true, name);
      } else if (action === 'rename') {
        setSubsMeta(prev => prev.map(s => s.id === item.sub.id ? { ...s, name } : s));
        setDirty(true);
      } else return deleteSub(item.key, true);
      return;
    }
    try {
      if (action === 'delete' && item.name === activeEnv) return '请先切换活动环境';
      const next = editEnvironment(interfaceDocument, action, name, item?.name);
      const key = environmentKey(environmentName(next));
      if (action === 'rename') {
        if (item.name === activeEnv) invalidateEnvironmentResult();
        setOpenTabs(tabs => tabs.map(k => k === item.key ? environmentKey(name) : k));
        setDoc(next);
      } else if (action === 'delete') {
        if (item.name === editorEnv) changeEnvironment(next);
        else setDoc(next);
        setOpenTabs(tabs => Array.from(new Set([...tabs.filter(k => k !== item.key),
          ...(editorPage === item.key ? [key] : [])])));
      } else {
        if (!changeEnvironment(next)) return $t('工程暂不能切换环境。');
        setOpenTabs(tabs => tabs.includes(key) ? tabs : [...tabs, key]);
        setActiveView('main');
        setLeftTab('palette');
      }
      setDirty(true);
      dirtyRef.current = true;
    } catch (error) { return error.message; }
  };
  const selectedPort = projected.nodes.find(node => node.id === selectedId)?.data;
  const selectedNode = displayNodes.find((node) => node.id === selectedId) || null;
  const runtimeSessionActive = !!rt.running && !rt.starting && !rt.stopping && !!rt.sessionId
    && editingActive && !rt.endpointFaulted && !externalChange && !environmentOperation;
  const getRuntimeParam = (viewKey, nodeId, key, flatId, trail) => {
    if (!rt.running) return null;
    if (!runtimeSessionActive) return { ready: false, error: $t('当前运行会话与设计无法确认一致') };
    try {
      const target = parameterAddress(views, viewKey, nodeId, key, flatId, trail);
      const state = runtimeValues?.project === current && runtimeValues?.sessionId === rt.sessionId ? runtimeValues : null;
      const origin = runtimeAddress(target.origin);
      const leaf = runtimeAddress(target);
      const verification = state?.origins?.[origin];
      const value = state?.values[leaf];
      if (origin !== leaf && (!verification?.ready || runtimeAddress(verification.target) !== leaf))
        return { target, ready: false, error: verification?.error };
      if (verification && !verification.ready) return { ...verification, target };
      const probe = rt.probes?.[target.node]?.[target.key];
      if (probe !== undefined) return { target, ready: true, value: probe, id: verification?.id };
      return value && (origin === leaf || value.id === verification?.id) ? { ...value, target } : { target, ready: false };
    } catch (error) { return { ready: false, error: api.errorDetail(error) }; }
  };
  const selectedRuntimeTargetKey = JSON.stringify(runtimeSessionActive && selectedNode
    ? (selectedNode.data.parameters || []).filter(p => p.kind !== 'bulk' && p.form !== 'BULK')
      .map(p => ({ p, target: getRuntimeParam(activeView, selectedId, p.id, undefined, viewPaths[activeView])?.target }))
      .filter(({p, target}) => target && (p.kind !== 'probe' || runtimeAddress(target.origin) !== runtimeAddress(target)))
      .map(({target}) => target)
    : []);
  useEffect(() => {
    const targets = JSON.parse(selectedRuntimeTargetKey);
    if (!runtimeSessionActive || !targets.length) return undefined;
    let cancelled = false, timer;
    const read = async () => {
      await readRuntimeParameters(targets, rt.sessionId);
      if (!cancelled) timer = setTimeout(read, 1500);
    };
    read();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [selectedRuntimeTargetKey, runtimeSessionActive, rt.sessionId, readRuntimeParameters]);
  const localSlots = selectedNode && activeView === 'main'
    ? Object.entries(doc?.graph_parameter_slots || {}).filter(([endpoint]) => endpoint.startsWith(`${selectedNode.id}:`)) : [];
  const isSlotConnected = (port) => view.edges.some((edge) => edge.type !== 'control'
    && edge.target === selectedNode?.id && edge.targetHandle === port);
  const addableSlots = selectedNode && activeView === 'main' && flowMode === 'task_sequence'
    ? (selectedNode.data.ports || []).filter((p) => p.direction === 'input' && p.type === 'bulk' && p.timing === 'latest'
      && p.optional && !p.process && p.channels === 1 && p.block_size === 1 && ['f32', 'i32'].includes(p.sample_format)
      && !isSlotConnected(p.id) && !localSlots.some(([address]) => address === `${selectedNode.id}:${p.id}`)) : [];
  const writeLocalSlot = (address, value) => {
    if (!structureGuardRef.current()) return;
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
  const inspectedCall = inspectedEdge && localCalls.byEdge.get(inspectedEdge.id);
  const changeCallOrder=(edgeId,offset)=>{
    if(!structureEditable||activeSub?.read_only||!structureGuardRef.current())return;
    const group=localCalls.byEdge.get(edgeId)?.group;
    const next=reorderLocalCallGroup(view.edges,group,edgeId,offset);
    if(next===view.edges)return;
    updateView(activeView,v=>({...v,edges:reorderLocalCallGroup(v.edges,group,edgeId,offset)}));
    setDirty(true);
  };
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
      ? $t("控制端口形状不匹配：{0} → {1}", [JSON.stringify(inspectedEdge.data.srcShape) ?? $t('未解析'),
        JSON.stringify(inspectedEdge.data.dstShape) ?? $t('未解析')]) : null;
  const onInterfaceChange = (field, id, exposed) => {
    updateView(activeView, (currentView) => ({
      ...currentView,
      nodes: currentView.nodes.map((node) => {
        if (node.id !== selectedId) return node;
        return { ...node, data: { ...node.data,
          interfaceUi: updateInterfaceUi(node, currentView.edges, field, id, exposed) } };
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
    setStatus($t("已定位子组件 {0} 的{1} {2}", [subId, kind === 'audio' ? $t('音频端口') : $t('公开参数'), id]));
  }, []);

  const locateSubExport = useCallback((kind, id) => {
    if (!activeSub) return;
    const exported = (kind === 'audio' ? activeSub.ports : activeSub.public_parameters || [])
      .find((item) => item.id === id);
    const separator = exported?.maps_to?.indexOf(':') ?? -1;
    const node = separator > 0 ? getNode(exported.maps_to.slice(0, separator)) : null;
    if (!node) {
      setStatus($t("无法定位内部映射：{0}", [exported?.maps_to || id]));
      return;
    }
    revealSubExport(activeSub.id, kind, id);
    setCenter(node.position.x + (node.width || 0) / 2, node.position.y + (node.height || 0) / 2,
      { zoom: Math.max(getZoom(), 0.75), duration: 200 });
  }, [activeSub, getNode, getZoom, revealSubExport, setCenter]);

  const takeControl = async () => {
    if (!window.confirm($t('接管将使其他页面变为只读，并重新加载最新工程。当前页面及参数/笔记中的未保存修改不会合并，请先复制需要保留的内容。'))) return;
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
      failLoading(controller, $t("接管失败：{0}", [api.errorDetail(error)]));
    }
  };

  return (
    <>
    <div className={`app${debugging ? ' debugging' : ''}${minimal && !debug ? ' minimal-editor' : ''}`} aria-busy={!!loading} inert={loading ? '' : undefined}>
      {!debug && <EditorHeader activity={policy.separated ? {
          name: activeEnv, names: environmentNames(doc), select: selectRunEnvironment, editable: managePages, blockedReason: environmentBlocked(),
        } : null} project={current} projects={projects} examples={examples}
        editing={{ canEdit, leaseStatus: editLease.status, leaseMessage: editLease.message,
          dirty, notesDirty: nodeNotesDirty, saving, autoSave, externalChange }}
        canvas={{ selectedCount: selectedIds.length, nodeCount: view.nodes.length,
          hasAlters: selectedIds.some((id) => (view.nodes.find((node) => node.id === id)?.data.alters || []).length > 0),
          ready: nodesInitialized && !loading, arranging, flowMode, driveDisplay, showControlLinks,
          componentDebugAvailable: activeView === 'main' && selectedIds.length === 1 && !!selectedNode }}
        execution={{ running: rt.running, starting: rt.starting, faulted: rt.endpointFaulted, buildingComponents, environmentOperation,
          environment: rt.running ? (rt.execution?.environment || rt.requestedEnvironment || null) : activeEnv,
          environmentConfirmed: !rt.running || !!rt.execution?.environment, recoveryUnknown: rt.recoveryUnknown,
          graphMismatch: !editingActive, hasRecording: lastRecording?.project === current && !!lastRecording.recording?.run_id, target: rtTarget, ports: serialPorts,
          baud: serialBaud, pace: paceRun, debugMode: !!runtimeDocument?.debug_mode }}
        hasLesson={!!doc?.lesson} status={rt.running && rt.liveMessage ? [rt.liveMessage, status].filter(Boolean).join($t(' ｜ ')) : status}
        resolving={!!(current && interfaceDocument && !portInterfaces)} diagnostics={portInterfaces?.diagnostics || []}
        downloadUrl={current ? api.downloadUrl(current) : undefined}
        actions={{ openProject, create: doCreate, importExample: doImportExample,
          importModel: () => distillFileRef.current?.click(),
          save: doSave, autoSave: setAutoSave, layout: autoLayout, parameters: () => setShowParams(true), tuning: () => editingActive ? setTuningProject(current) : setStatus($t('无法确认当前设计版本与运行会话一致，请停止后重新加载。')), observation: () => setObservationProject(current),
          modelBench: policy.separated && (() => setObservationProject(current)), applicationTemplate: () => setApplicationProject(current),
          wrap: wrapSelection, createSub, makeAlter: makeAlterGroup, clearAlter: clearAlterGroup, delete: deleteSelected,
          settings: () => setShowSettings(true), clockTree: () => setShowClockTree(true),
          palette: () => setLeftOpen((value) => !value),
          inspector: () => setRightOpen((value) => !value), controlLinks: setShowControlLinks,
          driveDisplay: setDriveDisplay, debugMode: enabled => withEnvironmentLock(() => setDebugMode(enabled)),
          debugWorkspace: () => withEnvironmentLock(async () => {
            await ensureSaved();
            if (!snapshotRef.current?.revision || snapshotRef.current.name !== current || dirtyRef.current
                || layoutPendingRef.current || saveBusyRef.current || draggingRef.current) {
              setStatus($t('请先等待工程和布局保存完成，再进入音频调试。'));
              return;
            }
            setDebug({ project: current, revision: snapshotRef.current.revision, views,
              pick: sourcePick(debugCanvas.prefix, selectedNode) });
          }),
          debugComponent: () => withEnvironmentLock(async () => {
            await ensureSaved();
            const snapshot = snapshotRef.current;
            if (!selectedNode || activeView !== 'main' || selectedIds.length !== 1) throw new Error($t('请在主图选中一个组件。'));
            if (!snapshot?.revision || snapshot.name !== current || dirtyRef.current
                || layoutPendingRef.current || saveBusyRef.current || draggingRef.current) {
              throw new Error($t('请先等待工程和布局保存完成，再进入单组件调试。'));
            }
            try {
              const { document, project_revision: revision } =
                await api.debugComponentPreview(current, selectedNode.id);
              const { views: fixture } = await docToViewsAsync(document, catalog);
              if (snapshotRef.current !== snapshot || revision !== snapshot.revision || dirtyRef.current) {
                throw new Error($t('准备期间工程已变化，请重新打开单组件调试。'));
              }
              setDebug({ project: current, revision, views: fixture, component: { node: selectedNode.id },
                pick: sourcePick([], { id: 'component_under_test' }) });
            } catch (error) {
              throw new Error(api.errorDetail(error));
            }
          }),
          target: setRtTarget, refreshPorts: refreshSerialPorts, baud: setSerialBaud, pace: setPaceRun,
          run: () => withEnvironmentLock(doRun), stop: doRtStop, compile: () => withEnvironmentLock(doCompile),
          buildComponents: () => withEnvironmentLock(doBuildComponents),
          generate: () => withEnvironmentLock(doGenerate), runGenerated: () => withEnvironmentLock(doRunGenerated),
          lesson: () => { setLessonResult(null); setShowLesson(true); }, takeover: takeControl,
          reload: () => {
            if (window.confirm($t('重新加载将放弃此页面未保存的工程和节点笔记。'))) reloadCurrent();
          },
        }} />}
      {/* 文件框常驻，避免菜单关闭后丢失文件选择的 change 事件。 */}
      <input ref={distillFileRef} type="file" accept=".yaml,.yml,.json" hidden onChange={onDistillFile} />
      {!debug && policy.separated && <PageTabs pages={pages} tabs={openTabs} selected={editorPage}
        active={activeEnv} open={openPage} close={closePage} blockedReason={environmentBlocked()}/>}
      {!debug?.component && !policy.separated && <ViewNavigation current={current} views={views} openTabs={openTabs} activeView={activeView}
        viewPaths={viewPaths} viewPath={viewPath} catalogById={catalogById} subsMeta={subsMeta}
        onActivate={activateView} onClose={closeTab}
        onRetainChain={() => setOpenTabs((tabs) => retainChainTabs(tabs, viewPath))} />}
      {!debug && current && <CompileMacroControls key={editorPage} doc={doc} disabled={!structureEditable}
        definitionReadOnly={activeSub?.read_only} selectedCount={selectedIds.length}
        selectedCondition={(() => {const values=[...new Set(view.nodes.filter(n=>selectedIds.includes(n.id)).map(n=>n.data.compileCondition || ''))];return values.length===1 ? values[0] : null;})()}
        usedMacros={[...new Set(Object.values(views).flatMap(v=>v.nodes.map(n=>n.data.compileCondition?.replace(/^!/, '')).filter(Boolean)))]}
        viewMode={macroView} setViewMode={mode=>{setMacroView(mode);setSelectedId(null);setSelectedIds([]);updateView(activeView,v=>({...v,nodes:v.nodes.map(n=>({...n,selected:false}))}));}}
        onConfigure={fields=>{if(!structureGuardRef.current())return;setDoc(prev=>({...prev,...fields}));setSelectedId(null);setSelectedIds([]);updateView(activeView,v=>({...v,nodes:v.nodes.map(n=>({...n,selected:false}))}));setDirty(true);}}
        onAssign={condition=>{if(!structureGuardRef.current() || activeSub?.read_only)return;updateView(activeView,v=>({...v,nodes:v.nodes.map(n=>selectedIds.includes(n.id)?{...n,data:{...n.data,compileCondition:condition}}:n)}));setDirty(true);}}/>}
      <div className="main">
        {!debug && <button
          className="side-toggle side-toggle-left"
          onClick={() => setLeftOpen((v) => !v)}
          title={leftOpen ? $t('收起组件库') : $t('展开组件库')}
        >
          {minimal && !leftOpen ? <span>{$t('工程与组件')}</span> : leftOpen ? '«' : '»'}
        </button>}
        {!debug && leftOpen && (
          <>
          <div className={'side-panel side-panel-left' + (policy.separated ? ' ws-sidebar' : '')} style={{ width: leftWidth }}>
            <div className="side-tabs">
              {policy.separated && <button className={leftTab === 'project' ? 'active' : ''}
                onClick={() => setLeftTab('project')}>{$t("工程导航")}</button>}
              <button className={leftTab === 'palette' ? 'active' : ''} onClick={() => setLeftTab('palette')}
                title={$t("全局组件库与工程子组件")}>{$t("组件库")}</button>
              <button className={leftTab === 'tree' ? 'active' : ''} onClick={() => setLeftTab('tree')}
                title={$t("工程结构树：按层级浏览/定位节点")}>{policy.separated ? $t('节点') : $t("工程树")}</button>
              <button className={leftTab === 'todos' ? 'active' : ''} onClick={() => setLeftTab('todos')}>TODO</button>
              <button className={leftTab === 'notes' ? 'active' : ''} onClick={() => setLeftTab('notes')}
                title={$t("工程笔记（workspace/<工程>/notes.md）")}>{$t("笔记")}</button>
            </div>
            {policy.separated && leftTab === 'project' && <WorkspaceNavigator key={current} pages={pages} selected={editorPage}
              active={activeEnv} editable={managePages} open={openPage} blockedReason={environmentBlocked()}
              apply={managePage} resources={doc.resources} views={views} document={interfaceDocument}
              selectedId={selectedId} locate={locateWorkspaceNode} setActive={selectRunEnvironment}/>}
            <div className="library-panel" hidden={leftTab !== 'palette'}>
              {current && interfaceDocument && <ModelPortPanel key={current + ':' + editorPage}
                project={current} doc={interfaceDocument} view={view} subs={subsMeta} sub={activeSub}
                setDeliveries={rows => { if (!structureGuardRef.current()) return; setDoc(d => ({ ...d, model_deliveries: rows })); setDirty(true); }}
                stale={stale} policy={policy} createModel={() => createSub(true)}
                setEdit={setPortEdit} editable={portEditable}
                open={id => activateView(subViewKey(id))} changeEnvironment={changeEnvironment}
                connect={onConnect} disconnect={edge => onEdgesChange([{ type: 'remove', id: edge.id }])}/>}
              <Palette key={current} readOnly={!structureEditable || activeSub?.read_only}
                graphKind={policy.separated ? (policy.environmentContext ? 'environment' : 'model') : null}
                modelIds={policy.ids}
                onCreateSource={current && structureEditable ? async () => {
                  if (await doSave()) setSourceComponentProject(current);
                } : null}
                components={catalog.filter(c => policy.allows(c.id))}
                subsMeta={subsMeta.filter(s => policy.allows(subViewKey(s.id)))}
                onDeleteSub={deleteSub}
                onDeleteComponent={onDeleteComponent}
                onPromoteComponent={onPromoteComponent}
                onShowResources={handleShowResources}
              />
            </div>
            {leftTab === 'tree' && (
              <ProjectTree
                page={policy.separated ? pages.find(p => p.key === editorPage) : null}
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
          <div className="side-resizer" onMouseDown={onLeftResizeStart} title={$t("拖拽调整宽度")} />
          </>
        )}
        {sourceComponentProject && <SourceComponentDialog
          key={sourceComponentProject}
          project={sourceComponentProject}
          readOnly={!structureEditable}
          onClose={() => setSourceComponentProject(null)}
          onRegistered={async (report) => {
            const components = await api.listProjectComponents(sourceComponentProject);
            if (!structureGuardRef.current()) throw new Error($t('编辑权已失效，请接管并刷新'));
            setDoc((previous) => ({ ...previous, imports: report.imports }));
            setCatalog(components);
            setStatus($t("已注册源码组件 {0}", [report.component.name]));
          }}
        />}
        {!debug && activeSub && portEdit && <PortEditor edit={portEdit} sub={activeSub} doc={interfaceDocument}
          view={view} editable={portEditable} save={saveModelPort} remove={removeSubPort} close={() => setPortEdit(null)} />}
        <div className={`canvas canvas-style-${canvasStyle.id} ${showControlLinks ? 'control-links-visible' : ''}`} onDrop={debug ? undefined : event => {
          const payload = event.dataTransfer.getData('application/model-port');
          if (!payload || !activeSub || !portEditable) return onDrop(event);
          event.preventDefault();
          setPortEdit({ ...JSON.parse(payload), position: screenToFlowPosition({ x: event.clientX, y: event.clientY }) });
        }} onDragOver={debug ? undefined : onDragOver}>
          {!debug && <CanvasStylePicker value={canvasStyle.id} onChange={changeCanvasStyle} />}
          <SignalLegend flowMode={flowMode} showControlLinks={showControlLinks} driveDisplay={driveDisplay} />
          <CanvasStyleContext.Provider value={canvasStyle}>
          <NodeActionsContext.Provider value={{ showResources: handleShowResources,
            showControlLinks, revealSubExport: debug ? () => {} : revealSubExport,
            showNodeReading: (nodeId, tab, ownerDocument) => openNodeReading(activeView, nodeId, tab, null, ownerDocument),
            hoverPortTrace, leavePortTrace,
            driveEditable: structureEditable && flowMode === 'task_sequence' && !activeSub?.read_only }}>
            <PortTraceOverlay trace={portTrace} onClose={closePortTrace}
              onEnter={clearPortTraceTimer} onLeave={leavePortTrace} onPin={()=>setPortTrace(prev=>prev && {...prev,pinned:true})}
              onGo={jumpPortTrace} onReturn={()=>portTrace && jumpPortTrace(portTrace.origin)} />
            <ReactFlow
            key={`${current || 'empty'}:${debug?.component ? 'component-debug' : editorPage}`}
            nodes={debugNodes ? debugNodes.map(({ node }) => node) : [...macroCanvasNodes, ...projected.nodes]}
            edges={debug ? (debug.component ? debug.views.main.edges : macroCanvasEdges).map(debugCanvas.decorateEdge) : [...macroCanvasEdges, ...projected.edges]}
            onNodesChange={debug ? (changes) => {
              debugCanvas.moveNodes(changes);
              if (!debug.component) onNodesChange(changes); // 原图调试只接收尺寸和选择
            } : projectedChanges}
            onEdgesChange={onEdgesChange}
            onConnect={debug ? undefined : connectPort}
            onConnectStart={debug ? undefined : onConnectStart}
            onConnectEnd={debug ? undefined : onConnectEnd}
            onEdgeUpdate={debug ? undefined : (edge, params) => onConnect(params, edge)}
            onNodeDragStart={dismissPortPreview}
            onNodeClick={(_, node) => {
              dismissPortPreview();
              if (debug?.component) { debugCanvas.pick(node); return; }
              setHighlightedExport(null); setEdgeInspection(null); setSelectedId(node.id);
              if (debug) debugCanvas.pick(node);
            }}
            onEdgeClick={(_, edge) => {
              if (debug?.component) return;
              setHighlightedExport(null);
              if (edge.type === 'audio' || edge.type === 'drive'
                || (edge.type === 'control' && edge.data?.mismatch)) {
                inspectEdge(edge.id);
              } else {
                setEdgeInspection(null);
              }
            }}
            onNodeDoubleClick={(e, n) => {
              if (n.type !== 'modelPort') return onNodeDoubleClick(e, n);
              e.stopPropagation();
              setSelectedId(n.id);
              setRightOpen(true);
            }}
            onPaneClick={() => {
              if (debug?.component) return;
              setHighlightedExport(null); setEdgeInspection(null); setSelectedId(null);
            }}
            onSelectionChange={({ nodes: sn }) => {
              if (debug?.component) return;
              const ids = (sn || []).filter(n=>!macroHiddenNodes.has(n.id)).map((n) => n.id);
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
            nodesConnectable={structureEditable}
            edgesUpdatable={structureEditable}
            deleteKeyCode={structureEditable ? ['Delete', 'Backspace'] : null}
            selectionKeyCode="Control"
            multiSelectionKeyCode="Control"
            minZoom={0.02}
            fitView
            fitViewOptions={minimal && !debug ? { padding: 0.09, maxZoom: 1.25 }
              : activeSub && policy.separated ? { padding: 0.24 } : undefined}
          >
            <Background />
            <Controls showInteractive={!debugging} />
            {(!minimal || debug) && <MiniMap />}
            {debugNodes?.map(({ node, marker }) => marker && <DebugMarker key={node.id} id={node.id} marker={marker} />)}
            {/* 分组框按 React Flow 视口换算，必须以同一个视口为绝对定位原点。 */}
            <AlterGroupOverlay nodes={debug ? previewNodes : displayNodes} />
          </ReactFlow>
          </NodeActionsContext.Provider>
          </CanvasStyleContext.Provider>
        </div>
        {debug ? <DebugWorkspace onBench={policy.separated && (() => { setDebug(null); setObservationProject(current); })}
          project={debug.project} canEdit={editLease.canEdit}
          graph={debugCanvas.graph} recordingDock={recordingDock} pipelineDock={pipelineDock} onShowResources={handleShowResources}
          onClose={() => setDebug(null)} /> : <>
        <InspectorWorkspace open={rightOpen} onOpenChange={setRightOpen} readOnly={!canEdit}
          contextKey={`${current}/${editorPage}`} selectionKey={inspectedEdge ? `edge:${inspectedEdge.id}` : selectedPort ? selectedId : selectedNode?.id}
          module={activeSub} node={selectedNode} edge={inspectedEdge}
          project={current} viewKey={activeView} viewPath={viewPath} moduleInstance={viewEntry(views, viewPath)}
          onRenameNode={onRenameNode}
          focusModuleKey={highlightedExport?.subId === activeSub?.id ? highlightedExport?.nonce : null}
          modulePanel={activeSub && ((visible) => (
              <SubPortsPanel
                visible={visible}
                key={activeSub.id}
                sub={structureEditable ? activeSub : {...activeSub, read_only:true}}
                viewNodes={displayNodes}
                onAddPort={addSubPort}
                onRemovePort={removeSubPort}
                onChangePortRole={changeSubPortRole}
                onAddParameter={addSubParameter}
                onRemoveParameter={removeSubParameter}
                onSelectExport={locateSubExport}
                highlightedExport={highlightedExport?.subId === activeSub.id ? highlightedExport : null}
              />
          ))}
          selectionPanel={selectedPort && !inspectedEdge ? !portEdit && <PortEditor inline
            key={JSON.stringify([current, activeView, selectedPort.id, selectedPort.maps_to])}
            sub={activeSub} doc={interfaceDocument} view={view} editable={portEditable}
            edit={{ port: selectedPort, type: selectedPort.type, direction: selectedPort.direction }}
            save={saveModelPort} remove={removeSubPort} /> : <>
            {!inspectedEdge && graphTiming && <GraphTiming timing={graphTiming}
              node={selectedNode?.data.graphTiming} onOpenClockTree={() => setShowClockTree(true)} /> }
            {inspectedCall && <section className="call-order-panel" aria-label={$t('出口调用顺序')}>
              <h4>{$t('出口调用顺序')} · {inspectedCall.group.source}:{inspectedCall.group.port}</h4>
              <small>{$t('只调整同一出口的调用，不改变全图顺序。')}</small>
              {!inspectedCall.group.editable&&<p role="status">{$t('当前出口跨作用域、未解析或顺序冲突，无法在本地安全重排。')}</p>}
              <ol>{inspectedCall.group.rows.map((row,i)=><li key={row.key} className={row.ids.includes(inspectedEdge.id)?'selected-call':''}>
                <span>{row.ordinal!=null?'#'+row.ordinal+' ':''}{row.target}:{row.targetPort}</span>
                <button type="button" aria-label={$t('前移 {0}',[row.target+':'+row.targetPort])} disabled={!structureEditable||activeSub?.read_only||!inspectedCall.group.editable||i===0}
                  onClick={()=>changeCallOrder(row.edge.id,-1)}>↑</button>
                <button type="button" aria-label={$t('后移 {0}',[row.target+':'+row.targetPort])} disabled={!structureEditable||activeSub?.read_only||!inspectedCall.group.editable||i===inspectedCall.group.rows.length-1}
                  onClick={()=>changeCallOrder(row.edge.id,1)}>↓</button>
              </li>)}</ol>
            </section>}
            {!inspectedCall && inspectedEdge?.data?.localOrder && <section aria-label={$t('出口调用顺序')}>
              <h4>{$t('出口调用顺序')} · #{inspectedEdge.data.localOrder.ordinal}</h4>
              <small>{$t('已编译的调用位置；此出口无法在当前图中安全重排。')}</small>
            </section>}
            {inspectedEdge?.type === 'audio' && (
              <SignalLabelPanel key={JSON.stringify([current, activeView, inspectedEdge.id])}
                edge={inspectedEdge} editable={canEdit && !activeSub?.read_only}
                showWire={!!activeEdgeInspection.showWire} onJump={jumpToEdgeEnd} onChange={editSignalLabel}
                onToggleWire={() => setEdgeInspection((previous) => ({ ...previous, showWire: !previous.showWire }))} />
            )}
            {edgeError && (
              <section aria-label={$t("连线错误")} role="status">
                <h4>{$t("连线错误")}</h4>
                <p>{inspectedEdge.source}:{inspectedEdge.sourceHandle} → {inspectedEdge.target}:{inspectedEdge.targetHandle}</p>
                <p style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{edgeError}</p>
              </section>
            )}
            {!inspectedEdge && <ParamPanel
              node={selectedNode}
              viewKey={activeView}
              heading={!activeSub}
              onParamChange={onParamChange}
              structureEditable={structureEditable} canLiveEdit={id => canLiveEdit(activeView, selectedId, id, undefined, viewPaths[activeView])}
              runtimeRunning={!!rt.running}
              runtimeValue={id => getRuntimeParam(activeView, selectedId, id, undefined, viewPaths[activeView])}
              refreshRuntime={() => readRuntimeParameters(JSON.parse(selectedRuntimeTargetKey))}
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
            {!inspectedEdge && (localSlots.length > 0 || addableSlots.length > 0) && <section aria-label={$t("图参数槽")}>
              <h4>{$t("图参数槽初值")}</h4>
              {addableSlots.map((p) => <div key={p.id}>
                <button disabled={!structureEditable}
                  onClick={() => writeLocalSlot(`${selectedNode.id}:${p.id}`, 0)}>{$t("添加本地值 ·")} {p.id}</button>
                {p.sample_format === 'i32' && <button disabled={!canEdit || externalChange}
                  onClick={() => writeLocalSlot(`${selectedNode.id}:${p.id}`, false)}>{$t("添加开关 ·")} {p.id}</button>}
              </div>)}
              {localSlots.map(([endpoint, value]) => {
                const port = endpoint.slice(selectedNode.id.length + 1);
                const connected = isSlotConnected(port);
                return <ScalarValueEditor key={`${current}:${endpoint}:${value}`} param={endpoint} label={port}
                  initial={value} valueLabel={connected ? $t('断线后恢复的本地初值') : $t('工程初值')}
                  disabled={!structureEditable || connected}
                  kind={selectedNode.data.ports?.find((p) => p.id === port)?.sample_format === 'i32' ? 'int' : 'float'}
                  apply={(address, next) => {
                    if (!connected) writeLocalSlot(address, next);
                  }}>
                  <button type="button" disabled={!structureEditable}
                    onClick={() => writeLocalSlot(endpoint, undefined)}>{$t("移除本地值")}</button>
                </ScalarValueEditor>;
              })}
            </section>}
          </>}
        />
        <button
          className="side-toggle side-toggle-right"
          onClick={() => setRightOpen((v) => !v)}
          title={rightOpen ? $t('收起参数面板') : $t('展开参数面板')}
        >
          {minimal && !rightOpen ? <span>{$t('属性')}</span> : rightOpen ? '»' : '«'}
        </button>
        </>}
      </div>
      {debug && <><div ref={setPipelineDock} /><div ref={setRecordingDock} /></>}
      {!debug && current && (
        <ClockTree key={current + ':' + documentVersion + ':' + clockScope.key} open={showClockTree} timing={clockTiming} selected={selectedNode?.data.graphTiming?.id}
          onClose={() => setShowClockTree(false)} canLocate={(path) => !!resolveClockAddress(views, path, clockScope.rootView)}
          onLocate={locateClockNode} releaseRoutes={doc?.task_release_routes}
          modelOnly={modelOnly}
          modelTree={policy.separated && (modelOnly || policy.environment) &&
            <ModelDriveTree catalog={catalogById} sub={clockModel} subs={subsMeta} views={views} deliveries={doc?.model_deliveries}
              timing={clockTiming} edit={modelOnly && activeView === clockScope.rootView ? port => {
                setShowClockTree(false);
                setPortEdit({ port, type: port.type, direction: port.direction });
              } : null}/>}
          previewError={clockPreview.error} onRefresh={clockPreview.refresh}
          previewBlocked={externalChange ? $t('磁盘版本已变化，请重新加载工程。') : loading || saving ? $t('正在等待工程载入或保存…') : ''}
          draftPreview={dirty && (modelOnly || !clockDraftMatches) && !!clockTiming}
          onAddRelease={!!editableClockTiming && canEdit && !externalChange && !rt.running && !saving && !buildingComponents ? editClockRelease : undefined}
          canUndoRelease={!!editableClockTiming && canEdit && !externalChange && !rt.running && !saving && !buildingComponents && releaseUndo?.project === current}
          onUndoRelease={(signal) => editClockRelease(null, signal)}
          releaseSaveState={!modelOnly && clockDraftMatches ? (saving || !dirty ? 'saving' : 'dirty') : null}
          releaseSaveError={!modelOnly && clockDraftMatches && releaseSaveError?.preview === releasePreview ? releaseSaveError.detail : null}
          onSaveRelease={canEdit && !externalChange && !rt.running && !saving && !buildingComponents && dirty ? doSave : undefined} />
      )}
      {!debug && current && applicationProject === current && <ApplicationTemplateDialog key={current} project={current}
        productName={doc?.metadata?.name || current} revision={snapshotRef.current?.revision}
        blocked={!canEdit ? $t('当前只读，请接管编辑权后操作。') : externalChange ? $t('磁盘版本已变化，请先重新加载。')
          : dirty || saving || layoutPendingRef.current ? $t('请先保存工程并等待保存完成。')
          : rt.running || jobProgress || buildingComponents || loading ? $t('运行、构建或载入进行中，请等待停止。') : ''}
        onClose={() => setApplicationProject(null)} />}
      {!debug && current && observationProject === current && <ObservationDialog key={current} project={current}
        revision={snapshotRef.current?.revision} run={(observation, paced) => withEnvironmentLock(() => doObservationRun(observation, paced))} environment={activeEnv}
        recording={lastRecording?.project === current ? lastRecording.recording : null}
        recordingRunning={!!rt.running && rt.observation?.run_id === lastRecording?.recording?.run_id}
        runtimeRunning={rt.running} stopRecording={canEdit && !rt.stopping ? doRtStop : null}
        saveProfile={policy.separated && editingActive && canEdit ? profile => {
          setDoc(prev => ({ ...prev, workbench: profile }));
          setDirty(true);
          setObservationProject(null);
          setStatus('已更新当前环境的工作台预设，请保存工程。');
        } : null}
        blocked={!canEdit || externalChange || dirty || saving || layoutPendingRef.current || rt.running || jobProgress || buildingComponents || loading || rtTarget !== 'local'}
        onClose={() => setObservationProject(null)} />}
      {!debug && current && tuningProject === current && <TuningDataDialog key={current} project={current}
        revision={snapshotRef.current?.revision} running={rt.running} sessionId={rt.sessionId}
        blocked={!canEdit ? $t('当前只读，请接管编辑权后操作。') : externalChange ? $t('磁盘版本已变化，请先重新加载。')
          : dirty || saving || layoutPendingRef.current ? $t('请先保存工程并等待保存完成。')
          : jobProgress || buildingComponents || loading ? $t('构建或载入进行中，请稍候。')
          : rtTarget !== 'local' ? $t('调音包仅在支持的本机执行方式应用，请先切回本机。') : ''}
        onClose={() => setTuningProject(null)} />}
      {showSettings && doc && (
        <ProjectSettings
          doc={doc}
          readOnly={!structureEditable}
          onClose={() => setShowSettings(false)}
          onSave={(fields) => {
            if (!structureGuardRef.current()) return;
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
          onCheck={() => withEnvironmentLock(checkLesson)}
          onClose={() => setShowLesson(false)}
        />
      )}
      {showParams && doc && (
        <ParamBrowser
          readOnly={!canEdit || !editingActive}
          structureEditable={structureEditable} canLiveEdit={(e,id) => canLiveEdit(e.viewKey,e.nodeId,id,e.flatId)}
          runtimeValue={(e,id) => getRuntimeParam(e.viewKey,e.nodeId,id,e.flatId)}
          refreshRuntime={(e,id) => { const target = getRuntimeParam(e.viewKey,e.nodeId,id,e.flatId)?.target;
            if (target) readRuntimeParameters([target]); }}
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
      {resourceRequest && <ComponentResources {...resourceRequest} readOnly={!!debug || !structureEditable} onComponentGenerated={onComponentGenerated} onClose={() => setResourceRequest(null)} />}
      {nodeReading && readingNode && <NodeReader
        key={JSON.stringify([nodeReading.project, nodeReading.viewKey, nodeReading.nodeId, nodeReading.tab, nodeReading.todoId])}
        node={{ ...readingNode, data: { ...readingNode.data, componentName: catalogById[readingNode.data.component]?.name } }}
        viewKey={nodeReading.viewKey} note={nodeNotes[nodeNoteKey(nodeReading.viewKey, nodeReading.nodeId)] || ''}
        initialTab={nodeReading.tab} todoId={nodeReading.todoId} ownerDocument={nodeReading.ownerDocument}
        onClose={() => setNodeReading(null)} />}
      {!debug && (logs.length > 0 || outputs.length > 0 || generatedInfo || runtimeConsole.records.length > 0 || rt.running || jobProgress || rt.faultFinalComplete === false || rt.faults?.some((f) => f.flags || f.count)) && (
        <div className={`bottombar ${logCollapsed ? 'collapsed' : ''}`}>
          <div
            className="bottombar-header"
            onMouseDown={onLogDragStart}
            title={$t("拖拽调整高度")}
          >
            <div className="bottombar-tabs" onMouseDown={(e) => e.stopPropagation()}>
              <button
                className={`bottombar-tab ${bottomTab === 'console' ? 'active' : ''}`}
                onClick={() => { setBottomTab('console'); setLogCollapsed(false); }}
              >
                {$t("控制台")}{logs.length + runtimeConsole.records.length > 0 ? ` (${logs.length + runtimeConsole.records.length})` : ''}
              </button>
              <button
                className={`bottombar-tab ${bottomTab === 'outputs' ? 'active' : ''}`}
                onClick={() => { setBottomTab('outputs'); setLogCollapsed(false); }}
              >
                {$t("产物")}{(outputs.length > 0 || generatedInfo) ? ` (${outputs.length + (generatedInfo ? 1 : 0)})` : ''}
              </button>
              {(jobProgress || rt.running) && (
                <span className="bottombar-activity">
                  <span className="bottombar-spinner" />
                  {jobProgress
                    ? `${jobProgress.title}${$t('：')}${jobProgress.text}${jobProgress.total ? `${$t('（')}${jobProgress.done}/${jobProgress.total}${$t('）')}` : ''}`
                    : $t('运行中…')}
                </span>
              )}
            </div>
            <span className="bottombar-title" />
            <button
              className="bottombar-toggle"
              onMouseDown={(e) => e.stopPropagation()}
              onClick={() => setLogCollapsed((c) => !c)}
            >
              {logCollapsed ? $t('展开 ▲') : $t('收起 ▼')}
            </button>
          </div>
          {!logCollapsed && bottomTab === 'console' && (
            <RuntimeConsole key={current + ':' + documentVersion}
              height={logHeight} entries={logs} runtime={runtimeConsole} rt={rt}
              onClear={() => { setLogs([]); clearRuntimeConsole(); }}
              faultProps={{ labelFor: (fault) => faultInstanceLabel(views, fault.node),
                connected: rt.running, startFailed: rt.endpointFaulted, supported: rt.faultSupported,
                ready: rt.faultReady, error: rt.faultError, faults: rt.faults,
                finalComplete: rt.faultFinalComplete, finalError: rt.faultFinalError,
                onClear: canEdit && !rt.endpointFaulted && !rt.stopping && rt.sessionId ? (fault) => api.rtClearFault(current, fault.index, fault.generation, rt.sessionId)
                      .then(() => setStatus($t('已请求清除错误，下次处理时按版本校验；历史记录保留')))
                      .catch((error) => setStatus($t("清除请求失败：{0}", [error.message]))) : undefined }}
              hostStatus={(() => {
                    const rb = rt.probes && rt.probes["__host__"] && rt.probes["__host__"].rb;
                    if (!rb) return null;
                    if (!rb.bridge) {
                      return <div className="rb-gauge"><span className="rb-text">{$t("设备时钟模式（单一设备，无环形缓冲水位）")}</span></div>;
                    }
                    const pct = rb.capacity > 0 ? Math.round((rb.level / rb.capacity) * 100) : 0;
                    if (rb.primed === false) {
                      return (
                        <div className="rb-gauge" title={$t("正在预充：播放暂输出静音，等待采集填满缓冲水位后再开始。持续不完成=采集未供数(loopback目标未播放/采集设备异常)。")}>
                          <span className="rb-label">{$t("预充中")}</span>
                          <div className="rb-bar"><div className="rb-fill" style={{ width: pct + "%", background: "#4dabf7" }} /></div>
                          <span className="rb-text">{$t("正在预充缓冲…")} {rb.level}/{rb.capacity} {$t("帧 (")}{pct}{$t("%) · 等待采集供数")}</span>
                        </div>
                      );
                    }
                    const color = pct < 10 || pct > 90 ? "#e03131" : pct < 25 || pct > 75 ? "#f59f00" : "#2f9e44";
                    const warn = pct < 10 || pct > 90 ? "rb-alert" : "";
                    return (
                      <div className="rb-gauge" title={$t("缓冲水位：持续偏低=采集供数不足(欠载)，持续偏高=采集过快(溢出)")}>
                        <span className="rb-label">{$t("缓冲水位")}</span>
                        <div className="rb-bar"><div className="rb-fill" style={{ width: pct + "%", background: color }} /></div>
                        <span className={"rb-text " + warn}>{rb.level}/{rb.capacity} {$t("帧 (")}{pct}{$t("%) · 欠载")} {rb.underruns} {$t("· 溢出")} {rb.overruns}</span>
                      </div>
                    );
                  })()}/>
          )}
          {!logCollapsed && bottomTab === 'outputs' && (
            <div className="bottombar-body" style={{ height: logHeight }}>
              {outputs.length > 0 && (
                <div className="outputs">
                  <strong>{$t("产物")}</strong>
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
                  <strong>{$t("生成工程")}</strong>
                  <div className="output-item">
                    <span className="muted">{generatedInfo.path}{$t("（工程目录下）")}</span>
                    <a href={generatedInfo.url} download>
                      {$t("下载生成代码 (zip)")}
                    </a>
                  </div>
                </div>
              )}
              {outputs.length === 0 && !generatedInfo && <div className="muted" style={{ padding: 8 }}>{$t("暂无产物；运行离线图后在此查看输出文件。")}</div>}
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
