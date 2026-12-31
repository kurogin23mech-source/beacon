import fs from 'node:fs'
import path from 'node:path'

function budgetPath(projectRoot) {
  return path.join(projectRoot, '.beacon', 'bus-budget.json')
}

export function readBusBudget(projectRoot) {
  const p = budgetPath(projectRoot)
  if (!fs.existsSync(p)) {
    return { state: 'missing' }
  }
  try {
    const raw = fs.readFileSync(p, 'utf8')
    const parsed = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      return { state: 'corrupt' }
    }
    return { state: 'present', data: parsed }
  } catch (_e) {
    return { state: 'corrupt' }
  }
}

export function isArmed(projectRoot) {
  const read = readBusBudget(projectRoot)
  return read.state === 'present'
    && Number.parseInt(read.data?.total ?? 0, 10) > 0
}

export function consumeBusBudgetOne(projectRoot) {
  const read = readBusBudget(projectRoot)
  if (read.state === 'missing') {
    return { allowed: false, reason: 'not_granted' }
  }
  if (read.state === 'corrupt') {
    return { allowed: false, reason: 'corrupt' }
  }
  const data = read.data
  const total = Number.parseInt(data.total ?? 0, 10) || 0
  const used = Number.parseInt(data.used ?? 0, 10) || 0
  if (total <= 0) {
    return { allowed: true, budget: { total, used, armed: false } }
  }
  if (used >= total) {
    return {
      allowed: false,
      reason: 'exhausted',
      budget: { total, used, armed: true },
    }
  }
  const next = { ...data, used: used + 1 }
  try {
    fs.writeFileSync(budgetPath(projectRoot), JSON.stringify(next, null, 2), 'utf8')
  } catch (_e) {
    return { allowed: false, reason: 'corrupt' }
  }
  return {
    allowed: true,
    budget: { total: next.total, used: next.used, armed: true },
  }
}

export function refundBusBudgetOne(projectRoot) {
  const read = readBusBudget(projectRoot)
  if (read.state !== 'present') {
    return { refunded: false }
  }
  const data = read.data
  const total = Number.parseInt(data.total ?? 0, 10) || 0
  const used = Number.parseInt(data.used ?? 0, 10) || 0
  if (total <= 0 || used <= 0) {
    return { refunded: false, budget: { total, used, armed: total > 0 } }
  }
  const next = { ...data, used: used - 1 }
  try {
    fs.writeFileSync(budgetPath(projectRoot), JSON.stringify(next, null, 2), 'utf8')
  } catch (_e) {
    return { refunded: false }
  }
  return {
    refunded: true,
    budget: { total: next.total, used: next.used, armed: true },
  }
}


export function refuseMessage(reason, budget) {
  if (reason === 'not_granted') {
    return (
      'reply refused: bus budget not granted. ' +
      'Run `beacon bus budget grant --turns N` to authorize N auto-replies, ' +
      'then retry.'
    )
  }
  if (reason === 'exhausted') {
    const b = budget || {}
    return (
      `reply refused: bus budget exhausted (${b.used || 0}/${b.total || 0} used). ` +
      'Run `beacon bus budget grant --turns N` to re-grant before sending again.'
    )
  }
  return (
    'reply refused: bus budget file is unreadable. ' +
    'Inspect .beacon/bus-budget.json (use `beacon bus budget show`) and ' +
    'run `beacon bus budget grant --turns N` to reset.'
  )
}
