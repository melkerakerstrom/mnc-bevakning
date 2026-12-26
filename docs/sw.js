/* Service worker: appen fungerar offline och tar emot notiser. */
const CACHE = 'mnc-v5';
const SKAL = ['./', 'index.html', 'app.css', 'app.js', 'config.js', 'manifest.webmanifest', 'favicon.ico', 'avgifter.json',
  'ikoner/ikon-192.png', 'ikoner/ikon-96.png', 'ikoner/apple-touch-icon.png', 'ikoner/mnc-ikon.svg'];
self.addEventListener('install', e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(SKAL)).then(() => self.skipWaiting())); });
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(k => Promise.all(k.filter(x => x !== CACHE).map(x => caches.delete(x)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET') return;
  if (u.origin === location.origin || u.host.endsWith('fonts.googleapis.com') || u.host.endsWith('fonts.gstatic.com')) {
    e.respondWith(fetch(e.request).then(r => { const c = r.clone(); caches.open(CACHE).then(x => x.put(e.request, c)); return r; })
      .catch(() => caches.match(e.request, { ignoreSearch: true })));
  }
});
self.addEventListener('push', e => {
  let d = {};
  try { d = e.data.json(); } catch { d = { title: 'M.N.C. Bevakning', body: e.data ? e.data.text() : '' }; }
  e.waitUntil(self.registration.showNotification(d.title || 'M.N.C. Bevakning', {
    body: d.body || '', icon: 'ikoner/ikon-192.png', badge: 'ikoner/ikon-96.png', tag: d.tag || 'mnc', renotify: true,
    data: { url: d.url || './' },
  }));
});
self.addEventListener('notificationclick', e => {
  e.notification.close();
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(cl => {
    const url = e.notification.data?.url || './';
    for (const c of cl) { if ('focus' in c) { c.postMessage({ mnc: 'oppna', url }); return c.focus(); } }
    return self.clients.openWindow(url);
  }));
});
