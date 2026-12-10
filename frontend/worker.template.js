// IPL Insights edge Worker (built by build.mjs; do not edit dist/worker.js by hand).
// Serves the single-page app and proxies /api/* to the FastAPI backend on Render,
// caching answers at the edge: the data is historical, so a cached answer stays right
// until the dataset version (sent as ?v=) changes.
const ASSETS = __ASSETS__;

const json = (o, status = 200) =>
  new Response(JSON.stringify(o), { status, headers: { 'content-type': 'application/json; charset=utf-8' } });

async function proxyApi(request, env, ctx, url) {
  if (request.method !== 'GET' && request.method !== 'HEAD') return json({ detail: 'Only GET is supported.' }, 405);
  const origin = env.API_ORIGIN;
  if (!origin) return json({ detail: 'API_ORIGIN is not configured.' }, 500);
  const cacheable = url.pathname !== '/api/health';
  const cacheKey = new Request(url.toString(), { method: 'GET' });
  const cache = typeof caches !== 'undefined' ? caches.default : null;
  if (cacheable && cache) {
    const hit = await cache.match(cacheKey);
    if (hit) {
      const r = new Response(hit.body, hit);
      r.headers.set('x-edge-cache', 'HIT');
      return r;
    }
  }
  let res;
  try {
    res = await fetch(new URL(url.pathname + url.search, origin).toString(), {
      headers: { accept: 'application/json', 'user-agent': 'ipl-insights-edge' },
    });
  } catch (e) {
    return json({ detail: { status: 'unreachable', message: 'The backend is waking up. Try again in a moment.' } }, 503);
  }
  const out = new Response(res.body, res);
  out.headers.set('x-edge-cache', 'MISS');
  if (cacheable && res.status === 200 && cache) {
    const meta = url.pathname === '/api/meta';
    out.headers.set('cache-control', meta ? 'public, max-age=60, s-maxage=300' : 'public, max-age=600, s-maxage=604800');
    ctx.waitUntil(cache.put(cacheKey, out.clone()));
  }
  return out;
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (url.pathname.startsWith('/api/')) return proxyApi(request, env, ctx, url);
    if (request.method !== 'GET' && request.method !== 'HEAD') return new Response('Method not allowed', { status: 405 });
    const path = url.pathname === '/' ? '/index.html' : url.pathname;
    const known = Object.prototype.hasOwnProperty.call(ASSETS, path);
    const asset = known ? ASSETS[path] : ASSETS['/index.html'];
    return new Response(request.method === 'HEAD' ? null : asset.body, {
      headers: {
        'content-type': asset.type,
        'cache-control': path === '/index.html' || !known ? 'public, max-age=60' : 'public, max-age=31536000, immutable',
        'x-content-type-options': 'nosniff',
        'referrer-policy': 'strict-origin-when-cross-origin',
        'permissions-policy': 'camera=(), microphone=(), geolocation=()',
      },
    });
  },
  // Cron trigger: keeps the free-tier backend and database from going to sleep for long.
  async scheduled(event, env, ctx) {
    if (env.API_ORIGIN) ctx.waitUntil(fetch(`${env.API_ORIGIN}/api/health?deep=1`).catch(() => null));
  },
};
