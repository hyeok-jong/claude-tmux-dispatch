export type Row = {
  name: string
  role: string
  state: 'busy' | 'idle' | 'menu' | 'error' | 'checking'
  activity: string
  /** the last reply in full, from the transcript */
  reply?: string
  /** account limits from worker.py status (~/.claude/dispatch-usage): % used, reset epoch seconds */
  usage?: { five?: number; five_reset?: number; week?: number; week_reset?: number; at?: number }
  checkedAt: number
}

/** One ledger line. `from`: the worker whose result dispatch passed on, when it says so. */
export type Entry = { time: string; who: string; kind: string; text: string; from: string }

/** Where a session runs and as whom; from assets/info.py. */
export type Info = { host?: string; project?: string; email?: string; plan?: string; model?: string }

/** What the history area shows: '' nothing, 'all', or one worker's name. */
export type View = { open: string; density?: number } // density 2 full, 1 compact, 0 one line

declare module 'claude-code' {
  interface PluginState {
    'dispatch-board': { rows: Shaped<Row[]>; log: Shaped<Entry[]>; view: View; tick: number; me: string; info: Shaped<Record<string, Info>>; seen: Record<string, string>; web: boolean; closed: boolean }
  }
}
