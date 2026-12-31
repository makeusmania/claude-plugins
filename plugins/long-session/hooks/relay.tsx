// Relay: hand long work over to a fresh session without the user.
//
// Off unless `relay.enabled` is true in the user's own ~/.claude/long-session.json, or the
// user types /relay. Claude calls the `relay` tool after writing a handoff; when its turn
// has ended, this clears the conversation (as /clear does) and submits the next prompt.
// Every rule that stops it is in relay-core.ts.
import type { EngineInterface, Register } from 'claude-code'

import type { Config, Pending } from './relay-core'
import {
  OFF, afterTurn, armedText, askText, bandOf, handOverText, limitReset, nextText, parseCheck,
  parseConfig, refusal, retryText, staleCount,
} from './relay-core'

const TOOL = 'mcp__long-session__relay'
const BUSY_LIMIT = 3600 // seconds to wait for background agents before giving up

let config: Config = OFF
let isReady = false // this session can relay: an interactive terminal, and turned on
let isArmed = false // there is approved work to carry to the end
let session = 1
let band = -1
let stale = 0
let hasAsked = false
let isHopping = false
let pending: Pending | null = null
let last: Pending | null = null
let left = 0
let waited = 0
let turns = 0

async function info($: EngineInterface, args: readonly string[]): Promise<string> {
  const ran = await $.process.run(
    ['python3', `${$.plugin.root}/scripts/relay_info.py`, ...args],
    { cwd: await $.session.root() },
  )
  return ran.stdout
}

/** Tells context_guard.py which of this session's reminders are the relay's. */
async function mark($: EngineInterface) {
  await info($, ['mark', '--session', await $.session.id(), isArmed ? 'armed' : isReady ? 'ready' : 'off'])
}

async function addTool($: EngineInterface, isDeferred: boolean) {
  await $.tool.register({
    name: 'relay',
    isDeferred,
    title: 'Relay',
    searchHint: 'hand over to a fresh session',
    description:
      'Report where relayed work stands, then end your turn. status "continue": a handoff file is written ' +
      'and work remains; the conversation is cleared and a fresh session continues from the file. Call it ' +
      'only when no background command or agent you still need is running. "done": all the work is ' +
      'finished and checked. "blocked": only the user can unblock it.',
    inputSchema: {
      type: 'object',
      properties: {
        status: { type: 'string', enum: ['continue', 'done', 'blocked'] },
        handoff: { type: 'string', description: 'Path of the handoff file. Required for "continue".' },
        reason: { type: 'string', description: 'What the user has to do. Required for "blocked".' },
      },
      required: ['status'],
    },
  })
}

async function arm($: EngineInterface) {
  isArmed = true
  session = 1
  stale = 0
  band = -1
  hasAsked = false
  pending = null
  last = null
  $.ui.invalidate('ui.render')
  await mark($)
}

function stop($: EngineInterface, why: string, title = 'Relay stopped') {
  const wasArmed = isArmed
  isArmed = false
  pending = null
  $.ui.invalidate('ui.render')
  if (wasArmed) {
    void mark($).catch(() => undefined)
    $.ui.toast(`${title}: ${why}`)
    void $.ui.notify(`${title}: ${why}`, { title: 'long-session' })
  }
}

async function tick($: EngineInterface, target: Pending) {
  if (!isArmed || pending !== target) return
  if ((await $.prompt.read()).text.trim() !== '') return stop($, 'you started typing. /relay resumes it')
  const { state } = await $.session.info()
  if (state !== undefined && state.status !== 'idle') {
    waited += 1
    if (waited > BUSY_LIMIT) return stop($, 'background work did not finish')
  } else if (left > 0) {
    left -= 1
    $.ui.invalidate('ui.render')
  } else {
    return hop($, target)
  }
  $.clock.after(1000, () => tick($, target))
}

async function hop($: EngineInterface, target: Pending) {
  const now = parseCheck(await info($, ['check', '--handoff', target.path]))
  if (!now.ok || now.hash !== target.hash) return stop($, now.reason ?? 'the handoff changed after the relay call')
  if (!isArmed || pending !== target) return
  const text = nextText(target.path, session + 1, config)
  try {
    isHopping = true
    const swapped = await $.session.load({ messages: [] })
    isHopping = false
    if (swapped.skip !== undefined) return stop($, swapped.skip)
    session += 1
    band = -1
    hasAsked = false
    pending = null
    last = target
    await mark($)
    const sent = await $.prompt.submit({ text })
    if (sent.drop !== undefined) throw new Error(sent.drop)
  } catch (err) {
    isHopping = false
    stop($, `${String(err)}. Press Enter to continue by hand`)
    await $.prompt.fill({ text })
  }
}

async function retry($: EngineInterface, turn: number) {
  if (!isArmed || turns !== turn) return
  if ((await $.prompt.read()).text.trim() !== '') return stop($, 'you started typing. /relay resumes it')
  await $.prompt.submit({ text: retryText() })
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    config = parseConfig(await info($, ['config']))
    const canRelay = e.isInteractive && e.surface === 'terminal'
    isReady = config.enabled && canRelay
    if (isReady) await addTool($, false)
    await mark($)
    if (canRelay) {
      await $.command.register({
        name: 'relay',
        description: 'Carry this work to the end across fresh sessions (/relay, /relay off, /relay status)',
      })
    }
    return next(e)
  })

  on('command.run', { command: 'relay' }, async ($, e) => {
    const word = e.args.trim()
    if (word === 'off') {
      isArmed = false
      pending = null
      $.ui.invalidate('ui.render')
      await mark($)
      return { text: 'Relay is off for this work.' }
    }
    if (word === 'status') {
      return { text: isArmed ? `Relay is on: session ${session} of at most ${config.max_sessions}.` : 'Relay is off.' }
    }
    if (word !== '') return { text: 'Use /relay, /relay off or /relay status.' }
    if (!isReady) {
      isReady = true
      await addTool($, true)
    }
    await arm($)
    await $.session.append({ message: { type: 'user', content: [{ type: 'text', text: armedText() }] } })
    return { text: 'Relay is on. Tell Claude what to carry to the end.' }
  })

  on('tool.call', async ($, e, next) => {
    const ran = await next(e)
    if (!isReady || e.agentId !== undefined || ran.deny !== undefined || ran.isError) return ran
    const added: string[] = []
    if (e.tool === 'ExitPlanMode') {
      await arm($)
      added.push(armedText())
    }
    if (!isArmed) return ran
    const { tokens } = (await $.session.usage()).context
    const now = bandOf(tokens ?? 0, config)
    if (now > band && e.tool !== TOOL) {
      band = now
      added.push(handOverText(tokens ?? 0))
    }
    return added.length > 0 ? { ...ran, context: [...(ran.context ?? []), ...added] } : ran
  })

  on('tool.call', { tool: TOOL }, async ($, e) => {
    if (e.agentId !== undefined) return { deny: 'Only the main conversation can relay.' }
    const { status, handoff, reason } = e as unknown as { status: string; handoff?: string; reason?: string }
    if (status === 'done' || status === 'blocked') {
      if (status === 'done') stop($, `sessions used: ${session}`, 'Relay finished')
      else stop($, reason ?? 'see the reply', 'Relay needs you')
      return { result: 'Noted. Tell the user in your reply and end your turn.' }
    }
    if (status !== 'continue') return { deny: 'status must be "continue", "done" or "blocked".' }
    if (!isArmed) return { deny: 'The relay is not on for this work. The user can turn it on with /relay.' }
    const check = parseCheck(await info($, ['check', '--handoff', handoff ?? '']))
    if (!check.ok) return { deny: `No relay: ${check.reason}` }
    const target = { path: check.path ?? '', hash: check.hash ?? '', head: check.head ?? '' }
    const count = staleCount(last, target, stale)
    const why = refusal(session, count, config)
    if (why !== undefined) {
      stop($, why)
      return { deny: `No relay: ${why}. Tell the user where the handoff is and end your turn.` }
    }
    stale = count
    pending = target
    return { result: 'A fresh session will continue from the handoff. End your turn now.' }
  }).catch(() => ({ deny: 'The relay failed. Tell the user where the handoff is.' }))

  on('prompt.submit', async ($, e, next) => {
    if (e.origin.kind !== 'plugin') {
      hasAsked = false
      if (pending !== null) {
        pending = null
        $.ui.invalidate('ui.render')
      }
    }
    return next(e)
  })

  on('turn.complete', async ($, e, next) => {
    const out = await next(e)
    if (e.agentId !== undefined || !isArmed) return out
    turns += 1
    const now = await $.clock.now()
    const reset = limitReset((await $.session.usage()).rateLimits, now)
    const step = afterTurn({
      reason: e.reason, isArmed, hasPending: pending !== null, hasAsked, isLimited: reset !== undefined,
    })
    if (step === 'hop' && pending !== null) {
      const target = pending
      left = config.countdown_seconds
      waited = 0
      $.ui.invalidate('ui.render')
      $.clock.after(500, () => tick($, target))
    } else if (step === 'ask') {
      hasAsked = true
      void $.prompt.submit({ text: askText() })
    } else if (step === 'retry' && reset !== undefined) {
      const turn = turns
      $.ui.toast('Relay: waiting for the usage limit to reset')
      $.clock.after(reset - now + 60000, () => retry($, turn))
    } else if (step === 'pause') {
      stop($, e.reason === 'answer' ? 'Claude ended its turn without handing over' : `the turn ended (${e.reason})`)
    }
    return out
  })

  on('session.stop', async ($, e, next) => {
    stop($, 'you pressed stop. /relay resumes it')
    return next(e)
  })

  on('session.load', async ($, e, next) => {
    const isOurs = isHopping
    const swapped = await next(e)
    if (!isOurs && swapped.skip === undefined) {
      isArmed = false
      pending = null
      band = -1
      await mark($)
    }
    return swapped
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    if (!isArmed || e.props.hasSurvey) return next(e)
    const { Box, Button, Text } = $.ui.resolve(e)
    const words = pending === null
      ? `Relay: session ${session} of at most ${config.max_sessions}`
      : `Relay: fresh session in ${left}s. Type anything to stop`
    return (
      <Box gap="sm">
        <Text dimColor>{words}</Text>
        <Button key="stop" label="Stop" onPress={() => stop($, 'you pressed stop. /relay resumes it')} />
      </Box>
    )
  })
}
