import axios from 'axios';
import { t as $t, getLocale, DEFAULT_LOCALE } from './i18n';

// Dev mode (CRA on :3000) talks to the API on :8000 via CORS; when the UI is
// hosted by the backend itself (single-command mode) use same-origin /api.
const api = axios.create({
  baseURL:
    process.env.REACT_APP_ORPHEUS_API ||
    (window.location.port === '3000' ? 'http://localhost:8000/api' : '/api'),
});

const unwrap = (p) => p.then((r) => r.data);
let editToken = null;
let editDeadline = 0;
const leaseListeners = new Set();
export const setEditToken = (token, seconds = 30) => {
  editToken = token;
  editDeadline = token ? Date.now() + seconds * 1000 : 0;
};
export const getEditToken = () => Date.now() < editDeadline ? editToken : null;
export const onEditLeaseLost = (listener) => {
  leaseListeners.add(listener);
  return () => leaseListeners.delete(listener);
};
api.interceptors.request.use((config) => {
  const token = config.editToken !== undefined ? config.editToken : getEditToken();
  if (token) config.headers.set('X-Orpheus-Edit-Token', token);
  return config;
});
api.interceptors.response.use((response) => response, (error) => {
  const token = error.config?.headers?.get?.('X-Orpheus-Edit-Token');
  if (error.response?.data?.code === 'edit_lease_lost' && token && token === editToken) {
    leaseListeners.forEach((listener) => listener(error.response.data.detail));
  }
  return Promise.reject(error);
});
export const acquireEditing = (takeover = false) =>
  unwrap(api.post('/editor/acquire', { takeover }, { timeout: 5000 }));
export const renewEditing = (token) =>
  unwrap(api.post('/editor/renew', null, { editToken: token, timeout: 5000 }));
export const releaseEditing = (token, keepalive = false) => keepalive
  ? fetch(`${api.defaults.baseURL}/editor/release`, {
    method: 'POST', headers: { 'X-Orpheus-Edit-Token': token }, keepalive: true,
  }).then((response) => {
    if (!response.ok && response.status !== 409) throw new Error($t("释放编辑权失败：{0}", [response.status]));
  })
  : unwrap(api.post('/editor/release', null, { editToken: token, timeout: 5000 }));

// 冒号在工程目录名中非法，可无歧义地将嵌套路径编码为一个 URL 段。
export const projectPath = (name) => `/projects/${encodeURIComponent(name.replace(/\//g, ':'))}`;

// 非默认界面语言时，组件目录与文档请求自动附带 lang 查询参数；默认语言保持原请求不变。
const currentLang = () => (getLocale() === DEFAULT_LOCALE ? null : getLocale());
const withLang = (config) => {
  const lang = currentLang();
  if (!lang) return config;
  return { ...(config || {}), params: { ...((config && config.params) || {}), lang } };
};
export const listComponents = (config) => unwrap(api.get('/components', withLang(config)));
export const listProjectComponents = (name, config) =>
  unwrap(api.get(`${projectPath(name)}/components`, withLang(config)));
const sourceComponentPath = (name, pkg) =>
  `${projectPath(name)}/source-components/${encodeURIComponent(pkg)}`;
export const readSourceComponent = (name, pkg) =>
  unwrap(api.get(sourceComponentPath(name, pkg)));
export const saveSourceComponent = (name, pkg, configuration, expectedSha256, token = getEditToken()) =>
  unwrap(api.put(sourceComponentPath(name, pkg), {
    configuration, expected_sha256: expectedSha256,
  }, { editToken: token }));
export const runSourceComponent = (name, pkg, operation, sha256, token = getEditToken()) =>
  unwrap(api.post(`${sourceComponentPath(name, pkg)}/${operation}`,
    { expected_sha256: sha256 }, { editToken: token }));
export const rescanComponents = () => unwrap(api.post('/components/rescan'));
export const getComponentReadme = (id, project = null) => {
  const lang = currentLang();
  return api
    .get(
      project
        ? `${projectPath(project)}/components/${id}/readme`
        : `/components/${id}/readme`,
      lang ? { responseType: 'text', params: { lang } } : { responseType: 'text' }
    )
    .then((r) => r.data);
};
export const getComponentResources = (id, project = null, file = null, config = {}) => {
  const params = file === null ? {} : { file };
  const lang = currentLang();
  if (lang) params.lang = lang;
  return unwrap(api.get(`${project ? `${projectPath(project)}/components` : '/components'}/${encodeURIComponent(id)}/resources`, {
    ...config, params,
  }));
};
const componentLifecyclePath = (id, project) =>
  `${project ? `${projectPath(project)}/components` : '/components'}/${encodeURIComponent(id)}/lifecycle`;
export const getComponentLifecycle = (id, project = null) => unwrap(api.get(componentLifecyclePath(id, project)));
export const runComponentAction = (id, project, operation, hash) =>
  unwrap(api.post(`${componentLifecyclePath(id, project)}/${operation}`, { expected_hash: hash }));
export const buildProjectComponents = (name) => unwrap(api.post(`${projectPath(name)}/build-components`));
export const startProjectJob = (name, operation, extra = {}) =>
  unwrap(api.post(`${projectPath(name)}/jobs`, { operation, ...extra }));
export const getJob = (jobId) => unwrap(api.get(`/jobs/${jobId}`));
export const getObservationTargets = (name) => unwrap(api.post(`${projectPath(name)}/observations/targets`));
export const getLiveObservation = (name, runId, track, params, config) => unwrap(api.get(`${projectPath(name)}/observations/${encodeURIComponent(runId)}/live`, { ...config, params: { track, ...params } }));
export const deleteComponent = (id) => unwrap(api.delete(`/components/${id}`));
export const promoteComponent = (id) => unwrap(api.post(`/components/${id}/promote`));
export const listProjects = (config) => unwrap(api.get('/projects', config));
export const listExamples = (config) => unwrap(api.get('/examples', config));
export const createProject = (name, fromExample = null) =>
  unwrap(api.post('/projects', { name, from_example: fromExample, model_project: !fromExample }));
export const importDistilled = (name, yamlText) =>
  unwrap(api.post(`${projectPath(name)}/distill`, { yaml: yamlText }));
export const checkModelPorts = (name, doc) =>
  unwrap(api.post(`${projectPath(name)}/model-ports/check`, doc));
export async function downloadModel(name, doc, model) {
  try {
    const { data } = await api.post(`${projectPath(name)}/model-ports/export`, doc,
      { responseType: 'blob', params: { model } });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(data);
    link.download = model + '.zip';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  } catch (e) {
    if (e.response?.data?.type === 'application/json') throw new Error(JSON.parse(await e.response.data.text()).detail);
    throw e;
  }
}
export const getProject = (name, config) => unwrap(api.get(projectPath(name), config));
export const getProjectSnapshot = (name, config) =>
  api.get(projectPath(name), config).then(({ data, headers }) => ({
    document: data, revision: headers.etag,
  }));
export const getProjectRevision = (name, config) =>
  unwrap(api.get(`${projectPath(name)}/revision`, config));
export const saveProject = (name, doc, revision, token = getEditToken()) =>
  unwrap(api.put(projectPath(name), doc, { editToken: token, headers: { 'If-Match': revision } }));
export const saveCanvasPositions = (name, view, nodes) =>
  unwrap(api.patch(`${projectPath(name)}/layout`, { view, nodes }, { editToken: null }));
export const resolveProjectInterfaces = (name, document, viewKey, config) =>
  unwrap(api.post(`${projectPath(name)}/interfaces`, { document, view_key: viewKey }, config));
export const checkLesson = (name) => unwrap(api.post(`${projectPath(name)}/lesson/check`));
export const getProjectNotes = (name) => unwrap(api.get(`${projectPath(name)}/notes`));
export const saveProjectNotes = (name, content) =>
  unwrap(api.put(`${projectPath(name)}/notes`, { content }));
export const getNodeNotes = (name, config) => unwrap(api.get(`${projectPath(name)}/node_notes`, config));
export const saveNodeNotes = (name, notes) =>
  unwrap(api.put(`${projectPath(name)}/node_notes`, { notes }));
export const deleteProject = (name) => unwrap(api.delete(projectPath(name)));
export const compileProject = (name) => unwrap(api.post(`${projectPath(name)}/compile`));
export const getProjectTiming = (name, options = {}) => unwrap(api.post(`${projectPath(name)}/timing`, {
  ...(options.document && { document: options.document }), ...(options.modelId && { model_id: options.modelId }),
}, { signal: options.signal }));
export const runProject = (name, pace) =>
  unwrap(api.post(`${projectPath(name)}/run`, null, { params: { pace: pace ? 1 : 0 } }));
export const runGenerated = (name) => unwrap(api.post(`${projectPath(name)}/run_generated`));
export const generateProject = (name) => unwrap(api.post(`${projectPath(name)}/generate`));
export const listApplicationTemplates = () => unwrap(api.get('/application-templates'));
export const exportApplication = (name, options, files) => {
  const form = new FormData();
  files.forEach(file => form.append('files', file));
  return unwrap(api.post(projectPath(name) + '/application-export', form, {
    params: options, responseType: 'blob', timeout: 600000,
  }));
};
export const listDevices = (config) => unwrap(api.get('/devices', config));
// 调试使用独立会话，所有读取仍经过编辑租约；失败时不回退到普通运行。
export const debugComponentPreview = (name, node) =>
  unwrap(api.get(`${projectPath(name)}/debug/component`, { params: { node } }));
export const debugStatus = (name, signal) => unwrap(api.get(`${projectPath(name)}/debug/status`, {
  params: { since: 0, limit: 128 }, signal, timeout: 8000,
}));
export const debugOpen = (name, data) =>
  unwrap(api.post(`${projectPath(name)}/debug/open`, data, { timeout: 180000 }));
export const debugCommand = (name, data) =>
  unwrap(api.post(`${projectPath(name)}/debug/command`, data, { timeout: 15000 }));
export const debugClose = (name, sessionId) =>
  unwrap(api.post(`${projectPath(name)}/debug/close`, { session_id: sessionId }, { timeout: 15000 }));

export const rtStart = (name, opts) => unwrap(api.post(`${projectPath(name)}/rt/start`, opts || {}));
export const getLinkPorts = () => unwrap(api.get('/link/ports'));
export const rtStop = (name) => unwrap(api.post(`${projectPath(name)}/rt/stop`));
export const rtStatus = (name, config) => unwrap(api.get(`${projectPath(name)}/rt/status`, config));
export const rtSetParam = (name, node, param, value, sessionId) =>
  unwrap(api.post(`${projectPath(name)}/rt/param`, { node, param, value, session_id: sessionId }));
export const rtReadParameters = (name, targets, sessionId) =>
  unwrap(api.post(`${projectPath(name)}/rt/parameters/read`, { targets, session_id: sessionId }));
export const rtWriteBulk = (name, node, key, values, sessionId) =>
  unwrap(api.post(`${projectPath(name)}/rt/bulk`, { node, key, values, ...(sessionId ? { session_id: sessionId } : {}) }));
export const rtResolve = (name, id) =>
  unwrap(api.get(`${projectPath(name)}/rt/resolve`, { params: { id } }));
export const rtMap = (name) => unwrap(api.get(`${projectPath(name)}/rt/map`));
export const rtWriteById = (name, id, value) =>
  unwrap(api.post(`${projectPath(name)}/rt/write`, { id, value }));
export const rtReadById = (name, id) =>
  unwrap(api.post(`${projectPath(name)}/rt/read`, { id }));
export const rtWriteBulkById = (name, id, values, sessionId) =>
  unwrap(api.post(`${projectPath(name)}/rt/write_bulk`, { id, values, ...(sessionId ? { session_id: sessionId } : {}) }));
export const rtReadBulkById = (name, id) =>
  unwrap(api.post(`${projectPath(name)}/rt/read_bulk`, { id }));
export const listProjectFiles = (name, ext = null) =>
  unwrap(api.get(`${projectPath(name)}/files`, { params: ext ? { ext } : {} }));
export const uploadProjectFile = (name, file) => {
  const form = new FormData();
  form.append('file', file);
  return unwrap(api.post(`${projectPath(name)}/uploads`, form));
};

export const projectFileUrl = (name, relpath) =>
  `${api.defaults.baseURL}${projectPath(name)}/files/${relpath.split('/').map(encodeURIComponent).join('/')}`;
export const downloadUrl = (name) => `${api.defaults.baseURL}${projectPath(name)}/download`;
export const downloadGeneratedUrl = (name) =>
  `${api.defaults.baseURL}${projectPath(name)}/generated/archive`;

/** Extract a readable message from an axios error. */
export const errorDetail = (e) =>
  e?.response?.data?.detail || e?.message || String(e);

export const rtClearFault = (name, index, generation, session_id) => unwrap(api.post(`${projectPath(name)}/rt/faults/clear`, { index, generation, session_id }));

// Project-scoped tuning package selection and genuine Runtime snapshot export.
const tuningPath = (name) => `${projectPath(name)}/tuning`;
export const tuningStatus = (name) => unwrap(api.get(`${tuningPath(name)}/status`, { timeout: 30000 }));
export const tuningImport = (name, file, generation) => {
  const form = new FormData(); form.append('file', file);
  return unwrap(api.post(`${tuningPath(name)}/import`, form, { timeout: 180000, params: { generation } }));
};
export const tuningSelect = (name, groupIds, generation) => unwrap(api.post(`${tuningPath(name)}/select`, { group_ids: groupIds, generation }, { timeout: 180000 }));
export const tuningClear = (name, generation) => unwrap(api.delete(`${tuningPath(name)}/selection`, { timeout: 30000, params: { generation } }));
export const tuningHotApply = (name, generation, sessionId) => unwrap(api.post(`${tuningPath(name)}/hot_apply`, { generation, session_id: sessionId }, { timeout: 30000 }));
export const tuningPrepare = (name, generation, defaultsOnly = false) =>
  unwrap(api.post(`${tuningPath(name)}/prepare`, { generation, ...(defaultsOnly ? { defaults_only: true } : {}) }, { timeout: 300000 }));
export const tuningDownload = (name, format, category) =>
  unwrap(api.get(`${tuningPath(name)}/export`, { params: { format, category }, responseType: 'blob', timeout: 60000 }));
export const tuningFragmentCatalog = (name, source = 'current') =>
  unwrap(api.get(`${tuningPath(name)}/fragments/catalog`, { params: { source }, timeout: 60000 }));
export const tuningFragmentDownload = (name, source, snapshotRunId, entries, format) =>
  unwrap(api.post(`${tuningPath(name)}/fragments/export`, {
    source, snapshot_run_id: snapshotRunId, entries, format,
  }, { responseType: 'blob', timeout: 60000 }));
export const saveTuningSnapshot = (data, format, category) => {
  const suffix = { json: 'json', binary: 'ophtune', dump: 'opdump' }[format];
  if (!suffix || !(data instanceof Blob)) throw new Error($t('未收到有效的调音快照文件'));
  const url = URL.createObjectURL(data);
  const anchor = document.createElement('a'); anchor.href = url; anchor.download = `tuning-${category}.${suffix}`;
  document.body.appendChild(anchor);
  try { anchor.click(); } finally { anchor.remove(); window.setTimeout(() => URL.revokeObjectURL(url), 1000); }
};
