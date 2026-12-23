// Bergamota — service worker: mostra o aviso das 7h e põe a bolinha no ícone.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('push', e => {
  let d = {}; try { d = e.data ? e.data.json() : {}; } catch (_) {}
  const n = d.pendentes || 0, t = [self.registration.showNotification(d.titulo || 'Bergamota', { body: d.corpo || '', icon: '/bergamota/icone-512.png?v=3', badge: '/bergamota/icone.png?v=3', tag: 'bergamota-diario', renotify: true })];
  if ('setAppBadge' in self.navigator) t.push((n ? self.navigator.setAppBadge(n) : self.navigator.clearAppBadge()).catch(() => {}));
  e.waitUntil(Promise.all(t));
});
self.addEventListener('notificationclick', e => {
  e.notification.close();
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(cs => { for (const c of cs) if (new URL(c.url).pathname.startsWith('/bergamota')) return c.focus(); return self.clients.openWindow('/bergamota'); }));
});
