import assert from 'node:assert/strict';
import { copyFileSync, mkdtempDisposableSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { requiredFiles, validateReferences } from './check-visual-baselines.mjs';

test('an absent or damaged baseline blocks comparison without writing a replacement', () => {
  const temp = mkdtempDisposableSync(join(tmpdir(), 'dle-visual-'));
  const fixture = temp.path;
  try {
    const names = requiredFiles('win32');
    assert.equal(names.length, 16);
    for (const filename of names) {
      copyFileSync(new URL('../tests/e2e/theme-visual-smoke.spec.ts-snapshots/' + filename, import.meta.url), join(fixture, filename));
    }
    assert.equal(validateReferences(fixture, 'win32'), 16);
    assert.throws(() => validateReferences(fixture, 'linux'), /blocked/);
    const missing = join(fixture, names[0]);
    rmSync(missing);
    assert.throws(() => validateReferences(fixture, 'win32'), /home-dark-chromium-win32/);
    assert.throws(() => validateReferences(fixture, 'win32'), /home-dark-chromium-win32/);
    writeFileSync(missing, 'invalid');
    assert.throws(() => validateReferences(fixture, 'win32'), /invalid references/);
  } finally {
    temp.remove();
  }
});
