import { app, BrowserWindow, dialog, ipcMain, Menu, powerMonitor, protocol, safeStorage, session, shell } from 'electron';
import type { IpcMainInvokeEvent, OpenDialogOptions } from 'electron';
import { autoUpdater } from 'electron-updater';
import * as path from 'path';
import { spawn, spawnSync, ChildProcess } from 'child_process';
import * as os from 'os';
import * as fs from 'fs';
import * as crypto from 'crypto';
import * as net from 'net';
import { runBoundedShutdown, shutdownBudget } from './lifecycle';
import { loadOrCreateSecret, readSecret } from './protected-secret';
import { evaluateUpdateTrustPolicy, type ReleaseTrustPolicy } from './update-trust';
import {
  createDesktopLogLine,
  redactDesktopLogText,
  type DesktopLogLevel,
} from './desktop-log';
import {
  desktopLogFilePath,
  desktopRuntimeDir,
  desktopSecretFilePath,
  desktopSecretVaultDir,
} from './paths';
import { envFlag } from './env-flag';
import { helperEnvironment } from './helper-environment';
import { isLocalServiceRequest } from './local-request-origin';
import { desktopContentSecurityPolicy } from './content-security-policy';
import { resolveAppRequest } from './app-protocol';
import { forbiddenDebugSwitches } from './debug-switch-guard';
import { buildAppMenuTemplate } from './app-menu';

// GUI launches do not guarantee that inherited stdout/stderr handles remain
// writable. A closed parent pipe must never crash the Electron main process.
for (const stream of [process.stdout, process.stderr]) {
  stream?.on('error', (error: NodeJS.ErrnoException) => {
    if (error.code !== 'EPIPE') {
      // Desktop file logging remains authoritative; console streams are best effort.
    }
  });
}

let mainWindow: BrowserWindow | null = null;
let splashWindow: BrowserWindow | null = null;
let backendProcess: ChildProcess | null = null;
let backendPort: number | null = null;
let desktopInstallSecret = '';
let updateCheckTimer: NodeJS.Timeout | null = null;
let intentionalBackendShutdown = false;
let backendRestartAttempts = 0;
let backendRestartTimer: NodeJS.Timeout | null = null;
let backendHealthyResetTimer: NodeJS.Timeout | null = null;
let backendQuitTimer: NodeJS.Timeout | null = null;
let gracefulQuitStarted = false;
let shutdownTiming = shutdownBudget({});
let clockDriftTimer: NodeJS.Timeout | null = null;

app.setName('DataLogicEngine Desktop');

type UpdateStatus =
  | 'disabled'
  | 'idle'
  | 'checking'
  | 'available'
  | 'not_available'
  | 'downloaded'
  | 'error';

type UpdateState = {
  enabled: boolean;
  status: UpdateStatus;
  lastCheckAt: string | null;
  currentVersion: string;
  availableVersion: string | null;
  message: string;
};

type ObjectStoreBucketStats = Record<string, { object_count: number; total_bytes: number }>;

type StructuredMemoryStats = {
  memory_vertices: number;
  memory_edges: number;
  last_recall_timestamp: string | null;
};

type PathCapability = {
  path: string;
  purpose: 'backup' | 'ingestion';
  expiresAt: number;
};

type JsonRecord = Record<string, unknown>;

type ReleaseChannelPolicy = {
  channel?: string;
  data_plane_profile?: string;
  production_authorized?: boolean;
};

const ALLOWED_IPC_WEB_ORIGINS = new Set(['http://localhost:3000', 'http://127.0.0.1:3000']);
const ALLOWED_IPC_APP_HOSTS = new Set(['-', 'dashboard']);
const DESKTOP_SECRET_PREFIX = 'enc:v1:';
const MAX_DESKTOP_LOG_FILE_BYTES = 5 * 1024 * 1024;
const MAX_DESKTOP_LOG_BACKUPS = 4;
const AUTO_UPDATE_CHECK_INTERVAL_MS = 6 * 60 * 60 * 1000;
const BACKEND_HEALTH_TIMEOUT_MS = 180 * 1000;
const BACKEND_HEALTHY_UPTIME_RESET_MS = 60 * 1000;
const MAX_BACKEND_RESTART_ATTEMPTS = 3;
const DESKTOP_SECRET_ROTATION_DAYS = 180;
const PATH_CAPABILITY_TTL_MS = 5 * 60 * 1000;
const MANAGED_PODMAN_MACHINE = 'datalogicengine';
const pathCapabilities = new Map<string, PathCapability>();
const activeDesktopOperations = new Map<string, AbortController>();

const updateState: UpdateState = {
  enabled: false,
  status: 'disabled',
  lastCheckAt: null,
  currentVersion: app.getVersion(),
  availableVersion: null,
  message: 'Auto-update is disabled.',
};

function requireBackendPort(): number {
  if (backendPort === null || !Number.isInteger(backendPort) || backendPort <= 0) {
    throw new Error('Backend loopback port has not been allocated');
  }
  return backendPort;
}

function backendUrl(pathname: string): string {
  return `http://127.0.0.1:${requireBackendPort()}${pathname}`;
}

function findFreeLoopbackPort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.on('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const address = server.address();
      if (!address || typeof address === 'string') {
        server.close(() => reject(new Error('Unable to determine allocated loopback port')));
        return;
      }
      const { port } = address;
      server.close((closeErr) => {
        if (closeErr) {
          reject(closeErr);
          return;
        }
        resolve(port);
      });
    });
  });
}

function clearBackendQuitTimer(): void {
  if (backendQuitTimer) {
    clearTimeout(backendQuitTimer);
    backendQuitTimer = null;
  }
}

function clearBackendLifecycleTimers(): void {
  if (backendRestartTimer) {
    clearTimeout(backendRestartTimer);
    backendRestartTimer = null;
  }
  if (backendHealthyResetTimer) {
    clearTimeout(backendHealthyResetTimer);
    backendHealthyResetTimer = null;
  }
  clearBackendQuitTimer();
}

function clearAllDesktopTimers(): void {
  clearBackendLifecycleTimers();
  if (updateCheckTimer) {
    clearInterval(updateCheckTimer);
    updateCheckTimer = null;
  }
  if (clockDriftTimer) {
    clearInterval(clockDriftTimer);
    clockDriftTimer = null;
  }
}

function terminateBackendProcess(proc: ChildProcess | null): void {
  if (!proc || proc.exitCode !== null) {
    return;
  }
  intentionalBackendShutdown = true;
  const pid = proc.pid;
  if (os.platform() === 'win32' && typeof pid === 'number' && pid > 0) {
    const result = spawnSync('taskkill', ['/PID', String(pid), '/T', '/F'], {
      encoding: 'utf8',
      windowsHide: true,
      timeout: 10_000,
      env: helperEnvironment(process.env),
    });
    if (result.status !== 0 && proc.exitCode === null) {
      appendDesktopLog(
        'WARN',
        `taskkill exited with status ${String(result.status)} for backend PID ${pid}; falling back to process.kill().`,
      );
      try {
        proc.kill();
      } catch {
        // Process may have exited between taskkill and fallback kill.
      }
    }
    return;
  }
  try {
    proc.kill();
  } catch {
    // Process may have already exited.
  }
}

function extractInlineScriptHashes(html: string): string[] {
  const hashes = new Set<string>();
  const scriptPattern = /<script\b([^>]*)>([\s\S]*?)<\/script>/gi;
  let match: RegExpExecArray | null;
  while ((match = scriptPattern.exec(html)) !== null) {
    const attrs = match[1] || '';
    const body = match[2] || '';
    if (/\bsrc\s*=/i.test(attrs) || body.length === 0) {
      continue;
    }
    const typeMatch = /\btype\s*=\s*["']?([^"'\s>]+)/i.exec(attrs);
    const scriptType = typeMatch ? typeMatch[1].toLowerCase() : '';
    if (
      scriptType === 'application/json' ||
      scriptType === 'application/ld+json' ||
      scriptType === 'importmap'
    ) {
      continue;
    }
    const digest = crypto.createHash('sha256').update(body, 'utf8').digest('base64');
    hashes.add(`'sha256-${digest}'`);
  }
  return Array.from(hashes).sort();
}

function desktopContentSecurityPolicyForBackendPort(
  port: number | null,
  scriptHashes: readonly string[] = [],
  allowUnsafeInlineScripts = false,
): string {
  let policy = desktopContentSecurityPolicy();
  if (!allowUnsafeInlineScripts) {
    const replacement = scriptHashes.length > 0 ? scriptHashes.join(' ') : '';
    policy = policy.replace(
      /script-src\s+([^;]+)/,
      (_full, sources: string) => {
        const cleaned = sources
          .split(/\s+/)
          .filter((token) => token && token !== "'unsafe-inline'");
        if (replacement) {
          cleaned.push(replacement);
        }
        return `script-src ${cleaned.join(' ')}`;
      },
    );
  }
  if (port === null || port === 5000) {
    return policy;
  }
  const extraOrigins = `http://localhost:${port} http://127.0.0.1:${port} ws://localhost:${port} ws://127.0.0.1:${port}`;
  return policy.replace('connect-src ', `connect-src ${extraOrigins} `);
}

async function responseJson<T>(response: Response): Promise<T> {
  return (await response.json()) as T;
}

function secureDirectoryBestEffort(targetPath: string): void {
  try {
    fs.mkdirSync(targetPath, { recursive: true });
    fs.chmodSync(targetPath, 0o700);
  } catch {
    // Best-effort hardening. Some platforms do not apply chmod semantics.
  }
}

function appendDesktopLog(
  level: DesktopLogLevel,
  rawMessage: string,
  correlationId = 'desktop',
): void {
  const line = createDesktopLogLine(level, rawMessage, {
    homePath: os.homedir(),
    correlationId,
  });
  if (!line) {
    return;
  }

  const logPath = desktopLogFilePath();
  const logDir = path.dirname(logPath);
  secureDirectoryBestEffort(logDir);

  try {
    if (fs.existsSync(logPath)) {
      const size = fs.statSync(logPath).size;
      if (size + Buffer.byteLength(line, 'utf8') > MAX_DESKTOP_LOG_FILE_BYTES) {
        for (let index = MAX_DESKTOP_LOG_BACKUPS; index >= 1; index -= 1) {
          const target = `${logPath}.${index}`;
          const source = index === 1 ? logPath : `${logPath}.${index - 1}`;
          if (fs.existsSync(target)) {
            fs.rmSync(target, { force: true });
          }
          if (fs.existsSync(source)) {
            fs.renameSync(source, target);
          }
        }
      }
    }
    fs.appendFileSync(logPath, line, { encoding: 'utf8', mode: 0o600 });
  } catch {
    // Logging must never block app startup/runtime.
  }
}

function persistDesktopSecret(secretPath: string, secret: string, createOnly = false): void {
  const useSafeStorage = safeStorage.isEncryptionAvailable();
  if (!useSafeStorage && app.isPackaged) {
    throw new Error('Windows protected storage is required for packaged desktop secrets');
  }
  const payload = useSafeStorage
    ? `${DESKTOP_SECRET_PREFIX}${safeStorage.encryptString(secret).toString('base64')}`
    : secret;

  secureDirectoryBestEffort(path.dirname(secretPath));
  fs.writeFileSync(secretPath, payload, { encoding: 'utf8', mode: 0o600, flag: createOnly ? 'wx' : 'w' });
  secureWindowsAclBestEffort(secretPath);
}

function loadOrCreateProtectedSecret(secretName: string): string {
  const normalizedName = secretName.toLowerCase();
  const secretPath = path.join(desktopSecretVaultDir(), `${normalizedName}.safe-storage`);
  const legacyPlaintextPath = path.join(desktopSecretVaultDir(), `${normalizedName}.secret`);

  const retained = app.isPackaged && secretName === 'ENCRYPTION_KEK_SECRET' &&
    ['installation.json', 'security/keys/dek_registry.json', 'data/security/keys/dek_registry.json']
      .some(relative => fs.existsSync(path.join(desktopRuntimeDir(), relative)));
  const value = loadOrCreateSecret(secretPath, legacyPlaintextPath, safeStorage, app.isPackaged,
    secret => persistDesktopSecret(secretPath, secret, true), !retained);
  secureWindowsAclBestEffort(secretPath);
  return value;
}

function migrateAndLoadPackagedDotenvSecrets(runtimeDir: string): Record<string, string> {
  const dotenvPath = path.join(runtimeDir, '.env');
  const result: Record<string, string> = {};
  const vaultDir = desktopSecretVaultDir();
  secureDirectoryBestEffort(vaultDir);

  if (fs.existsSync(dotenvPath)) {
    const rewritten: string[] = [];
    let migratedCount = 0;
    for (const line of fs.readFileSync(dotenvPath, 'utf8').split(/\r?\n/)) {
      const trimmed = line.trim();
      const eqIdx = trimmed.indexOf('=');
      if (!trimmed || trimmed.startsWith('#') || eqIdx <= 0) {
        rewritten.push(line);
        continue;
      }
      const key = trimmed.slice(0, eqIdx).trim();
      const value = trimmed.slice(eqIdx + 1).trim();
      const secretLike = /^[A-Z][A-Z0-9_]*$/.test(key) && /(KEY|SECRET|TOKEN|PASSWORD)/.test(key);
      if (secretLike && value) {
        const target = path.join(vaultDir, `dotenv-${key}.safe-storage`);
        const existing = readSecret(target, safeStorage, true);
        if (existing === null) persistDesktopSecret(target, value, true);
        if (readSecret(target, safeStorage, true) !== value) {
          throw new Error('Conflicting protected desktop configuration');
        }
        result[key] = value;
        rewritten.push(`${key}=`);
        migratedCount += 1;
      } else {
        rewritten.push(line);
      }
    }
    if (migratedCount > 0) {
      fs.writeFileSync(dotenvPath, rewritten.join('\n'), { encoding: 'utf8', mode: 0o600 });
      secureWindowsAclBestEffort(dotenvPath);
      appendDesktopLog('INFO', `Migrated ${migratedCount} plaintext runtime secret value(s) into Windows protected storage.`);
    }
  }

  if (fs.existsSync(vaultDir)) {
    for (const filename of fs.readdirSync(vaultDir)) {
      const match = /^dotenv-([A-Z][A-Z0-9_]*)\.safe-storage$/.exec(filename);
      if (!match) {
        continue;
      }
      const value = readSecret(path.join(vaultDir, filename), safeStorage, true);
      if (value) {
        result[match[1]] = value;
      }
    }
  }
  return result;
}

function loadOrCreateDesktopInstallSecret(): string {
  const envSecret = (process.env.DESKTOP_INSTALL_SECRET || '').trim();
  if (envSecret && !app.isPackaged) {
    return envSecret;
  }

  const secretPath = desktopSecretFilePath();
  const existing = readSecret(secretPath, safeStorage);
  if (existing) {
    const ageMs = Math.max(0, Date.now() - fs.statSync(secretPath).mtimeMs);
    if (ageMs >= DESKTOP_SECRET_ROTATION_DAYS * 24 * 60 * 60 * 1000) {
      const rotated = crypto.randomBytes(32).toString('hex');
      persistDesktopSecret(secretPath, rotated);
      appendDesktopLog('INFO', 'Rotated the desktop install secret after its configured lifetime.');
      return rotated;
    }
    // Migrate plaintext to safeStorage-protected payload when available.
    const existingRaw = fs.readFileSync(secretPath, 'utf8').trim();
    if (
      safeStorage.isEncryptionAvailable() &&
      existingRaw &&
      !existingRaw.startsWith(DESKTOP_SECRET_PREFIX)
    ) {
      persistDesktopSecret(secretPath, existing);
    }
    secureWindowsAclBestEffort(secretPath);
    return existing;
  }

  const generated = crypto.randomBytes(32).toString('hex');
  persistDesktopSecret(secretPath, generated, true);
  return generated;
}

function setUpdateState(

  status: UpdateStatus,
  message: string,
  availableVersion: string | null = updateState.availableVersion,
) {
  updateState.status = status;
  updateState.message = message;
  updateState.availableVersion = availableVersion;
}

function loadReleaseTrustPolicy(isDev: boolean): ReleaseTrustPolicy | null {
  const policyPath = isDev
    ? path.resolve(__dirname, '..', '..', 'config', 'release-trust-policy.json')
    : path.join(process.resourcesPath, 'config', 'release-trust-policy.json');
  try {
    return JSON.parse(fs.readFileSync(policyPath, 'utf-8')) as ReleaseTrustPolicy;
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    appendDesktopLog('ERROR', `Release trust policy could not be loaded: ${message}`);
    return null;
  }
}

function resolveDataPlaneProfile(isDev: boolean): 'qualification' | 'production' | 'blocked' {
  if (isDev) {
    return 'qualification';
  }
  const policyPath = path.join(process.resourcesPath, 'config', 'release-channel.json');
  try {
    const policy = JSON.parse(fs.readFileSync(policyPath, 'utf-8')) as ReleaseChannelPolicy;
    if (
      policy.channel === 'production'
      && policy.data_plane_profile === 'production'
      && policy.production_authorized === true
    ) {
      return 'production';
    }
    if (
      policy.channel === 'candidate'
      && policy.data_plane_profile === 'qualification'
      && policy.production_authorized === false
    ) {
      return 'qualification';
    }
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    appendDesktopLog('ERROR', `Release channel policy could not be loaded: ${message}`);
  }
  return 'blocked';
}

function configureAutoUpdater(isDev: boolean): void {
  const trustDecision = evaluateUpdateTrustPolicy(loadReleaseTrustPolicy(isDev));
  const updatesAllowed = !isDev
    && trustDecision.allowed
    && envFlag('DLE_AUTO_UPDATE_ENABLED', false);
  updateState.enabled = updatesAllowed;
  updateState.currentVersion = app.getVersion();

  if (!updatesAllowed) {
    const reason = isDev
      ? 'development build'
      : trustDecision.allowed
        ? 'runtime policy is disabled'
        : trustDecision.reason;
    setUpdateState('disabled', `Auto-update disabled: ${reason}.`, null);
    return;
  }

  const feedUrl = (process.env.DLE_AUTO_UPDATE_FEED_URL || '').trim();
  if (!feedUrl) {
    updateState.enabled = false;
    setUpdateState('disabled', 'Auto-update disabled (no feed URL configured).', null);
    return;
  }

  autoUpdater.setFeedURL({
    provider: 'generic',
    url: feedUrl,
  });

  autoUpdater.autoDownload = envFlag('DLE_AUTO_UPDATE_AUTO_DOWNLOAD', false);
  autoUpdater.autoInstallOnAppQuit = envFlag('DLE_AUTO_UPDATE_AUTO_INSTALL_ON_QUIT', true);
  setUpdateState('idle', 'Auto-update ready.', null);

  autoUpdater.on('checking-for-update', () => {
    setUpdateState('checking', 'Checking for updates...', null);
  });

  autoUpdater.on('update-available', (info) => {
    const version = info?.version || null;
    setUpdateState('available', 'Update available.', version);
    appendDesktopLog('INFO', `Update available: ${version || 'unknown version'}`);
  });

  autoUpdater.on('update-not-available', () => {
    setUpdateState('not_available', 'No updates available.', null);
  });

  autoUpdater.on('update-downloaded', (info) => {
    const version = info?.version || updateState.availableVersion;
    setUpdateState('downloaded', 'Update downloaded and ready to install.', version || null);
    appendDesktopLog('INFO', `Update downloaded: ${version || 'unknown version'}`);
  });

  autoUpdater.on('error', (error) => {
    const message = error instanceof Error ? error.message : String(error);
    setUpdateState('error', `Update check failed: ${message}`);
    appendDesktopLog('ERROR', `Auto-update error: ${message}`);
  });

  const checkForUpdates = async () => {
    if (!updateState.enabled) {
      return;
    }
    updateState.lastCheckAt = new Date().toISOString();
    try {
      await autoUpdater.checkForUpdates();
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      setUpdateState('error', `Update check failed: ${message}`);
    }
  };

  void checkForUpdates();
  updateCheckTimer = setInterval(() => {
    void checkForUpdates();
  }, AUTO_UPDATE_CHECK_INTERVAL_MS);
}

function readHeaderValue(
  headers: Record<string, string | string[] | undefined>,
  canonicalName: string,
): string | null {
  const exactValue = headers[canonicalName];
  if (typeof exactValue === 'string') {
    return exactValue;
  }
  if (Array.isArray(exactValue) && exactValue.length > 0) {
    return String(exactValue[0]);
  }

  const lowered = canonicalName.toLowerCase();
  const matchKey = Object.keys(headers).find((key) => key.toLowerCase() === lowered);
  if (!matchKey) {
    return null;
  }

  const matchedValue = headers[matchKey];
  if (typeof matchedValue === 'string') {
    return matchedValue;
  }
  if (Array.isArray(matchedValue) && matchedValue.length > 0) {
    return String(matchedValue[0]);
  }
  return null;
}

function secureWindowsAclBestEffort(targetPath: string): void {
  if (os.platform() !== 'win32' || !fs.existsSync(targetPath)) {
    return;
  }
  try {
    const account = os.userInfo().username;
    const inheritance = fs.statSync(targetPath).isDirectory() ? '(OI)(CI)' : '';
    const result = spawnSync(
      'icacls',
      [
        targetPath,
        '/inheritance:r',
        '/grant:r',
        `${account}:${inheritance}F`,
        '/grant:r',
        `*S-1-5-18:${inheritance}F`,
      ],
      { encoding: 'utf8', windowsHide: true, env: helperEnvironment(process.env) },
    );
    if (result.status !== 0) {
      throw new Error('icacls returned a non-zero status');
    }
  } catch {
    if (app.isPackaged) {
      throw new Error('Unable to apply the required per-user ACL');
    }
  }
}

function podmanRecoveryMessage(detail: string): string {
  return (
    `${detail}\n\n` +
    'Recovery steps:\n' +
    '1. Install Podman Desktop / Podman for Windows if missing.\n' +
    `2. Create the machine (once): podman machine init ${MANAGED_PODMAN_MACHINE}\n` +
    `3. Start it: podman machine start ${MANAGED_PODMAN_MACHINE}\n` +
    '4. Confirm: podman machine list\n' +
    '5. Relaunch DataLogicEngine.\n\n' +
    `Desktop log: ${desktopLogFilePath()}`
  );
}

function ensureManagedPodmanMachineAvailable(): void {
  if (!app.isPackaged || os.platform() !== 'win32') {
    return;
  }

  const inspect = spawnSync(
    'podman',
    ['machine', 'inspect', MANAGED_PODMAN_MACHINE],
    { encoding: 'utf8', windowsHide: true, timeout: 30_000, env: helperEnvironment(process.env) },
  );
  if (inspect.status !== 0) {
    const stderr = String(inspect.stderr || inspect.stdout || '').trim();
    throw new Error(
      podmanRecoveryMessage(
        'The app-owned local data runtime (Podman machine ' +
          `"${MANAGED_PODMAN_MACHINE}") is not installed or not visible.` +
          (stderr ? `\nDetails: ${stderr.slice(0, 400)}` : ''),
      ),
    );
  }

  let state = '';
  try {
    const payload = JSON.parse(inspect.stdout || '[]') as Array<{ State?: string }>;
    state = String(payload[0]?.State || '').toLowerCase();
  } catch {
    throw new Error(
      podmanRecoveryMessage(
        'The app-owned local data runtime returned invalid status JSON.',
      ),
    );
  }
  if (state === 'running') {
    return;
  }

  appendDesktopLog('INFO', 'Starting the app-owned local data runtime.');
  const started = spawnSync(
    'podman',
    ['machine', 'start', MANAGED_PODMAN_MACHINE],
    { encoding: 'utf8', windowsHide: true, timeout: 120_000, env: helperEnvironment(process.env) },
  );
  if (started.status !== 0) {
    const stderr = String(started.stderr || started.stdout || '').trim();
    throw new Error(
      podmanRecoveryMessage(
        'The app-owned local data runtime could not be started.' +
          (stderr ? `\nDetails: ${stderr.slice(0, 400)}` : ''),
      ),
    );
  }
}

function issuePathCapability(selectedPath: string, purpose: PathCapability['purpose']) {
  const canonicalPath = fs.realpathSync(selectedPath);
  const token = crypto.randomBytes(32).toString('base64url');
  const expiresAt = Date.now() + PATH_CAPABILITY_TTL_MS;
  pathCapabilities.set(token, { path: canonicalPath, purpose, expiresAt });
  return {
    token,
    display_name: path.basename(canonicalPath),
    expires_at: new Date(expiresAt).toISOString(),
  };
}

function consumePathCapability(token: string, purpose: PathCapability['purpose']): string {
  const capability = pathCapabilities.get(token);
  pathCapabilities.delete(token);
  if (!capability || capability.purpose !== purpose || capability.expiresAt <= Date.now()) {
    throw new Error('Selected path capability is invalid or expired');
  }
  return capability.path;
}

function requireJsonRecord(value: unknown, channel: string): JsonRecord {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    throw new Error(`Blocked invalid IPC payload for channel "${channel}"`);
  }
  return value as JsonRecord;
}

function rejectUnknownKeys(payload: JsonRecord, allowedKeys: readonly string[], channel: string): void {
  const unknownKeys = Object.keys(payload).filter((key) => !allowedKeys.includes(key));
  if (unknownKeys.length > 0) {
    throw new Error(`Blocked unknown IPC fields for channel "${channel}"`);
  }
}

function optionalBoundedString(
  payload: JsonRecord,
  key: string,
  channel: string,
  maxLength: number,
): string | undefined {
  const value = payload[key];
  if (value === undefined) {
    return undefined;
  }
  if (typeof value !== 'string' || value.length === 0 || value.length > maxLength) {
    throw new Error(`Blocked invalid ${key} for channel "${channel}"`);
  }
  return value;
}

function optionalBoolean(payload: JsonRecord, key: string, channel: string, fallback: boolean): boolean {
  const value = payload[key];
  if (value === undefined) {
    return fallback;
  }
  if (typeof value !== 'boolean') {
    throw new Error(`Blocked invalid ${key} for channel "${channel}"`);
  }
  return value;
}

function optionalBoundedInteger(
  payload: JsonRecord,
  key: string,
  channel: string,
  fallback: number,
  minimum: number,
  maximum: number,
): number {
  const value = payload[key];
  if (value === undefined) {
    return fallback;
  }
  if (!Number.isInteger(value) || (value as number) < minimum || (value as number) > maximum) {
    throw new Error(`Blocked invalid ${key} for channel "${channel}"`);
  }
  return value as number;
}

function requiredOperationId(payload: JsonRecord, channel: string): string {
  const operationId = optionalBoundedString(payload, 'operation_id', channel, 80);
  if (!operationId || !/^[A-Za-z0-9_-]{16,80}$/.test(operationId)) {
    throw new Error(`Blocked invalid operation_id for channel "${channel}"`);
  }
  return operationId;
}

async function withCancellableDesktopOperation<T>(
  operationId: string,
  operation: (signal: AbortSignal) => Promise<T>,
): Promise<T> {
  if (activeDesktopOperations.has(operationId)) {
    throw new Error('Desktop operation identifier is already active');
  }
  const controller = new AbortController();
  activeDesktopOperations.set(operationId, controller);
  try {
    return await operation(controller.signal);
  } finally {
    activeDesktopOperations.delete(operationId);
  }
}

function responseDataRecord(payload: unknown, channel: string): JsonRecord {
  const envelope = requireJsonRecord(payload, channel);
  const value = envelope.data ?? envelope;
  return requireJsonRecord(value, channel);
}

function setHeaderValue(
  headers: Record<string, string | string[] | undefined>,
  canonicalName: string,
  value: string,
): void {
  const lowered = canonicalName.toLowerCase();
  for (const key of Object.keys(headers)) {
    if (key.toLowerCase() === lowered && key !== canonicalName) {
      delete headers[key];
    }
  }
  headers[canonicalName] = value;
}

function signDesktopAuthPayload(payload: string): string {
  return crypto
    .createHmac('sha256', desktopInstallSecret)
    .update(payload, 'utf8')
    .digest('hex');
}

function signDesktopAuthNonce(nonce: string): string {
  return signDesktopAuthPayload(nonce);
}

function signedDesktopRequestPayload(
  method: string,
  requestUrl: string,
  timestamp: string,
  requestNonce = '',
): string {
  const parsedUrl = new URL(requestUrl);
  const base = `${method.toUpperCase()}\n${parsedUrl.pathname}${parsedUrl.search}\n${timestamp}`;
  return requestNonce ? `${base}\n${requestNonce}` : base;
}

function isTrustedIpcSender(event: IpcMainInvokeEvent): boolean {
  const senderUrl = event.senderFrame?.url || event.sender.getURL();
  try {
    const parsed = new URL(senderUrl);
    if (parsed.protocol === 'app:') {
      return ALLOWED_IPC_APP_HOSTS.has(parsed.hostname);
    }
    return !app.isPackaged && ALLOWED_IPC_WEB_ORIGINS.has(parsed.origin);
  } catch {
    return false;
  }
}

function assertTrustedIpcInvoke(event: IpcMainInvokeEvent, channel: string, args: unknown[]) {
  if (!isTrustedIpcSender(event)) {
    throw new Error(`Blocked untrusted IPC sender for channel "${channel}"`);
  }
  if (args.length > 0) {
    throw new Error(`Blocked unexpected IPC payload for channel "${channel}"`);
  }
}

// Register the custom scheme 'app' as privileged
protocol.registerSchemesAsPrivileged([
  { scheme: 'app', privileges: { secure: true, standard: true, supportFetchAPI: true, corsEnabled: true } }
]);

function createWindow() {
  const isDev = !app.isPackaged;

  mainWindow = new BrowserWindow({
    width: 1200,
    height: 800,
    minWidth: 960,
    minHeight: 640,
    title: 'DataLogicEngine Desktop',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      nodeIntegration: false,
      contextIsolation: true,
      sandbox: true,
      webSecurity: true,
      webviewTag: false,
      devTools: isDev,
      spellcheck: false,
    },
  });

  // Security: Stop navigation to external sites unless specifically allowed
  mainWindow.webContents.on('will-navigate', (event, url) => {
    const parsedUrl = new URL(url);
    if (parsedUrl.protocol !== 'app:' && parsedUrl.origin !== 'http://localhost:3000') {
      console.warn(`Blocked navigation to: ${url}`);
      event.preventDefault();
    }
  });

  // Security: never open a window inside the app. A user-clicked https link
  // (a cited web source) opens in the user's own browser instead; the app
  // itself fetches nothing.
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (isExternalSourceLink(url)) {
      void shell.openExternal(url);
    } else {
      console.warn(`Blocked window open request to: ${url}`);
    }
    return { action: 'deny' };
  });

  if (isDev) {
    mainWindow.loadURL('http://localhost:3000/dashboard');
    mainWindow.webContents.openDevTools();
  } else {
    // In production, load via custom protocol
    mainWindow.loadURL('app://-/');
  }

  mainWindow.on('closed', () => {
    mainWindow = null;
  });
  mainWindow.on('query-session-end', (event) => {
    const lifecycleEvent = event.reasons.includes('logoff') ? 'logoff' : 'shutdown';
    void notifyBackendLifecycleEvent(lifecycleEvent);
  });
}

function isExternalSourceLink(url: string): boolean {
  try {
    const parsed = new URL(url);
    return parsed.protocol === 'https:' && !parsed.username && !parsed.password;
  } catch {
    return false;
  }
}

function assertTrustedIpcSender(event: IpcMainInvokeEvent, channel: string): void {
  if (!isTrustedIpcSender(event)) {
    throw new Error(`Blocked untrusted IPC sender for channel "${channel}"`);
  }
}

function desktopRequestHeaders(method: string, requestUrl: string): Record<string, string> {
  const timestamp = Math.floor(Date.now() / 1000).toString();
  const requestNonce = crypto.randomBytes(24).toString('base64url');
  return {
    'Content-Type': 'application/json',
    'X-Correlation-ID': crypto.randomUUID(),
    'X-DataLogic-Desktop': 'true',
    'X-Desktop-Auth-Timestamp': timestamp,
    'X-Desktop-Auth-Request-Nonce': requestNonce,
    'X-Desktop-Auth-Request-Signature': signDesktopAuthPayload(
      signedDesktopRequestPayload(method, requestUrl, timestamp, requestNonce),
    ),
  };
}

function desktopFetch(requestUrl: string, init: RequestInit = {}): Promise<Response> {
  const method = (init.method || 'GET').toString().toUpperCase();
  return fetch(requestUrl, {
    ...init,
    method,
    headers: {
      ...desktopRequestHeaders(method, requestUrl),
      ...(init.headers as Record<string, string> | undefined),
    },
  });
}

async function notifyBackendLifecycleEvent(
  event: 'suspend' | 'hibernate' | 'resume' | 'logoff' | 'shutdown' | 'time_changed' | 'forced_termination',
  timeoutMs = event === 'shutdown' || event === 'logoff' ? shutdownTiming.notificationMs : 3000,
): Promise<boolean> {
  if (!backendProcess || backendProcess.exitCode !== null) {
    return false;
  }
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await desktopFetch(
      backendUrl('/api/v1/system/lifecycle/event'),
      {
        method: 'POST',
        body: JSON.stringify({ event }),
        signal: controller.signal,
      },
    );
    appendDesktopLog(response.ok ? 'INFO' : 'WARN', `Backend lifecycle event ${event}: ${response.status}`);
    return response.ok;
  } catch {
    appendDesktopLog('WARN', `Backend lifecycle event ${event} could not be delivered.`);
    return false;
  } finally {
    clearTimeout(timeout);
  }
}

function desktopIpcFetch(
  requestUrl: string,
  capability: 'backup' | 'ingestion',
  init: RequestInit = {},
): Promise<Response> {
  const method = (init.method || 'GET').toString().toUpperCase();
  const headers = desktopRequestHeaders(method, requestUrl);
  const timestamp = headers['X-Desktop-Auth-Timestamp'];
  const requestNonce = headers['X-Desktop-Auth-Request-Nonce'];
  headers['X-Desktop-IPC-Capability'] = capability;
  headers['X-Desktop-IPC-Signature'] = signDesktopAuthPayload(
    `${signedDesktopRequestPayload(method, requestUrl, timestamp, requestNonce)}\nipc:${capability}`,
  );
  return fetch(requestUrl, {
    ...init,
    method,
    headers: {
      ...(init.headers as Record<string, string> | undefined),
      ...headers,
    },
  });
}

function createSplashWindow() {
  splashWindow = new BrowserWindow({
    width: 420,
    height: 220,
    resizable: false,
    frame: false,
    show: true,
    title: 'Starting DataLogicEngine',
    webPreferences: {
      nodeIntegration: false,
      contextIsolation: true,
      sandbox: true,
      webSecurity: true,
    },
  });

  const html = `
    <html>
      <body style="margin:0;background:#0f172a;color:#e2e8f0;font-family:Segoe UI,Arial,sans-serif;display:grid;place-items:center;height:100vh">
        <main style="text-align:center">
          <h1 style="font-size:18px;font-weight:600;margin:0 0 10px">DataLogicEngine</h1>
          <p style="font-size:13px;margin:0;color:#94a3b8">Starting local reasoning services...</p>
        </main>
      </body>
    </html>
  `;
  void splashWindow.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(html)}`);
  splashWindow.on('closed', () => {
    splashWindow = null;
  });
}

async function waitForBackendReady(timeoutMs = BACKEND_HEALTH_TIMEOUT_MS): Promise<boolean> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (!backendProcess || backendProcess.exitCode !== null) {
      return false;
    }
    try {
      const response = await fetch(backendUrl('/ready'), {
        // A half-open loopback connection must not freeze the entire startup
        // deadline. Each probe gets a short bound and the outer loop retries.
        signal: AbortSignal.timeout(2_000),
        cache: 'no-store',
      });
      if (response.ok) {
        backendRestartAttempts = 0;
        appendDesktopLog('INFO', 'Backend core readiness check passed.');
        return true;
      }
    } catch {
      // Backend is still starting.
    }
    await new Promise((resolve) => setTimeout(resolve, 1000));
  }
  appendDesktopLog(
    'WARN',
    `Backend core readiness check timed out after ${Math.ceil(timeoutMs / 1000)} seconds.`,
  );
  return false;
}

// Security: the installed app must not expose a debugging endpoint. A
// --remote-debugging-port launch let any local process attach to the
// renderer and call the backend with the desktop session. Refuse to start.
// Runs at module load, before 'ready', so Chromium never starts the server.
if (app.isPackaged) {
  const refusedSwitches = forbiddenDebugSwitches(process.argv, (name) => app.commandLine.hasSwitch(name));
  if (refusedSwitches.length > 0) {
    appendDesktopLog(
      'ERROR',
      `Refusing to start: debugging switch(es) are not allowed in the installed app: ${refusedSwitches.join(', ')}`,
    );
    app.exit(1);
  }
}

app.on('ready', async () => {
  const isDev = !app.isPackaged;
  appendDesktopLog('INFO', `Desktop runtime booting (packaged=${app.isPackaged})`);
  Menu.setApplicationMenu(Menu.buildFromTemplate(buildAppMenuTemplate(isDev)));
  try {
    desktopInstallSecret = loadOrCreateDesktopInstallSecret();
  } catch {
    failProtectedStartup();
    return;
  }
  configureAutoUpdater(isDev);
  createSplashWindow();

  // Register protocol handler for 'app://'
  protocol.handle('app', async (request) => {
    const resolution = resolveAppRequest(path.join(__dirname, '../out'), request.url);
    if (resolution.kind === 'redirect') {
      return Response.redirect(resolution.location, 302);
    }
    if (resolution.kind === 'not-found') {
      return new Response('Not Found', { status: 404 });
    }
    try {
      const data = await fs.promises.readFile(resolution.filePath);
      const headers: Record<string, string> = { 'content-type': resolution.mimeType };
      if (resolution.mimeType === 'text/html') {
        const scriptHashes = extractInlineScriptHashes(data.toString('utf8'));
        headers['content-security-policy'] = desktopContentSecurityPolicyForBackendPort(
          backendPort,
          scriptHashes,
          false,
        );
      }
      return new Response(data, { headers });
    } catch (error) {
      appendDesktopLog('ERROR', `app:// failed to read ${resolution.filePath}: ${String(error)}`);
      return new Response('Not Found', { status: 404 });
    }
  });

  // Tag desktop-originated requests so Next middleware can bypass web login redirects.
  session.defaultSession.webRequest.onBeforeSendHeaders((details, callback) => {
    const requestHeaders = { ...details.requestHeaders };
    if (isLocalServiceRequest(details.url, 3000)) {
      setHeaderValue(requestHeaders, 'X-DataLogic-Desktop', 'true');
    }

    if (backendPort !== null && isLocalServiceRequest(details.url, backendPort)) {
      setHeaderValue(requestHeaders, 'X-DataLogic-Desktop', 'true');
      const timestamp = Math.floor(Date.now() / 1000).toString();
      const requestNonce = crypto.randomBytes(24).toString('base64url');
      setHeaderValue(requestHeaders, 'X-Desktop-Auth-Timestamp', timestamp);
      setHeaderValue(requestHeaders, 'X-Desktop-Auth-Request-Nonce', requestNonce);
      setHeaderValue(
        requestHeaders,
        'X-Desktop-Auth-Request-Signature',
        signDesktopAuthPayload(
          signedDesktopRequestPayload(details.method || 'GET', details.url, timestamp, requestNonce),
        ),
      );

      const nonce = (readHeaderValue(requestHeaders, 'X-Desktop-Auth-Nonce') || '').trim();
      if (nonce && desktopInstallSecret) {
        setHeaderValue(requestHeaders, 'X-Desktop-Auth-Signature', signDesktopAuthNonce(nonce));
      }
    }

    callback({ requestHeaders });
  });

  // Security: Set CSP headers on all responses.
  // Packaged app:// HTML responses carry per-page SHA-256 script hashes with zero
  // 'unsafe-inline' in script-src. style-src keeps 'unsafe-inline' for Radix UI /
  // Recharts dynamic inline styles. See docs/DESKTOP_CSP.md.
  session.defaultSession.webRequest.onHeadersReceived((details, callback) => {
    const existingCsp = readHeaderValue(details.responseHeaders ?? {}, 'Content-Security-Policy');
    if (details.url.startsWith('app://') && existingCsp) {
      callback({ responseHeaders: { ...details.responseHeaders } });
      return;
    }
    const allowDevInlineScripts = !app.isPackaged && isLocalServiceRequest(details.url, 3000);
    callback({
      responseHeaders: {
        ...details.responseHeaders,
        'Content-Security-Policy': [
          desktopContentSecurityPolicyForBackendPort(backendPort, [], allowDevInlineScripts),
        ],
      }
    });
  });

  try {
    ensureManagedPodmanMachineAvailable();
  } catch (error) {
    const message = error instanceof Error ? error.message : 'The local data runtime is unavailable.';
    appendDesktopLog('ERROR', message);
    splashWindow?.close();
    dialog.showErrorBox('DataLogicEngine could not start', message);
    app.quit();
    return;
  }

  try {
    backendPort = await findFreeLoopbackPort();
    appendDesktopLog('INFO', `Allocated dynamic backend loopback port: ${backendPort}`);
  } catch (error) {
    const message = error instanceof Error ? error.message : 'Unable to allocate a local port.';
    appendDesktopLog('ERROR', message);
    splashWindow?.close();
    dialog.showErrorBox('DataLogicEngine could not start', message);
    app.quit();
    return;
  }

  if (!startBackend()) return;
  const backendReady = await waitForBackendReady();
  if (!backendReady) {
    splashWindow?.close();
    dialog.showErrorBox(
      'DataLogicEngine could not start',
      'Core services did not become ready. Open the desktop runtime log for the safe failure reason.',
    );
    app.quit();
    return;
  }

  powerMonitor.on('suspend', () => {
    void notifyBackendLifecycleEvent('suspend');
  });
  powerMonitor.on('resume', () => {
    void notifyBackendLifecycleEvent('resume');
  });
  let lastWallClock = Date.now();
  let lastUptime = process.uptime() * 1000;
  clockDriftTimer = setInterval(() => {
    const wallClock = Date.now();
    const uptime = process.uptime() * 1000;
    const drift = Math.abs((wallClock - lastWallClock) - (uptime - lastUptime));
    lastWallClock = wallClock;
    lastUptime = uptime;
    if (drift > 5000) {
      void notifyBackendLifecycleEvent('time_changed');
    }
  }, 30000);
  createWindow();
  splashWindow?.close();
});

function failProtectedStartup() {
  const message = 'Startup stopped. Check Windows protected storage and the desktop configuration. ' +
    'Keep the existing profile and keys intact. Have the owner verify recovery before retrying.';
  appendDesktopLog('ERROR', message);
  splashWindow?.close();
  dialog.showErrorBox('DataLogicEngine could not start', message);
  app.quit();
}

function startBackend(): boolean {
  if (gracefulQuitStarted || intentionalBackendShutdown) return false;
  try {
    launchBackend();
    return true;
  } catch {
    failProtectedStartup();
    return false;
  }
}

// Explicit app-level keys permitted when forwarding .env / parent process values
// to the Python backend child process. OS baseline keys come from
// helperEnvironment() (matching backend/child_environment.py).
const BACKEND_ALLOWED_ENV_KEYS = new Set([
  'PORT',
  'IS_DESKTOP_APP',
  'SESSION_COOKIE_SECURE',
  'SESSION_COOKIE_SAMESITE',
  'CORS_ORIGINS',
  'TRUSTED_HOSTS',
  'ADMIN_USERNAME',
  'ADMIN_PASSWORD',
  'LOG_LEVEL',
  'LOG_FILE',
  'PYTHONUNBUFFERED',
  'PYTHONIOENCODING',
  'PYTHONUTF8',
  'PYTHON_DOTENV_DISABLED',
  'DATALOGIC_STORAGE_SETTINGS_PATH',
  'PRODUCTION_VAULT_SECRETS_REQUIRED',
  'ALLOW_PLAINTEXT_PROD_SECRETS',
  'SECRET_KEYRING_ENABLED',
  'SECRET_KEYRING_SERVICE',
  'UKG_DPAPI_ENTROPY',
  'AUTO_CREATE_SCHEMA',
  'HF_HOME',
  'TRANSFORMERS_CACHE',
  'TOKENIZERS_PARALLELISM',
  'REQUEST_TIMEOUT_SECONDS',
  'DATABASE_URL',
  'REDIS_URL',
  'NEO4J_URI',
  'NEO4J_USER',
  'NEO4J_USERNAME',
  'NEO4J_PASSWORD',
  'CHROMA_HOST',
  'CHROMA_PORT',
  'CHROMA_URL',
  'OBJECT_STORE_ENDPOINT',
  'OBJECT_STORE_BUCKET',
  'OBJECT_STORE_ACCESS_KEY',
  'OBJECT_STORE_SECRET_KEY',
  'MINIO_ENDPOINT',
  'MINIO_ACCESS_KEY',
  'MINIO_SECRET_KEY',
  'OPENAI_API_KEY',
  'OPENAI_MODEL',
  'OPENAI_BASE_URL',
  'GOOGLE_API_KEY',
  'GEMINI_API_KEY',
  'GEMINI_MODEL',
  'ANTHROPIC_API_KEY',
  'ANTHROPIC_MODEL',
  'DEFAULT_LLM_PROVIDER',
  'LLM_PROVIDER',
  'DESKTOP_INSTALL_SECRET_FILE',
  'DESKTOP_INSTALL_SECRET_ROTATION_DAYS',
  'DESKTOP_AUTH_NONCE_TTL_SECONDS',
  'DESKTOP_AUTH_MAX_SKEW_SECONDS',
]);

function isAllowedBackendEnvKey(key: string): boolean {
  return (
    BACKEND_ALLOWED_ENV_KEYS.has(key)
    || key.startsWith('DLE_')
    || key.startsWith('FLASK_')
  );
}

function buildBackendEnvironment(
  sourceEnv: Readonly<Record<string, string | undefined>>,
  dotenvKeys: Readonly<Record<string, string>>,
  overrides: Readonly<Record<string, string | undefined>>,
): NodeJS.ProcessEnv {
  const allowlisted: NodeJS.ProcessEnv = helperEnvironment(sourceEnv);
  for (const [key, value] of Object.entries(dotenvKeys)) {
    if (isAllowedBackendEnvKey(key)) {
      allowlisted[key] = value;
    }
  }
  for (const [key, value] of Object.entries(sourceEnv)) {
    if (value !== undefined && isAllowedBackendEnvKey(key)) {
      allowlisted[key] = value;
    }
  }
  return {
    ...allowlisted,
    ...overrides,
  };
}

function launchBackend() {
  intentionalBackendShutdown = false;
  console.log(`Starting Python backend... v${app.getVersion()}`);
  appendDesktopLog('INFO', 'Starting backend process.');
  
  const isDev = !app.isPackaged;
  const rootDir = path.join(__dirname, '../../');
  const runtimeDir = isDev ? rootDir : desktopRuntimeDir();
  secureDirectoryBestEffort(runtimeDir);
  secureDirectoryBestEffort(path.join(runtimeDir, 'logs'));
  secureDirectoryBestEffort(path.join(runtimeDir, 'instance'));

  let pythonPath = 'python'; // Default to system python
  let scriptPath = path.join(rootDir, 'main.py');
  
  if (!isDev) {
    // In production, backend is bundled as an executable
    const exeName = os.platform() === 'win32' ? 'DataLogic_Backend.exe' : 'DataLogic_Backend';
    pythonPath = path.join(process.resourcesPath, 'backend', exeName);
    scriptPath = ''; // Not used when running exe directly
  }

  const args = scriptPath ? [scriptPath] : [];
  const sessionSecret = loadOrCreateProtectedSecret('SESSION_SECRET');
  const encryptionKekSecret = loadOrCreateProtectedSecret('ENCRYPTION_KEK_SECRET');
  const dotenvKeys: Record<string, string> = isDev
    ? {}
    : migrateAndLoadPackagedDotenvSecrets(runtimeDir);
  const dotenvCandidates = isDev ? [path.join(rootDir, '.env')] : [];
  for (const dotenvPath of dotenvCandidates) {
    if (fs.existsSync(dotenvPath)) {
      appendDesktopLog('INFO', `Loading .env from: ${dotenvPath}`);
      const lines = fs.readFileSync(dotenvPath, 'utf8').split('\n');
      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed || trimmed.startsWith('#')) continue;
        const eqIdx = trimmed.indexOf('=');
        if (eqIdx === -1) continue;
        const k = trimmed.slice(0, eqIdx).trim();
        const v = trimmed.slice(eqIdx + 1).trim();
        // Only set if not already set by a higher-priority source
        if (k && !(k in dotenvKeys)) dotenvKeys[k] = v;
      }
      break;  // Use the first .env found
    }
  }

  // UP-4.5: Inherit only explicit OS keys (matching backend/child_environment.py)
  // and allowlisted backend/DLE_*/FLASK_* keys. NOTE: the 3 desktop handoff keys
  // (DESKTOP_INSTALL_SECRET, SESSION_SECRET, ENCRYPTION_KEK_SECRET) remain on the
  // current DLE_DESKTOP_SECRET_HANDOFF=true contract enforced by
  // backend/runtime/production_profile.py and tests/unit/test_pr90_config.py; full
  // pipe/FD handoff requires a coordinated backend/launcher change (deferred to
  // Phase 6 runtime hardening).
  const env: NodeJS.ProcessEnv = buildBackendEnvironment(process.env, dotenvKeys, {
    PORT: String(requireBackendPort()),
    FLASK_ENV: isDev ? 'development' : 'production',
    IS_DESKTOP_APP: 'true',
    SESSION_COOKIE_SECURE: 'false',
    SESSION_COOKIE_SAMESITE: 'Lax',
    CORS_ORIGINS: isDev ? 'http://localhost:3000,http://127.0.0.1:3000,app://dashboard,app://-' : 'app://dashboard,app://-',
    DESKTOP_INSTALL_SECRET: desktopInstallSecret,
    DLE_DESKTOP_SECRET_HANDOFF: 'true',
    SESSION_SECRET: sessionSecret,
    ENCRYPTION_KEK_SECRET: encryptionKekSecret,
    DLE_RUNTIME_ROOT: runtimeDir,
    DLE_DATA_PLANE_PROFILE: resolveDataPlaneProfile(isDev),
    LOG_FILE: path.join(runtimeDir, 'logs', 'app.log'),
    DATALOGIC_STORAGE_SETTINGS_PATH: path.join(runtimeDir, 'settings.json'),
    AUTO_CREATE_SCHEMA: 'False',
    HF_HOME: path.join(runtimeDir, 'cache', 'huggingface'),
    TRANSFORMERS_CACHE: path.join(runtimeDir, 'cache', 'huggingface'),
    DLE_TRUTHGATE_POLICY: isDev
      ? path.join(rootDir, 'policies', 'truthgate.rego')
      : path.join(process.resourcesPath, 'policies', 'truthgate.rego'),
  });
  shutdownTiming = shutdownBudget(env);
  env.DLE_DRAIN_TIMEOUT_SECONDS = String(shutdownTiming.drain);
  env.DLE_SERVICE_STOP_TIMEOUT_SECONDS = String(shutdownTiming.stop);
  if (isDev) {
    env.DATABASE_URL = `sqlite:///${path.join(runtimeDir, 'ukg_database.db').replace(/\\/g, '/')}`;
  }

  appendDesktopLog('INFO', `Backend working directory: ${runtimeDir}`);
  
  // Ensure cache directories exist
  secureDirectoryBestEffort(path.join(runtimeDir, 'cache'));
  secureDirectoryBestEffort(path.join(runtimeDir, 'cache', 'huggingface'));

  const child = spawn(pythonPath, args, { env, cwd: runtimeDir });
  backendProcess = child;

  if (backendHealthyResetTimer) {
    clearTimeout(backendHealthyResetTimer);
    backendHealthyResetTimer = null;
  }
  backendHealthyResetTimer = setTimeout(() => {
    backendHealthyResetTimer = null;
    if (
      backendProcess === child &&
      child.exitCode === null &&
      !intentionalBackendShutdown &&
      backendRestartAttempts > 0
    ) {
      backendRestartAttempts = 0;
      appendDesktopLog('INFO', 'Reset backend restart counter after healthy uptime.');
    }
  }, BACKEND_HEALTHY_UPTIME_RESET_MS);
  backendHealthyResetTimer.unref?.();

  child.stdout?.on('data', (data) => {
    const log = redactDesktopLogText(data.toString(), os.homedir());
    mainWindow?.webContents.send('backend-log', log);
    appendDesktopLog('INFO', `[Backend] ${log}`);
  });

  child.stderr?.on('data', (data) => {
    const log = redactDesktopLogText(data.toString(), os.homedir());
    mainWindow?.webContents.send('backend-error', log);
    appendDesktopLog('ERROR', `[Backend Error] ${log}`);
  });

  child.on('close', (code) => {
    if (backendHealthyResetTimer) {
      clearTimeout(backendHealthyResetTimer);
      backendHealthyResetTimer = null;
    }
    if (intentionalBackendShutdown || gracefulQuitStarted) {
      clearBackendQuitTimer();
    }
    appendDesktopLog('WARN', `Backend process exited with code ${String(code)}`);
    if (!intentionalBackendShutdown && backendRestartAttempts < MAX_BACKEND_RESTART_ATTEMPTS) {
      backendRestartAttempts += 1;
      appendDesktopLog(
        'WARN',
        `Restarting backend after unexpected exit (${backendRestartAttempts}/${MAX_BACKEND_RESTART_ATTEMPTS}).`,
      );
      if (backendRestartTimer) {
        clearTimeout(backendRestartTimer);
      }
      backendRestartTimer = setTimeout(() => {
        backendRestartTimer = null;
        startBackend();
      }, 1500);
      return;
    }
    if (!intentionalBackendShutdown && backendRestartAttempts >= MAX_BACKEND_RESTART_ATTEMPTS) {
      mainWindow?.webContents.send(
        'backend-error',
        `Backend exited repeatedly and will not restart automatically. Last exit code: ${String(code)}`,
      );
    }
  });
}

// (This tool call is strictly for deleting the old block, so empty replacement or comments)
// Old app.on('ready') removed because it is now handled above with protocol registration.


app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit();
  }
});

app.on('before-quit', (event) => {
  if (gracefulQuitStarted || !backendProcess || backendProcess.exitCode !== null) {
    clearAllDesktopTimers();
    return;
  }
  event.preventDefault();
  gracefulQuitStarted = true;
  intentionalBackendShutdown = true;
  if (backendRestartTimer) {
    clearTimeout(backendRestartTimer);
    backendRestartTimer = null;
  }
  if (backendHealthyResetTimer) {
    clearTimeout(backendHealthyResetTimer);
    backendHealthyResetTimer = null;
  }
  clearBackendQuitTimer();
  backendQuitTimer = setTimeout(() => {
    backendQuitTimer = null;
    terminateBackendProcess(backendProcess);
    app.quit();
  }, shutdownTiming.terminationMs + 2000);
  backendQuitTimer.unref?.();

  void runBoundedShutdown(
    () => notifyBackendLifecycleEvent('shutdown'),
    () => {
      terminateBackendProcess(backendProcess);
    },
    shutdownTiming.terminationMs,
  ).finally(() => {
    clearBackendQuitTimer();
    app.quit();
  });
});

app.on('quit', () => {
  clearAllDesktopTimers();

  if (backendProcess) {
    console.log('Terminating Python backend...');
    terminateBackendProcess(backendProcess);
    appendDesktopLog('INFO', 'Backend process termination requested.');
  }
});

app.on('activate', () => {
  if (mainWindow === null) {
    createWindow();
  }
});

// IPC Handlers
ipcMain.handle('ping', (event, ...args: unknown[]) => {
  assertTrustedIpcInvoke(event, 'ping', args);
  return 'pong';
});

ipcMain.handle('get-backend-status', (event, ...args: unknown[]) => {
  assertTrustedIpcInvoke(event, 'get-backend-status', args);
  return backendProcess ? (backendProcess.exitCode === null ? 'running' : 'stopped') : 'not_started';
});

ipcMain.handle('get-db-status', async (event, ...args: unknown[]) => {
  assertTrustedIpcInvoke(event, 'get-db-status', args);
  if (!backendProcess || backendProcess.exitCode !== null) {
    return { status: 'offline', phase: 'stopped', services: {}, chroma_collections: {}, redis_ping_ms: null, object_store_buckets: {}, memory_vertices: 0, memory_edges: 0, last_recall_timestamp: null };
  }

  try {
    const response = await desktopFetch(backendUrl('/api/v1/system/diagnostics/health'));
    const payload = await responseJson<{
      runtime?: {
        phase?: string;
        ready?: boolean;
        services?: Record<string, { state?: string; safe_reason?: string | null }>;
      };
      database?: {
        status?: string;
        chromadb?: { collections?: Record<string, number> };
        redis?: { ping_ms?: number | null };
        object_store?: { buckets?: ObjectStoreBucketStats };
        memory?: StructuredMemoryStats;
      };
    }>(response);
    return {
      status: payload?.runtime?.ready && payload?.database?.status === 'ok' ? 'managed' : 'degraded',
      phase: payload?.runtime?.phase ?? 'unknown',
      services: payload?.runtime?.services ?? {},
      chroma_collections: payload?.database?.chromadb?.collections ?? {},
      redis_ping_ms: payload?.database?.redis?.ping_ms ?? null,
      object_store_buckets: payload?.database?.object_store?.buckets ?? {},
      memory_vertices: payload?.database?.memory?.memory_vertices ?? 0,
      memory_edges: payload?.database?.memory?.memory_edges ?? 0,
      last_recall_timestamp: payload?.database?.memory?.last_recall_timestamp ?? null,
    };
  } catch {
    return { status: 'unavailable', phase: 'unknown', services: {}, chroma_collections: {}, redis_ping_ms: null, object_store_buckets: {}, memory_vertices: 0, memory_edges: 0, last_recall_timestamp: null };
  }
});

ipcMain.handle('quad-analysis-status', async (event, ...args: unknown[]) => {
  assertTrustedIpcInvoke(event, 'quad-analysis-status', args);
  if (!backendProcess || backendProcess.exitCode !== null) {
    return { pod_count: 0, collective_confidence: 0, mode: 'offline' };
  }

  try {
    const response = await desktopFetch(backendUrl('/api/v1/gateway/quad-analysis-status'));
    const payload = await responseJson<{
      pod_count?: number;
      collective_confidence?: number;
      mode?: string;
    }>(response);
    return {
      pod_count: payload?.pod_count ?? 0,
      collective_confidence: payload?.collective_confidence ?? 0,
      mode: payload?.mode ?? 'unknown',
    };
  } catch {
    return { pod_count: 0, collective_confidence: 0, mode: 'unavailable' };
  }
});

ipcMain.handle('dmrf-status', async (event, ...args: unknown[]) => {
  assertTrustedIpcInvoke(event, 'dmrf-status', args);
  if (!backendProcess || backendProcess.exitCode !== null) {
    return { status: 'offline' };
  }

  try {
    const response = await desktopFetch(backendUrl('/api/v1/gateway/dmrf-status'));
    const payload = await responseJson<{
      status?: string;
      tier?: string | null;
      frost_depth?: number | null;
      run_id?: string | null;
      tier_counts?: Record<string, number>;
    }>(response);
    return {
      status: payload?.status ?? 'idle',
      tier: payload?.tier ?? null,
      frost_depth: payload?.frost_depth ?? null,
      run_id: payload?.run_id ?? null,
      tier_counts: payload?.tier_counts ?? {},
    };
  } catch {
    return { status: 'unavailable' };
  }
});

ipcMain.handle('dsqp-persona-profiles', async (event, ...args: unknown[]) => {
  assertTrustedIpcInvoke(event, 'dsqp-persona-profiles', args);
  if (!backendProcess || backendProcess.exitCode !== null) {
    return { success: false, profiles: [], partial: true, failures: { backend: 'offline' } };
  }

  try {
    const response = await desktopFetch(backendUrl('/api/v1/gateway/dsqp-persona-profiles'));
    const payload = await responseJson<{
      success?: boolean;
      profiles?: unknown[];
      partial?: boolean;
      failures?: Record<string, string>;
    }>(response);
    return {
      success: Boolean(payload?.success),
      profiles: Array.isArray(payload?.profiles) ? payload.profiles : [],
      partial: Boolean(payload?.partial),
      failures: payload?.failures ?? {},
    };
  } catch {
    return { success: false, profiles: [], partial: true, failures: { dsqp: 'unavailable' } };
  }
});

ipcMain.handle('network-status', async (event, ...args: unknown[]) => {
  assertTrustedIpcInvoke(event, 'network-status', args);
  if (!backendProcess || backendProcess.exitCode !== null) {
    return { state: 'OFFLINE', last_checked: new Date().toISOString(), active_provider: null, details: {} };
  }

  try {
    const response = await desktopFetch(backendUrl('/api/v1/gateway/network-status'));
    const payload = await responseJson<{
      state?: string;
      last_checked?: string;
      active_provider?: string | null;
      details?: Record<string, unknown>;
    }>(response);
    return {
      state: payload?.state ?? 'DEGRADED',
      last_checked: payload?.last_checked ?? new Date().toISOString(),
      active_provider: payload?.active_provider ?? null,
      details: payload?.details ?? {},
    };
  } catch {
    return { state: 'DEGRADED', last_checked: new Date().toISOString(), active_provider: null, details: {} };
  }
});

ipcMain.handle('local-model-status', async (event, ...args: unknown[]) => {
  assertTrustedIpcInvoke(event, 'local-model-status', args);
  // Compatibility response only. The cloud-only product never probes Ollama
  // or any local model service from idle/background desktop status work.
  return { ollama_available: false, models_installed: [], active_model: null };
});

ipcMain.handle('reasoning-layer-progress', async (event, ...args: unknown[]) => {
  assertTrustedIpcInvoke(event, 'reasoning-layer-progress', args);
  if (!backendProcess || backendProcess.exitCode !== null) {
    return {
      active_run_id: null,
      status: 'offline',
      current_layer: null,
      layer_name: null,
      kas_running: [],
      confidence_so_far: null,
      persona_confidences: [],
      frost_snapshot_count: 0,
      updated_at: new Date().toISOString(),
    };
  }

  try {
    const response = await desktopFetch(backendUrl('/api/v1/trace/live-progress'));
    if (!response.ok) {
      throw new Error(`Backend returned ${response.status}`);
    }
    return await responseJson<Record<string, unknown>>(response);
  } catch {
    return {
      active_run_id: null,
      status: 'unavailable',
      current_layer: null,
      layer_name: null,
      kas_running: [],
      confidence_so_far: null,
      persona_confidences: [],
      frost_snapshot_count: 0,
      updated_at: new Date().toISOString(),
    };
  }
});

ipcMain.handle('ka-execution-feed', async (event, ...args: unknown[]) => {
  assertTrustedIpcInvoke(event, 'ka-execution-feed', args);
  if (!backendProcess || backendProcess.exitCode !== null) {
    return { items: [], limit: 20, updated_at: new Date().toISOString() };
  }

  try {
    const response = await desktopFetch(backendUrl('/api/v1/trace/ka-execution-feed?limit=20'));
    if (!response.ok) {
      throw new Error(`Backend returned ${response.status}`);
    }
    return await responseJson<Record<string, unknown>>(response);
  } catch {
    return { items: [], limit: 20, updated_at: new Date().toISOString() };
  }
});

ipcMain.handle('get-desktop-storage-metrics', async (event, ...args: unknown[]) => {
  assertTrustedIpcInvoke(event, 'get-desktop-storage-metrics', args);
  if (!backendProcess || backendProcess.exitCode !== null) {
    return null;
  }

  const response = await desktopFetch(backendUrl('/api/v1/storage/desktop-metrics'));
  const payload = await responseJson<{ data?: unknown }>(response);
  return payload?.data ?? payload;
});

ipcMain.handle('choose-backup-folder', async (event, ...args: unknown[]) => {
  assertTrustedIpcInvoke(event, 'choose-backup-folder', args);
  const options: OpenDialogOptions = {
    properties: ['openDirectory', 'createDirectory'],
    title: 'Choose DataLogicEngine backup folder',
  };
  const result = mainWindow
    ? await dialog.showOpenDialog(mainWindow, options)
    : await dialog.showOpenDialog(options);
  const selectedPath = result.filePaths[0];
  return result.canceled || !selectedPath
    ? null
    : issuePathCapability(selectedPath, 'backup');
});

ipcMain.handle('choose-ingestion-source', async (event, ...args: unknown[]) => {
  assertTrustedIpcInvoke(event, 'choose-ingestion-source', args);
  const options: OpenDialogOptions = {
    properties: ['openFile', 'openDirectory'],
    title: 'Choose a knowledge file or folder',
  };
  const result = mainWindow
    ? await dialog.showOpenDialog(mainWindow, options)
    : await dialog.showOpenDialog(options);
  const selectedPath = result.filePaths[0];
  return result.canceled || !selectedPath
    ? null
    : issuePathCapability(selectedPath, 'ingestion');
});

ipcMain.handle('run-database-backup', async (event, payload?: unknown, ...args: unknown[]) => {
  assertTrustedIpcSender(event, 'run-database-backup');
  if (args.length > 0) {
    throw new Error('Blocked unexpected IPC payload for channel "run-database-backup"');
  }
  const parsedPayload = payload === undefined ? {} : requireJsonRecord(payload, 'run-database-backup');
  rejectUnknownKeys(parsedPayload, ['target_capability', 'operation_id', 'recovery_secret'], 'run-database-backup');
  const operationId = requiredOperationId(parsedPayload, 'run-database-backup');
  const targetCapability = optionalBoundedString(
    parsedPayload,
    'target_capability',
    'run-database-backup',
    128,
  );
  const recoverySecret = optionalBoundedString(
    parsedPayload,
    'recovery_secret',
    'run-database-backup',
    256,
  );
  if (!recoverySecret || recoverySecret.length < 12) {
    throw new Error('Recovery passphrase must be at least 12 characters.');
  }
  const targetDir = targetCapability
    ? consumePathCapability(targetCapability, 'backup')
    : undefined;

  const response = await withCancellableDesktopOperation(operationId, (signal) =>
    desktopIpcFetch(backendUrl('/api/v1/storage/backup'), 'backup', {
      method: 'POST',
      body: JSON.stringify({ target_dir: targetDir, recovery_secret: recoverySecret }),
      signal,
    }),
  );
  const result = await responseJson<unknown>(response);
  if (!response.ok) {
    throw new Error(`Backup failed with status ${response.status}`);
  }
  const data = responseDataRecord(result, 'run-database-backup');
  if (
    typeof data.artifact_path !== 'string' ||
    typeof data.size_bytes !== 'number' ||
    !data.manifest ||
    typeof data.manifest !== 'object' ||
    Array.isArray(data.manifest)
  ) {
    throw new Error('Backup returned an invalid response contract');
  }
  return data;
});

ipcMain.handle('run-local-ingestion', async (event, payload?: unknown, ...args: unknown[]) => {
  assertTrustedIpcSender(event, 'run-local-ingestion');
  if (args.length > 0) {
    throw new Error('Blocked unexpected IPC payload for channel "run-local-ingestion"');
  }
  const parsedPayload = requireJsonRecord(payload, 'run-local-ingestion');
  rejectUnknownKeys(
    parsedPayload,
    [
      'source_capability',
      'recursive',
      'chunk_size',
      'max_file_bytes',
      'max_total_bytes',
      'max_files',
      'max_pages',
      'max_archive_entries',
      'max_decompressed_bytes',
      'max_archive_depth',
      'parser_timeout_seconds',
      'source_label',
      'async_mode',
      'sync_neo4j',
      'operation_id',
    ],
    'run-local-ingestion',
  );
  const operationId = requiredOperationId(parsedPayload, 'run-local-ingestion');
  const sourceCapability = optionalBoundedString(
    parsedPayload,
    'source_capability',
    'run-local-ingestion',
    128,
  );
  if (!sourceCapability) {
    throw new Error('A selected ingestion source capability is required');
  }
  const sourcePath = consumePathCapability(sourceCapability, 'ingestion');
  const asyncMode = optionalBoolean(parsedPayload, 'async_mode', 'run-local-ingestion', false);
  const requestPayload = {
    path: sourcePath,
    recursive: optionalBoolean(parsedPayload, 'recursive', 'run-local-ingestion', true),
    chunk_size: optionalBoundedInteger(parsedPayload, 'chunk_size', 'run-local-ingestion', 1200, 100, 100_000),
    max_file_bytes: optionalBoundedInteger(
      parsedPayload,
      'max_file_bytes',
      'run-local-ingestion',
      10 * 1024 * 1024,
      1,
      500 * 1024 * 1024,
    ),
    max_total_bytes: optionalBoundedInteger(
      parsedPayload,
      'max_total_bytes',
      'run-local-ingestion',
      100 * 1024 * 1024,
      1,
      1024 * 1024 * 1024,
    ),
    max_files: optionalBoundedInteger(
      parsedPayload,
      'max_files',
      'run-local-ingestion',
      1000,
      1,
      10_000,
    ),
    max_pages: optionalBoundedInteger(
      parsedPayload,
      'max_pages',
      'run-local-ingestion',
      500,
      1,
      10_000,
    ),
    max_archive_entries: optionalBoundedInteger(
      parsedPayload,
      'max_archive_entries',
      'run-local-ingestion',
      10_000,
      1,
      100_000,
    ),
    max_decompressed_bytes: optionalBoundedInteger(
      parsedPayload,
      'max_decompressed_bytes',
      'run-local-ingestion',
      100 * 1024 * 1024,
      1,
      2 * 1024 * 1024 * 1024,
    ),
    max_archive_depth: optionalBoundedInteger(
      parsedPayload,
      'max_archive_depth',
      'run-local-ingestion',
      1,
      0,
      3,
    ),
    parser_timeout_seconds: optionalBoundedInteger(
      parsedPayload,
      'parser_timeout_seconds',
      'run-local-ingestion',
      60,
      1,
      300,
    ),
    source_label: optionalBoundedString(parsedPayload, 'source_label', 'run-local-ingestion', 200),
    ...(asyncMode
      ? { sync_neo4j: optionalBoolean(parsedPayload, 'sync_neo4j', 'run-local-ingestion', false) }
      : {}),
  };
  const endpoint = asyncMode
    ? backendUrl('/api/v1/ingestion/local/async')
    : backendUrl('/api/v1/ingestion/local');
  const response = await withCancellableDesktopOperation(operationId, (signal) =>
    desktopIpcFetch(endpoint, 'ingestion', {
      method: 'POST',
      body: JSON.stringify(requestPayload),
      signal,
    }),
  );
  const result = await responseJson<unknown>(response);
  if (!response.ok) {
    throw new Error(`Local ingestion failed with status ${response.status}`);
  }
  const data = responseDataRecord(result, 'run-local-ingestion');
  if (typeof data.ingestion_id !== 'string') {
    throw new Error('Local ingestion returned an invalid response contract');
  }
  if (asyncMode) {
    if (typeof data.status !== 'string') {
      throw new Error('Async ingestion returned an invalid response contract');
    }
  } else {
    for (const key of ['files_ingested', 'files_rejected', 'chunks_created', 'chunks_indexed']) {
      if (typeof data[key] !== 'number') {
        throw new Error('Local ingestion returned an invalid response contract');
      }
    }
  }
  return data;
});

ipcMain.handle('cancel-desktop-operation', (event, payload?: unknown, ...args: unknown[]) => {
  assertTrustedIpcSender(event, 'cancel-desktop-operation');
  if (args.length > 0) {
    throw new Error('Blocked unexpected IPC payload for channel "cancel-desktop-operation"');
  }
  const parsedPayload = requireJsonRecord(payload, 'cancel-desktop-operation');
  rejectUnknownKeys(parsedPayload, ['operation_id'], 'cancel-desktop-operation');
  const operationId = requiredOperationId(parsedPayload, 'cancel-desktop-operation');
  const controller = activeDesktopOperations.get(operationId);
  if (!controller) {
    return { cancelled: false };
  }
  controller.abort();
  return { cancelled: true };
});

ipcMain.handle('get-update-state', (event, ...args: unknown[]) => {
  assertTrustedIpcInvoke(event, 'get-update-state', args);
  return { ...updateState };
});

ipcMain.handle('check-for-updates', async (event, ...args: unknown[]) => {
  assertTrustedIpcInvoke(event, 'check-for-updates', args);
  if (!updateState.enabled) {
    return { ...updateState };
  }

  try {
    updateState.lastCheckAt = new Date().toISOString();
    await autoUpdater.checkForUpdates();
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    setUpdateState('error', `Update check failed: ${message}`);
  }
  return { ...updateState };
});

ipcMain.handle('download-update', async (event, ...args: unknown[]) => {
  assertTrustedIpcInvoke(event, 'download-update', args);
  if (!updateState.enabled) {
    return { ...updateState };
  }

  if (updateState.status !== 'available') {
    return { ...updateState };
  }

  try {
    await autoUpdater.downloadUpdate();
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    setUpdateState('error', `Update download failed: ${message}`);
  }
  return { ...updateState };
});
