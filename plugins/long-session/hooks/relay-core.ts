// The relay's decisions, with no engine calls, so tests can read them directly.

export type Config = {
  enabled: boolean
  threshold: number
  band_size: number
  max_sessions: number
  countdown_seconds: number
}

export const OFF: Config = {
  enabled: false,
  threshold: 150000,
  band_size: 50000,
  max_sessions: 10,
  countdown_seconds: 10,
}

/** What `scripts/relay_info.py check` answers about a handoff file. */
export type Check = { ok: boolean; reason?: string; path?: string; hash?: string; head?: string }

export type Pending = { path: string; hash: string; head: string }

export type Limit = { percentUsed: number; resetsAt?: string }

export type AfterTurn = 'hop' | 'ask' | 'retry' | 'pause' | 'none'

export function parseConfig(text: string): Config {
  try {
    return { ...OFF, ...(JSON.parse(text) as Partial<Config>) }
  } catch {
    return OFF
  }
}

export function parseCheck(text: string): Check {
  try {
    return JSON.parse(text) as Check
  } catch {
    return { ok: false, reason: 'the handoff check did not run' }
  }
}

/** -1 under the threshold, then 0, 1, 2 ... for each band above it. */
export function bandOf(tokens: number, config: Config): number {
  if (tokens < config.threshold) return -1
  return Math.floor((tokens - config.threshold) / Math.max(1, config.band_size))
}

/** What to do when a main turn has ended. */
export function afterTurn(turn: {
  reason: string
  isArmed: boolean
  hasPending: boolean
  hasAsked: boolean
  isLimited: boolean
}): AfterTurn {
  if (!turn.isArmed) return 'none'
  if (turn.reason === 'error') return turn.isLimited ? 'retry' : 'pause'
  if (turn.reason !== 'answer') return 'pause'
  if (turn.hasPending) return 'hop'
  return turn.hasAsked ? 'pause' : 'ask'
}

/** Sessions in a row that ended with the same commit and the same handoff. */
export function staleCount(last: Pending | null, now: Pending, stale: number): number {
  return last !== null && last.hash === now.hash && last.head === now.head ? stale + 1 : 0
}

/** Why the next session must not start, or undefined when it may. */
export function refusal(session: number, stale: number, config: Config): string | undefined {
  if (session >= config.max_sessions) return `reached the limit of ${config.max_sessions} sessions`
  if (stale >= 2) return 'two sessions in a row changed neither a commit nor the handoff'
  return undefined
}

/** When the used-up usage window resets, in milliseconds, or undefined when none is used up. */
export function limitReset(limits: readonly Limit[], now: number): number | undefined {
  const times = limits
    .filter(one => one.percentUsed >= 100 && one.resetsAt !== undefined)
    .map(one => Date.parse(one.resetsAt ?? ''))
    .filter(at => at > now)
  return times.length > 0 ? Math.max(...times) : undefined
}

const RULES =
  'When everything is finished and checked, delete the handoff and call the relay tool with status "done". ' +
  'If only the user can unblock you, call it with status "blocked" and the reason.'

export function armedText(): string {
  return (
    '[long-session relay] The relay is on for this work: when the context gets large you will be asked to ' +
    'hand over to a fresh session, which starts by itself. Do not ask the user to open a new session and do ' +
    `not give them a line to paste. ${RULES}`
  )
}

export function handOverText(tokens: number): string {
  return (
    `[long-session relay: context ~${Math.round(tokens / 1000)}k tokens] This conversation is large. Finish ` +
    'the step you are on, run its checks and commit if this repository commits as it goes. If work remains ' +
    'after that, write the handoff with the `long-session:handoff` skill, call the relay tool with status ' +
    '"continue" and the path of the handoff, and end your turn. The conversation is then cleared and a fresh ' +
    'session continues from the file. Do not start another step first, and do not give the user a line to ' +
    'paste. If the work is nearly done, just finish it.'
  )
}

export function askText(): string {
  return (
    'The turn ended without a call to the relay tool. If work remains that you can do, continue it now. ' +
    'If it is finished, call the relay tool with status "done". If it waits on the user, call it with ' +
    'status "blocked" and the reason.'
  )
}

export function nextText(path: string, session: number, config: Config): string {
  return (
    `This is session ${session} (of at most ${config.max_sessions}) of a relay the user turned on. The ` +
    `previous conversation was cleared on purpose. Read ${path} and continue its remaining work in order, ` +
    `within what the user already approved there. ${RULES}`
  )
}

export function retryText(): string {
  return 'The usage limit that stopped the last turn should have reset. Continue the work where it stopped.'
}
