import { request } from '@/lib/api/client';

export type QueueReading = { checkedAt: number } & (
  | { state: 'unknown'; count: null; oldestAt: null; overdue: null }
  | { state: 'empty'; count: 0; oldestAt: null; overdue: 0 }
  | { state: 'pending' | 'overdue'; count: number; oldestAt: number; overdue: number }
);

// Bound diagnostics work independently of any policy for how long a job may wait.
const PAGE_SIZE = 200;
const MAX_PAGES = 5;
const READ_BUDGET_MS = 5_000;
const UUID = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
const TIMESTAMP = /^(\d{4}-\d\d-\d\d)T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.(\d{1,6}))?(Z|[+-]\d\d:\d\d)?$/;

// SQL timestamps without an offset are UTC. Preserve Python's microseconds for
// tied rows and the expiration boundary, then return milliseconds to the UI.
function epochMicros(value: unknown): number | null {
  if (typeof value !== 'string') return null;
  const match = TIMESTAMP.exec(value);
  if (!match) return null;
  const [, day, fraction = '', zone] = match;
  const millis = Date.parse(zone ? value : value + 'Z');
  if (!Number.isFinite(millis) || new Date(day).toISOString().slice(0, 10) !== day) return null;
  const micros = millis * 1_000 + Number(fraction.padEnd(6, '0').slice(3));
  return Number.isSafeInteger(micros) ? micros : null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/** Sample only queued jobs visible to the current session. Discard partial readings. */
export async function readQueue(signal?: AbortSignal): Promise<QueueReading> {
  const checkedAt = Date.now();
  const unknown: QueueReading = { state: 'unknown', count: null, oldestAt: null, checkedAt, overdue: null };
  if (signal?.aborted) return unknown;

  const controller = new AbortController();
  const abort = () => controller.abort();
  signal?.addEventListener('abort', abort, { once: true });
  const timeout = setTimeout(abort, READ_BUDGET_MS);
  // Session initialization can outlive the fetch signal. Bound that wait too.
  const cancelled = new Promise<null>((resolve) => {
    controller.signal.addEventListener('abort', () => resolve(null), { once: true });
  });
  const params = new URLSearchParams({ status: 'queued', limit: String(PAGE_SIZE) });
  const cursors = new Set<string>();
  let count = 0;
  let overdue = 0;
  let oldest = Infinity;
  let previousId = '';

  try {
    for (let page = 0; page < MAX_PAGES; page++) {
      const data = await Promise.race([
        request<unknown>('/gateway/runs?' + params, {
          method: 'GET', cache: 'no-store', signal: controller.signal,
        }),
        cancelled,
      ]);
      if (controller.signal.aborted || !isRecord(data) || !Array.isArray(data.jobs)) return unknown;
      if (data.jobs.length > PAGE_SIZE || (page > 0 && data.jobs.length === 0)) return unknown;

      for (const job of data.jobs) {
        if (!isRecord(job) || job.status !== 'queued') return unknown;
        if (typeof job.job_id !== 'string' || !UUID.test(job.job_id)) return unknown;
        const id = job.job_id.toLowerCase();
        const created = epochMicros(job.created_at);
        const expires = epochMicros(job.expires_at);
        if (created === null || expires === null || created > checkedAt * 1_000 || expires <= created) return unknown;
        // The gateway orders by (created_at, job_id) descending, including across pages.
        if (created > oldest || (created === oldest && id >= previousId)) return unknown;
        oldest = created;
        previousId = id;
        count++;
        if (expires <= checkedAt * 1_000) overdue++;
      }

      const next = data.next_cursor;
      if (next === null) {
        if (!count) return { state: 'empty', count: 0, oldestAt: null, checkedAt, overdue: 0 };
        return {
          state: overdue ? 'overdue' : 'pending',
          count,
          oldestAt: Math.floor(oldest / 1_000),
          checkedAt,
          overdue,
        };
      }
      if (!data.jobs.length || typeof next !== 'string' || next.length > 512 || !next.trim() || cursors.has(next)) {
        return unknown;
      }
      cursors.add(next);
      params.set('cursor', next);
    }
    return unknown;
  } catch {
    return unknown;
  } finally {
    clearTimeout(timeout);
    signal?.removeEventListener('abort', abort);
  }
}
