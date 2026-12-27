(() => {
  'use strict';
  const tray = document.querySelector('[data-comparison-tray]');
  if (!tray) return;
  const buttons = Array.from(document.querySelectorAll('[data-compare-vehicle]'));
  const storageKey = 'quickrent.compare.v1';
  const validId = id => typeof id === 'string' && /^[a-zA-Z0-9-]{1,80}$/.test(id);
  const validName = name => typeof name === 'string' && name.trim() ? name.slice(0,120) : 'Vehicle';
  let selected = new Map(), storageOk = true;
  try {
    const existing = JSON.parse(localStorage.getItem(storageKey) || '[]');
    if (Array.isArray(existing)) for (const item of existing) {
      if (selected.size >= 3) break;
      if (Array.isArray(item) && validId(item[0])) selected.set(item[0],validName(item[1]));
    }
  } catch (_) { storageOk = false; }
  const count = tray.querySelector('[data-comparison-count]');
  const intro = tray.querySelector('[data-comparison-intro]');
  const items = tray.querySelector('[data-comparison-items]');
  const link = tray.querySelector('[data-comparison-link]');
  const floating = document.querySelector('[data-comparison-float]');
  const clear = tray.querySelector('[data-comparison-clear]');
  const status = tray.querySelector('[data-comparison-status]');
  function save() {
    try { localStorage.setItem(storageKey, JSON.stringify(Array.from(selected))); }
    catch (_) { storageOk = false; }
  }
  function render() {
    count.textContent = selected.size + ' of 3 selected';
    intro.textContent = storageOk ? 'Compare current rental rates, with no account needed.' : 'Storage unavailable. Selections last only on this page.';
    items.replaceChildren();
    for (const [id,name] of selected) {
      const remove = document.createElement('button');
      remove.type='button'; remove.className='market-button market-button-small market-secondary';
      remove.textContent=name+' ×'; remove.setAttribute('aria-label','Remove '+name+' from comparison');
      remove.addEventListener('click',()=>{selected.delete(id); save(); render(); if(!items.children.length) tray.querySelector('a:not([hidden])')?.focus();});
      items.append(remove);
    }
    const query = new URLSearchParams();
    for (const id of selected.keys()) query.append('vehicle', id);
    link.href = '/compare?' + query;
    link.hidden = selected.size < 2;
    if (floating) { floating.href=link.href; floating.hidden=link.hidden; floating.textContent='Compare ('+selected.size+') →'; }
    clear.hidden = !selected.size;
    buttons.forEach(button => {
      const active=selected.has(button.dataset.compareVehicle);
      button.hidden=!validId(button.dataset.compareVehicle);
      button.textContent=active?'Selected':'Compare';
      button.setAttribute('aria-pressed',String(active));
      button.setAttribute('aria-label','Compare '+validName(button.dataset.compareName));
    });
  }
  for (const button of buttons) button.addEventListener('click',()=>{
    const id=button.dataset.compareVehicle;
    if(!validId(id)) return;
    if(selected.has(id)) selected.delete(id);
    else if(selected.size>=3) {status.textContent='You can compare three vehicles. Remove one before adding another.';return;}
    else selected.set(id,validName(button.dataset.compareName));
    save(); render(); status.textContent=selected.size>=2?'Ready to compare your selected vehicles.':selected.size+' vehicle selected.';
  });
  clear.addEventListener('click',()=>{selected.clear();save();render();status.textContent='Comparison cleared.';});
  render();tray.hidden=false;
})();
