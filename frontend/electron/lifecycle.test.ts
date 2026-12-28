import { afterEach, describe, expect, it, vi } from 'vitest';

import { runBoundedShutdown, shutdownBudget } from './lifecycle';

afterEach(() => {
  vi.useRealTimers();
});

describe('runBoundedShutdown', () => {
  it('preserves a healthy four-second drain and applies distinct stop budgets', async () => {
    vi.useFakeTimers();
    const budget = shutdownBudget({ DLE_SERVICE_STOP_TIMEOUT_SECONDS: '2' });
    expect(budget.notificationMs).toBeGreaterThan(5000 + 5 * 2000);
    expect(budget.terminationMs).toBeGreaterThan(budget.notificationMs);
    const terminate = vi.fn();
    const close = runBoundedShutdown(
      () => new Promise(resolve => setTimeout(resolve, 4000)), terminate, budget.terminationMs,
    );
    await vi.advanceTimersByTimeAsync(3900);
    expect(terminate).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(100);
    await close;
    expect(terminate).toHaveBeenCalledOnce();
    expect(() => shutdownBudget({ DLE_DRAIN_TIMEOUT_SECONDS: 'NaN' })).toThrow();
  });
  it('forces cleanup when an active backend request does not drain in time', async () => {
    vi.useFakeTimers();
    const terminate = vi.fn();
    const pendingNotification = new Promise<void>(() => undefined);

    const shutdown = runBoundedShutdown(() => pendingNotification, terminate, 2500);
    await vi.advanceTimersByTimeAsync(2500);
    await shutdown;

    expect(terminate).toHaveBeenCalledTimes(1);
  });

  it('cleans up immediately after a graceful lifecycle acknowledgement', async () => {
    const terminate = vi.fn();

    await runBoundedShutdown(async () => true, terminate, 2500);

    expect(terminate).toHaveBeenCalledTimes(1);
  });
});
