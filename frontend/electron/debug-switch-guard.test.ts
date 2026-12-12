import { describe, expect, it } from 'vitest';
import { forbiddenDebugSwitches } from './debug-switch-guard';

describe('forbiddenDebugSwitches', () => {
  it('finds remote debugging and inspector switches in any spelling', () => {
    expect(
      forbiddenDebugSwitches([
        'C:\\Program Files\\DataLogicEngine Desktop\\DataLogicEngine Desktop.exe',
        '--remote-debugging-port=9333',
        '--Remote-Debugging-Pipe',
        '--inspect-brk=9229',
        '-inspect',
      ]),
    ).toEqual(['remote-debugging-port', 'remote-debugging-pipe', 'inspect-brk', 'inspect']);
  });

  it('also trusts what Chromium parsed, which catches switches argv does not show', () => {
    expect(forbiddenDebugSwitches(['app.exe'], (name) => name === 'remote-debugging-port')).toEqual([
      'remote-debugging-port',
    ]);
  });

  it('allows an ordinary launch', () => {
    expect(forbiddenDebugSwitches(['app.exe', '--allow-file-access', 'C:\\data\\remote-debugging-port.txt'])).toEqual([]);
    expect(forbiddenDebugSwitches(['app.exe'], () => false)).toEqual([]);
  });
});
