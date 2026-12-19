'use strict';

for (const fields of document.querySelectorAll('[data-location-fields]')) {
  const button = fields.querySelector('[data-use-location]');
  const status = fields.querySelector('[data-location-status]');
  const latitude = fields.querySelector('[name="lat"], [name="latitude"]');
  const longitude = fields.querySelector('[name="lng"], [name="longitude"]');
  if (!button || !status || !latitude || !longitude || !navigator.geolocation || !window.isSecureContext) continue;
  button.hidden = false;
  button.addEventListener('click', () => {
    button.disabled = true;
    status.textContent = 'Finding your location…';
    navigator.geolocation.getCurrentPosition(({ coordinates, coords }) => {
      const point = coords || coordinates;
      const precision = latitude.type === 'hidden' ? 2 : 5;
      latitude.value = point.latitude.toFixed(precision);
      longitude.value = point.longitude.toFixed(precision);
      status.textContent = latitude.type === 'hidden'
        ? 'Approximate location added. Select Find vehicles to use it in this search.'
        : 'Coordinates filled. Check they match your public pickup location before saving.';
      button.disabled = false;
    }, () => {
      status.textContent = 'Location unavailable. Search by city or enter coordinates manually.';
      button.disabled = false;
    }, { enableHighAccuracy: false, timeout: 8000, maximumAge: 60000 });
  });
}

const installButton = document.querySelector('[data-install-app]');
const installStatus = document.querySelector('[data-install-status]');
if (installButton && !window.matchMedia('(display-mode: standalone)').matches) {
  let installPrompt;
  window.addEventListener('beforeinstallprompt', event => {
    event.preventDefault();
    installPrompt = event;
    installButton.hidden = false;
  });
  installButton.addEventListener('click', async () => {
    if (!installPrompt) return;
    installButton.hidden = true;
    try {
      await installPrompt.prompt();
      const result = await installPrompt.userChoice;
      if (result.outcome === 'accepted' && installStatus) installStatus.textContent = 'QuickRent can open from your home screen.';
    } catch {
      if (installStatus) installStatus.textContent = 'To install, use your browser’s app menu.';
    } finally {
      installPrompt = undefined;
    }
  });
  window.addEventListener('appinstalled', () => { installButton.hidden = true; });
}
