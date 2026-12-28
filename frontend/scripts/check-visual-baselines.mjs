import { existsSync, readFileSync } from 'node:fs';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { join } from 'node:path';

const specRoot = fileURLToPath(new URL('../tests/e2e/', import.meta.url));
const references = join(specRoot, 'theme-visual-smoke.spec.ts-snapshots');
const matrix = JSON.parse(readFileSync(join(specRoot, 'support/theme-matrix.json'), 'utf8'));

export function requiredFiles(platform) {
  return matrix.routes.flatMap(route => matrix.themes.map(theme =>
    (route.slice(1) || 'home') + '-' + theme + '-chromium-' + platform + '.png'));
}

export function inspectReferences(directory, platform) {
  const missing = [];
  const invalid = [];
  const required = requiredFiles(platform);
  for (const filename of required) {
    const path = join(directory, filename);
    if (!existsSync(path)) {
      missing.push(filename);
      continue;
    }
    const png = readFileSync(path);
    if (png.length < 24 || !png.subarray(0, 8).equals(Buffer.from('89504e470d0a1a0a', 'hex')) ||
        png.readUInt32BE(16) !== matrix.viewport.width * matrix.scale ||
        png.readUInt32BE(20) < matrix.viewport.height * matrix.scale) invalid.push(filename);
  }
  return { required, missing, invalid };
}

export function validateReferences(directory, platform) {
  const { required, missing, invalid } = inspectReferences(directory, platform);
  if (!required.length || missing.length || invalid.length) {
    throw new Error('Visual release validation blocked for ' + platform +
      '. Missing or invalid references: ' + [...missing, ...invalid].join(', '));
  }
  return required.length;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    const count = validateReferences(references, process.platform);
    console.log(count + ' references present for ' + process.platform + '. Comparison and reviewer acceptance still required.');
  } catch (error) {
    console.error('::error::' + error.message);
    process.exitCode = 1;
  }
}
