// The rules of finish-line, as plain functions: no `$`, no clock of their own.
import type { Job, Limit, Meter, Turn } from '../types'

export type Run = { estimate: number; actual: number } // minutes
export type Options = {
  hasFinish: boolean
  hasModel: boolean
  hasUsage: boolean
  usageFrom: number
  isCorrecting: boolean
}
export type Part = { text: string; short: string; color?: 'yellow' | 'red' }

export const MINUTE = 60_000
export const LONG_WORK = 5 * MINUTE // work past this should have a finish time
const HIDE_AFTER = 60 * MINUTE // a time this far past says nothing
const KEPT_RUNS = 20
const USED_RUNS = 5
const NEEDED_RUNS = 3
const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
const LABELS: Record<string, string> = { five_hour: '5h', seven_day: '7d', spend_limit: 'spend' }

export function parseOptions(raw: Record<string, unknown>): Options {
  const from = Number(raw['usage_from'] ?? 0)
  return {
    hasFinish: raw['show_finish_time'] !== false,
    hasModel: raw['show_model'] !== false,
    hasUsage: raw['show_usage'] !== false,
    usageFrom: Number.isFinite(from) ? from : 0,
    isCorrecting: raw['auto_correct'] !== false,
  }
}

const two = (n: number) => String(n).padStart(2, '0')

/** The time of day on this computer: 16:40. */
export function clock(ms: number): string {
  const d = new Date(ms)
  return `${two(d.getHours())}:${two(d.getMinutes())}`
}

/** Minutes from now to then, rounded up: 23m, 1h 05m. */
export function leftText(ms: number): string {
  const minutes = Math.max(1, Math.ceil(ms / MINUTE))
  return minutes < 60 ? `${minutes}m` : `${Math.floor(minutes / 60)}h ${two(minutes % 60)}m`
}

/** claude-opus-5-6 -> Opus 5.6; anything else stays as it is. */
export function modelName(id: string): string {
  const [, family, major, minor] = /^claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-\d{8})?(?:\[.*\])?$/.exec(id) ?? []
  if (family === undefined || major === undefined) return id
  return `${family.charAt(0).toUpperCase()}${family.slice(1)} ${major}${minor === undefined ? '' : `.${minor}`}`
}

export const limitLabel = (kind: string) => LABELS[kind] ?? kind

export function resetText(limit: Limit): string {
  const at = Date.parse(limit.resetsAt ?? '')
  if (Number.isNaN(at)) return ''
  return limit.kind === 'five_hour' ? clock(at) : `${DAYS[new Date(at).getDay()]} ${clock(at)}`
}

/** Limits whose window has not reset since they were read. */
export function current(limits: readonly Limit[], now: number): Limit[] {
  return limits.filter(l => !(Date.parse(l.resetsAt ?? '') <= now))
}

export function levelColor(percent: number): 'yellow' | 'red' | undefined {
  return percent >= 90 ? 'red' : percent >= 70 ? 'yellow' : undefined
}

/** What to multiply an estimate by: the middle actual/estimate of the last runs. */
export function correction(runs: readonly Run[]): number {
  const ratios = runs.slice(-USED_RUNS).map(r => r.actual / r.estimate).sort((a, b) => a - b)
  if (ratios.length < NEEDED_RUNS) return 1
  const mid = ratios.length >> 1
  const middle = ratios.length % 2 === 1 ? ratios[mid]! : (ratios[mid - 1]! + ratios[mid]!) / 2
  return Math.min(10, Math.max(0.05, middle))
}

/** What the store held, whatever it was. */
export function parseRuns(raw: unknown): Run[] {
  if (!Array.isArray(raw)) return []
  return raw.filter(r => r !== null && typeof r === 'object' && r.estimate > 0 && r.actual > 0)
    .map(r => ({ estimate: Number(r.estimate), actual: Number(r.actual) }))
}

export function addRun(runs: readonly Run[], run: Run): Run[] {
  return [...runs, run].slice(-KEPT_RUNS)
}

/** The runs without those taken back: for each, the last equal one goes. */
export function dropRuns(runs: readonly Run[], taken: readonly Run[]): Run[] {
  const left = [...runs]
  for (const run of taken) {
    const at = left.findLastIndex(r => r.estimate === run.estimate && r.actual === run.actual)
    if (at >= 0) left.splice(at, 1)
  }
  return left
}

export function runOf(job: Job, now: number): Run {
  const actual = Math.max(0.1, (now - job.startedAt - job.waited) / MINUTE)
  return { estimate: job.estimate, actual: Math.round(actual * 10) / 10 }
}

/** The end of the work, moved by a wait that is still going on. */
export function endOf(job: Job, turn: Turn, now: number): number {
  return job.endAt + (turn.waitingSince > 0 ? now - turn.waitingSince : 0)
}

export const isShown = (job: Job, turn: Turn, now: number) => now - endOf(job, turn, now) <= HIDE_AFTER

/**
 * The work with a new estimate. An estimate made after the shown time passed is
 * taken as it is: the correction has already been wrong for this work.
 */
export function plan(job: Job | null, minutes: number, what: string, now: number, factor: number): Job {
  const isPast = job !== null && now > job.endAt
  return {
    what: what || job?.what || '',
    startedAt: job?.startedAt ?? now,
    endAt: now + minutes * (isPast ? 1 : factor) * MINUTE,
    estimate: job?.estimate ?? minutes,
    waited: job?.waited ?? 0,
    isLateTold: false,
    isHeld: false,
  }
}

/** Which note goes with a tool result, or undefined for none. */
export function noteFor(tool: string, job: Job | null, turn: Turn, now: number): 'plan' | 'long' | 'late' | undefined {
  if (job !== null) return now > job.endAt && !job.isLateTold ? 'late' : undefined
  if (tool === 'ExitPlanMode') return 'plan'
  return turn.startedAt > 0 && !turn.isTold && now - turn.startedAt > LONG_WORK ? 'long' : undefined
}

// Plain facts about what the user sees. When to call the tool is in the tool's own description.
export const NOTES = {
  plan: '[finish-line] The user has approved a plan and sees no finish time for it.',
  long: '[finish-line] This work has run for more than 5 minutes. The user sees no finish time for it.',
  late: '[finish-line] The finish time the user sees has passed.',
}

/** What the user sees as they send a message; undefined once the time is hidden. */
export function promptNote(job: Job, turn: Turn, now: number): string | undefined {
  if (!isShown(job, turn, now)) return undefined
  const end = endOf(job, turn, now)
  const work = job.what === '' ? 'the work under way' : JSON.stringify(job.what)
  return `[finish-line] The user sees a finish time of ${clock(end)} for ${work}${now > end ? ', which has passed' : ''}.`
}

/** The parts of the line, in the order they are drawn. */
export function parts(meter: Meter, job: Job | null, turn: Turn, options: Options, now: number): Part[] {
  const out: Part[] = []
  if (options.hasModel && meter.model !== '') {
    const name = modelName(meter.model)
    out.push({ text: meter.effort === '' ? name : `${name} ${meter.effort}`, short: '' })
  }
  if (options.hasUsage) {
    for (const limit of current(meter.limits, now)) {
      const percent = Math.floor(limit.percentUsed)
      if (percent < options.usageFrom) continue
      const short = `${limitLabel(limit.kind)} ${percent}%`
      const reset = resetText(limit)
      const color = levelColor(percent)
      out.push({ text: reset === '' ? short : `${short} (${reset})`, short, ...(color && { color }) })
    }
  }
  if (options.hasFinish && job !== null && isShown(job, turn, now)) {
    const end = endOf(job, turn, now)
    const short = now > end ? `~${clock(end)} passed` : `done ~${clock(end)}`
    out.push({ text: now > end ? short : `${short} (${leftText(end - now)})`, short, ...(now > end && { color: 'yellow' as const }) })
  }
  return out
}

const SGR = { yellow: '\x1b[33m', red: '\x1b[31m' }
const paint = (text: string, color?: 'yellow' | 'red') => (color ? `${SGR[color]}${text}\x1b[39m` : text)

/** The parts as one line that fits: without reset times and minutes left, then without the model, then the finish time alone. */
export function line(list: readonly Part[], columns: number): string {
  const shapes = [
    list.map(p => ({ text: p.text, color: p.color })),
    list.map(p => ({ text: p.short || p.text, color: p.color })),
    list.filter(p => p.short !== '').map(p => ({ text: p.short, color: p.color })),
    list.slice(-1).map(p => ({ text: p.short || p.text, color: p.color })),
  ]
  const fits = shapes.find(s => s.map(p => p.text).join(' · ').length <= columns) ?? []
  return fits.map(p => paint(p.text, p.color)).join(' · ')
}

const ESCAPES = /\x1b\[[0-9;:]*m|\x1b\]8;[^\x07\x1b]*(?:\x07|\x1b\\)/g
const EMOJI_STYLE = /\p{Emoji}\ufe0f/gu // drawn as a picture, two columns wide
const NO_WIDTH = /[\p{Mn}\p{Me}\p{Cf}]/u
const WIDE = /[\u1100-\u115f\u2e80-\u303e\u3041-\ua4cf\uac00-\ud7a3\uf900-\ufaff\ufe30-\ufe6f\uff00-\uff60\uffe0-\uffe6\u{20000}-\u{3fffd}]|\p{Emoji_Presentation}/u

/** The terminal columns a text takes, its colors and links left out. */
export function widthOf(text: string): number {
  let width = 0
  for (const char of text.replace(ESCAPES, '').replace(EMOJI_STYLE, '__')) width += NO_WIDTH.test(char) ? 0 : WIDE.test(char) ? 2 : 1
  return width
}

// Columns kept free. `columns` counts the padding of the user's status line setting, which a
// plugin cannot read: this has room for a padding of 2 on each side.
const EDGE = 4
const MIN_GAP = 3

/** The user's status line with this one at its right end; below it when there is no room or it has more rows. */
export function place(theirs: string, mine: string, columns: number, maxRows: number): string {
  if (theirs === '') return mine
  const rows = theirs.split('\n').length
  const gap = columns - EDGE - widthOf(theirs) - widthOf(mine)
  if (rows === 1 && gap >= MIN_GAP) return `${theirs}${' '.repeat(gap)}${mine}`
  return `${theirs}${rows >= maxRows ? ' · ' : '\n'}${mine}`
}
