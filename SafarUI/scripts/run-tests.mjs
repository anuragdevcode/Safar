import { readdirSync, rmSync, mkdirSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { spawnSync } from 'node:child_process';
import { build } from 'esbuild';

const root = resolve(import.meta.dirname, '..');
const testDir = join(root, 'src', '__tests__');
const outDir = join(root, '.test-dist');

rmSync(outDir, { recursive: true, force: true });
mkdirSync(outDir, { recursive: true });

const files = readdirSync(testDir)
  .filter((f) => f.endsWith('.test.ts') || f.endsWith('.test.tsx'))
  .sort();

if (files.length === 0) {
  console.error('No test files found in src/__tests__');
  process.exit(1);
}

try {
  const entryPoints = files.map((f) => join(testDir, f));
  await build({
    entryPoints,
    outdir: outDir,
    bundle: true,
    platform: 'node',
    format: 'esm',
    target: 'node20',
    sourcemap: false,
    outExtension: { '.js': '.mjs' },
    external: ['node:*'],
    define: {
      'import.meta.env': '{}',
    },
    banner: {
      js: 'const __safarTestWindow = { location: { origin: "http://localhost:5173" }, setTimeout, clearTimeout, addEventListener() {}, removeEventListener() {}, dispatchEvent() { return true; }, localStorage: { getItem() { return null; }, setItem() {}, removeItem() {} } }; if (typeof globalThis.window === "undefined") { globalThis.window = __safarTestWindow; }',
    },
  });

  const builtFiles = files.map((f) => join(outDir, f.replace(/\.tsx?$/, '.mjs')));
  const run = spawnSync(process.execPath, ['--test', ...builtFiles], {
    stdio: 'inherit',
  });
  process.exitCode = run.status ?? 1;
} finally {
  rmSync(outDir, { recursive: true, force: true });
}
