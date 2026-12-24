/**
 * 轻量界面国际化框架。
 *
 * 设计约定：
 * - 源代码里保留中文原文作为消息键：翻译调用写成 t('中文原文') / t('共 {0} 项', [n])，
 *   中文资源文件不需要重复维护一份映射，缺省语言下 t() 原样返回中文，行为与改动前一致。
 * - 每种语言是 locales/ 目录下的一个自描述 JSON 资源文件（文件名即语言代码，例如 en-US.json），
 *   文件内的 label 是语言菜单显示名，messages 是「中文原文 → 译文」映射。
 * - 新增语言只需在 locales/ 目录增加一个 JSON 文件；localeIndex.js 由 scripts/buildI18nIndex.js
 *   在 npm start / build / test 前自动扫描生成，不需要修改任何代码。
 * - 当前语言持久化到 localStorage；默认语言固定为 zh-CN（不跟随浏览器），保证既有中文界面和测试稳定。
 */
import { useCallback, useSyncExternalStore } from 'react';
import localeResources from './localeIndex';

export const DEFAULT_LOCALE = 'zh-CN';
const STORAGE_KEY = 'orpheus.locale';

function readStorage() {
  try {
    return typeof localStorage !== 'undefined' ? localStorage.getItem(STORAGE_KEY) : null;
  } catch (error) {
    return null;
  }
}

function writeStorage(code) {
  try {
    if (typeof localStorage !== 'undefined') localStorage.setItem(STORAGE_KEY, code);
  } catch (error) {
    // 隐私模式等环境禁用存储时只影响记忆，不阻断界面。
  }
}

function normalizeResources(rawResources) {
  const resources = {};
  for (const [fileCode, raw] of Object.entries(rawResources || {})) {
    if (!raw || typeof raw !== 'object') continue;
    const code = String(raw.code || fileCode).trim();
    if (!code) continue;
    const extra = {};
    for (const [key, value] of Object.entries(raw)) {
      if (!['code', 'label', 'htmlLang', 'order', 'messages'].includes(key)) extra[key] = value;
    }
    resources[code] = {
      ...extra,
      code,
      label: typeof raw.label === 'string' && raw.label ? raw.label : code,
      htmlLang: raw.htmlLang || raw.lang || code,
      order: Number.isFinite(raw.order) ? raw.order : 1000,
      messages: raw.messages && typeof raw.messages === 'object' ? raw.messages : {},
    };
  }
  if (!resources[DEFAULT_LOCALE]) {
    resources[DEFAULT_LOCALE] = {
      code: DEFAULT_LOCALE, label: '简体中文', htmlLang: 'zh-CN', order: 0, messages: {},
    };
  }
  return resources;
}

const resources = normalizeResources(localeResources);

/** 解析请求的语言代码：精确匹配（忽略大小写）→ 基础语言匹配 → 默认语言。 */
export function resolveLocale(requested) {
  const wanted = String(requested || '').trim().replace(/_/g, '-').toLowerCase();
  if (!wanted) return DEFAULT_LOCALE;
  const codes = Object.keys(resources);
  const exact = codes.find((code) => code.toLowerCase() === wanted);
  if (exact) return exact;
  const base = wanted.split('-')[0];
  const baseMatch = codes.find((code) => code.toLowerCase() === base)
    || codes.find((code) => code.toLowerCase().split('-')[0] === base);
  return baseMatch || DEFAULT_LOCALE;
}

function hasLocale(requested) {
  const wanted = String(requested || '').trim().replace(/_/g, '-').toLowerCase();
  return Object.keys(resources).some((code) => code.toLowerCase() === wanted
    || code.toLowerCase().split('-')[0] === wanted.split('-')[0] && !wanted.includes('-'));
}

function initialLocale() {
  const saved = readStorage();
  if (!saved) return DEFAULT_LOCALE;
  return hasLocale(saved) ? resolveLocale(saved) : DEFAULT_LOCALE;
}

let currentLocale = initialLocale();
const listeners = new Set();

function applyDocumentLanguage() {
  try {
    if (typeof document !== 'undefined' && document.documentElement) {
      document.documentElement.lang = resources[currentLocale]?.htmlLang || currentLocale;
    }
  } catch (error) {
    // 非浏览器环境（单元测试/SSR）忽略文档语言同步。
  }
}
applyDocumentLanguage();

export function getLocale() {
  return currentLocale;
}

export function setLocale(requested) {
  const next = resolveLocale(requested);
  if (next === currentLocale) return currentLocale;
  currentLocale = next;
  writeStorage(next);
  applyDocumentLanguage();
  for (const listener of [...listeners]) listener();
  return currentLocale;
}

export function getLocales() {
  return Object.values(resources)
    .sort((a, b) => (a.order - b.order) || a.label.localeCompare(b.label))
    .map(({ code, label }) => ({ code, label }));
}

export function subscribe(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function interpolate(template, params) {
  if (params == null || typeof template !== 'string') return template;
  if (Array.isArray(params)) {
    return template.replace(/\{(\d+)\}/g, (match, index) => {
      const value = params[Number(index)];
      return value === undefined || value === null ? match : String(value);
    });
  }
  if (typeof params === 'object') {
    return template.replace(/\{(\w+)\}/g, (match, key) => {
      const value = params[key];
      return value === undefined || value === null ? match : String(value);
    });
  }
  return template.replace(/\{0\}/g, String(params));
}

/** 指定语言翻译（不改当前语言），供 API 请求、后端消息等非组件场景复用。 */
export function translateFor(locale, source, params) {
  if (typeof source !== 'string') return source;
  const resource = resources[resolveLocale(locale)] || resources[DEFAULT_LOCALE];
  const messages = resource.messages;
  const translated = Object.prototype.hasOwnProperty.call(messages, source) ? messages[source] : source;
  return interpolate(translated, params);
}

/** 按当前界面语言翻译；未命中译文时原样返回源文（默认语言即中文原文）。 */
export function t(source, params) {
  return translateFor(currentLocale, source, params);
}

/** 当前语言是否提供了该源文（排查漏译用）。 */
export function hasTranslation(source, locale = currentLocale) {
  const resource = resources[resolveLocale(locale)] || resources[DEFAULT_LOCALE];
  return Object.prototype.hasOwnProperty.call(resource.messages, source);
}

export function translationsFor(locale) {
  return (resources[resolveLocale(locale)] || resources[DEFAULT_LOCALE]).messages;
}

/** React hook：返回当前语言与绑定语言的翻译函数；语言切换时自动重渲染。 */
export function useI18n() {
  const locale = useSyncExternalStore(subscribe, getLocale, getLocale);
  const translate = useCallback((source, params) => translateFor(locale, source, params), [locale]);
  return { locale, t: translate, setLocale, locales: getLocales() };
}

/** 只需要在语言切换时触发重渲染的轻量 hook。 */
export function useLocale() {
  return useSyncExternalStore(subscribe, getLocale, getLocale);
}

export default t;