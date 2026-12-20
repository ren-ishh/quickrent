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
const installHelp = document.querySelector('[data-install-help]');
const installed = window.matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
if (installed && installHelp) installHelp.hidden = true;
if (installButton && !installed) {
  let installPrompt;
  window.addEventListener('beforeinstallprompt', event => {
    event.preventDefault();
    installPrompt = event;
    installButton.hidden = false;
  });
  installButton.addEventListener('click', async () => {
    if (!installPrompt) return;
    const prompt = installPrompt;
    installPrompt = undefined;
    const restoreFocus = document.activeElement === installButton;
    installButton.disabled = true;
    try {
      await prompt.prompt();
      const result = await prompt.userChoice;
      if (result.outcome === 'accepted' && installStatus) installStatus.textContent = 'QuickRent can open from your home screen.';
    } catch {
      if (installStatus) installStatus.textContent = 'To install, use your browser’s app menu.';
    } finally {
      installButton.disabled = false;
      installButton.hidden = !installPrompt;
      if (restoreFocus && !installHelp?.hidden) installHelp?.querySelector('summary')?.focus();
    }
  });
  window.addEventListener('appinstalled', () => {
    installButton.hidden = true;
    if (installHelp) installHelp.hidden = true;
  });
}
