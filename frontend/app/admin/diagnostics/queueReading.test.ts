import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { request } from '@/lib/api/client';
import { readQueue } from './queueReading';

vi.mock('@/lib/api/client', () => ({ request: vi.fn() }));

const get = vi.mocked(request);
const now = Date.parse('2027-01-01T12:00:00Z');
const unknown = { state: 'unknown', checkedAt: now, count: null, oldestAt: null, overdue: null };
const job = {
  status: 'queued',
  job_id: 'fedcba98-7654-4321-abcd-000000000001',
  created_at: '2027-01-01T10:00:00.123456',
  expires_at: '2027-01-01T13:00:00',
  request_id: 'private-request',
  error_message: 'private-detail',
};

function page(jobs: unknown[], next: string | null = null) {
  return { jobs, next_cursor: next };
}

function batch(index: number) {
  return Array.from({ length: 200 }, (_, offset) => ({
    ...job,
    job_id: 'fedcba98-7654-4321-abcd-' + String(1000 - index * 200 - offset).padStart(12, '0'),
  }));
}

describe('local queue diagnostics', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(now);
    get.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('reports an empty queue only on a complete read', async () => {
    get.mockResolvedValueOnce(page([]));
    await expect(readQueue()).resolves.toEqual({
      state: 'empty', checkedAt: now, count: 0, oldestAt: null, overdue: 0,
    });
    expect(get).toHaveBeenCalledExactlyOnceWith('/gateway/runs?status=queued&limit=200', {
      method: 'GET', cache: 'no-store', signal: expect.any(AbortSignal),
    });
  });

  it('preserves the opaque cursor and filter, aggregates tied timestamps, and returns no job details', async () => {
    const cursor = '2027-01-01T10:00:00.123456+00:00|' + job.job_id;
    get.mockResolvedValueOnce(page(batch(0), cursor)).mockResolvedValueOnce(page([{
      ...job, created_at: '2027-01-01T10:00:00.123455', expires_at: '2027-01-01T06:59:59-05:00',
    }]));
    await expect(readQueue()).resolves.toEqual({
      state: 'overdue', checkedAt: now, count: 201, overdue: 1,
      oldestAt: Date.parse('2027-01-01T10:00:00.123Z'),
    });
    const [endpoint] = get.mock.calls[1];
    expect(endpoint).toBe('/gateway/runs?status=queued&limit=200&cursor=' + encodeURIComponent(cursor));
  });

  it.each([
    ['2027-01-01T11:59:59.999999', 'overdue', 1],
    ['2027-01-01T12:00:00', 'overdue', 1],
    ['2027-01-01T12:00:00.000001Z', 'pending', 0],
    ['2027-01-01T14:00:01+02:00', 'pending', 0],
  ])('compares the job deadline %s with the UTC sample time', async (expires_at, state, overdue) => {
    get.mockResolvedValueOnce(page([{ ...job, expires_at }]));
    await expect(readQueue()).resolves.toEqual({
      state, count: 1, oldestAt: Date.parse('2027-01-01T10:00:00.123Z'), checkedAt: now, overdue,
    });
  });

  it.each([
    ['null response', null],
    ['missing cursor', { jobs: [] }],
    ['missing jobs', { next_cursor: null }],
    ['wrong job list', { jobs: {}, next_cursor: null }],
    ['empty continuation', page([], 'more')],
    ['blank cursor', page([job], ' ')],
    ['oversized cursor', page([job], 'x'.repeat(513))],
    ['non-string cursor', { jobs: [job], next_cursor: 1 }],
    ['oversized page', page([...batch(0), job])],
    ['malformed job', page([null])],
    ['missing identity', page([{ ...job, job_id: undefined }])],
    ['wrong status', page([{ ...job, status: 'running' }])],
    ['missing expiry', page([{ ...job, expires_at: undefined }])],
    ['missing creation', page([{ ...job, created_at: null }])],
    ['invalid date', page([{ ...job, created_at: '2026-02-30T10:00:00' }])],
    ['future creation', page([{ ...job, created_at: '2027-01-01T12:00:01' }])],
    ['expiry before creation', page([{ ...job, expires_at: '2026-12-31T10:00:00Z' }])],
    ['duplicate job', page([job, job])],
  ])('leaves the sample unknown on %s', async (_reason, payload) => {
    get.mockResolvedValueOnce(payload);
    await expect(readQueue()).resolves.toEqual(unknown);
    expect(get).toHaveBeenCalledTimes(1);
  });

  it.each([
    ['cursor loop', page(batch(1), 'more')],
    ['overlapping pages', page(batch(0))],
    ['missing final marker', { jobs: batch(1) }],
    ['disappearing continuation', page([])],
  ])('discards the entire sample on a %s', async (_reason, payload) => {
    get.mockResolvedValueOnce(page(batch(0), 'more')).mockResolvedValueOnce(payload);
    await expect(readQueue()).resolves.toEqual(unknown);
    expect(get).toHaveBeenCalledTimes(2);
  });

  it('does not log, persist or return private data from a partial read or exception', async () => {
    const log = vi.spyOn(console, 'error');
    const save = vi.spyOn(localStorage, 'setItem');
    get.mockResolvedValueOnce(page([job], 'more')).mockRejectedValueOnce(new Error('private-detail'));
    await expect(readQueue()).resolves.toEqual(unknown);
    expect(log).not.toHaveBeenCalled();
    expect(save).not.toHaveBeenCalled();
  });

  it.each([true, false])('stops at five pages, complete = %s', async (complete) => {
    for (let i = 0; i < 5; i++) {
      get.mockResolvedValueOnce(page(batch(i), complete && i === 4 ? null : String(i + 1)));
    }
    await expect(readQueue()).resolves.toEqual(complete ? {
      state: 'pending', checkedAt: now, count: 1000, overdue: 0,
      oldestAt: Date.parse('2027-01-01T10:00:00.123Z'),
    } : unknown);
    expect(get).toHaveBeenCalledTimes(5);
  });

  it('bounds the whole traversal even if the last request ignores cancellation', async () => {
    get.mockImplementationOnce(() => new Promise((resolve) => setTimeout(() => resolve(page([job], 'more')), 4_000)))
      .mockImplementationOnce(() => new Promise(() => {}));
    const result = readQueue();
    await vi.advanceTimersByTimeAsync(5_000);
    expect(get).toHaveBeenCalledTimes(2);
    expect(get.mock.calls[1][1]?.signal?.aborted).toBe(true);
    await expect(result).resolves.toEqual(unknown);
  });

  it('cancels pending work and does not start work after an abort', async () => {
    const controller = new AbortController();
    get.mockImplementationOnce(() => new Promise(() => {}));
    const result = readQueue(controller.signal);
    controller.abort();
    await expect(result).resolves.toEqual(unknown);
    await expect(readQueue(controller.signal)).resolves.toEqual(unknown);
    expect(get).toHaveBeenCalledTimes(1);
    expect(get.mock.calls[0][1]?.signal?.aborted).toBe(true);
    expect(vi.getTimerCount()).toBe(0);
  });
});
