const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawnSync } = require('child_process');

const scriptPath = path.resolve(__dirname, '../../scripts/buildI18nIndex.js');

test('新增一个语言 JSON 后脚本自动生成语言索引，无需改动界面代码', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'orpheus-i18n-'));
  try {
    const scripts = path.join(root, 'scripts');
    const locales = path.join(root, 'src', 'i18n', 'locales');
    fs.mkdirSync(scripts, { recursive: true });
    fs.mkdirSync(locales, { recursive: true });
    fs.copyFileSync(scriptPath, path.join(scripts, 'buildI18nIndex.js'));
    fs.writeFileSync(path.join(locales, 'zh-CN.json'), JSON.stringify({
      label: '简体中文', htmlLang: 'zh-CN', order: 0, messages: {},
    }), 'utf8');
    fs.writeFileSync(path.join(locales, 'ja-JP.json'), JSON.stringify({
      label: '日本語', htmlLang: 'ja', order: 2, messages: { 保存: '保存する' },
    }), 'utf8');
    const result = spawnSync(process.execPath, [path.join(scripts, 'buildI18nIndex.js')], { encoding: 'utf8' });
    expect(result.status).toBe(0);
    const index = fs.readFileSync(path.join(root, 'src', 'i18n', 'localeIndex.js'), 'utf8');
    expect(index).toContain('"ja-JP": require("./locales/ja-JP.json")');
    expect(index).toContain('"zh-CN": require("./locales/zh-CN.json")');
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test('语言资源非法或缺少默认语言时索引脚本明确报错', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'orpheus-i18n-'));
  try {
    const scripts = path.join(root, 'scripts');
    const locales = path.join(root, 'src', 'i18n', 'locales');
    fs.mkdirSync(scripts, { recursive: true });
    fs.mkdirSync(locales, { recursive: true });
    fs.copyFileSync(scriptPath, path.join(scripts, 'buildI18nIndex.js'));
    fs.writeFileSync(path.join(locales, 'en-US.json'), JSON.stringify({ label: 'English', messages: {} }), 'utf8');
    const missingDefault = spawnSync(process.execPath, [path.join(scripts, 'buildI18nIndex.js')], { encoding: 'utf8' });
    expect(missingDefault.status).toBe(1);
    expect(missingDefault.stderr).toContain('zh-CN.json');
    fs.writeFileSync(path.join(locales, 'zh-CN.json'), JSON.stringify({ label: '简体中文', messages: {} }), 'utf8');
    fs.writeFileSync(path.join(locales, 'bad.json'), '{ not json', 'utf8');
    const badJson = spawnSync(process.execPath, [path.join(scripts, 'buildI18nIndex.js')], { encoding: 'utf8' });
    expect(badJson.status).toBe(1);
    expect(badJson.stderr).toContain('bad.json');
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});