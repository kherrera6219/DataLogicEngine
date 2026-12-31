import { afterEach, describe, expect, it, vi } from 'vitest';
import * as fs from 'node:fs';
import { tmpdir } from 'node:os';
import * as path from 'node:path';
import { loadOrCreateSecret, readSecret } from './protected-secret';

const roots: string[] = [];
function fixture() {
  const dir = fs.mkdtempSync(path.join(tmpdir(), 'dle-secret-'));
  roots.push(dir);
  const file = path.join(dir, 'key.safe-storage');
  const legacy = path.join(dir, 'key.secret');
  const storage = {
    isEncryptionAvailable: () => true,
    decryptString: (bytes: Buffer) => bytes.toString('utf8'),
  };
  const write = vi.fn((value: string) => fs.writeFileSync(file, 'enc:v1:' + Buffer.from(value).toString('base64'), { flag: 'wx' }));
  const open = () => loadOrCreateSecret(file, legacy, storage, true, write);
  return { file, legacy, storage, write, open };
}

afterEach(() => {
  for (const dir of roots.splice(0)) fs.rmSync(dir, { recursive: true, force: true });
});

describe('protected profile recovery', () => {
  it('never overwrites an unreadable key or falls back to a legacy key', () => {
    const { file, legacy, storage, write, open } = fixture();
    const original = open();
    const bytes = fs.readFileSync(file);
    fs.writeFileSync(legacy, 'other');
    vi.spyOn(storage, 'decryptString').mockImplementationOnce(() => { throw new Error('transient read'); });
    expect(open).toThrow();
    expect(fs.readFileSync(file)).toEqual(bytes);
    expect(open()).toBe(original);
    expect(write).toHaveBeenCalledTimes(1);
  });

  it.each(['', 'enc:v1:!', 'plaintext'])('stops on malformed packaged vault data %j', data => {
    const { file, open, write } = fixture();
    fs.writeFileSync(file, data);
    expect(open).toThrow();
    expect(write).not.toHaveBeenCalled();
    expect(fs.readFileSync(file, 'utf8')).toBe(data);
  });

  it('keeps a legacy secret if migration fails', () => {
    const { legacy, open, write } = fixture();
    fs.writeFileSync(legacy, 'retained');
    write.mockImplementationOnce(() => { throw new Error('write blocked'); });
    expect(open).toThrow();
    expect(fs.readFileSync(legacy, 'utf8')).toBe('retained');
    expect(open()).toBe('retained');
    expect(fs.existsSync(legacy)).toBe(false);
  });

  it('refuses protected storage loss and missing retained keys', () => {
    const { file, legacy, storage, open, write } = fixture();
    expect(() => loadOrCreateSecret(file, legacy, storage, true, write, false)).toThrow();
    expect(write).not.toHaveBeenCalled();
    open();
    storage.isEncryptionAvailable = () => false;
    expect(() => readSecret(file, storage)).toThrow();
  });
});
