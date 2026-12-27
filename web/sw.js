// Caches the app's own files so it opens offline. Never caches your data:
// requests to your Mac and demo.json always go to the network.
const CACHE = 'ring-libre-v2';
const SHELL = ['./', 'index.html', 'app.css', 'app.js', 'manifest.webmanifest',
  'assets/icon-192.png', 'assets/favicon.svg', 'assets/mark.svg', 'assets/sky-calm.jpg', 'assets/sky-notice.jpg', 'assets/sky-watch.jpg',
  ...['silver', 'brushed-silver', 'gold', 'deep-rose', 'black', 'stealth'].flatMap((k) => [`assets/ring-${k}-back.png`, `assets/ring-${k}-front.png`])];
self.addEventListener('install', (e) => { e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL))); self.skipWaiting(); });
self.addEventListener('activate', (e) => { e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k))))); self.clients.claim(); });
self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== location.origin || url.pathname.endsWith('demo.json')) return;
  e.respondWith(caches.match(e.request).then((hit) => hit || fetch(e.request)));
});
