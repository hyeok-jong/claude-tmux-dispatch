export type Row = {
  name: string
  role: string
  /** board number: board.json workers order, from 1 (dispatch's status table uses it) */
  n?: number
  state: 'busy' | 'idle' | 'menu' | 'error' | 'checking'
  activity: string
  /** the last reply in full, from the transcript */
  reply?: string
  /** account limits from worker.py status (dispatch-usage in the pane's config folder): % used, reset epoch seconds */
  usage?: { five?: number; five_reset?: number; week?: number; week_reset?: number; at?: number }
  /** the last reply's Still running line (work left running after Claude's turn); alive = its pid still runs, null = elsewhere, unchecked */
  job?: { where: string; pid?: number; what: string; eta: string; alive: boolean | null }
  /** Claude idle while that job runs (or runs elsewhere): badge IDLE, Now labelled Running */
  running?: boolean
  /** the turn did not finish (an API error such as a usage limit, Esc, a hook's refusal): Now labelled Stopped, not Done */
  stopped?: boolean
  /** Claude idle with its own shells still running: "Shells 1 · 23 min · CPU 0%" (worker.py status shells) */
  shells?: string
  /** Codex runs this worker's Claude started (codex-plugin-cc job records) that still run */
  codex?: CodexRun[]
  /** its ended Codex runs, newest first (the last 5, and any of the last 30 min); the result text is in dispatch/codex/<id>.json, not here */
  codexLog?: CodexDone[]
  /** Codex account limits as this worker's own machine or container last saw them (~/.codex/sessions rollout rate_limits), like
   * Claude's usage never another card's: "30d" 2%; at = when Codex wrote it; acct = 8 hex of the account id's sha256, plan = plan_type */
  codexUsage?: { name: string; pct: number; reset?: number; at?: number; acct?: string; plan?: string }[]
  /** on a question screen (state menu): the questions and options the worker's state hook saw (AskUserQuestion input) */
  questions?: Question[]
  checkedAt: number
}

/** One Codex run from worker.py status `codex`. */
export type CodexRun = { id?: string; kind: string; title?: string; since?: string }

/** One ended Codex run from worker.py status `codex_log`; lost = its process went away without a final record. */
export type CodexDone = CodexRun & { state: 'completed' | 'failed' | 'cancelled' | 'lost'; ended?: string; /** what it did, one line */ did?: string }

/** One AskUserQuestion question, as the tool got it. */
export type Question = { question: string; header?: string; multiSelect?: boolean; options?: { label: string; description?: string }[] }

/** One ledger line. `from`: the worker whose result dispatch passed on, when it says so. */
export type Entry = { time: string; who: string; kind: string; text: string; from: string }

/** Where a session runs and as whom; from assets/info.py. cc: Claude Code's version, codex: Codex's (read once at session start). */
export type Info = { host?: string; project?: string; email?: string; plan?: string; model?: string; cc?: string; codex?: string }

/** What the history area shows: '' nothing, 'all', or one worker's name. */
export type View = { open: string; density?: number; codex?: string } // density 2 full, 1 compact, 0 one line; codex: the run whose result is unfolded

declare module 'claude-code' {
  interface PluginState {
    'dispatch-board': { standing: { who: string; what: string; scope: string; workers: string[] }[]; rows: Shaped<Row[]>; log: Shaped<Entry[]>; view: View; tick: number; me: string; info: Shaped<Record<string, Info>>; web: boolean; closed: boolean; codexClosed: string[] }
  }
}
