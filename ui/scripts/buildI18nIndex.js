/**
 * 扫描 ui/src/i18n/locales/*.json 并生成 ui/src/i18n/localeIndex.js。
 * 新增语言只需要增加一个自描述 JSON 资源文件；npm start / build / test 前会自动刷新索引。
 */
const fs = require('fs');
const path = require('path');

const root = path.resolve(__dirname, '..');
const localesDir = path.join(root, 'src', 'i18n', 'locales');
const target = path.join(root, 'src', 'i18n', 'localeIndex.js');

function fail(message) {
  console.error(`[i18n] ${message}`);
  process.exit(1);
}

function main() {
  if (!fs.existsSync(localesDir)) fail(`缺少语言资源目录：${localesDir}`);
  const files = fs.readdirSync(localesDir)
    .filter((name) => name.toLowerCase().endsWith('.json'))
    .sort((a, b) => a.localeCompare(b));
  const entries = [];
  for (const file of files) {
    const full = path.join(localesDir, file);
    let resource;
    try {
      resource = JSON.parse(fs.readFileSync(full, 'utf8'));
    } catch (error) {
      fail(`${file} 不是合法 JSON：${error.message}`);
    }
    if (!resource || typeof resource !== 'object' || Array.isArray(resource)) {
      fail(`${file} 必须是 JSON 对象`);
    }
    const code = path.basename(file, path.extname(file));
    if (resource.label !== undefined && (typeof resource.label !== 'string' || !resource.label.trim())) {
      fail(`${file} 的 label 必须是非空字符串`);
    }
    if (resource.messages !== undefined
      && (typeof resource.messages !== 'object' || resource.messages === null || Array.isArray(resource.messages))) {
      fail(`${file} 的 messages 必须是「原文 → 译文」对象`);
    }
    if (resource.messages) {
      for (const [key, value] of Object.entries(resource.messages)) {
        if (typeof value !== 'string') fail(`${file} 的译文 ${JSON.stringify(key)} 必须是字符串`);
      }
    }
    entries.push([code, `./locales/${file}`]);
  }
  if (!entries.some(([code]) => code.toLowerCase() === 'zh-cn')) {
    fail('缺少默认语言资源 zh-CN.json');
  }
  const lines = [
    '// 此文件由 scripts/buildI18nIndex.js 自动生成；请勿手工编辑。',
    '// 新增语言：在 locales/ 目录放入 <语言代码>.json 后运行 npm start / npm run build / npm test。',
    'export default {',
    ...entries.map(([code, relative]) => `  ${JSON.stringify(code)}: require(${JSON.stringify(relative)}),`),
    '};',
    '',
  ];
  const content = lines.join('\n');
  let previous = '';
  try { previous = fs.readFileSync(target, 'utf8'); } catch (error) { /* 首次生成 */ }
  if (previous !== content) fs.writeFileSync(target, content, 'utf8');
  console.log(`[i18n] 已载入 ${entries.length} 种语言：${entries.map(([code]) => code).join(', ')}`);
}

main();