(() => {
  const tabs = Array.from(document.querySelectorAll('[data-owner-nav]'));
  if (!tabs.length) return;
  const destinations = {
    '#fleet': 'fleet',
    '#vehicle-editor': 'fleet',
    '#bookings': 'bookings',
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
  window.addEventListener('hashchange', highlight);
  highlight();
})();
