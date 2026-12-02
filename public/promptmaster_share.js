/**
 * PromptMaster shareable view links (pure, no DOM).
 *
 * Encodes the studio mode into a shareable query string (?mode=) and
 * parses it back with a strict allowlist. Prefill only — pure client-side
 * view state, never touches history or storage beyond the normal render.
 *
 * UMD: works as window.PromptShare in the browser and as a CommonJS module
 * under node for unit tests.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.PromptShare = factory();
  }
}(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  var MODES = ['optimize', 'diff', 'history'];

  function parsePromptView(search) {
    var p;
    try {
      p = new URLSearchParams(search || '');
    } catch (e) {
      return null;
    }
    if (!p.has('mode')) return null;
    var m = p.get('mode');
    return MODES.indexOf(m) >= 0 ? { mode: m } : null;
  }

  function buildPromptQuery(mode) {
    if (MODES.indexOf(mode) <= 0) return '';
    return '?mode=' + mode;
  }

  return {
    MODES: MODES,
    parsePromptView: parsePromptView,
    buildPromptQuery: buildPromptQuery
  };
}));
