import { expect, mock, test } from 'claude-code/testing'

import {
  OFF, afterTurn, bandOf, limitReset, parseCheck, parseConfig, refusal, staleCount,
} from './relay-core'

const TOOL = 'mcp__long-session__relay'
const START = { cwd: '/p', surface: 'terminal', isInteractive: true } as const
const at = (hash: string, head = 'h') => ({ path: 'docs/handoffs/a.md', hash, head })
const turn = { reason: 'answer', isArmed: true, hasPending: false, hasAsked: false, isLimited: false }

test('settings and check answers that do not parse are the safe ones', () => {
  expect(parseConfig('').enabled).toBe(false)
  expect(parseConfig('{"enabled":true,"max_sessions":3}').max_sessions).toBe(3)
  expect(parseCheck('oops').ok).toBe(false)
})

test('bands start at the threshold', () => {
  expect(bandOf(149999, OFF)).toBe(-1)
  expect(bandOf(150000, OFF)).toBe(0)
  expect(bandOf(200000, OFF)).toBe(1)
})

test('what follows a turn', () => {
  expect(afterTurn({ ...turn, isArmed: false, hasPending: true })).toBe('none')
  expect(afterTurn({ ...turn, hasPending: true })).toBe('hop')
  expect(afterTurn(turn)).toBe('ask')
  expect(afterTurn({ ...turn, hasAsked: true })).toBe('pause')
  expect(afterTurn({ ...turn, hasPending: true, reason: 'aborted' })).toBe('pause')
  expect(afterTurn({ ...turn, reason: 'error' })).toBe('pause')
  expect(afterTurn({ ...turn, reason: 'error', isLimited: true })).toBe('retry')
})

test('the relay ends at its limit and when nothing moves', () => {
  expect(refusal(9, 0, OFF)).toBe(undefined)
  expect(refusal(10, 0, OFF)).toBeDefined()
  expect(refusal(2, 2, OFF)).toBeDefined()
  expect(staleCount(null, at('1'), 0)).toBe(0)
  expect(staleCount(at('1'), at('1'), 1)).toBe(2)
  expect(staleCount(at('1'), at('1', 'other'), 1)).toBe(0)
})

test('only a used-up window with a reset ahead counts', () => {
  const later = new Date(5000).toISOString()
  expect(limitReset([{ percentUsed: 99, resetsAt: later }], 0)).toBe(undefined)
  expect(limitReset([{ percentUsed: 100, resetsAt: later }], 0)).toBe(5000)
  expect(limitReset([{ percentUsed: 100, resetsAt: later }], 6000)).toBe(undefined)
})

/** The engine beneath the plugin, answered from memory. */
function engine(on: any, isOn: boolean) {
  const seen = { tools: 0, loads: [] as unknown[], prompts: [] as string[], draft: '' }
  const value = (v: unknown) => () => ({ value: v })
  on('process.run', (_: unknown, e: any) => {
    const line = JSON.stringify(e)
    const stdout = line.includes('"config"')
      ? JSON.stringify({ ...OFF, enabled: isOn, countdown_seconds: 3 })
      : line.includes('"check"') ? JSON.stringify({ ok: true, ...at('1') }) : '{}'
    return { value: { exitCode: 0, stdout, stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
  })
  on('session.root', value('/p'))
  on('session.id', value('s'))
  on('session.info', value({ transcriptPath: '', state: { status: 'idle' } }))
  on('session.usage', value({ startedAt: 0, context: { window: 1000000, tokens: 1000 }, rateLimits: [] }))
  on('prompt.read', () => ({ value: { text: seen.draft, cursor: 0 } }))
  on('ui.toast', value(undefined))
  on('ui.notify', value({ isSent: true, channel: 'x' }))
  on('ui.invalidate', value(undefined))
  on('command.register', value({ command: 'relay' }))
  on('tool.register', () => { seen.tools += 1; return { value: { tool: TOOL } } })
  on('session.start', (_: unknown, e: any) => ({ cwd: e.cwd }))
  on('tool.call', () => ({ result: {} }))
  on('turn.complete', (_: unknown, e: any) => ({ text: e.answer }))
  on('session.load', (_: unknown, e: any) => { seen.loads.push(e.messages); return { skip: 'test' } })
  on('prompt.submit', (_: unknown, e: any) => { seen.prompts.push(e.text); return { text: e.text } })
  return seen
}

const END = { answer: 'ok', durationMs: 1, isAborted: false, turnId: 't', reason: 'answer' } as const

// The kit lets no test mint a session id, so the prompt after the swap is not covered here.
test('a relay call clears the session once the turn has ended', async ($, on) => {
  const clock = mock.clock(on)
  const seen = engine(on, true)
  await $.session.start(START)
  expect(seen.tools).toBe(1)
  await $.tool.call({ tool: 'ExitPlanMode' } as any)
  await $.tool.call({ tool: TOOL, status: 'continue', handoff: 'docs/handoffs/a.md' } as any)
  expect(seen.loads).toHaveLength(0)
  await $.turn.complete(END)
  await clock.advance(10000)
  expect(seen.loads).toEqual([[]])
})

test('a draft in the prompt box stops it', async ($, on) => {
  const clock = mock.clock(on)
  const seen = engine(on, true)
  await $.session.start(START)
  await $.tool.call({ tool: 'ExitPlanMode' } as any)
  await $.tool.call({ tool: TOOL, status: 'continue', handoff: 'docs/handoffs/a.md' } as any)
  await $.turn.complete(END)
  seen.draft = 'wait'
  await clock.advance(10000)
  expect(seen.loads).toHaveLength(0)
  expect(seen.prompts).toHaveLength(0)
})

test('a turn that ends without the relay call is asked about once', async ($, on) => {
  mock.clock(on)
  const seen = engine(on, true)
  await $.session.start(START)
  await $.tool.call({ tool: 'ExitPlanMode' } as any)
  await $.turn.complete(END)
  await $.turn.complete(END)
  expect(seen.prompts).toHaveLength(1)
  expect(seen.prompts[0]).toContain('without a call to the relay tool')
})

test('Claude cannot turn it on, or back on after the user stopped it', async ($, on) => {
  const clock = mock.clock(on)
  const seen = engine(on, true)
  on('session.stop', () => ({ isTurnRunning: true }))
  const call = { tool: TOOL, status: 'continue', handoff: 'docs/handoffs/a.md' } as any
  await $.session.start(START)
  expect((await $.tool.call(call)).deny).toContain('/relay')
  await $.tool.call({ tool: 'ExitPlanMode' } as any)
  await $.session.stop({ isTurnRunning: true } as any)
  expect((await $.tool.call(call)).deny).toContain('/relay')
  await $.turn.complete(END)
  await clock.advance(10000)
  expect(seen.loads).toHaveLength(0)
})

test('turned off, it adds no tool and submits nothing', async ($, on) => {
  const clock = mock.clock(on)
  const seen = engine(on, false)
  await $.session.start(START)
  await $.tool.call({ tool: 'ExitPlanMode' } as any)
  await $.turn.complete(END)
  await clock.advance(10000)
  expect(seen.tools).toBe(0)
  expect(seen.prompts).toHaveLength(0)
})
