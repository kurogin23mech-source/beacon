import fs from 'node:fs'

export const LOCAL_SESSION_DEBOUNCE_MS = 60_000

export function createLocalSessionHeartbeat({
  sessionJsonPath,
  log,
  debounceMs = LOCAL_SESSION_DEBOUNCE_MS,
} = {}) {
  let lastWriteAtMs = 0

  return function updateLocalSessionLastActive(nowIso, { force = false } = {}) {
    try {
      const nowMs = Date.now()
      if (!force && nowMs - lastWriteAtMs < debounceMs) {
        return { skipped: 'debounce' }
      }
      const raw = fs.readFileSync(sessionJsonPath, 'utf-8')
      const data = JSON.parse(raw)
      if (data.last_active === nowIso) {
        lastWriteAtMs = nowMs
        return { skipped: 'unchanged' }
      }
      data.last_active = nowIso
      const tmp = sessionJsonPath + '.tmp'
      fs.writeFileSync(tmp, JSON.stringify(data, null, 2) + '\n')
      fs.renameSync(tmp, sessionJsonPath)
      lastWriteAtMs = nowMs
      return { written: true, last_active: nowIso }
    } catch (e) {
      if (log) log(`local session.json heartbeat write failed (non-fatal): ${e.message}`)
      return { error: e.message }
    }
  }
}
