import axios from 'axios';
import * as api from '../api';
import { DEFAULT_LOCALE, setLocale } from './index';

jest.mock('axios', () => ({
  create: jest.fn(() => ({
    defaults: { baseURL: '/api' },
    interceptors: { request: { use: jest.fn() }, response: { use: jest.fn() } },
    get: jest.fn().mockResolvedValue({ data: {} }),
    post: jest.fn().mockResolvedValue({ data: {} }),
    put: jest.fn().mockResolvedValue({ data: {} }),
    patch: jest.fn().mockResolvedValue({ data: {} }),
    delete: jest.fn().mockResolvedValue({ data: {} }),
  })),
}));

const client = axios.create.mock.results[0].value;

beforeEach(() => {
  client.get.mockResolvedValue({ data: {} });
});

afterEach(() => {
  setLocale(DEFAULT_LOCALE);
  localStorage.clear();
});

test('默认中文下组件目录和文档请求保持原有参数不变', async () => {
  setLocale(DEFAULT_LOCALE);
  await api.listComponents();
  expect(client.get).toHaveBeenLastCalledWith('/components', undefined);
  await api.listComponents({ signal: 'sig' });
  expect(client.get).toHaveBeenLastCalledWith('/components', { signal: 'sig' });
  await api.listProjectComponents('demo', { params: { view: 'main' } });
  expect(client.get).toHaveBeenLastCalledWith('/projects/demo/components', { params: { view: 'main' } });
  await api.getComponentReadme('orpheus.builtin.gain');
  expect(client.get).toHaveBeenLastCalledWith('/components/orpheus.builtin.gain/readme', { responseType: 'text' });
  await api.getComponentResources('orpheus.builtin.gain');
  expect(client.get).toHaveBeenLastCalledWith('/components/orpheus.builtin.gain/resources', { params: {} });
});

test('非默认语言自动为组件目录、资源和文档请求附加 lang', async () => {
  setLocale('en-US');
  const signal = new AbortController().signal;
  await api.listComponents({ signal });
  expect(client.get).toHaveBeenLastCalledWith('/components', { signal, params: { lang: 'en-US' } });
  await api.listProjectComponents('demo', { params: { view: 'main' } });
  expect(client.get).toHaveBeenLastCalledWith('/projects/demo/components', {
    params: { view: 'main', lang: 'en-US' },
  });
  await api.getComponentReadme('orpheus.builtin.gain');
  expect(client.get).toHaveBeenLastCalledWith('/components/orpheus.builtin.gain/readme', {
    responseType: 'text', params: { lang: 'en-US' },
  });
  await api.getComponentReadme('orpheus.builtin.gain', 'team/demo');
  expect(client.get).toHaveBeenLastCalledWith('/projects/team%3Ademo/components/orpheus.builtin.gain/readme', {
    responseType: 'text', params: { lang: 'en-US' },
  });
  await api.getComponentResources('orpheus.builtin.gain', null, 'README.en.md');
  expect(client.get).toHaveBeenLastCalledWith('/components/orpheus.builtin.gain/resources', {
    params: { file: 'README.en.md', lang: 'en-US' },
  });
  await api.getComponentResources('orpheus.builtin.gain', 'demo');
  expect(client.get).toHaveBeenLastCalledWith('/projects/demo/components/orpheus.builtin.gain/resources', {
    params: { lang: 'en-US' },
  });
});