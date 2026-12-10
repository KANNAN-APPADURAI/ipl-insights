// Bundles src/ into a single Worker module: dist/worker.js
//   node build.mjs
import { createHash } from 'node:crypto';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const read = (p) => readFileSync(join(here, p), 'utf8');
const files = {
  '/index.html': ['src/index.html', 'text/html; charset=utf-8'],
  '/app.js': ['src/app.js', 'application/javascript; charset=utf-8'],
  '/styles.css': ['src/styles.css', 'text/css; charset=utf-8'],
};
const raw = Object.fromEntries(Object.entries(files).map(([k, [p]]) => [k, read(p)]));
// Minify JS and CSS when esbuild is installed (npm install), so the Worker upload stays small.
try {
  const { transformSync } = await import('esbuild');
  raw['/app.js'] = transformSync(raw['/app.js'], { loader: 'js', minify: true, target: 'es2020' }).code;
  raw['/styles.css'] = transformSync(raw['/styles.css'], { loader: 'css', minify: true }).code;
} catch (e) {
  if (e.code !== 'ERR_MODULE_NOT_FOUND') throw e;
  console.warn('esbuild not installed: bundling unminified');
}
const build = createHash('sha256').update(Object.values(raw).join('\n')).digest('hex').slice(0, 10);
const assets = {};
for (const [k, [, type]] of Object.entries(files)) assets[k] = { type, body: raw[k].replaceAll('__BUILD__', build) };
const worker = read('worker.template.js').replace('__ASSETS__', JSON.stringify(assets));
mkdirSync(join(here, 'dist'), { recursive: true });
writeFileSync(join(here, 'dist', 'worker.js'), worker);
writeFileSync(join(here, 'dist', 'assets.json'), JSON.stringify(assets));
console.log(`dist/worker.js built (${build}), ${(worker.length / 1024).toFixed(1)} KB`);
