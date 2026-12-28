// OS and user-profile settings only. Neither Podman nor icacls needs app secrets.
const osKeys = new Set((
  'ALLUSERSPROFILE APPDATA COMMONPROGRAMFILES COMPUTERNAME COMSPEC HOME ' +
  'HOMEDRIVE HOMEPATH LANG LOCALAPPDATA LOGONSERVER NUMBER_OF_PROCESSORS ' +
  'OS PATH PATHEXT PROCESSOR_ARCHITECTURE PROGRAMDATA PROGRAMFILES ' +
  'PROGRAMFILES(X86) PROGRAMW6432 PSMODULEPATH PUBLIC SYSTEMDRIVE SYSTEMROOT ' +
  'TEMP TMP TMPDIR USERDOMAIN USERNAME USERPROFILE WINDIR XDG_CONFIG_HOME ' +
  'XDG_DATA_HOME XDG_RUNTIME_DIR'
).split(' '));

export function helperEnvironment(env: Readonly<Record<string, string | undefined>>): NodeJS.ProcessEnv {
  return {
    NODE_ENV: 'production',
    ...Object.fromEntries(Object.entries(env).filter(([key]) => osKeys.has(key.toUpperCase()))),
  };
}
