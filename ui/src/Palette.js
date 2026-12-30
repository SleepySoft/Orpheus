import React, { useMemo, useState } from 'react';
import { subCatalogEntry, subIdOf, subViewKey } from './graphUtils';
import { fuzzyMatch } from './fuzzy';
import { componentTone, componentOriginLabel } from './componentAppearance';
import { t as $t } from './i18n';

const SOURCE_FAMILIES = {
  beat_trigger: '节拍与触发', test_signal: '测试信号', file_replay: '文件回放',
  host_data: '宿主数据入口', hardware_audio: '硬件音频入口',
};
const SOURCE_DEBUG = { graph: '原图输入', host_replay: '合成宿主输入', device: '声卡捕获', synthetic: '合成输入' };
const LEGACY_SOURCE_FAMILIES = Object.fromEntries(Object.entries({
  beat_trigger: ['task_source', 'timer', 'trigger_divider', 'trigger_selector', 'trigger_counter', 'one_shot'],
  test_signal: ['signal_gen', 'sweep_gen', 'constant_source', 'host_tone'],
  file_replay: ['wav_in', 'mp3_in'],
  host_data: ['buffer_source', 'host_audio'],
  hardware_audio: ['device_in', 'embed_in', 'sport_tdm_in'],
}).flatMap(([family, ids]) => ids.map((id) => ['orpheus.builtin.' + id, family])));
const familyOf = (component) => SOURCE_FAMILIES[component.source_family ?? LEGACY_SOURCE_FAMILIES[component.id]];
const debugInputs = (component) => (component.source_capabilities?.debug_inputs || [])
  .map((name) => name === 'graph' && component.source_capabilities.graph_input_kind === 'synthetic_injection'
    ? $t('原图模式（合成注入）') : $t(SOURCE_DEBUG[name])).filter(Boolean);

// 通用组件按功能排列，工程分组始终置顶；未知分类仍可显示。
const TOP_ORDER = [
  ...Object.values(SOURCE_FAMILIES), '输入与输出', '路由与混音', '增益与动态', '滤波与均衡', '延迟与重采样',
  '频域处理', '测量与观测', '数学与数组', '控制与平滑', '驱动与缓冲',
  '自适应与降噪', '工程与平台',
];
// 后端分类在英文界面下会本地化；category_key 保存规范中文分类，保证分组与排序稳定。
const categoryKeyOf = (component) => familyOf(component) || component.category_key || component.category || '未分类';

function topSort(a, b) {
  const ia = TOP_ORDER.indexOf(a);
  const ib = TOP_ORDER.indexOf(b);
  if (ia !== -1 || ib !== -1) return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
  return a.localeCompare(b, 'zh');
}

// 叶内排序：manifest order 字段小的在前（0=未指定排最后），同级按中文名
function leafSort(a, b) {
  const oa = a.order || 0;
  const ob = b.order || 0;
  if (oa !== ob) return (oa === 0 ? 999 : oa) - (ob === 0 ? 999 : ob);
  return (a.name || a.id).localeCompare(b.name || b.id, 'zh');
}

// 导入组件仍可使用多级分类；通用库按功能平铺，避免碎片化目录。
function buildTree(components) {
  const root = { name: '', children: new Map(), items: [] };
  for (const c of components) {
    const segs = categoryKeyOf(c).split('/').map((s) => s.trim()).filter(Boolean);
    let node = root;
    for (const seg of segs) {
      if (!node.children.has(seg)) node.children.set(seg, { name: seg, children: new Map(), items: [] });
      node = node.children.get(seg);
    }
    node.items.push(c);
  }
  return root;
}

function countItems(node) {
  let n = node.items.length;
  for (const ch of node.children.values()) n += countItems(ch);
  return n;
}

/** Left-hand palette: project subcomponents + category tree of global components. */
export default function Palette({ components, subsMeta, graphKind, modelIds = new Set(), onDeleteSub, onDeleteComponent, onPromoteComponent, onShowResources, onCreateSource, readOnly = false }) {
  const catalogById = useMemo(() => Object.fromEntries(components.map((component) => [component.id, component])), [components]);
  const [collapsed, setCollapsed] = useState({ '@model-subs': true, '@project-subs': true, '@project-custom': true });
  const [searchCollapsed, setSearchCollapsed] = useState({});
  const [query, setQuery] = useState('');
  const [showAdvanced, setShowAdvanced] = useState(false);

  const projectSubs = useMemo(
    () => subsMeta.map((sub) => ({ item: subCatalogEntry(sub), deletable: !sub.read_only })),
    [subsMeta]
  );
  const visibleComponents = useMemo(() => {
    const subIds = new Set(projectSubs.map(({ item }) => item.id));
    return components.filter((component) => !component.ui_hidden && !subIds.has(subViewKey(component.id)));
  }, [components, projectSubs]);
  const isEnvironment = (component) => graphKind === 'environment' && component.graph_role === 'environment';
  const projectCustom = useMemo(
    () => visibleComponents.filter((component) => component.project_local || component.user_owned).sort(leafSort),
    [visibleComponents]
  );
  const publicComponents = useMemo(
    () => visibleComponents.filter((component) => !component.project_local && !component.user_owned),
    [visibleComponents]
  );
  const advancedCount = publicComponents.filter((component) => component.palette_level === 'advanced').length;
  const searching = query.trim().length > 0;
  const matches = (item) => !searching
    || fuzzyMatch(query, item.name, item.id, familyOf(item) || item.category || '', item.description || '');
  const subs = projectSubs.filter(({ item }) => matches(item));
  const matchedCustom = projectCustom.filter(matches);
  const custom = matchedCustom.filter(item => !isEnvironment(item)).map((item) => ({ item, deletable: false }));
  const models = graphKind === 'environment' ? subs.filter(({ item }) => modelIds.has(subIdOf(item.id))) : [];
  const ordinarySubs = graphKind === 'environment' ? subs.filter(({ item }) => !modelIds.has(subIdOf(item.id))) : subs;
  const publicItems = publicComponents.filter((item) =>
    (searching || showAdvanced || item.palette_level !== 'advanced') && matches(item));
  const environmentItems = [...publicItems, ...matchedCustom].filter(isEnvironment);
  const environmentTree = buildTree(environmentItems);
  const tree = buildTree(publicItems.filter(item => !isEnvironment(item)));
  const resultCount = subs.length + matchedCustom.length + publicItems.length;
  const folded = searching ? searchCollapsed : collapsed;

  const onDragStart = (event, componentId) => {
    event.dataTransfer.setData('application/orpheus-component', componentId);
    event.dataTransfer.effectAllowed = 'move';
  };

  const toggle = (path) => (searching ? setSearchCollapsed : setCollapsed)(
    (prev) => ({ ...prev, [path]: !prev[path] })
  );

  const renderItem = (c, deletable = false) => {
    const modes = familyOf(c) && Array.isArray(c.source_capabilities?.debug_inputs) ? debugInputs(c) : null;
    const emptyHint = graphKind === 'model' && modes?.length === 0;
    return <div
      key={c.id}
      className={`palette-item component-${componentTone(c, catalogById)} ${c.sub ? 'sub' : ''}`}
      draggable={!readOnly}
      onDragStart={(e) => onDragStart(e, c.id)}
      title={$t("组件名称（name）：{0}\n组件 ID：{1}\n归属：{2}{3}", [c.name || c.id, c.id,
        componentOriginLabel(componentTone(c, catalogById)), c.description ? `\n${$t("功能说明：{0}", [c.description])}` : ''])
        + (emptyHint ? '\n' + $t('当前无已声明调试输入') : '')}
    >
      <div className="palette-item-name">
        <span>{c.name || c.id.split('.').pop()}</span>
        {c.palette_level === 'advanced' && !c.project_local && !c.user_owned && (
          <small className="palette-level">{$t("高级")}</small>
        )}
        <span className="palette-item-actions">
          {onShowResources && (
            <button
              className="palette-item-info"
              title={$t("浏览组件资源（源码 / YAML / 说明）")}
              draggable={false}
              onMouseDown={(e) => e.stopPropagation()}
              onDragStart={(e) => e.stopPropagation()}
              onClick={(e) => {
                e.stopPropagation();
                onShowResources(c.id);
              }}
            >
              ‹/›
            </button>
          )}
          {deletable && !readOnly && (
            <span
              className="palette-item-del"
              title={$t("删除子组件（无实例引用时可用）")}
              onClick={(e) => {
                e.stopPropagation();
                onDeleteSub(c.id);
              }}
            >
              ×
            </span>
          )}
        </span>
      </div>
      <div className="palette-item-id">{c.id}</div>
      {modes && !emptyHint &&
        <small className="palette-source-debug" title={$t("组件可参与这些输入模式；能否调试当前工程以调试工作台检查为准。")}>
          {modes.length ? $t('调试输入：') + modes.join($t('、')) : $t('当前无已声明调试输入')}
        </small>}
      {c.source_capabilities?.generated_capture_replay === true &&
        <small className="palette-source-debug" title={$t("需接入生成宿主的平台适配；不等于编辑器支持硬件录制或单步。")}>
          {$t("生成宿主录制回放")}
        </small>}
      {!c.sub && c.user_owned && !c.project_local && (
        <div className="palette-manage">
          <button
            disabled={readOnly}
            title={$t("提升为公共库组件（之后不可直接删除）")}
            onClick={(e) => {
              e.stopPropagation();
              onPromoteComponent(c.id);
            }}
          >
            {$t("提升")}
          </button>
          <button
            disabled={readOnly}
            className="palette-del-btn"
            title={$t("删除自定义组件（移除源码目录，需确认）")}
            onClick={(e) => {
              e.stopPropagation();
              onDeleteComponent(c.id);
            }}
          >
            {$t("删除")}
          </button>
        </div>
      )}
    </div>;
  };

  const renderProjectSection = (name, path, entries) => entries.length > 0 && (
    <div className="palette-category" key={path}>
      <button
        type="button"
        className="palette-category-header section"
        aria-label={name}
        aria-expanded={!folded[path]}
        onClick={() => toggle(path)}
      >
        <span className="palette-caret">{folded[path] ? '▶' : '▼'}</span>
        {name}
        <span className="palette-count">{entries.length}</span>
      </button>
      {!folded[path] && entries.map(({ item, deletable }) => renderItem(item, deletable))}
    </div>
  );

  // 递归渲染分类树：顶层按 TOP_ORDER，更深层按中文名；叶内按 order/名字
  const renderNode = (node, path, depth) => {
    const sorter = depth === 0 ? topSort : (a, b) => a.localeCompare(b, 'zh');
    const kids = [...node.children.values()].sort((a, b) => sorter(a.name, b.name));
    const items = [...node.items].sort(leafSort);
    return (
      <React.Fragment key={path}>
        {kids.map((ch) => {
          const cp = path ? `${path}/${ch.name}` : ch.name;
          const count = countItems(ch);
          return (
            <div key={cp} className="palette-category">
              <button
                type="button"
                className={`palette-category-header${depth > 0 ? ' sub' : ''}`}
                aria-label={$t(ch.name)}
                aria-expanded={!folded[cp]}
                style={depth > 0 ? { marginLeft: depth * 10 } : undefined}
                onClick={() => toggle(cp)}
              >
                <span className="palette-caret">{folded[cp] ? '▶' : '▼'}</span>
                {$t(ch.name)}
                <span className="palette-count">{count}</span>
              </button>
              {!folded[cp] && renderNode(ch, cp, depth + 1)}
            </div>
          );
        })}
        {items.length > 0 && (
          <div style={depth > 0 ? { marginLeft: depth * 10 } : undefined}>
            {items.map((c) => renderItem(c))}
          </div>
        )}
      </React.Fragment>
    );
  };

  return (
    <div className="palette">
      <div className="palette-heading">
        {graphKind && <h3>{graphKind === 'environment' ? $t('环境组件与通用组件') : $t('算法与功能组件')}</h3>}
        {onCreateSource && <button disabled={readOnly} onClick={onCreateSource}>{$t("＋ 新建源码组件")}</button>}
      </div>
      <input
        className="palette-search"
        placeholder={$t("搜索组件（中/英文模糊）")}
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      <div className="palette-list" key={query}>
        {advancedCount > 0 && (
          <label className="palette-advanced">
            <input type="checkbox" checked={showAdvanced} onChange={(e) => setShowAdvanced(e.target.checked)} />
            {$t("显示高级组件（")}{advancedCount}{$t("）")}
            <small>{$t("搜索包含全部组件")}</small>
          </label>
        )}
        {searching && <div className="palette-category-header static">{$t("搜索结果（")}{resultCount}{$t("）")}</div>}
        {environmentItems.length > 0 && <div className="palette-category" key="@environment">
          <button type="button" className="palette-category-header section"
            aria-label={$t('环境与平台组件')} aria-expanded={!folded['@environment']}
            onClick={() => toggle('@environment')}>
            <span className="palette-caret">{folded['@environment'] ? '▶' : '▼'}</span>
            {$t('环境与平台组件')}<span className="palette-count">{environmentItems.length}</span>
          </button>
          {!folded['@environment'] && renderNode(environmentTree, '@environment', 0)}
        </div>}
        {renderProjectSection($t('模型实例'), '@model-subs', models)}
        {renderProjectSection($t('工程子组件'), '@project-subs', ordinarySubs)}
        {renderProjectSection($t('工程定制组件'), '@project-custom', custom)}
        {tree.children.size > 0 && renderNode(tree, '', 0)}
        {searching && resultCount === 0 && <p className="muted">{$t("无匹配组件")}</p>}
        {!searching && visibleComponents.length === 0 && projectSubs.length === 0 && <p className="muted">{$t("后端未连接或无组件")}</p>}
      </div>
    </div>
  );
}
