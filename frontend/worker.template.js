// IPL Insights edge Worker (built by build.mjs; do not edit dist/worker.js by hand).
// Serves the single-page app and proxies /api/* to the FastAPI backend on Render,
// caching answers at the edge: the data is historical, so a cached answer stays right
// until the dataset version (sent as ?v=) changes.
// Access: /api/* answers only this site's own pages, and the backend answers only this
// Worker: every backend request is signed with an Ed25519 key that exists only in this
// Worker's secrets (EDGE_SIGNING_KEY, PKCS#8 base64). The backend holds the public half.
const ASSETS = __ASSETS__;

const json = (o, status = 200) =>
  new Response(JSON.stringify(o), {
    status,
    headers: { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' },
  });

// Browsers mark a request from the same site with Sec-Fetch-Site; older ones send a same-origin
// Origin or Referer. Other websites, scripts and servers get 403.
function fromOwnPages(request, url) {
  const site = request.headers.get('sec-fetch-site');
  if (site) return site === 'same-origin';
  const origin = request.headers.get('origin');
  if (origin) return origin === url.origin;
  return (request.headers.get('referer') || '').startsWith(`${url.origin}/`);
}

let signer = null;   // imported once per isolate
function signingKey(env) {
  if (!signer) {
    const der = Uint8Array.from(atob(env.EDGE_SIGNING_KEY), (c) => c.charCodeAt(0));
    signer = crypto.subtle.importKey('pkcs8', der, { name: 'Ed25519' }, false, ['sign']).catch((e) => {
      signer = null;
      throw e;
    });
  }
  return signer;
}

const b64url = (buf) =>
  btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');

// target: the path and query exactly as sent. The signature covers "<unix seconds>\nGET\n<target>",
// so it cannot be reused for another URL, and the backend refuses it after five minutes.
async function backendHeaders(env, target, signed = true) {
  const headers = { accept: 'application/json', 'user-agent': 'ipl-insights-edge' };
  if (signed && env.EDGE_SIGNING_KEY) {
    const ts = Math.floor(Date.now() / 1000);
    const sig = await crypto.subtle.sign({ name: 'Ed25519' }, await signingKey(env), new TextEncoder().encode(`${ts}\nGET\n${target}`));
    headers['x-edge-ts'] = String(ts);
    headers['x-edge-sig'] = b64url(sig);
  }
  return headers;
}

async function proxyApi(request, env, ctx, url) {
  if (request.method !== 'GET' && request.method !== 'HEAD') return json({ detail: 'Only GET is supported.' }, 405);
  if (url.pathname !== '/api/health' && !fromOwnPages(request, url)) {
    return json({ detail: 'This API only serves the IPL Insights pages.' }, 403);
  }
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
  const target = new URL(url.pathname + url.search, origin);
  let headers;
  try {
    // The public health check stays unsigned, so it only ever shows a bare status.
    headers = await backendHeaders(env, target.pathname + target.search, url.pathname !== '/api/health');
  } catch (e) {
    return json({ detail: 'The edge could not sign the request.' }, 500);
  }
  let res;
  try {
    res = await fetch(target.toString(), { headers });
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
    if (!env.API_ORIGIN) return;
    const target = new URL('/api/health?deep=1', env.API_ORIGIN);
    ctx.waitUntil(
      backendHeaders(env, target.pathname + target.search)
        .then((headers) => fetch(target.toString(), { headers }))
        .catch(() => null),
    );
  },
};
