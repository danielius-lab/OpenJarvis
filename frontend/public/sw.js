// On a phone: when Jarvis is off, show a page that can start him instead of
// GitHub's "Page not found". Nothing of Jarvis himself is kept here, because a
// cached copy once kept showing the old page after updates. On computers, where
// the clap helper starts him, this only removes what older versions left.
const PHONE = /iPhone|iPad|Android/.test(self.navigator.userAgent);
const SPACE = self.location.hostname.match(/^([a-z0-9-]+)-\d+\.app\.github\.dev$/)?.[1];

const OFF_PAGE = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#070b11">
<title>Jarvis is off</title>
<style>
  body { margin: 0; min-height: 100vh; min-height: 100dvh; display: grid; place-content: center; gap: 20px;
    padding: 24px; box-sizing: border-box; text-align: center; background: #070b11; color: #c9d6e2;
    font: 17px/1.5 system-ui, sans-serif; }
  h1 { margin: 0; font-size: 26px; color: #3fd9f5; }
  p { margin: 0 auto; max-width: 20em; }
  a { color: #3fd9f5; }
  .start { padding: 16px 40px; border-radius: 14px; background: #3fd9f5; color: #04121a;
    font-size: 19px; font-weight: 600; text-decoration: none; }
</style>
</head>
<body>
<h1>Jarvis is off</h1>
<a class="start" href="https://${SPACE}.github.dev" target="_blank" rel="noopener">Start Jarvis</a>
<p id="help">GitHub opens in a new tab. When it has loaded, come back here. Jarvis opens by himself.</p>
<p><a href="/?now">Open him now</a></p>
<script>
  const look = async () => {
    try {
      const answer = await fetch('/health', { cache: 'no-store', redirect: 'error' });
      if (answer.ok) location.replace('/?now');
    } catch {}
  };
  setInterval(look, 5000);
  document.addEventListener('visibilitychange', look);
  document.querySelector('.start').addEventListener('click', () => {
    document.querySelector('h1').textContent = 'Jarvis is starting...';
    document.getElementById('help').textContent =
      'This takes a few minutes. If nothing happens then, tap "Open him now" below.';
  });
</script>
</body>
</html>`;

const offPage = () =>
  new Response(OFF_PAGE, { headers: { 'Content-Type': 'text/html; charset=utf-8' } });

self.addEventListener('install', () => self.skipWaiting());

self.addEventListener('activate', (event) => {
  event.waitUntil(
    (async () => {
      for (const name of await caches.keys()) await caches.delete(name);
      if (!PHONE || !SPACE) await self.registration.unregister();
    })(),
  );
});

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (!PHONE || !SPACE || request.mode !== 'navigate' || request.method !== 'GET') return;
  // "Open him now" goes straight to GitHub, which may want a new sign-in.
  if (new URL(request.url).searchParams.has('now')) return;
  // Not ok: he is off, or GitHub sends the browser to its sign-in page.
  event.respondWith(fetch(request).then((answer) => (answer.ok ? answer : offPage()), offPage));
});
