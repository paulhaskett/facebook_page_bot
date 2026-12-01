/**
 * Security tests for trend-source link rendering in the dashboard.
 * Extract the served HTML helpers so URL normalization and attribute escaping
 * are tested without a browser or third-party dependencies.
 */

const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const test = require('node:test');

const html = fs.readFileSync(new URL('./static/index.html', `file://${__dirname}/`), 'utf8');

function extractFunction(name) {
  const start = html.indexOf(`function ${name}(`);
  assert.notEqual(start, -1, `missing ${name} helper`);
  const end = html.indexOf('\n}', start);
  assert.notEqual(end, -1, `unterminated ${name} helper`);
  return html.slice(start, end + 2);
}

const helperSource = [
  extractFunction('escapeHtmlAttribute'),
  extractFunction('normalizeHttpsUrl'),
  `globalThis.reviewLinkHelpers = {escapeHtmlAttribute, normalizeHttpsUrl};`
].join('\n');
const sandbox = {URL};
vm.runInNewContext(helperSource, sandbox, {timeout: 1000});
const {escapeHtmlAttribute, normalizeHttpsUrl} = sandbox.reviewLinkHelpers;

test('rejects non-HTTPS source links', () => {
  assert.equal(normalizeHttpsUrl('javascript:alert(1)'), '');
  assert.equal(normalizeHttpsUrl('http://example.com/story'), '');
  assert.equal(normalizeHttpsUrl('not a URL'), '');
});

test('canonicalizes quotes in HTTPS URLs before HTML insertion', () => {
  const raw = 'https://example.com/" onmouseover="alert(1)';
  const normalized = normalizeHttpsUrl(raw);
  assert.match(normalized, /^https:\/\/example\.com\//);
  assert.equal(normalized.includes('"'), false);
  assert.equal(normalized.includes('<'), false);
});

test('escapes HTML attribute delimiters and renderer uses the attribute helper', () => {
  const escaped = escapeHtmlAttribute('" onmouseover="alert(1)&<tag>\'');
  assert.equal(escaped.includes('"'), false);
  assert.equal(escaped.includes("'"), false);
  assert.equal(escaped.includes('<'), false);
  assert.match(escaped, /&quot;/);
  assert.match(escaped, /&#39;/);
  assert.match(html, /href="\$\{escapeHtmlAttribute\(url\)\}"/);
});
