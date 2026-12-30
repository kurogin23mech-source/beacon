import fs from 'node:fs'

export const STATE_TERMINATED = 'terminated'

export function readStateMarker(markerPath) {
  let raw
  try {
    raw = fs.readFileSync(markerPath, 'utf-8')
  } catch (e) {
    return null
  }
  try {
    const obj = JSON.parse(raw)
    const declaredState = obj && obj.declared_state
    const declaredAt = obj && obj.declared_at
    if (typeof declaredState === 'string' && declaredState &&
        typeof declaredAt === 'string' && declaredAt) {
      const rawSince = obj && obj.state_since
      const stateSince = (typeof rawSince === 'string' && rawSince) ? rawSince : undefined
      const rawDetail = obj && obj.state_detail
      const stateDetail = (typeof rawDetail === 'string' && rawDetail) ? rawDetail : undefined
      return { declaredState, declaredAt, stateSince, stateDetail }
    }
  } catch (e) {
  }
  return null
}
