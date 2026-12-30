export function buildHeartbeatBody({ nowIso, pollIntervalMs, shutdown = false, transport, declaredState, declaredAt, stateSince, stateDetail, contextPct, where }) {
  const body = {
    last_active: nowIso,
    last_poll_at: nowIso,
    poll_interval_ms: pollIntervalMs,
    shutdown: !!shutdown,
  }
  if (transport !== undefined && transport !== null) body.transport = transport
  if (declaredState && declaredAt) {
    body.declared_state = declaredState
    body.declared_at = declaredAt
    if (stateSince) body.state_since = stateSince
    if (stateDetail) body.state_detail = stateDetail
  }
  if (contextPct !== undefined && contextPct !== null) body.context_pct = contextPct
  if (where && typeof where === 'object') {
    if (where.cwd) body.cwd = where.cwd
    const g = where.git
    if (g && typeof g === 'object'
        && g.branch && g.head_short && g.head_subject) {
      body.git = g
    }
  }
  return body
}

export async function runPollLoopForTest({
  pollOnceFn, putFn, nowFn, pollIntervalMs, iterations,
}) {
  const writes = []
  const pollErrors = []
  const putErrors = []

  const wrappedPut = async (body) => {
    writes.push(body)
    try {
      await putFn(body)
    } catch (e) {
      putErrors.push(e)
    }
  }

  for (let i = 0; i < iterations; i++) {
    try {
      await pollOnceFn()
    } catch (e) {
      pollErrors.push(e)
    }
    await wrappedPut(buildHeartbeatBody({
      nowIso: nowFn(), pollIntervalMs, shutdown: false,
    }))
  }

  await wrappedPut(buildHeartbeatBody({
    nowIso: nowFn(), pollIntervalMs, shutdown: true,
  }))

  return { writes, pollErrors, putErrors }
}
