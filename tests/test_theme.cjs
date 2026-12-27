const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const script = fs.readFileSync(require.resolve('../static/js/theme.js'), 'utf8');

function setup(saved, blocked=false) {
  const classes = new Set();
  const classList = {
    contains: key => classes.has(key),
    toggle: (key, enabled) => enabled ? classes.add(key) : classes.delete(key),
  };
  const events = {};
  const context = vm.createContext({
    document: {documentElement:{classList}, getElementById:()=>null, querySelectorAll:()=>[]},
    window:{addEventListener:(event,handler)=>events[event]=handler},
    localStorage:{
      getItem(){if(blocked)throw new Error('Blocked');return saved;},
      setItem(key,value){if(blocked)throw new Error('Blocked');saved=value;},
    },
  });
  vm.runInContext(script,context);
  return {classes, events, context, saved:()=>saved};
}
test('brand-new and invalid theme preferences start dark; existing light preference is preserved',()=>{
  for(const saved of [null,'unknown','dark']) {
    assert.deepEqual([...setup(saved).classes],['dark']);
  }
  assert.deepEqual([...setup('light').classes],['light']);
});
test('explicit toggle is saved and reloaded without changing the default',()=>{
  const state=setup(null);
  state.context.toggleTheme();
  assert.equal(state.saved(),'light');
  assert.deepEqual([...setup(state.saved()).classes],['light']);
  state.events.DOMContentLoaded();
  assert.deepEqual([...state.classes],['light']);
});
test('blocked storage never prevents the page or current theme toggle from working',()=>{
  const state=setup(null,true);
  assert.deepEqual([...state.classes],['dark']);
  state.context.toggleTheme();
  state.events.DOMContentLoaded();
  assert.deepEqual([...state.classes],['light']);
});
