'use strict';

// Accept explicit pins only; never fetch URLs, resolve redirects, or use
// a map's camera center as a shop location.
function parseShopLocation(value) {
  const raw = String(value || '').trim();
  const number = '[+-]?(?:\\d+(?:\\.\\d+)?|\\.\\d+)';
  const pair = new RegExp('^\\s*(' + number + ')\\s*,\\s*(' + number + ')\\s*$');
  const toPoint = matches => {
    if (!matches) return null;
    const lat = Number(matches[1]), lng = Number(matches[2]);
    return Number.isFinite(lat) && Number.isFinite(lng) &&
      Math.abs(lat) <= 90 && Math.abs(lng) <= 180 ? {lat, lng} : null;
  };
  const direct = toPoint(raw.match(pair));
  if (direct) return direct;
  let url;
  try { url = new URL(raw); } catch (_) { return null; }
  if (url.protocol !== 'https:' || url.username || url.password || url.port ||
      !['www.google.com','google.com','maps.google.com','www.google.co.in','google.co.in','maps.google.co.in'].includes(url.hostname)) return null;
  if (!url.pathname.startsWith('/maps') && !url.hostname.startsWith('maps.')) return null;
  for (const key of ['query','q']) {
    const point = toPoint((url.searchParams.get(key) || '').match(pair));
    if (point) return point;
  }
  let path;
  try { path = decodeURIComponent(url.pathname); } catch (_) { return null; }
  const pin = new RegExp('!3d(' + number + ')!4d(' + number + ')(?:!|/|$)');
  return toPoint(path.match(pin));
}

if (typeof module !== 'undefined') module.exports = {parseShopLocation};
if (typeof document !== 'undefined') {
  document.querySelectorAll('[data-map-pin-helper]').forEach(helper => {
    const group = helper.closest('[data-location-fields]');
    const button = helper.querySelector('[data-use-map-pin]');
    const input = helper.querySelector('[data-map-pin]');
    const lat = group.querySelector('[name=latitude]'), lng = group.querySelector('[name=longitude]');
    const status = group.querySelector('[data-location-status]');
    if (!button || !lat || !lng || !status) return;
    helper.hidden = false;
    button.addEventListener('click', () => {
      const point = parseShopLocation(input.value);
      if (!point) {
        status.textContent = 'Paste coordinates (latitude, longitude) or a full Google Maps link with an explicit pin. Short links and map camera locations are not supported.';
        return;
      }
      lat.value = point.lat;
      lng.value = point.lng;
      status.textContent = 'Pickup coordinates added. Check they match your public rental location before saving.';
    });
    input.addEventListener('keydown', event => {
      if (event.key === 'Enter') { event.preventDefault(); button.click(); }
    });
  });
}
