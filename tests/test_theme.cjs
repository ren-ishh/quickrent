const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const test = require('node:test');
const vm = require('node:vm');

const source = readFileSync('static/js/theme.js', 'utf8');

function boot(value, storageBlocked = false) {
  const classes = new Set(['dark']);
  const writes = [];
  const classList = {
    contains: name => classes.has(name),
    toggle(name, on) { return on ? classes.add(name) : classes.delete(name); }
  };
  const context = {
    document: { documentElement: { classList }, getElementById: () => null, addEventListener() {} },
    localStorage: {
      getItem() { if (storageBlocked) throw Error('blocked'); return value; },
      setItem(k, v) { if (storageBlocked) throw Error('blocked'); writes.push([k, v]); }
    }
  };
  vm.createContext(context);
  vm.runInContext(source, context);
  return { context, classes, writes };
}

test('fresh, invalid and blocked storage use dark without saving a preference', () => {
  for (const state of [boot(null), boot('system'), boot(null, true)]) {
    assert.deepEqual([...state.classes], ['dark']);
    assert.deepEqual(state.writes, []);
  }
});
test('explicit light and dark preferences survive page load', () => {
  for (const mode of ['light', 'dark']) {
    assert.deepEqual([...boot(mode).classes], [mode]);
  }
});
test('the theme can still be switched and the user choice persists', () => {
  const { context, classes, writes } = boot();
  context.toggleTheme();
  assert.deepEqual([...classes], ['light']);
  assert.deepEqual(writes, [['qr-theme', 'light']]);
  context.toggleTheme();
  assert.deepEqual([...classes], ['dark']);
});
