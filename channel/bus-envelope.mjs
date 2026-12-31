export const TIER_T1 = 'T1'
export const TIER_T5 = 'T5'

export const T5_PING_KEYS = new Set(['ping', 'ack', 'status', 'kind', 'ts'])
export const T5_PING_VALUE_MAX_LEN = 32

export function validateT5Payload(payload) {
  if (payload === null || typeof payload !== 'object' || Array.isArray(payload)) {
    return 'T5 payload must be a dict'
  }
  const keys = Object.keys(payload)
  const extra = keys.filter((k) => !T5_PING_KEYS.has(k))
  if (extra.length > 0) {
    return `T5 payload keys not in allowlist: ${JSON.stringify(extra.sort())}`
  }
  for (const key of keys) {
    const value = payload[key]
    if (typeof value === 'string') {
      if (value.length > T5_PING_VALUE_MAX_LEN) {
        return `T5 payload field "${key}" exceeds ${T5_PING_VALUE_MAX_LEN} chars`
      }
      continue
    }
    if (
      value === null ||
      typeof value === 'number' ||
      typeof value === 'boolean'
    ) {
      continue
    }
    return `T5 payload field "${key}" must be primitive`
  }
  return null
}

export function selectTierForBridge(payload, requestedAction) {
  if (
    !requestedAction &&
    validateT5Payload(payload) === null
  ) {
    return { tier: TIER_T5, actionsAuthorized: [], dataClass: 'free' }
  }
  return { tier: TIER_T1, actionsAuthorized: [], dataClass: 'free' }
}
