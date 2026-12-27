const test = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {resolve} = require('node:path');
const {runInNewContext} = require('node:vm');

test('owner fleet combines words and status, clears filters and focuses search', () => {
  const elements = new Map();
  const get = id => {
    if (!elements.has(id)) elements.set(id, {
      value: '', hidden: false, events: {}, focus() { this.focused = true; },
      addEventListener(key, fn) { this.events[key] = fn; }
    });
    return elements.get(id);
  };
  const rows = [{dataset:{fleetName:'City scooter Honda',fleetStatus:'available'}},
                {dataset:{fleetName:'City car Honda',fleetStatus:'maintenance'}}];
  const tab = {dataset:{ownerNav:'overview'},setAttribute(){},removeAttribute(){}};
  const location = {hash:''};
  runInNewContext(readFileSync(resolve(__dirname,'../static/js/shop-owner.js'),'utf8'), {
    window:{location,addEventListener(){}}, location,
    document:{getElementById:get,querySelectorAll:s=>s==='[data-owner-nav]'?[tab]:rows,querySelector:()=>null}
  });
  const search = get('fleet-search'), status = get('fleet-status');
  search.value = 'HONDA city'; search.events.input();
  status.value = 'maintenance'; status.events.change();
  assert.equal(get('fleet-count').textContent,'1 of 2 vehicles shown');
  assert.equal(rows[0].hidden,true);
  search.value = 'scooter'; search.events.input();
  assert.equal(get('fleet-empty').hidden,false);
  get('fleet-reset').events.click();
  assert.equal(search.focused,true);
  assert.equal(get('fleet-count').textContent,'2 of 2 vehicles shown');
  assert.equal(get('fleet-empty').hidden,true);
});
