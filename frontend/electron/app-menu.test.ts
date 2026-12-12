import { describe, expect, it } from 'vitest';
import type { MenuItemConstructorOptions } from 'electron';
import { buildAppMenuTemplate } from './app-menu';

function roles(template: MenuItemConstructorOptions[]): string[] {
  return template.flatMap((item) => [
    ...(item.role ? [String(item.role)] : []),
    ...(Array.isArray(item.submenu) ? roles(item.submenu) : []),
  ]);
}

describe('buildAppMenuTemplate', () => {
  it('offers no developer tools or force reload in the installed app', () => {
    const installed = roles(buildAppMenuTemplate(false));
    expect(installed).not.toContain('toggleDevTools');
    expect(installed).not.toContain('forceReload');
    expect(installed).toEqual(expect.arrayContaining(['quit', 'copy', 'paste', 'reload', 'zoomIn']));
  });

  it('keeps developer tools in development builds', () => {
    expect(roles(buildAppMenuTemplate(true))).toEqual(expect.arrayContaining(['toggleDevTools', 'forceReload']));
  });
});
