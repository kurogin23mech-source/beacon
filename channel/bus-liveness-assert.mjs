export function livenessAssertionStale(lastHeartbeatOkAt, now, limitMs) {
  if (!Number.isFinite(lastHeartbeatOkAt) || !Number.isFinite(now)) return false
  if (!Number.isFinite(limitMs) || limitMs <= 0) return false
  return (now - lastHeartbeatOkAt) > limitMs
}

export function isOrphanedBridge(platform, initialPpid, currentPpid) {
  if (platform === 'win32') return false
  if (initialPpid === 1) return false
  if (!Number.isFinite(initialPpid) || !Number.isFinite(currentPpid)) return false
  return currentPpid === 1
}
