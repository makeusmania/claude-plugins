import { expect, mock, test } from 'claude-code/testing'

import type { Job, Turn } from '../types'
import {
  LONG_WORK, MINUTE, addRun, clock, correction, current, endOf, leftText, line, modelName, noteFor, parseOptions,
  dropRuns, parseRuns, parts, place, plan, promptNote, runOf, widthOf,
} from './core'

const TOOL = 'mcp__finish-line__eta'
const START = { cwd: '/p', surface: 'terminal', isInteractive: true } as const
const NOON = new Date(2027, 0, 8, 12, 0).getTime() // a Friday, local time
const CLEAR = { reason: 'clear', sessionId: 's1', resume: {} } as const
const IDLE: Turn = { startedAt: 0, isTold: false, waitingSince: 0 }
const ON = parseOptions({})
const job = (more: Partial<Job> = {}): Job => ({
  what: 'build', startedAt: NOON, endAt: NOON + 30 * MINUTE, estimate: 30, waited: 0, isLateTold: false, isHeld: false, ...more,
})
const LIMITS = [
  { kind: 'five_hour', percentUsed: 20.6, resetsAt: new Date(NOON + 90 * MINUTE).toISOString() },
  { kind: 'seven_day', percentUsed: 91, resetsAt: new Date(NOON + 24 * 60 * MINUTE).toISOString() },
]
const METER = { model: 'claude-opus-5-6', effort: 'high', limits: LIMITS }
const plain = (text: string) => text.replace(/\x1b\[\d+m/g, '')

test('model names', () => {
  expect(modelName('claude-opus-5-6')).toBe('Opus 5.6')
  expect(modelName('claude-haiku-4-5-20251001')).toBe('Haiku 4.5')
  expect(modelName('claude-sonnet-5-20270101')).toBe('Sonnet 5')
  expect(modelName('claude-opus-5-6[1m]')).toBe('Opus 5.6')
  expect(modelName('my-gateway/model')).toBe('my-gateway/model')
})

test('the correction starts at three runs and uses the middle of the last five', () => {
  const run = (estimate: number, actual: number) => ({ estimate, actual })
  expect(correction([])).toBe(1)
  expect(correction([run(60, 15), run(60, 15)])).toBe(1)
  expect(correction([run(60, 15), run(60, 30), run(60, 60)])).toBe(0.5)
  expect(correction([run(1, 9), run(10, 1), run(10, 2), run(10, 3), run(10, 4)])).toBe(0.3)
  expect(correction([run(1, 900), run(10, 1), run(10, 1), run(10, 1), run(10, 2), run(10, 1)])).toBe(0.1)
})

test('what the store held is read with care', () => {
  expect(parseRuns(undefined)).toEqual([])
  expect(parseRuns([null, 3, { estimate: 0, actual: 1 }, { estimate: 5, actual: 2, what: 'x' }])).toEqual([{ estimate: 5, actual: 2 }])
  expect(addRun(Array(20).fill({ estimate: 1, actual: 1 }), { estimate: 2, actual: 2 }).length).toBe(20)
})

test('runs taken back are the last equal ones', () => {
  const [a, b] = [{ estimate: 5, actual: 2 }, { estimate: 9, actual: 1 }]
  expect(dropRuns([a, b, a], [a])).toEqual([a, b])
  expect(dropRuns([a, b], [b, a])).toEqual([])
  expect(dropRuns([b], [a])).toEqual([b])
})

test('an estimate is corrected, and a new one after the time passed is not', () => {
  const first = plan(null, 60, 'x', NOON, 0.25)
  expect(first.endAt).toBe(NOON + 15 * MINUTE)
  expect(first.estimate).toBe(60)
  const later = plan(first, 10, '', NOON + 20 * MINUTE, 0.25)
  expect(later.endAt).toBe(NOON + 30 * MINUTE)
  expect([later.estimate, later.startedAt, later.what]).toEqual([60, NOON, 'x'])
})

test('waits are left out of the end and of what is kept', () => {
  expect(endOf(job(), { ...IDLE, waitingSince: NOON + MINUTE }, NOON + 5 * MINUTE)).toBe(NOON + 34 * MINUTE)
  expect(runOf(job({ waited: 5 * MINUTE }), NOON + 25 * MINUTE)).toEqual({ estimate: 30, actual: 20 })
})

test('when Claude is told', () => {
  const turn = { ...IDLE, startedAt: NOON }
  expect(noteFor('Bash', null, turn, NOON + LONG_WORK)).toBe(undefined)
  expect(noteFor('Bash', null, turn, NOON + LONG_WORK + 1)).toBe('long')
  expect(noteFor('Bash', null, { ...turn, isTold: true }, NOON + 9 * MINUTE)).toBe(undefined)
  expect(noteFor('ExitPlanMode', null, turn, NOON)).toBe('plan')
  expect(noteFor('ExitPlanMode', job(), turn, NOON)).toBe(undefined)
  expect(noteFor('Bash', job(), turn, NOON + 31 * MINUTE)).toBe('late')
  expect(noteFor('Bash', job({ isLateTold: true }), turn, NOON + 31 * MINUTE)).toBe(undefined)
})

test('the line, and what goes first when it is narrow', () => {
  const list = parts(METER, job(), IDLE, ON, NOON)
  const full = 'Opus 5.6 high · 5h 20% (13:30) · 7d 91% (Sat 12:00) · done ~12:30 (30m)'
  expect(plain(line(list, 200))).toBe(full)
  expect(plain(line(list, full.length))).toBe(full)
  expect(plain(line(list, full.length - 1))).toBe('Opus 5.6 high · 5h 20% · 7d 91% · done ~12:30')
  expect(plain(line(list, 40))).toBe('5h 20% · 7d 91% · done ~12:30')
  expect(plain(line(list, 15))).toBe('done ~12:30')
  expect(line(list, 5)).toBe('')
  expect(line(list, 200)).toMatch(/\x1b\[31m7d 91%/)
})

test('the note with a message says what the user sees', () => {
  expect(promptNote(job(), IDLE, NOON)).toBe('[finish-line] The user sees a finish time of 12:30 for "build".')
  expect(promptNote(job(), IDLE, NOON + 40 * MINUTE)).toMatch(/12:30 for "build", which has passed\.$/)
  expect(promptNote(job(), IDLE, NOON + 91 * MINUTE)).toBe(undefined)
})

test('minutes left', () => {
  expect([1, MINUTE, 22.2 * MINUTE, 60 * MINUTE, 65 * MINUTE].map(leftText)).toEqual(['1m', '1m', '23m', '1h 00m', '1h 05m'])
})

test('widths leave out colors and links and count wide characters twice', () => {
  expect(widthOf('\x1b[2m\x1b[38;5;12mab\x1b[0m')).toBe(2)
  expect(widthOf('\x1b]8;;https://example.com\x07ab\x1b]8;;\x07')).toBe(2)
  expect(widthOf('세션 23% │ ⚠')).toBe(12)
  expect(widthOf('日本🚀')).toBe(6)
  expect(widthOf('⚠️ ⚙️ ⏱️')).toBe(8)
})

test('the line goes to the right end when there is room, else below', () => {
  const mine = 'done ~12:30 (30m)'
  const right = place('세션', mine, 80, 5)
  expect([right.startsWith('세션   '), right.endsWith(mine), widthOf(right)]).toEqual([true, true, 76])
  expect(place('세션', mine, 28, 5)).toBe(`세션   ${mine}`)
  expect(place('세션', mine, 27, 5)).toBe(`세션\n${mine}`)
  expect(place('a\nb', mine, 80, 5)).toBe(`a\nb\n${mine}`)
  expect(place('a\nb', mine, 80, 2)).toBe(`a\nb · ${mine}`)
  expect(place('', mine, 80, 5)).toBe(mine)
})

test('parts can be left out, and old readings are', () => {
  const only = parseOptions({ show_model: false, show_usage: false })
  expect(parts(METER, null, IDLE, only, NOON)).toEqual([])
  expect(parts(METER, job(), IDLE, only, NOON + 40 * MINUTE)[0]).toEqual({ text: '~12:30 passed', short: '~12:30 passed', color: 'yellow' })
  expect(parts(METER, job(), IDLE, only, NOON + 91 * MINUTE)).toEqual([])
  expect(parts(METER, null, IDLE, parseOptions({ show_model: false, usage_from: 70 }), NOON).length).toBe(1)
  expect(current(LIMITS, NOON + 100 * MINUTE).map(l => l.kind)).toEqual(['seven_day'])
})

/** The engine beneath the mod: what it answers to the calls the mod makes. */
function engine(on: any, runs: unknown[] = []) {
  const time = mock.clock(on, { now: NOON })
  mock.store(on, { runs })
  const seen = { tools: [] as string[], descriptions: [] as string[], sets: [] as unknown[], opened: 0, swap: async (): Promise<unknown> => undefined }
  on('command.register', () => ({ value: { command: 'finish-line' } }))
  on('tool.register', (_: unknown, e: any) => { seen.tools.push(e.name); seen.descriptions.push(e.description); return { value: { name: TOOL } } })
  on('session.model', () => ({ value: METER.model }))
  on('session.usage', () => ({ value: { startedAt: NOON, context: {}, rateLimits: LIMITS } }))
  on('ui.open', () => { seen.opened += 1; return { value: { isPlaced: true } } })
  on('config.set', (_: unknown, e: any) => { seen.sets.push([e.key, e.value]); return { value: e.value } })
  on('session.start', (_: unknown, e: any) => ({ cwd: e.cwd }))
  on('session.state', (_: unknown, e: any) => ({ status: e.status }))
  on('turn.start', (_: unknown, e: any) => ({ turnId: e.turnId }))
  on('turn.complete', () => ({ text: '' }))
  on('classic.Stop', () => ({}))
  on('prompt.submit', (_: unknown, e: any) => ({ text: e.text }))
  on('session.end', (_: unknown, e: any) => ({ sessionId: e.sessionId }))
  // Only the engine itself can answer with the new id, so the stand-in clears and then says skip.
  on('session.load', async () => {
    await seen.swap()
    return { skip: 'test' }
  })
  on('tool.call', () => ({ result: 'ok' }))
  // Claude Code draws the text a hook hands down, its colors read out of it.
  on('ui.render', { component: 'StatusLine' }, ($: any, e: any) => {
    const { Text } = $.ui.resolve(e)
    return <Text>{plain(e.props.text ?? '')}</Text>
  })
  return { time, seen }
}

const STATUS = {
  plugin: 'finish-line', component: 'StatusLine', requestId: 'status-line', surface: 'terminal',
  props: { text: 'mine', isManaged: false, isWorking: true, maxRows: 5, columns: 120 },
} as const
const PANE = {
  plugin: 'finish-line', component: 'Pane', requestId: 'finish-line',
  props: { title: 'Finish Line', isFocused: true, bodyColumns: 80, placement: 'inline', scroll: { offset: 0, bodyRows: 20 }, view: {} },
} as const
const begin = ($: any) => $.turn.start({ text: 'go', turnId: 't1' })
const finish = ($: any, reason = 'answer') => $.turn.complete({ turnId: 't1', reason, answer: 'ok' })
const eta = ($: any, input: object) => $.tool.call({ tool: TOOL, ...input })
async function hop($: any, time: any) {
  await $.turn.complete({ turnId: 't2', reason: 'answer', answer: 'hop' })
  await time.advance(1)
}
/** A plugin that clears the conversation after the answer "hop", as a relay does. A call by the test itself reads as the user's. */
const RELAY = {
  name: 'relay',
  register(on: any) {
    on('turn.complete', async ($: any, e: any, next: any) => {
      if (e.answer === 'hop') $.clock.after(1, () => $.session.load({ messages: [] }))
      return next(e)
    })
  },
}
async function kept($: any) {
  const pane = await $.ui.mount({ ...PANE, surface: 'terminal' })
  const found = await pane.findAll({ type: 'Text', text: /took/ })
  await pane.unmount()
  return found.map((t: any) => t.text.replace('Estimated → took: ', '')).join()
}

async function shown($: any, props: object = {}) {
  const ui = await $.ui.mount({ ...STATUS, props: { ...STATUS.props, ...props } })
  const text = (await ui.findAll({ type: 'Text' })).map((t: any) => t.text).join('\n')
  await ui.unmount()
  return plain(text)
}

test('a finish time from the tool to the store, less the wait for the user', async ($, on) => {
  const { time, seen } = engine(on)
  await $.session.start(START)
  expect(seen.tools).toEqual(['eta'])
  await begin($)
  expect((await eta($, { minutes: 30, what: 'build' })).deny).toBe(undefined)
  expect(await shown($)).toMatch(/^mine {3,}Opus.*done ~12:30 \(30m\)$/)
  await $.session.state({ status: 'waiting', waitingFor: 'permission prompt' })
  await time.advance(10 * MINUTE)
  await $.session.state({ status: 'busy' })
  expect(await shown($)).toMatch(/done ~12:40 \(\d+m\)$/)
  await time.advance(15 * MINUTE)
  await finish($)
  expect(await shown($)).not.toMatch(/done/)

  const pane = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect((await pane.find({ type: 'Text', text: /took/ }))?.text).toMatch(/30m → 15m/)
  await pane.unmount()
})

test('past runs correct the next estimate', async ($, on) => {
  engine(on, [{ estimate: 60, actual: 15 }, { estimate: 60, actual: 15 }, { estimate: 60, actual: 15 }])
  await $.session.start(START)
  await begin($)
  await eta($, { minutes: 60 })
  expect(await shown($)).toMatch(/done ~12:15 \(\d+m\)$/)
})

test('stopped work is not kept, and work with a background command is held', async ($, on) => {
  const { time } = engine(on)
  await $.session.start(START)
  await begin($)
  await eta($, { minutes: 30 })
  await finish($, 'aborted')
  expect(await shown($)).not.toMatch(/done/)

  await begin($)
  await eta($, { minutes: 30 })
  await $.classic.Stop({ stop_hook_active: false, background_tasks: [{ id: 'b', type: 'shell', status: 'running', description: 'x' }] } as any)
  await finish($)
  expect(await shown($)).toMatch(/done ~12:30 \(\d+m\)$/)
  await time.advance(5 * MINUTE)
  await begin($)
  await finish($)
  expect(await shown($)).not.toMatch(/done/)
  const pane = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect((await pane.findAll({ type: 'Text', text: /took/ })).map((t: any) => t.text)).toEqual(['Estimated → took: 30m → 5m'])
  await pane.unmount()
})

test('work another plugin hands to a fresh session is not kept', { plugins: [RELAY] }, async ($, on) => {
  const { time, seen } = engine(on, [{ estimate: 9, actual: 8 }])
  await $.session.start(START)
  await begin($)
  await eta($, { minutes: 40 })
  await time.advance(MINUTE / 2)
  await finish($)
  expect(await kept($)).toBe('9m → 8m, 40m → 0.5m')
  // The plugin asks for a handoff in a turn of its own, then clears.
  await $.prompt.submit({ text: 'hand over', origin: { kind: 'plugin', name: 'x' } } as any)
  await begin($)
  await finish($)
  await hop($, time) // refused: nothing was cleared
  expect(await kept($)).toBe('9m → 8m, 40m → 0.5m')
  seen.swap = () => $.session.end(CLEAR as any)
  await hop($, time)
  expect(await kept($)).toBe('9m → 8m')

  // The fresh session's own work counts, and stays once the user has written again.
  await begin($)
  await eta($, { minutes: 20 })
  await time.advance(10 * MINUTE)
  await finish($)
  await $.prompt.submit({ text: 'next', origin: { kind: 'composer' } } as any)
  await hop($, time)
  expect(await kept($)).toBe('9m → 8m, 20m → 10m')
})

test('work stays kept when the user clears the conversation', async ($, on) => {
  const { time, seen } = engine(on)
  seen.swap = () => $.session.end(CLEAR as any)
  await $.session.start(START)
  await begin($)
  await eta($, { minutes: 20 })
  await time.advance(10 * MINUTE)
  await finish($)
  await $.session.load({ messages: [] })
  expect(await kept($)).toBe('20m → 10m')
})

test('Claude is asked to call the tool first in its message', async ($, on) => {
  const { seen } = engine(on)
  await $.session.start(START)
  expect(seen.descriptions[0]).toMatch(/before (the|any) other tool call/)
})

test('held work that was over long ago is not kept', async ($, on) => {
  const { time } = engine(on)
  await $.session.start(START)
  await begin($)
  await eta($, { minutes: 10 })
  await $.classic.Stop({ stop_hook_active: false, background_tasks: [{ id: 'b', type: 'shell', status: 'running', description: 'x' }] } as any)
  await finish($)
  await time.advance(120 * MINUTE)
  await begin($)
  await finish($)
  const pane = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect(await pane.findAll({ type: 'Text', text: /took/ })).toEqual([])
  await pane.unmount()
})

test('Claude is told once about long work and never in a subagent', async ($, on) => {
  const { time } = engine(on)
  await $.session.start(START)
  await begin($)
  await time.advance(6 * MINUTE)
  expect((await $.tool.call({ tool: 'Bash', command: 'ls', agentId: 'a1' })).context).toBe(undefined)
  expect((await $.tool.call({ tool: 'Bash', command: 'ls' })).context?.length).toBe(1)
  expect((await $.tool.call({ tool: 'Bash', command: 'ls' })).context).toBe(undefined)
})

test('minutes that make no sense are refused', async ($, on) => {
  engine(on)
  await $.session.start(START)
  for (const minutes of [undefined, 0, -3, 'soon', 5000]) expect((await eta($, { minutes })).deny).toBeDefined()
})

test('a line without room for a row joins the last one', async ($, on) => {
  engine(on)
  await $.session.start(START)
  expect(await shown($, { maxRows: 1, columns: 55 })).toMatch(/^mine · Opus 5\.6/)
  expect(await shown($, { text: null })).toMatch(/^Opus 5\.6/)
  expect(await shown($, { maxRows: 0 })).toBe('mine')
})

test('elsewhere Claude is asked for times only once the panel is opened', async ($, on) => {
  const { seen } = engine(on)
  await $.session.start({ cwd: '/p', surface: null, isInteractive: false })
  expect(seen.tools).toEqual([])
  await $.command.run({ command: 'finish-line', args: '', origin: { kind: 'composer' }, presentation: { isFullscreen: false, columns: 80 } } as any)
  expect([seen.tools.length, seen.opened]).toEqual([1, 1])
})

test('the panel draws and switches on every surface', async ($, on) => {
  const { seen } = engine(on)
  await $.session.start(START)
  for (const surface of ['terminal', 'desktop', 'vscode', 'mobile'] as const) {
    const ui = await $.ui.mount({ ...PANE, surface })
    expect(await ui.find({ type: 'Text', text: /No finish time now/ })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: /resets 13:30/ })).toBeDefined()
    await ui.press({ key: 'show_model' })
    await ui.unmount()
  }
  expect(seen.sets).toEqual(Array(4).fill(['finish-line.show_model', false]))
  seen.sets.length = 0
  const fields = ['show_finish_time', 'show_model', 'show_usage', 'auto_correct']
  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  for (const key of fields) await ui.press({ key })
  await ui.unmount()
  expect(seen.sets).toEqual(fields.map(key => [`finish-line.${key}`, false]))
})

test('with finish times off no tool is offered', { options: { show_finish_time: false } }, async ($, on) => {
  const { seen } = engine(on)
  await $.session.start(START)
  expect(seen.tools).toEqual([])
  // Turned off while the tool was listed: a call says so and shows nothing.
  const { result } = await $.tool.call({ tool: TOOL, minutes: 10 } as never) as { result?: string }
  expect(result).toContain('turned finish times off')
  expect(clock(NOON)).toBe('12:00')
})
