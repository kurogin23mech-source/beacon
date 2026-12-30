export const PRE_APPROVED_CHANNELS = new Set([
  'operation-trigger',
])

export function isPreApprovedChannel(channel) {
  return PRE_APPROVED_CHANNELS.has(String(channel || ''))
}

export const CAT_NORMAL = 'normal_chat'
export const CAT_EXTERNAL = 'external'
export const CAT_ACTION = 'action'
export const CAT_CONFIDENTIAL = 'confidential'

export function sameUser(senderUserId, recipientUserId) {
  const su = String(senderUserId || '').trim().toLowerCase()
  const ru = String(recipientUserId || '').trim().toLowerCase()
  return !!su && su === ru
}

export function classifyOutboundReply({
  channel = '',
  senderProjectId = '',
  recipientProjectId = '',
  actionsAuthorized = null,
  confidential = false,
  senderUserId = '',
  recipientUserId = '',
} = {}) {
  if (confidential) return CAT_CONFIDENTIAL
  if (Array.isArray(actionsAuthorized) && actionsAuthorized.length > 0) {
    return CAT_ACTION
  }
  if (isPreApprovedChannel(channel)) return CAT_NORMAL
  if (
    recipientProjectId && senderProjectId &&
    recipientProjectId !== senderProjectId
  ) {
    if (sameUser(senderUserId, recipientUserId)) return CAT_NORMAL
    return CAT_EXTERNAL
  }
  return CAT_NORMAL
}

export function evaluateOutboundQualGate({ classification, armed }) {
  if (!armed) {
    return { hold: false, category: classification, reason: 'not_armed' }
  }
  if (classification === CAT_NORMAL) {
    return { hold: false, category: classification, reason: CAT_NORMAL }
  }
  return { hold: true, category: classification, reason: `${classification}_needs_human` }
}

export function qualHoldMessage(category) {
  if (category === CAT_EXTERNAL) {
    return (
      'reply held: this is an autonomous cross-project message to another ' +
      "project's bus. armed mode holds外部宛 (external) sends for you to review. " +
      'Send it yourself (e.g. via /beacon-dm-send) if intended.'
    )
  }
  if (category === CAT_CONFIDENTIAL) {
    return (
      'reply held: flagged confidential. armed mode holds 機密 (confidential) ' +
      'sends for you to review before it leaves this session.'
    )
  }
  if (category === CAT_ACTION) {
    return (
      'reply held: this reply carries an authorised action. armed mode holds ' +
      'action付き sends for your approval (a text ping would not be held).'
    )
  }
  return 'reply held for human review.'
}
