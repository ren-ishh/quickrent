(() => {
  'use strict';
  const key = 'quickrent.shortlist.v1';
  const limit = 50;
  const actions = [...document.querySelectorAll('[data-shortlist-actions]')];
  const panels = [...document.querySelectorAll('[data-shortlist-panel]')];
  if (!actions.length && !panels.length) return;

  // Only accept public vehicle IDs and storefront slugs; discard URL state.
  function publicPath(value, vehiclesOnly = false) {
    if (typeof value !== 'string') return null;
    try {
      const url = new URL(value, window.location.origin);
      if (url.origin !== window.location.origin || url.username || url.password) return null;
      if (/^\/vehicle\/[a-zA-Z0-9_-]{1,128}$/.test(url.pathname)) return url.pathname;
      if (!vehiclesOnly && /^\/shops\/[a-zA-Z0-9_-]{1,128}$/.test(url.pathname)) return url.pathname;
    } catch { /* Ignore malformed input. */ }
    return null;
  }

  let storage = true;
  let saved = new Map();
  function read(value) {
    const entries = new Map();
    try {
      const rows = JSON.parse(value || '[]');
      if (!Array.isArray(rows)) return entries;
      for (const row of rows.slice(0, limit)) {
        const path = publicPath(row?.path, true);
        if (path && typeof row.name === 'string') entries.set(path, row.name.slice(0, 120));
      }
    } catch { /* Ignore corrupt local data. */ }
    return entries;
  }
  try { saved = read(window.localStorage.getItem(key)); }
  catch { storage = false; }

  function persist() {
    if (!storage) return;
    try { window.localStorage.setItem(key, JSON.stringify([...saved].map(([path, name]) => ({ path, name })))); }
    catch { storage = false; }
  }
  function status(container, message) {
    const node = container.querySelector('[data-shortlist-status]');
    if (node) node.textContent = message;
  }
  function render(focusIndex) {
    for (const action of actions) {
      const button = action.querySelector('[data-save-vehicle]');
      if (!button) continue;
      const path = publicPath(button.dataset.saveVehicle, true);
      const name = button.dataset.vehicleName || 'vehicle';
      const active = saved.has(path);
      button.textContent = active ? 'Saved' : 'Save';
      button.setAttribute('aria-label', 'Save ' + name);
      button.setAttribute('aria-pressed', String(active));
    }
    for (const panel of panels) {
      const list = panel.querySelector('[data-shortlist-list]');
      panel.querySelector('[data-shortlist-count]').textContent = String(saved.size);
      panel.querySelector('[data-shortlist-empty]').hidden = saved.size !== 0;
      panel.querySelector('[data-shortlist-intro]').textContent = storage
        ? 'Saved in this browser, not synced to an account.'
        : 'Browser storage is unavailable. Saves last only while this page is open.';
      list.replaceChildren();
      for (const [path, name] of saved) {
        const item = document.createElement('li');
        const link = document.createElement('a');
        link.href = path;
        link.textContent = name;
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.className = 'market-button market-button-small market-secondary';
        remove.textContent = 'Remove';
        remove.setAttribute('aria-label', 'Remove ' + name + ' from saved vehicles');
        remove.addEventListener('click', () => {
          const index = [...list.children].indexOf(item);
          saved.delete(path);
          persist();
          render({panel, index});
          status(panel, 'Removed ' + name + ' from saved vehicles.');
        });
        item.append(link, document.createTextNode(' '), remove);
        list.append(item);
      }
      if (focusIndex?.panel === panel) {
        const next = list.children[Math.min(focusIndex.index, list.children.length - 1)];
        (next?.querySelector('button') || panel.querySelector('summary')).focus();
      }
    }
  }
  async function share(button, container) {
    const path = publicPath(button.dataset.shareUrl);
    if (!path) return;
    const url = new URL(path, window.location.origin).href;
    const manual = container.querySelector('[data-manual-share]');
    manual.hidden = true;
    if (typeof navigator.share === 'function') {
      try { await navigator.share({ title: (button.dataset.shareTitle || 'QuickRent').slice(0, 120), url }); return; }
      catch (error) { if (error?.name === 'AbortError') return; }
    }
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(url);
        status(container, 'Public link copied.');
        return;
      }
    } catch { /* Display a selectable link when clipboard access is blocked. */ }
    manual.hidden = false;
    const input = manual.querySelector('input');
    input.value = url;
    input.focus();
    input.select();
    status(container, 'Copy the selected public link.');
  }

  for (const container of actions) {
    const save = container.querySelector('[data-save-vehicle]');
    const shareButton = container.querySelector('[data-share-url]');
    if (save && !publicPath(save.dataset.saveVehicle, true)) save.hidden = true;
    if (shareButton && !publicPath(shareButton.dataset.shareUrl)) shareButton.hidden = true;
    save?.addEventListener('click', () => {
      const path = publicPath(save.dataset.saveVehicle, true);
      if (!path) return;
      if (saved.has(path)) {
        saved.delete(path);
        persist();
        status(container, 'Removed from saved vehicles.');
      } else {
        if (saved.size >= limit) return status(container, 'Remove a saved vehicle before saving another.');
        saved.set(path, (save.dataset.vehicleName || 'Vehicle').slice(0, 120));
        persist();
        status(container, storage ? 'Saved in this browser.' : 'Saved for this page only.');
      }
      render();
    });
    shareButton?.addEventListener('click', () => void share(shareButton, container));
    container.hidden = false;
  }
  window.addEventListener('storage', event => {
    if (storage && (event.key === key || event.key === null)) {
      saved = read(event.newValue);
      render();
    }
  });
  panels.forEach(panel => { panel.hidden = false; });
  render();
})();
