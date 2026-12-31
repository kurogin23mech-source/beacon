export const TERM_PROGRAM_KINDS = Object.freeze({
  'Apple_Terminal': 'apple-terminal',
  'iTerm.app': 'iterm2',
})

export const RAW_TERMINAL_PREFIX = 'terminal:'

export function harnessKindFromEnv(env) {
  const e = env || {}
  if (e.VSCODE_PID || e.VSCODE_IPC_HOOK) return 'vscode-ext'
  if (e.JETBRAINS_IDE) return 'jetbrains-ext'
  if (e.TAURI_PLATFORM) return 'desktop-app'
  const term = String(e.TERM_PROGRAM || '').trim()
  if (!term) return 'terminal'
  if (Object.prototype.hasOwnProperty.call(TERM_PROGRAM_KINDS, term)) {
    return TERM_PROGRAM_KINDS[term]
  }
  return `${RAW_TERMINAL_PREFIX}${term}`
}
