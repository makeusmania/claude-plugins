// finish-line: when the work should be done, beside the model and the usage limits.
//
// Claude calls the `eta` tool with the minutes it expects; this shows the time of day under
// the prompt, moves it by the time spent waiting for the user, and keeps estimate and actual
// minutes to correct the next one. The rules are in core.ts. No network, no commands.
import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Job, Meter, Turn } from '../types'
import type { Options, Run } from './core'
import {
  NOTES, addRun, clock, correction, current, dropRuns, endOf, isShown, leftText, levelColor, limitLabel, line,
  modelName, noteFor, parseOptions, parseRuns, parts, place, plan, promptNote, resetText, runOf,
} from './core'

const NAME = 'finish-line'
const TOOL = 'mcp__finish-line__eta'
const IDLE: Turn = { startedAt: 0, isTold: false, waitingSince: 0 }

// Session values, so that a changed setting (which reloads this module) loses nothing.
const jobs = atom({ plugin: 'finish-line', key: 'job' } as const, null as Job | null, { shape: 'job-1' })
const turns = atom({ plugin: 'finish-line', key: 'turn' } as const, IDLE, { shape: 'turn-1' })
const meters = atom(
  { plugin: 'finish-line', key: 'meter' } as const,
  { model: '', effort: '', limits: [] } as Meter,
  { shape: 'meter-1' },
)

let hasTool = false
let hasBackground = false // a background command ran when Claude last stopped
let fresh: Run[] = [] // kept since the user last wrote: taken back if the work moves to a fresh session
let isHandOver = false // another plugin is clearing the conversation

async function addTool($: EngineInterface) {
  if (hasTool) return
  hasTool = true
  await $.tool.register({
    name: 'eta',
    isDeferred: false,
    title: 'Finish time',
    description:
      'Show the user when the current work should be finished. When work will take more than 5 minutes, call ' +
      'this once at its start, in the same message as other tool calls and before any other tool call in it, ' +
      'never alone: calls run in order, and after a slow one the time shows late. Count your own working ' +
      'speed and the waits for tests, builds and agents; leave out time spent waiting for the user. Call it ' +
      'again only when the time left changes a lot, as when the shown time has passed or the user adds work. ' +
      'The time clears by itself when you finish; call this with action "done" when a shown time is for work that is already over.',
    inputSchema: {
      type: 'object',
      properties: {
        action: { type: 'string', enum: ['set', 'done'], description: '"set" (default) shows a time; "done" clears it.' },
        minutes: { type: 'number', description: 'Minutes left from now. Required for "set".' },
        what: { type: 'string', description: 'The work, in a few words.' },
      },
    },
  })
}

async function readMeter($: EngineInterface) {
  const model = await $.session.model()
  const { rateLimits } = await $.session.usage()
  await update($, meters, m => ({ ...m, model, limits: rateLimits.length > 0 ? rateLimits : m.limits }))
}

/** Sessions share the store, so the write is conditional. */
async function changeRuns($: EngineInterface, change: (runs: Run[]) => Run[]) {
  for (let tries = 0; tries < 3; tries += 1) {
    const held = await $.store.get('runs', { isVersioned: true })
    const { isSet } = await $.store.set('runs', change(parseRuns(held.value)), { ifVersion: held.version })
    if (isSet) return
  }
}

/** Keeps the minutes of finished work. */
async function keepRun($: EngineInterface, job: Job, now: number) {
  const run = runOf(job, now)
  fresh.push(run)
  await changeRuns($, runs => addRun(runs, run))
}

/** Ends a wait for the user: the finish time and the turn's start move by its length. */
async function endWait($: EngineInterface) {
  const { waitingSince } = await read($, turns)
  if (waitingSince === 0) return
  const wait = (await $.clock.now()) - waitingSince
  await update($, turns, t => ({ ...t, waitingSince: 0, startedAt: t.startedAt > 0 ? t.startedAt + wait : 0 }))
  await update($, jobs, j => (j === null ? null : { ...j, endAt: j.endAt + wait, waited: j.waited + wait }))
}

function tellDeny($: EngineInterface, deny: string | undefined) {
  if (deny !== undefined) $.ui.toast(`Not changed: ${deny}`)
}

export const register: Register = (on, raw) => {
  const options: Options = parseOptions(raw)

  on('session.start', async ($, e, next) => {
    await $.command.register({ name: NAME, description: 'Show the finish time, model and usage limits, and switch each on or off' })
    // Elsewhere nobody sees a line, so Claude is asked for times only once the panel is opened.
    if (options.hasFinish && e.isInteractive && e.surface === 'terminal') await addTool($)
    await readMeter($)
    $.clock.every(30_000, () => $.ui.invalidate('ui.render'))
    return next(e)
  })

  on('command.run', { command: NAME }, async $ => {
    if (options.hasFinish) await addTool($)
    await readMeter($)
    await $.ui.open({ id: NAME, title: 'Finish Line', focus: true, closeOnEscape: true, rows: 14 })
    return { text: 'Finish Line panel opened.' }
  })

  on('turn.step', async function* ($, e, next) {
    if (e.agentId === undefined) {
      const { model, effort } = await read($, meters)
      const now = e.effort === undefined ? '' : String(e.effort)
      if (model !== e.model || effort !== now) await update($, meters, m => ({ ...m, model: e.model, effort: now }))
    }
    return yield* next(e)
  })

  on('session.measure', async ($, e, next) => {
    if (e.changed.includes('rateLimits')) await update($, meters, m => ({ ...m, limits: e.rateLimits }))
    return next(e)
  })

  on('turn.start', async ($, e, next) => {
    if (e.agentId === undefined) {
      hasBackground = false
      const now = await $.clock.now()
      await update($, turns, () => ({ startedAt: now, isTold: false, waitingSince: 0 }))
    }
    return next(e)
  })

  on('session.state', async ($, e, next) => {
    if (e.status === 'waiting') {
      const now = await $.clock.now()
      await update($, turns, t => (t.waitingSince > 0 || t.startedAt === 0 ? t : { ...t, waitingSince: now }))
    } else {
      await endWait($)
    }
    return next(e)
  })

  on('prompt.submit', async ($, e, next) => {
    if (e.origin.kind === 'composer' || e.origin.kind === 'bridge') fresh = []
    const job = await read($, jobs)
    if (job === null || !options.hasFinish || e.command !== undefined) return next(e)
    if (e.origin.kind !== 'composer' && e.origin.kind !== 'bridge') return next(e)
    const note = promptNote(job, await read($, turns), await $.clock.now())
    return note === undefined ? next(e) : next({ ...e, context: [...(e.context ?? []), note] })
  })

  on('tool.call', async ($, e, next) => {
    const ran = await next(e)
    if (!hasTool || e.agentId !== undefined || e.tool === TOOL || ran.deny !== undefined || ran.isError) return ran
    const word = noteFor(e.tool, await read($, jobs), await read($, turns), await $.clock.now())
    if (word === undefined) return ran
    if (word === 'late') await update($, jobs, j => (j === null ? null : { ...j, isLateTold: true }))
    else await update($, turns, t => ({ ...t, isTold: true }))
    return { ...ran, context: [...(ran.context ?? []), NOTES[word]] }
  })

  on('tool.call', { tool: TOOL }, async ($, e) => {
    if (e.agentId !== undefined) return { deny: 'Only the main conversation has a finish time.' }
    // Switched off in the panel: the tool stays listed until the session ends.
    if (!options.hasFinish) return { result: 'The user has turned finish times off. Do not call this tool again.' }
    const { action, minutes, what } = e as unknown as { action?: string; minutes?: unknown; what?: unknown }
    const now = await $.clock.now()
    const job = await read($, jobs)
    if (action === 'done') {
      await update($, jobs, () => null)
      if (job !== null && !job.isHeld) await keepRun($, job, now)
      return { result: 'Cleared.' }
    }
    const left = Number(minutes)
    if (!(left > 0 && left < 24 * 60)) return { deny: 'minutes must be a number above 0 and below 1440.' }
    const factor = options.isCorrecting ? correction(parseRuns(await $.store.get('runs'))) : 1
    const words = typeof what === 'string' ? what.replace(/\s+/g, ' ').trim().slice(0, 80) : ''
    // Work left over from an earlier turn is not this work.
    await update($, jobs, () => plan(job?.isHeld ? null : job, left, words, now, factor))
    return { result: 'The user now sees a finish time. Go on with the work.' }
  }).catch(() => ({ deny: 'The finish time could not be shown. Go on with the work.' }))

  on('classic.Stop', async ($, e, next) => {
    hasBackground = (e.background_tasks ?? []).length > 0
    return next(e)
  })

  on('turn.complete', async ($, e, next) => {
    const out = await next(e)
    if (e.agentId !== undefined) return out
    await update($, turns, () => IDLE)
    const job = await read($, jobs)
    if (job === null) return out
    if (e.reason === 'answer' && hasBackground) {
      await update($, jobs, j => (j === null ? null : { ...j, isHeld: true }))
      return out
    }
    await update($, jobs, () => null)
    // Held work whose time is long hidden was over before this turn: its minutes would be wrong.
    const now = await $.clock.now()
    if (e.reason === 'answer' && !(job.isHeld && !isShown(job, IDLE, now))) await keepRun($, job, now)
    return out
  })

  // A plugin that clears the conversation goes on with the work in a fresh one: handed over, not
  // finished, so its minutes say nothing. The user's own /clear comes from the engine.
  on('session.load', async ($, e, next) => {
    isHandOver = next.origin.plugin !== 'engine' && e.id === undefined && e.messages?.length === 0
    try {
      return await next(e) // raises session.end once the swap goes ahead
    } finally {
      isHandOver = false
    }
  })

  on('session.end', async ($, e, next) => {
    if (e.reason === 'clear') {
      const taken = fresh
      fresh = []
      if (isHandOver && taken.length > 0) await changeRuns($, runs => dropRuns(runs, taken))
      await update($, jobs, () => null)
      await update($, turns, () => IDLE)
    }
    return next(e)
  })

  on('ui.render', { component: 'StatusLine' }, async ($, e, next) => {
    const { text, columns, maxRows } = e.props
    const mine = line(parts(await read($, meters), await read($, jobs), await read($, turns), options, await $.clock.now()), columns)
    if (mine === '' || maxRows < 1) return next(e)
    return next({ ...e, props: { ...e.props, text: place(text ?? '', mine, columns, maxRows) } })
  })

  on('ui.render', { component: 'Pane', requestId: NAME }, async ($, e) => {
    const { Box, Button, Text } = $.ui.resolve(e)
    const now = await $.clock.now()
    const meter = await read($, meters)
    const job = await read($, jobs)
    const turn = await read($, turns)
    const runs = parseRuns(await $.store.get('runs'))
    const factor = correction(runs)
    const limits = current(meter.limits, now)
    const isTerminal = e.surface === 'terminal'
    const minutes = (n: number) => `${n < 10 ? n : Math.round(n)}m`
    const label = (name: string, isOn: boolean) => `${name}: ${isOn ? 'on' : 'off'}`

    return (
      <Box flexDirection="column" gap={1}>
        <Box flexDirection="column">
          {job !== null && isShown(job, turn, now) ? (
            <Text bold>
              {now > endOf(job, turn, now) ? `~${clock(endOf(job, turn, now))} passed` : `Done ~${clock(endOf(job, turn, now))} (${leftText(endOf(job, turn, now) - now)})`}
              {job.what === '' ? '' : ` · ${job.what}`}
            </Text>
          ) : (
            <Text dimColor>{options.hasFinish ? 'No finish time now. Claude sets one for work over 5 minutes.' : 'Finish times are off.'}</Text>
          )}
          {runs.length > 0 && (
            <Text dimColor>
              Estimated → took: {runs.slice(-5).map(r => `${minutes(r.estimate)} → ${minutes(r.actual)}`).join(', ')}
            </Text>
          )}
          {options.isCorrecting && runs.length > 2 && (
            <Text dimColor>{`Estimates are multiplied by ${factor.toFixed(2)}`}</Text>
          )}
        </Box>
        <Box flexDirection="column">
          <Text>{[modelName(meter.model), meter.effort].filter(w => w !== '').join(' · ')}</Text>
          {limits.map(limit => {
            const percent = Math.floor(limit.percentUsed)
            const color = levelColor(percent)
            const fill = Math.min(100, Math.max(0, percent))
            return (
              <Box gap={1} alignItems="center">
                <Box width={6}><Text>{limitLabel(limit.kind)}</Text></Box>
                <Box width={20} height={isTerminal ? 1 : 0.3} backgroundColor={isTerminal ? 'userMessageBackground' : 'promptBorder'}>
                  {fill > 0 && (
                    <Box width={`${fill}%`} height={isTerminal ? 1 : 0.3} backgroundColor={color === 'red' ? 'error' : color === 'yellow' ? 'warning' : 'success'} />
                  )}
                </Box>
                <Text>{`${percent}%`}</Text>
                {resetText(limit) !== '' && <Text dimColor>{`resets ${resetText(limit)}`}</Text>}
              </Box>
            )
          })}
          {limits.length === 0 && <Text dimColor>No usage limits reported yet (subscriptions only, after a reply).</Text>}
        </Box>
        <Box gap={1} flexWrap="wrap">
          {/* Each key is written out, so that a reader (and the directory's check) sees which settings can change. */}
          <Button
            key="show_finish_time"
            label={label('Finish time', options.hasFinish)}
            onPress={async () => tellDeny($, (await $.config.set({ key: 'finish-line.show_finish_time', value: !options.hasFinish })).deny)}
          />
          <Button
            key="show_model"
            label={label('Model', options.hasModel)}
            onPress={async () => tellDeny($, (await $.config.set({ key: 'finish-line.show_model', value: !options.hasModel })).deny)}
          />
          <Button
            key="show_usage"
            label={label('Usage', options.hasUsage)}
            onPress={async () => tellDeny($, (await $.config.set({ key: 'finish-line.show_usage', value: !options.hasUsage })).deny)}
          />
          <Button
            key="auto_correct"
            label={label('Correct estimates', options.isCorrecting)}
            onPress={async () => tellDeny($, (await $.config.set({ key: 'finish-line.auto_correct', value: !options.isCorrecting })).deny)}
          />
        </Box>
        {isTerminal && <Text dimColor>Tab moves between switches, Enter presses one, Esc closes.</Text>}
      </Box>
    )
  })
}
