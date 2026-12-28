// Budget the HTTP drain, a worker/checkpoint grace period and five serial
// managed-service stops. Pass these exact values into the child process.
export function shutdownBudget(env: Readonly<Record<string, string | undefined>>) {
  function seconds(name: string, fallback: number, minimum: number) {
    const value = Number(env[name] ?? fallback);
    if (!Number.isFinite(value) || value < minimum || value > 300) {
      throw new Error('Invalid shutdown timeout');
    }
    return value;
  }
  const drain = seconds('DLE_DRAIN_TIMEOUT_SECONDS', 5, 0);
  const stop = seconds('DLE_SERVICE_STOP_TIMEOUT_SECONDS', 15, 0.1);
  const total = drain + 10 + 5 * stop;
  return {
    drain, stop, total,
    notificationMs: Math.ceil(total * 1000) + 1000,
    terminationMs: Math.ceil(total * 1000) + 2000,
  };
}

export async function runBoundedShutdown(
  notify: () => Promise<unknown>,
  terminate: () => void,
  timeoutMs = shutdownBudget({}).terminationMs,
): Promise<void> {
  let timeout: NodeJS.Timeout | null = null;
  try {
    await Promise.race([
      notify(),
      new Promise<void>((resolve) => {
        timeout = setTimeout(resolve, timeoutMs);
      }),
    ]);
  } finally {
    if (timeout) {
      clearTimeout(timeout);
    }
    terminate();
  }
}
