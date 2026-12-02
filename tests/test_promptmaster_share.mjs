import assert from 'node:assert/strict';
import test from 'node:test';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const PromptShare = require('../public/promptmaster_share.js');

test('parsePromptView accepts known modes, drops junk', () => {
  assert.deepEqual(PromptShare.parsePromptView('?mode=diff'), { mode: 'diff' });
  assert.deepEqual(PromptShare.parsePromptView('?mode=history'), { mode: 'history' });
  assert.equal(PromptShare.parsePromptView('?mode=turbo'), null);
  assert.equal(PromptShare.parsePromptView('?mode='), null);
  assert.equal(PromptShare.parsePromptView(''), null);
  assert.equal(PromptShare.parsePromptView('?foo=1'), null);
});

test('buildPromptQuery emits minimal URLs (default omitted)', () => {
  assert.equal(PromptShare.buildPromptQuery('diff'), '?mode=diff');
  assert.equal(PromptShare.buildPromptQuery('optimize'), '');
  assert.equal(PromptShare.buildPromptQuery('nope'), '');
  assert.equal(PromptShare.buildPromptQuery(undefined), '');
});

test('build/parse round-trip', () => {
  assert.deepEqual(PromptShare.parsePromptView(PromptShare.buildPromptQuery('history')), { mode: 'history' });
  assert.equal(PromptShare.parsePromptView(PromptShare.buildPromptQuery('optimize')), null);
});

test('MODES matches the three studio modes', () => {
  assert.deepEqual(PromptShare.MODES, ['optimize', 'diff', 'history']);
});
