import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'

export const DEFAULT_PROFILE = 'default'
export const DEFAULT_API_URL = 'https://beacon-ai.dev'

const PROFILE_NAME_RE = /^[a-z0-9][a-z0-9-]{0,62}$/

export class ProfileError extends Error {}

export function validateProfileName(name) {
  if (typeof name !== 'string' || !PROFILE_NAME_RE.test(name)) {
    throw new ProfileError(
      `Invalid profile name ${JSON.stringify(name)}: must be 1-63 chars, ` +
      `lowercase alphanumeric with hyphens, starting with alphanumeric`
    )
  }
}

function beaconHome(env = process.env) {
  return env.BEACON_HOME || path.join(os.homedir(), '.beacon')
}

function safeReadJson(p) {
  try {
    const txt = fs.readFileSync(p, 'utf8')
    const v = JSON.parse(txt)
    return (v && typeof v === 'object' && !Array.isArray(v)) ? v : {}
  } catch {
    return {}
  }
}

function readCwdCloudJson(cwd) {
  return safeReadJson(path.join(cwd, '.beacon', 'cloud.json'))
}

function profileDir(name, env = process.env) {
  return path.join(beaconHome(env), 'profiles', name)
}

function legacyCredentialsPath(env = process.env) {
  return path.join(beaconHome(env), 'credentials.json')
}

export function resolveProfileName({
  cliArg = null,
  cwd = process.cwd(),
  env = process.env,
} = {}) {
  if (cliArg) {
    validateProfileName(cliArg)
    return cliArg
  }
  if (env.BEACON_PROFILE) {
    validateProfileName(env.BEACON_PROFILE)
    return env.BEACON_PROFILE
  }
  const cloud = readCwdCloudJson(cwd)
  if (cloud.profile) {
    validateProfileName(cloud.profile)
    return cloud.profile
  }
  return DEFAULT_PROFILE
}

function resolveApiUrl(profileConfig, cwd, env) {
  if (env.BEACON_API_URL) return String(env.BEACON_API_URL).replace(/\/$/, '')
  const cloud = readCwdCloudJson(cwd)
  if (cloud.api_url) return String(cloud.api_url).replace(/\/$/, '')
  if (profileConfig.api_url) return String(profileConfig.api_url).replace(/\/$/, '')
  return DEFAULT_API_URL
}

export function loadProfile(name, {
  cwd = process.cwd(),
  env = process.env,
} = {}) {
  validateProfileName(name)
  const pdir = profileDir(name, env)
  const profileConfig = safeReadJson(path.join(pdir, 'profile.json'))
  const apiUrl = resolveApiUrl(profileConfig, cwd, env)
  const credentialsPath = path.join(pdir, 'credentials.json')
  const firebaseConfigPath = path.join(pdir, 'firebase_config.json')
  return {
    name,
    apiUrl,
    credentialsPath,
    firebaseConfigPath: fs.existsSync(firebaseConfigPath) ? firebaseConfigPath : null,
    backendType: String(profileConfig.backend_type || 'gcp'),
  }
}

export function resolveActiveProfile({
  cliArg = null,
  cwd = process.cwd(),
  env = process.env,
} = {}) {
  const name = resolveProfileName({ cliArg, cwd, env })
  return loadProfile(name, { cwd, env })
}

export function loadToken(profile, { env = process.env } = {}) {
  if (env.BEACON_AUTH_TOKEN) return env.BEACON_AUTH_TOKEN
  const c = safeReadJson(profile.credentialsPath)
  if (c.token || c.id_token) return c.token || c.id_token
  if (profile.name === DEFAULT_PROFILE) {
    const legacy = safeReadJson(legacyCredentialsPath(env))
    return legacy.token || legacy.id_token || ''
  }
  return ''
}

export function loadEmail(profile, { env = process.env } = {}) {
  if (env.BEACON_USER_EMAIL) return env.BEACON_USER_EMAIL
  const c = safeReadJson(profile.credentialsPath)
  if (c.email) return String(c.email)
  if (profile.name === DEFAULT_PROFILE) {
    const legacy = safeReadJson(legacyCredentialsPath(env))
    return legacy.email ? String(legacy.email) : ''
  }
  return ''
}
