import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const rootDir = path.resolve(__dirname, '..');
const src = path.join(rootDir, 'node_modules', 'maplibre-gl', 'dist', 'maplibre-gl-worker.mjs');
const destDir = path.join(rootDir, 'public');
const dest = path.join(destDir, 'maplibre-gl-worker.mjs');

if (fs.existsSync(src)) {
  fs.mkdirSync(destDir, { recursive: true });
  fs.copyFileSync(src, dest);
  console.log('Copied maplibre-gl worker to public/maplibre-gl-worker.mjs');
} else {
  console.warn('Skipping maplibre-gl worker copy: source not found at', src);
}
