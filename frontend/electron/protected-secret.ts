import { randomBytes } from 'node:crypto';
import * as fs from 'node:fs';

const prefix = 'enc:v1:';
type Storage = {
  isEncryptionAvailable(): boolean;
  decryptString(value: Buffer): string;
};

/** Only an absent file authorizes first creation. Read and decryption errors propagate. */
export function readSecret(file: string, storage: Storage, requireProtected = false): string | null {
  let value: string;
  try {
    value = fs.readFileSync(file, 'utf8').trim();
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') return null;
    throw error;
  }
  if (!value) throw new Error('Empty desktop secret');
  if (!value.startsWith(prefix)) {
    if (requireProtected || value.startsWith('enc:')) throw new Error('Invalid desktop secret format');
    return value;
  }
  if (!storage.isEncryptionAvailable()) throw new Error('Protected storage unavailable');
  const encoded = value.slice(prefix.length);
  const bytes = Buffer.from(encoded, 'base64');
  if (!bytes.length || encoded !== bytes.toString('base64')) throw new Error('Invalid protected data');
  const cleartext = storage.decryptString(bytes).trim();
  if (!cleartext) throw new Error('Empty protected data');
  return cleartext;
}

export function loadOrCreateSecret(
  file: string, legacy: string, storage: Storage, packaged: boolean,
  create: (value: string) => void, allowFirstCreation = true,
): string {
  const existing = readSecret(file, storage, packaged);
  if (existing !== null) return existing;
  const retained = readSecret(legacy, storage);
  if (retained === null && !allowFirstCreation) throw new Error('Missing retained desktop key');
  const value = retained ?? randomBytes(32).toString('hex');
  create(value);
  if (readSecret(file, storage, packaged) !== value) throw new Error('Vault verification failed');
  if (retained !== null) fs.unlinkSync(legacy);
  return value;
}
