export const CHANNEL_TO_SKILL = Object.freeze({
  'operation-trigger': '/beacon-operation-execute',
})

function _buildOperationActionContent(evt) {
  const payload = (evt && evt.payload) || {}
  const opId = String(payload.op_id || '?')
  const specDocId = String(payload.spec_doc_id || '')
  const triggerName = String(payload.trigger_name || '')
  const eventId = String((evt && evt.event_id) || '?')
  const lines = [
    '## AUTONOMOUS ACTION — operation autonomy active',
    '',
    '以下の operation-trigger event は `bus_auto_execute_channels` allowlist に登録済 (= 人間 opt-in 済) のため、**確認を取らず autonomous に実行する**。',
    'Run this autonomously without asking the user first.',
    '',
    `- event_id: ${eventId}`,
    `  - op_id: ${opId}`,
  ]
  if (specDocId) lines.push(`  - spec_doc_id: ${specDocId}`)
  if (triggerName) lines.push(`  - trigger_name: ${triggerName}`)
  lines.push(`  - launch: \`/beacon-operation-execute ${opId}\`  (no confirmation prompt)`)
  lines.push('')
  lines.push('budget が枯渇していたら Skill 側 (Step 4.5) が自動で停止 → incident open → note 残しに降格する。')
  return lines.join('\n')
}

export function buildAutonomousActionContent(evt) {
  return _buildOperationActionContent(evt)
}

export function shouldEmitAutonomousImperative({
  channel,
  delivery,
  autonomousImperativeDisabled,
}) {
  if (autonomousImperativeDisabled) return false
  if (delivery !== 'auto-execute') return false
  if (!Object.prototype.hasOwnProperty.call(CHANNEL_TO_SKILL, channel)) return false
  return true
}
