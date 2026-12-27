(() => {
  const tabs = Array.from(document.querySelectorAll('[data-owner-nav]'));
  if (!tabs.length) return;
  const controls = document.getElementById('fleet-controls');
  if (controls) {
    const search = document.getElementById('fleet-search');
    const status = document.getElementById('fleet-status');
    const reset = document.getElementById('fleet-reset');
    const rows = Array.from(document.querySelectorAll('#fleet-results [data-fleet-name]'));
    function filterFleet() {
      const words = search.value.trim().toLowerCase().split(/\s+/);
      let count = 0;
      rows.forEach(row => {
        const match = words.every(word => row.dataset.fleetName.toLowerCase().includes(word));
        row.hidden = !(match && (!status.value || status.value === row.dataset.fleetStatus));
        if (!row.hidden) count++;
      });
      document.getElementById('fleet-count').textContent = count + ' of ' + rows.length + ' vehicles shown';
      document.getElementById('fleet-empty').hidden = count !== 0;
    }
    search.addEventListener('input', filterFleet);
    status.addEventListener('change', filterFleet);
    reset.addEventListener('click', () => {
      search.value = '';
      status.value = '';
      filterFleet();
      search.focus();
    });
    filterFleet();
    controls.hidden = false;
  }
  const destinations = {
    '#fleet': 'fleet',
    '#vehicle-editor': 'fleet',
    '#bookings': 'bookings',
    '#history': 'bookings',
    '#storefront': 'storefront',
    '#payments': 'storefront',
    '#reviews': 'storefront'
  };
  function highlight() {
    const current = window.location.hash.startsWith('#booking-') ? 'bookings' : destinations[window.location.hash] || 'overview';
    tabs.forEach(link => {
      if (link.dataset.ownerNav === current) link.setAttribute('aria-current', 'location');
      else link.removeAttribute('aria-current');
    });
  }
  const historyPanel = document.getElementById('history');
  function showHistory() {
    if (historyPanel) historyPanel.open = true;
  }
  document.querySelector('a[href="#history"]')?.addEventListener('click', showHistory);
  window.addEventListener('hashchange', () => {
    if (location.hash === '#history') showHistory();
    highlight();
  });
  if (location.hash === '#history') showHistory();
  highlight();
})();
