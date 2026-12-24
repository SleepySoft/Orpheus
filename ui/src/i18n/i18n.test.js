import { act } from 'react';
import {
  DEFAULT_LOCALE, getLocale, getLocales, hasTranslation, resolveLocale, setLocale, t, translateFor,
} from './index';

afterEach(() => {
  act(() => { setLocale(DEFAULT_LOCALE); });
  localStorage.clear();
});

test('默认中文下 t 原样返回源文并支持占位符插值', () => {
  expect(getLocale()).toBe('zh-CN');
  expect(t('保存')).toBe('保存');
  expect(t('组件 ID：{0}', ['gain'])).toBe('组件 ID：gain');
  expect(t('组件 ID：{0}', { 0: 'gain' })).toBe('组件 ID：gain');
});

test('英文资源覆盖界面文案，未知键回退源文', () => {
  expect(setLocale('en-US')).toBe('en-US');
  expect(getLocale()).toBe('en-US');
  expect(t('保存')).toBe('Save');
  expect(t('组件 ID：{0}', ['gain'])).toBe('Component ID: gain');
  expect(t('未翻译的源文')).toBe('未翻译的源文');
  expect(hasTranslation('保存', 'en-US')).toBe(true);
  expect(hasTranslation('未翻译的源文', 'en-US')).toBe(false);
});

test('语言代码按 BCP 47 回退并列出全部自描述语言', () => {
  expect(resolveLocale('en-GB')).toBe('en-US');
  expect(resolveLocale('en_us')).toBe('en-US');
  expect(resolveLocale('zh-CN')).toBe('zh-CN');
  expect(resolveLocale('unknown')).toBe('zh-CN');
  expect(getLocales().map((item) => item.code)).toEqual(expect.arrayContaining(['zh-CN', 'en-US']));
  expect(getLocales().every((item) => item.label)).toBe(true);
  expect(translateFor('en-US', '保存')).toBe('Save');
  expect(document.documentElement.lang).toBe('zh-CN');
  setLocale('en-US');
  expect(document.documentElement.lang).toBe('en');
});

test('语言选择持久化到 localStorage', () => {
  setLocale('en-US');
  expect(localStorage.getItem('orpheus.locale')).toBe('en-US');
});