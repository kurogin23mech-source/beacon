import fs from 'node:fs'
import path from 'node:path'

export function readContextUsageForSession(dirPath, me) {
  let names
  try {
    names = fs.readdirSync(dirPath)
  } catch (e) {
    return null
  }
  const ppid = me && Number.isInteger(me.ppid) && me.ppid > 0 ? me.ppid : null
  const parentPid = me && Number.isInteger(me.parentPid) && me.parentPid > 0 ? me.parentPid : null
  let best = null
  for (const name of names) {
    if (!name.endsWith('.json')) continue
    const rec = readRecord(path.join(dirPath, name))
    if (!rec) continue
    let score = 0
    if (ppid !== null && rec.pids.includes(ppid)) score = 2
    else if (parentPid !== null && rec.parentPid === parentPid) score = 1
    if (score === 0) continue
    if (!best || score > best.score ||
        (score === best.score && rec.updatedAt > best.rec.updatedAt)) {
      best = { score, rec }
    }
  }
  return best ? { contextPct: best.rec.contextPct } : null
}

function readRecord(statePath) {
  let raw
  try {
    raw = fs.readFileSync(statePath, 'utf-8')
  } catch (e) {
    return null
  }
  try {
    const obj = JSON.parse(raw)
    if (!obj || typeof obj !== 'object') return null
    const pct = obj.context_pct
    if (!(typeof pct === 'number' && Number.isFinite(pct) && pct >= 0 && pct <= 100)) return null
    const pids = Array.isArray(obj.pids)
      ? obj.pids.filter((p) => Number.isInteger(p) && p > 0)
      : []
    const parentPid = Number.isInteger(obj.parent_pid) && obj.parent_pid > 0 ? obj.parent_pid : null
    const updatedAt = typeof obj.updated_at === 'string' ? obj.updated_at : ''
    return { contextPct: pct, pids, parentPid, updatedAt }
  } catch (e) {
    return null
  }
}
