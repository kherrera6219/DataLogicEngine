/**
 * Debugging switches the packaged app must refuse.
 *
 * `--remote-debugging-port` / `--remote-debugging-pipe` open a Chrome DevTools
 * endpoint that any local process can attach to, read the renderer, and call
 * the loopback backend with the signed desktop session. Electron fuses
 * (electron-builder.yml `electronFuses`) cover Node's `--inspect` family, but
 * not these Chromium switches, so the main process checks them at startup.
 */
export const FORBIDDEN_PACKAGED_SWITCHES = [
  'remote-debugging-port',
  'remote-debugging-pipe',
  'remote-debugging-address',
  'remote-allow-origins',
  'inspect',
  'inspect-brk',
  'inspect-port',
  'inspect-publish-uid',
] as const;

/** Return the forbidden switches present in a command line, in the order given. */
export function forbiddenDebugSwitches(
  argv: readonly string[],
  hasSwitch?: (name: string) => boolean,
): string[] {
  const found = new Set<string>();
  for (const arg of argv) {
    const match = /^--?([a-z-]+)(?:=.*)?$/i.exec(arg);
    if (!match) continue;
    const name = match[1].toLowerCase();
    if ((FORBIDDEN_PACKAGED_SWITCHES as readonly string[]).includes(name)) found.add(name);
  }
  if (hasSwitch) {
    for (const name of FORBIDDEN_PACKAGED_SWITCHES) {
      if (hasSwitch(name)) found.add(name);
    }
  }
  return [...found];
}
