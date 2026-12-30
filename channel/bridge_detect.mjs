import fs from 'node:fs'
import path from 'node:path'

export function isPidAlive(pid) {
  if (!Number.isInteger(pid) || pid <= 0) return false
  try {
    process.kill(pid, 0)
    return true
  } catch (e) {
    return !!(e && e.code === 'EPERM')
  }
}

export function claimIsOtherAliveBridge(data, { myPpid, myPid, canonicalSid = '', pidAlive = isPidAlive }) {
  if (!data || typeof data !== 'object') return false
  const pp = Number.isInteger(data.parent_pid) ? data.parent_pid : 0
  const bp = Number.isInteger(data.pid) ? data.pid : 0
  if (!bp || bp === myPid) return false
  if (pp && pp === myPpid) return false
  if (canonicalSid && data.session_id === canonicalSid) return false
  return pidAlive(bp)
}

export function detectOtherAliveBridges({ bridgesDir, legacyPath, myPpid, myPid, canonicalSid = '', pidAlive = isPidAlive, log = () => {} }) {
  const found = []
  const seen = new Set()
  try {
    if (bridgesDir && fs.existsSync(bridgesDir)) {
      for (const f of fs.readdirSync(bridgesDir)) {
        if (!f.endsWith('.json')) continue
        let data
        try {
          data = JSON.parse(fs.readFileSync(path.join(bridgesDir, f), 'utf8'))
        } catch {
          continue
        }
        if (claimIsOtherAliveBridge(data, { myPpid, myPid, canonicalSid, pidAlive })) {
          found.push(data)
          if (data.session_id) seen.add(data.session_id)
        }
      }
    }
  } catch (e) {
    log(`bridges scan failed (non-fatal): ${e.message}`)
  }
  try {
    if (legacyPath && fs.existsSync(legacyPath)) {
      const data = JSON.parse(fs.readFileSync(legacyPath, 'utf8'))
      if (claimIsOtherAliveBridge(data, { myPpid, myPid, canonicalSid, pidAlive }) &&
          !(data && data.session_id && seen.has(data.session_id))) {
        found.push(data)
      }
    }
  } catch {}
  return found
}
