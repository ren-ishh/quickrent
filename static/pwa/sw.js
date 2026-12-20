/* Cache only the offline document. Requests and responses containing user state
   always remain outside the service worker's Cache Storage. */
const CACHE = 'quickrent-offline-v2';
const OFFLINE = '/static/pwa/offline.html';

self.addEventListener('install', event => {
  event.waitUntil((async () => {
    const response = await fetch(OFFLINE, {cache: 'reload', credentials: 'omit', redirect: 'error'});
    if (!response.ok) throw new Error('Offline shell is unavailable');
    const cache = await caches.open(CACHE);
    await cache.put(OFFLINE, response);
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter(key => key.startsWith('quickrent-offline-') && key !== CACHE)
      .map(key => caches.delete(key)));
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', event => {
  const request = event.request;
  if (request.method !== 'GET' || request.mode !== 'navigate' ||
      new URL(request.url).origin !== self.location.origin) return;
  event.respondWith(fetch(request).catch(async () => {
    const cached = await caches.match(OFFLINE, {cacheName: CACHE});
    return cached || new Response('QuickRent is offline. Reconnect and try again.', {
      status: 503,
      headers: {'Content-Type': 'text/plain; charset=utf-8'}
    });
  }));
});
