const fs = require('fs');
const path = require('path');
const parser = require('@babel/parser');

const sourceRoot = path.resolve(__dirname, '..');
const english = require('./locales/en-US.json');

function collectSourceFiles(directory, output = []) {
  for (const entry of fs.readdirSync(directory)) {
    const full = path.join(directory, entry);
    const stat = fs.statSync(full);
    if (stat.isDirectory()) {
      if (entry === 'i18n') continue;
      collectSourceFiles(full, output);
    } else if (entry.endsWith('.js') && !entry.includes('.test.')) {
      output.push(full);
    }
  }
  return output;
}

function stringValue(node) {
  if (!node) return null;
  if (node.type === 'StringLiteral') return node.value;
  if (node.type === 'TemplateLiteral' && node.expressions.length === 0) {
    return node.quasis[0].value.cooked;
  }
  return null;
}

function collectLiteralKeys() {
  const keys = new Set();
  for (const file of collectSourceFiles(sourceRoot)) {
    const code = fs.readFileSync(file, 'utf8');
    const ast = parser.parse(code, { sourceType: 'module', plugins: ['jsx'] });
    const visit = (node) => {
      if (!node || typeof node !== 'object') return;
      if (Array.isArray(node)) { node.forEach(visit); return; }
      if (node.type === 'CallExpression' && node.callee?.type === 'Identifier' && node.callee.name === '$t') {
        const value = stringValue(node.arguments[0]);
        if (value !== null) keys.add(value);
      }
      for (const key of Object.keys(node)) {
        if (['loc', 'start', 'end', 'extra'].includes(key)) continue;
        const child = node[key];
        if (child && typeof child === 'object') visit(child);
      }
    };
    visit(ast.program);
  }
  return [...keys];
}

function placeholders(text) {
  return [...new Set([...text.matchAll(/\{(\w+)\}/g)].map((match) => match[1]))].sort();
}

const messages = english.messages || {};

test('源码中所有 $t 字面量文案在英文资源中都有译文', () => {
  const keys = collectLiteralKeys();
  expect(keys.length).toBeGreaterThan(1000);
  const missing = keys.filter((key) => !Object.prototype.hasOwnProperty.call(messages, key));
  expect(missing).toEqual([]);
});

test('英文资源占位符与源文一致且不残留中文', () => {
  const han = /[\u4e00-\u9fff]/;
  const badPlaceholders = [];
  const chineseValues = [];
  for (const [key, value] of Object.entries(messages)) {
    if (typeof value !== 'string') continue;
    if (placeholders(key).join('|') !== placeholders(value).join('|')) {
      badPlaceholders.push({ key, value });
    }
    if (han.test(value)) chineseValues.push(key);
  }
  expect(badPlaceholders).toEqual([]);
  expect(chineseValues).toEqual([]);
});