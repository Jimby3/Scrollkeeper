'use strict';
/* Persistent word blocklist — shared across stats and session pages */
const WordBlocklist = (() => {
  const KEY = 'sk_blocked_words';
  let _set;
  try { _set = new Set(JSON.parse(localStorage.getItem(KEY) || '[]')); }
  catch { _set = new Set(); }
  const _save = () => { try { localStorage.setItem(KEY, JSON.stringify([..._set])); } catch {} };
  return {
    has:     w => _set.has(w),
    block:   w => { _set.add(w); _save(); },
    unblock: w => { _set.delete(w); _save(); },
    clear:   ()  => { _set.clear(); _save(); },
    list:    ()  => [..._set].sort(),
  };
})();
