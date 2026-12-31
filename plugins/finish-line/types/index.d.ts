/** A usage window as the session reports it. */
export type Limit = { kind: string; percentUsed: number; resetsAt?: string }

/** The work under way that has a finish time. Times are milliseconds since the epoch. */
export type Job = {
  what: string
  startedAt: number
  endAt: number
  /** Claude's first estimate for this work, in minutes, before correction. */
  estimate: number
  /** Time spent waiting for the user, in milliseconds. */
  waited: number
  /** Claude has been told that the finish time passed. */
  isLateTold: boolean
  /** The turn ended while a background command still ran. */
  isHeld: boolean
}

/** The turn under way: when it began, less the time spent waiting for the user. */
export type Turn = { startedAt: number; isTold: boolean; waitingSince: number }

/** The last readings of the session. */
export type Meter = { model: string; effort: string; limits: Limit[] }

declare module 'claude-code' {
  interface PluginState {
    'finish-line': {
      job: Shaped<Job | null>
      turn: Shaped<Turn>
      meter: Shaped<Meter>
    }
  }
}
