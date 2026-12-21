(() => {
  const tabs = Array.from(document.querySelectorAll('[data-owner-nav]'));
  if (!tabs.length) return;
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
    const current = destinations[window.location.hash] || 'overview';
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
