import { atom, read, update } from 'claude-code'
import type { EngineInterface, HookStream, ProcessSpawnChunk, ProcessSpawnResult, Register } from 'claude-code'

import type { CodexDone, CodexRun, Entry, Info, Question, Row, View } from '../types'

const PANE = 'dispatch-board'
const POLL_MS = 15_000
// The looks fall on the machine clock's marks, not counted from when the pane opened, so the pane and watch change together.
// SSH and docker workers: a full status every POLL_MS mark (:00 :15 :30 :45).
// This machine's: on every mark of the chosen step (board.json "localEvery", the Local button: 5, 10, 20 or 60 s) the hooks'
// state of all its panes read at once (worker.py peek) and a full status only of those that changed, and a full status of
// them all with the far ones. A step of 20 or 60 s is the full status on its own marks and nothing in between.
export const LOCAL_STEPS = [5, 10, 20, 60]
/** s between the looks at this machine's workers: board.json "localEvery", else 10 (worker.py local_every reads the same) */
export const localEvery = (board?: { localEvery?: unknown }) => {
  const v = board?.localEvery, n = typeof v === 'number' || typeof v === 'string' ? Number(v) : 0
  return n >= 1 ? n : 10
}
/** board.json's text with "localEvery" set to n and nothing else touched: dispatch writes the file by hand (an array on one
 *  line stayed so). Falls back to a full rewrite if the edited text does not read back as the same board. */
export const withLocalEvery = (raw: string, n: number) => {
  const want = { ...(JSON.parse(raw) as Record<string, unknown>), localEvery: n }
  const key = /("localEvery"\s*:\s*)(?:"[^"]*"|[^,}\s]+)/
  const text = key.test(raw) ? raw.replace(key, `$1${n}`) : raw.replace(/^(\s*\{)(\s*\n)?/, (_, b: string, nl?: string) => nl ? `${b}\n  "localEvery": ${n},\n` : `${b}"localEvery": ${n}, `)
  try {
    const got = JSON.parse(text) as Record<string, unknown>
    if (Object.keys(got).length === Object.keys(want).length && Object.entries(want).every(([k, v]) => JSON.stringify(got[k]) === JSON.stringify(v))) return text
  } catch { /* fall through */ }
  return JSON.stringify(want, null, 2) + '\n'
}
/** ms until the next mark of the clock */
export const untilMark = (now: number, step: number) => step - (now % step)
/** which looks fall on a mark passed since `last` (undefined: all of them): the rule of worker.py looks_due, in ms */
export const looksDue = (now: number, last: number | undefined, fast: number, every = POLL_MS) => {
  const crossed = (step: number) => last === undefined || Math.floor(now / step) !== Math.floor(last / step)
  return { fast: crossed(fast), near: crossed(Math.max(fast, every)), far: crossed(every) }
}
const LOG_MS = 5_000
// a session that is not a dispatch folder yet looks for board.json this often (two fs.exists a look)
const WAIT_MS = 20_000
const rows = atom({ plugin: 'dispatch-board', key: 'rows' } as const, [], { shape: 'rows-1' })
const log = atom({ plugin: 'dispatch-board', key: 'log' } as const, [], { shape: 'log-2' })
const view = atom({ plugin: 'dispatch-board', key: 'view' } as const, { open: '' })
const tick = atom({ plugin: 'dispatch-board', key: 'tick' } as const, 0)
// this session's own state: busy | waiting | idle
const me = atom({ plugin: 'dispatch-board', key: 'me' } as const, 'idle')
const info = atom({ plugin: 'dispatch-board', key: 'info' } as const, {}, { shape: 'info-1' })
const webOn = atom({ plugin: 'dispatch-board', key: 'web' } as const, false)
const WEB_PORT = 8787
// 8787 when it is free, else a free port: a second dispatch folder's Web button started no server (the port was taken)
// and opened the first folder's board
// A port the server just closed is free: a plain bind refused it for ~30 s after any request, so off-and-on opened another
// port and the open tab stayed "not reachable". Taken = something answers there, or the bind fails as the server's own
// would (SO_REUSEADDR). The connect comes first: on a Mac that bind does not see a listener on 0.0.0.0
export const FREE_PORT = `import socket
s = socket.socket()
try:
    if socket.socket().connect_ex(("127.0.0.1", ${WEB_PORT})) == 0: raise OSError
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", ${WEB_PORT}))
except OSError:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])`
// a pane name goes into a remote shell's command line: quoted, so "a b:0.0; id" stays one word
export const sq = (s: string) => `'${s.replace(/'/g, `'\\''`)}'`
/** the SSH call that runs `python3 - <args>` at a worker. board.json's host goes to ssh's own options and its docker name to
    a remote shell: the host after "--", the name quoted (worker.py probe() does the same) */
export const remoteCall = (w: { host: string; docker?: string }, args: string) =>
  ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', '--', w.host, `${w.docker ? `docker exec -i ${sq(w.docker)} ` : ''}python3 - ${args}`]
let web: HookStream<ProcessSpawnChunk, ProcessSpawnResult> | undefined
const INFO_MS = 300_000
// true while the pane is closed (or could not be placed): the band above the prompt offers to open it again
const closed = atom({ plugin: 'dispatch-board', key: 'closed' } as const, false)
// ended Codex runs whose box the user closed: kept in dispatch/codex/closed.json, so a restart does not bring them back
// what the user left to dispatch for good: the project CLAUDE.md's "- Standing delegation: …" lines (standingDelegations)
const standing = atom({ plugin: 'dispatch-board', key: 'standing' } as const, [])
const codexClosed = atom({ plugin: 'dispatch-board', key: 'codexClosed' } as const, [])
type Usage = NonNullable<Row['usage']>
/** When a limit resets, local time: " (resets 18:50)" within 12 hours, " (resets Fri 17:00)" within a week, " (resets 1/20)" later; '' without one. */
const WEEKDAY = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
export function resetText(at?: number, now = Date.now()): string {
  if (!at) return ''
  const d = new Date(at * 1000), hm = d.toTimeString().slice(0, 5), left = at * 1000 - now
  return left < 43_200_000 ? ` (resets ${hm})` : left < 7 * 86_400_000 ? ` (resets ${WEEKDAY[d.getDay()]} ${hm})` : ` (resets ${d.getMonth() + 1}/${d.getDate()})`
}
/** "5h 78% (resets 18:50) · Week 25% (resets Fri 17:00)" from worker.py's usage (dispatch-usage in the pane's config folder); '' when the worker has none. */
export const usageText = (u?: Usage, now = Date.now()) =>
  [u?.five != null ? `5h ${u.five}%${resetText(u.five_reset, now)}` : '', u?.week != null ? `Week ${u.week}%${resetText(u.week_reset, now)}` : ''].filter(Boolean).join(' · ')
/** 90+ danger, 70+ warning. */
export const usageColor = (u?: Usage) => {
  const top = Math.max(u?.five ?? 0, u?.week ?? 0)
  return top >= 90 ? 'error' : top >= 70 ? 'warning' : 'success'
}

/** Where a session leaves its account's limits: dispatch-usage in its own config folder (CLAUDE_CONFIG_DIR, else
 *  ~/.claude). Limits are per login and a login lives in a config folder: one file per HOME showed a pane the other
 *  login's limits. '' when neither is known. */
export const usageFile = (configDir?: string, home?: string) => {
  const conf = (configDir || (home ? `${home}/.claude` : '')).replace(/\/+$/, '')
  return conf ? `${conf}/dispatch-usage` : ''
}
/** The dispatch-usage line from session.measure's rate-limit windows. */
export function usageLine(limits: { kind: string; percentUsed: number; resetsAt?: string }[], now: number): string {
  const one = (kind: string) => {
    const l = limits.find(x => x.kind === kind)
    return l ? [String(Math.round(l.percentUsed)), l.resetsAt ? String(Math.floor(Date.parse(l.resetsAt) / 1000)) : '-'] : ['-', '-']
  }
  return [...one('five_hour'), ...one('seven_day'), String(Math.floor(now / 1000))].join(' ')
}

// "claude-opus-5-5" -> "Opus 5.5"
export function shortModel(id?: string): string {
  if (!id) return ''
  const parts = id.replace(/^.*?claude-/, '').split('@')[0]!.split('-')
  let name = ''
  const nums: string[] = []
  for (const p of parts) {
    if (/^\d{8}$/.test(p)) break
    if (/^\d+$/.test(p)) nums.push(p)
    else if (!name) name = p[0]!.toUpperCase() + p.slice(1)
    else break
  }
  return name ? (nums.length ? `${name} ${nums.join('.')}` : name) : id
}
// one redraw of the whole pane per frame: at 250 ms the dispatch window's Claude process took 12-18% of a core while a
// worker was busy, 1-2% with all idle (measured). Once a second is enough.
export const FRAME_MS = 1000
// Claude Code's own spinner glyphs, there and back
export const SPIN = ['·', '✢', '✳', '✶', '✻', '✽', '✻', '✶', '✳', '✢']
// Claude Code's mascot as its welcome screen draws it; busy frames move the legs (walking)
const BODY = [' ▐▛███▛█ ', '▝▜██████▀']
const LEGS = [' ▝▝   ▝▝ ', ' ▝▘   ▝▘ ', ' ▘▘   ▘▘ ', ' ▘▝   ▘▝ ']
const BLINK = [' ▐█████▛█', '▝▜██████▀']
export function mascot(state: string, t: number): string[] {
  if (state === 'busy') return [...BODY, LEGS[t % LEGS.length] ?? LEGS[0]!]
  if (state === 'menu' && t % 4 >= 2) return [...BLINK, LEGS[0]!]
  return [...BODY, LEGS[0]!]
}

// board.json "icon": "claude" the mascot above, "motion" the drawings below, "none" no picture; anything else is claude
type Icon = 'claude' | 'motion' | 'none'
export const iconOf = (v?: unknown): Icon => (v === 'motion' || v === 'none' ? v : 'claude')
type Art = [text: string, color: string][]
const GRAY = '#8a8a8a', DIM = '#444444'
const row = (s: string, c: string | string[]): Art => [...s].reduce((out: Art, ch, i) => {
  const color = typeof c === 'string' ? c : c[i]!, last = out[out.length - 1]
  if (last?.[1] === color) last[0] += ch
  else out.push([ch, color])
  return out
}, [])
const CORE = [DIM, '#875f00', '#af5f00', '#ff8700', '#ff0000', '#ff8700', '#af5f00', '#875f00']
/** busy: a CPU, a signal running round its pins and the core heating up; menu: a swaying red ?; idle: coffee, the steam turns every 2 s;
 * other states: the CPU switched off. 3 lines of 10 cells. `t` counts FRAME_MS; a tick moves two frames. */
export function motion(state: string, t: number): Art[] {
  if (state === 'menu') {
    const d = [0, 1, 2, 3, 4, 3, 2, 1][t % 8]!
    return ['▄▀▀▄', '  ▄▀', '  ▄ '].map(s => row((' '.repeat(d) + s).padEnd(10), '#ff0000'))
  }
  if (state === 'idle') return [row(Math.floor(t / 8) % 2 ? '   ( (    ' : '    ) )   ', '#bcbcbc'), row(' ▐████▌▚  ', GRAY), row('  ▜██▛▀   ', GRAY)]
  const on = state === 'busy', f = t * 2
  const pins = Array.from({ length: 16 }, (_, i) => (on && (f - i + 16) % 16 < 3 ? '#ffd700' : DIM))
  const core = on ? CORE[Math.floor(f / 3) % 8]! : DIM
  return [
    row(' ▖▖▖▖▖▖▖▖ ', [DIM, ...pins.slice(0, 8), DIM]),
    row('▐██▓▓▓▓██▌', [GRAY, GRAY, GRAY, core, core, core, core, GRAY, GRAY, GRAY]),
    row(' ▘▘▘▘▘▘▘▘ ', [DIM, ...pins.slice(8).reverse(), DIM]),
  ]
}

type Worker = { name: string; role?: string; host: string; docker?: string; pane: string; project?: string }
type Group = { name: string; lead?: string; workers: string[] }
type Board = { worker: string; workers: Worker[]; dispatch?: { pane: string }; groups?: Group[]; icon?: string; codexAccounts?: Record<string, string>; localEvery?: number }

// Board order, a group's members gathered at its first member; `n` is the board number (the one master says), `header` a group's first card.
export function arrange<R extends { name: string }>(list: R[], groups: Group[] = []): { r: R; n: number; header?: string; lead: boolean }[] {
  const out: { r: R; n: number; header?: string; lead: boolean }[] = []
  const used = new Set<string>()
  const lead = (name: string) => groups.some(g => g.lead === name)
  list.forEach((r, i) => {
    if (used.has(r.name)) return
    const g = groups.find(g => g.workers.includes(r.name))
    if (!g) return void out.push({ r, n: i + 1, lead: false })
    const members = list.map((m, k) => ({ m, k })).filter(({ m }) => g.workers.includes(m.name) && !used.has(m.name))
    members.forEach(({ m, k }, j) => { used.add(m.name); out.push({ r: m, n: k + 1, header: j === 0 ? `▾ ${g.name} · ${members.length}` : undefined, lead: lead(m.name) }) })
  })
  return out
}

const short = (name: string) => name.split('-')[0] ?? name
// terminal cells a string takes: Hangul, CJK and full-width forms take two
/** Which panes' hook state differs from the last look (worker.py peek gives {pane: [state, turn, done, ask]}). The first look changes nothing: the full poll has just read them. */
export function changedPanes(before: Record<string, string>, peek: Record<string, unknown>): { sigs: Record<string, string>; changed: string[] } {
  const sigs = Object.fromEntries(Object.entries(peek).map(([k, v]) => [k, JSON.stringify(v)]))
  return { sigs, changed: Object.keys(before).length ? Object.keys(sigs).filter(k => sigs[k] !== before[k]) : [] }
}

export const cells = (s: string) => [...s].reduce((n, c) => n + (/[\u1100-\u115f\u2e80-\ua4cf\uac00-\ud7a3\uf900-\ufaff\ufe30-\ufe4f\uff00-\uff60\uffe0-\uffe6]/.test(c) ? 2 : 1), 0)

// Now line, no model call: while working, what it was asked; once it answers, the reply's own "Summary:" lines.
// The screen line is only the fallback (it says "Cooked for 3m" or "auto mode", not the job).
type Job = NonNullable<Row['job']>
// Idle at the prompt with background shells still running is still working.
// ...unless those shells sat idle with no CPU for long: likely a wait loop that never ends, so ask the user to look.
/** "Shells 2 · 23 min · CPU 0%": how many, the oldest, CPU of all (a finished reply is told at once, its shells shown) */
export const shellLine = (sh: { min: number; cpu: number }[] = []) =>
  sh.length ? `Shells ${sh.length} · ${Math.max(...sh.map(x => x.min))} min · CPU ${Math.round(sh.reduce((a, x) => a + x.cpu, 0) * 10) / 10}%` : ''
export const withBg = <D extends { state: string; step?: string; bg?: number; stalled?: string; failed?: string }>(d: D): D =>
  d.state !== 'idle' || !d.bg || d.failed ? d  // cut by an API error: left-over shells do not make it Working
    : d.stalled ? { ...d, state: 'menu' }
    : { ...d, state: 'busy', step: `${d.bg} running in background` }
// the "Summary:" part the dispatch header asks every reply to end with, on one line
export const replySummary = (reply?: string): string | undefined => {
  const parts = (reply ?? '').split(/^\s*\**Summary\**\s*[:：]/m)
  return parts.length < 2 ? undefined : parts[parts.length - 1]!.trim().replace(/\s*\n+\s*/g, ' ') || undefined
}
// "model training · 14:30", with late? once that local time has passed (within 12h, so an eta after midnight is not late)
export const jobLine = (j: { what: string; eta?: string; alive?: boolean | null }, now = Date.now()) => {
  const m = (j.eta ?? '').match(/(\d\d?):(\d\d)/)
  const t = new Date(now), past = m ? ((t.getHours() * 60 + t.getMinutes() - (+m[1]! * 60 + +m[2]!)) % 1440 + 1440) % 1440 : 0 // minutes since eta
  const late = past > 0 && past < 720
  return `${[j.what, j.eta].filter(Boolean).join(' · ')}${late ? ' · late?' : ''}${j.alive === null ? ' · unchecked' : ''}`
}
// Claude rests while its Still running job runs (or runs elsewhere, unchecked): the badge stays Claude's (BREAK), the label says
// Running. status sends job {} when there is none: only a job with a name counts.
// Codex runs a worker's Claude started, from worker.py status `codex` (plugin job records, no model call):
// a small box inside that worker's card, one per run, no number key (dispatch cannot drive Codex directly)
export const CODEX_COLOR = '#14b8a6' // teal: apart from Claude's orange; a drawing of our own, not OpenAI's logo
const CODEX_TOP = '╭───╮', CODEX_BOT = '╰┬─┬╯'
const CODEX_TYPE = ['│>_ │', '│> _│', '│>  │', '│>▌ │'] // a prompt typing while it runs
export function codexFace(t: number, ended?: string): string[] {
  return [CODEX_TOP, ended ? (ended === 'completed' ? '│>✓ │' : '│>× │') : CODEX_TYPE[t % CODEX_TYPE.length]!, CODEX_BOT]
}
/** "Running · 12 min" */
export function codexState(c: CodexRun, now = Date.now()): string {
  return c.since ? `Running · ${Math.max(0, Math.floor((now - Date.parse(c.since)) / 60_000))} min` : 'Running'
}
/** ended runs whose box still shows: 30 min from the end, unless closed */
export const codexShown = (list: CodexDone[] = [], closed: string[] = [], now = Date.now()) =>
  list.filter(c => now - Date.parse(c.ended ?? '') < 30 * 60_000 && !closed.includes(c.id ?? ''))
/** the closed list after closing these boxes: only runs named here, so one that ends later shows again */
export const codexShut = (old: string[], ids: string[]) => [...old.filter(x => !ids.includes(x)), ...ids].slice(-1000)
/** minutes a run took: "12 min", "<1 min", '' when unknown */
const codexTook = (c: CodexDone) => {
  const min = Math.floor((Date.parse(c.ended ?? '') - Date.parse(c.since ?? '')) / 60_000)
  return Number.isNaN(min) ? '' : min < 1 ? '<1 min' : `${min} min`
}
/** "Done · 19:40 · took 12 min", local time */
export function codexDone(c: CodexDone): string {
  const at = Date.parse(c.ended ?? ''), took = codexTook(c)
  return [CODEX_END[c.state] ?? 'Done', at ? new Date(at).toTimeString().slice(0, 5) : '', took && `took ${took}`].filter(Boolean).join(' · ')
}
/** Text cut into lines of at most `width` cells, so a card knows its exact height; past `max` lines it ends in … */
export function foldCells(s: string, width: number, max = 3): string[] {
  const lines = ['']
  for (const ch of s) {
    if (cells(lines.at(-1)! + ch) > width) lines.push('')
    lines[lines.length - 1] += ch
  }
  return lines.length > max ? [...lines.slice(0, max - 1), `${lines[max - 1]!.slice(0, -2)}…`] : lines
}
const CODEX_END: Record<string, string> = { failed: 'Failed', cancelled: 'Cancelled', lost: 'Lost' }
/** "review · SCOPE (bundle 1 of 4) · 01-05 16:23 · 4 min · Failed": an ended run in the opened card, local time */
export function codexLogLine(c: CodexDone): string {
  const at = Date.parse(c.ended ?? '')
  return [c.kind, c.title || '-', at ? new Date(at - new Date(at).getTimezoneOffset() * 60_000).toISOString().slice(5, 16).replace('T', ' ') : '',
    codexTook(c), CODEX_END[c.state] ?? ''].filter(Boolean).join(' · ')
}
/** dispatch's ledger lines on what became of them: "<worker> · note: Codex …", newest first */
export const codexNotes = (list: Entry[], who: string) => list.filter(e => e.who === who && e.kind === 'note' && /^Codex/.test(e.text)).slice(-5).reverse()
/** A card's own Codex reading, like Claude's: each card shows what its own machine or container's last Codex run wrote, never
 * another machine's. acct "acct 1a2b · free" (or the name board.json codexAccounts gives
 * that hash), last "last run 12/22 01:45" (local time) = when Codex wrote it, so an old number shows as old. */
export function codexWho(u: Row['codexUsage'] = [], names: Record<string, string> = {}): { acct: string; last: string } {
  const x = u[0]
  if (!x) return { acct: '', last: '' }
  const d = x.at ? new Date(x.at * 1000) : undefined
  return { acct: [x.acct ? names[x.acct] ?? `acct ${x.acct.slice(0, 4)}` : '', x.plan ?? ''].filter(Boolean).join(' · '),
           last: d ? `last run ${d.getMonth() + 1}/${d.getDate()} ${d.toTimeString().slice(0, 5)}` : '' }
}
/** "Codex 30d 2% (resets 1/20)" beside Claude's limits; the same 70/90 levels */
export const codexUsageText = (u: Row['codexUsage'] = [], now = Date.now()) => (u.length ? `Codex ${u.map(x => `${x.name} ${x.pct}%${resetText(x.reset, now)}`).join(' · ')}` : '')
/** A card's info as rows of pieces with a faint │ between them: ⌂ machine; Claude model │ account │ version, its limits on the
 * next line; Codex version │ limits when known. No background and no padding to other cards: those made the pieces run
 * together and wrap. compact: one ⌂ row. */
export type Chip = { text: string; color?: string }
export function chipRows(at: { host: string; docker?: string; project?: string }, i: Info = {}, u?: Usage, cu?: Row['codexUsage'], compact = false, now = Date.now(), who = { acct: '', last: '' }): { label: string; chips: Chip[] }[] {
  const keep = (l: Chip[]) => l.filter(c => c.text)
  const machine = keep([{ text: at.host }, { text: at.docker ? `docker ${at.docker}` : '' }, { text: at.project ?? '' }])
  // one piece per window, so a narrow card moves "Week 23% (resets Fri 17:00)" down whole instead of splitting it
  const pieces = (s: string, color?: string) => s.split(' · ').filter(Boolean).map(text => ({ text, color }))
  const model = { text: shortModel(i.model) || '…' }, used = pieces(usageText(u, now), usageColor(u))
  if (compact) return [{ label: '⌂', chips: keep([...machine, model, ...used]) }]
  const rows = [{ label: '⌂', chips: machine }, { label: 'Claude', chips: keep([model, { text: [i.email, i.plan].filter(Boolean).join(' · ') }, { text: i.cc ? `v${i.cc}` : '' }]) }]
  if (used.length) rows.push({ label: '', chips: used })
  const cx = pieces(codexUsageText(cu, now).replace(/^Codex /, ''), codexUsageColor(cu))
  if (i.codex || cx.length) rows.push({ label: 'Codex', chips: keep([{ text: i.codex ? `v${i.codex}` : '' }, { text: who.acct }, ...cx, { text: who.last }]) })
  return rows
}
/** A row's pieces in lines at `width` cells: the label takes 7, " │ " 3; a piece never splits, it starts the next line. */
export function chipLines(chips: Chip[], width: number): Chip[][] {
  const lines: Chip[][] = [[]]
  let x = 0
  for (const c of chips) {
    const n = cells(c.text)
    if (x && x + 3 + n > width - 7) { lines.push([]); x = 0 }
    x += (x ? 3 : 0) + n
    lines[lines.length - 1]!.push(c)
  }
  return lines
}
/** In a Codex box, beside its name: "30d 25% used · 75% left (resets 1/20)", the window with the least left (the account line has them all) */
export function codexLeftText(u: Row['codexUsage'] = [], now = Date.now()): string {
  if (!u.length) return ''
  const x = u.reduce((a, b) => (b.pct > a.pct ? b : a))
  return `${x.name} ${x.pct}% used · ${Math.max(0, 100 - x.pct)}% left${resetText(x.reset, now)}`
}
export const codexUsageColor = (u: Row['codexUsage'] = []) => usageColor({ five: Math.max(0, ...u.map(x => x.pct)) })
export const running = (d: { state: string; job?: Job }) => d.state === 'idle' && !!d.job?.what && d.job.alive !== false
// mine: this worker's ledger lines. Working: the open asked (a request typed by the user: its transcript line; woke on its own: the done of its last reply, or a later note such as "restarted, carries on").
// Answered: the reply's Summary, else the ledger done (a decision comes as a question screen, not a reply ending in "?").
// a turn that did not finish: an API error (a usage limit) cut it, Esc stopped it, or a hook refused the request (worker.py status)
export const stopped = (d: { failed?: string; interrupted?: boolean }) => !!(d.failed || d.interrupted)
export function nowLine(d: { state: string; screen?: string[]; task?: string; step?: string; reply?: string; stalled?: string; by?: string; job?: Job; failed?: string; interrupted?: boolean; blocked?: string }, mine: Entry[] = []): string {
  // not the reply before it as "Done" (a window cut by its limit read busy for good)
  if (stopped(d)) return `${d.failed ?? (d.blocked ? `blocked by a hook: ${d.blocked}` : 'stopped with Esc')}${d.task ? ` · ${d.task}` : ''}`
  if (running(d)) return jobLine(d.job!)
  if (d.stalled && d.state === 'menu') return `stuck? · ${d.stalled}${d.task ? ` · ${d.task}` : ''}`
  if (d.state === 'menu') return activity(d.state, d.screen ?? [])
  const asked = mine.findLast(e => e.kind === 'asked'), done = mine.findLast(e => e.kind === 'done')
  const open = asked && (!done || mine.indexOf(asked) > mine.indexOf(done)) ? asked : undefined
  const note = mine.findLast(e => e.kind === 'note')
  const since = note && (!done || mine.indexOf(note) > mine.indexOf(done)) ? note : done
  const fallback = d.task || (d.state === 'busy' && d.step) || activity(d.state, d.screen ?? [])
  if (d.state === 'busy') return (d.by === 'user' ? d.task : open?.text ?? since?.text) || fallback
  return replySummary(d.reply) ?? done?.text ?? (d.task ? `done · ${d.task}` : fallback)
}

// A question screen as text: every question (header — question) and its options numbered as choose counts them.
export const questionText = (qs: Question[]) =>
  qs.map((q, i) => [
    `${qs.length > 1 ? `${i + 1}/${qs.length} ` : ''}${q.header ? `${q.header} — ` : ''}${q.question}${q.multiSelect ? ' (several allowed)' : ''}`,
    ...(q.options ?? []).map((o, j) => `  ${j + 1}. ${o.label}${o.description ? ` — ${o.description}` : ''}`),
  ].join('\n')).join('\n\n')

// The name before that line: what the text is, not the state badge
// Claude's own state badge per card
export const look = {
  busy: { label: ' WORKING ', color: 'warning' },
  idle: { label: ' BREAK ', color: 'success' }, // Claude's badge: WORKING or BREAK
  menu: { label: ' Need! ', color: 'error' }, // a question screen: the user has something to answer
  error: { label: ' OFFLINE ', color: 'inactive' },
  checking: { label: ' CHECKING ', color: 'inactive' },
  unknown: { label: ' NO HOOK ', color: 'inactive' }, // no state hook in that pane: run install.sh there
} as const
export const nowLabel = (state: string, jobRuns?: boolean, stopped?: boolean) => (state === 'busy' ? 'Working' : stopped ? 'Stopped' : jobRuns ? 'Running' : 'Done')
// the label's own color, apart from the badge: Working orange, Running blue, Done green, Stopped red
export const labelColor = (label: string) => (label === 'Working' ? 'claude' : label === 'Running' ? 'suggestion' : label === 'Stopped' ? 'error' : 'success')

// The one line of a worker's screen that says what it is doing now.
export function activity(state: string, screen: string[]): string {
  const last = (re: RegExp) => [...screen].reverse().find(l => re.test(l))?.trim()
  if (state === 'menu') return last(/Do you want|\?\s*$/) ?? 'a question is up'
  if (state === 'busy') return 'working' // what it is on comes from the hook's step, not the screen
  // a status line ("● full $0.00 0s") also starts with ●: a dollar amount marks it
  return last(/· done /) ?? last(/^\s*●(?!.*\$\d)/) ?? 'idle'
}

// dispatch/log.md lines: "- 2026-01-05 01:44 · gpu · asked(← laptop): text", an optional zone after the time
// ("01:44 UTC+0900"); who, kind and from are best effort.
export function parseLog(md: string, names: string[]): Entry[] {
  return md.split('\n').flatMap(line => {
    const m = line.match(/^- (\d{4}-\d\d-\d\d) (\d\d:\d\d)(?: [^ ·]+)? · (.*)$/)
    if (!m) return []
    const [, day, time, rest] = m as unknown as [string, string, string, string]
    const parts = rest.split(' · ')
    const head = parts[0] ?? ''
    // the exact name first: "lab-eval" also starts with lab-train's short name "lab"
    const who = names.find(n => head === n) ?? names.find(n => head.startsWith(n) || head.startsWith(short(n))) ?? ''
    const body = who ? parts.slice(1).join(' · ') : rest
    const kind = /^done/.test(body) ? 'done' : /^asked/.test(body) ? 'asked' : /^pending/.test(body) ? 'pending' : /^decided/.test(body) ? 'decided'
      : /^job done/.test(body) ? 'job done' : /^job/.test(body) ? 'job' : 'note'
    const text = body.replace(/^(done|asked|note|pending|decided|job done|job)(\([^)]*\))?:?\s*/, '')
    const marked = body.match(/^\S+\(←\s*([\w-]+)/)?.[1]
    const from = names.find(n => marked && (n === marked || short(n) === marked)) ?? ''
    return [{ time: `${day.slice(5)} ${time}`, who, kind, text, from }]
  })
}

// dispatch's own put-off decisions: a "dispatch · pending: X" line stays open until a later "dispatch · decided: X → pick"
// whose part before " → " is the same X. Ledger only, no model call.
export function openDecisions(list: Entry[]): string[] {
  const open: string[] = []
  for (const e of list) {
    if (e.who !== 'dispatch') continue
    if (e.kind === 'pending') open.push(e.text.trim())
    else if (e.kind === 'decided') { const i = open.indexOf(e.text.split(' → ')[0]!.trim()); if (i >= 0) open.splice(i, 1) }
  }
  return open
}
// History shows each worker's last HISTORY_PER lines, plus what is still open however old: dispatch's pending decisions and jobs
// without their closing line, and a "note: delegated: X — scope" without "note: delegation done: X" (the whole ledger in
// "All history" would pass the pane's 20000-node limit once the ledger grows to a few times its size).
export const HISTORY_PER = 10
export function pinned(list: Entry[]): Set<Entry> {
  const dec: Entry[] = [], job: Entry[] = [], del: Entry[] = []
  const what = (en: Entry) => { const t = en.text.trim(), i = t.lastIndexOf(' · '); return i < 0 ? t : t.slice(0, i) }
  const task = (en: Entry) => en.text.trim().replace(/^delegated:\s*/, '').split(' — ')[0]!.trim()
  const close = (open: Entry[], hit: (en: Entry) => boolean) => { const i = open.findIndex(hit); if (i >= 0) open.splice(i, 1) }
  for (const e of list) {
    if (e.who !== 'dispatch') continue
    const t = e.text.trim()
    if (e.kind === 'pending') dec.push(e)
    else if (e.kind === 'decided') close(dec, d => d.text.trim() === t.split(' → ')[0]!.trim())
    else if (e.kind === 'job') job.push(e)
    else if (e.kind === 'job done') close(job, j => what(j) === t)
    else if (e.kind === 'note' && /^delegation done:/.test(t)) close(del, d => task(d) === t.replace(/^delegation done:\s*/, '').trim())
    else if (e.kind === 'note' && /^delegated:/.test(t)) del.push(e)
  }
  return new Set([...dec, ...job, ...del])
}
/** picked in order, cut to the last n of each group (by), plus the pinned ones */
export function recent(picked: Entry[], pin: Set<Entry>, by: (en: Entry) => string, n = HISTORY_PER): Entry[] {
  const seen = new Map<string, number>(), keep = new Set<Entry>()
  for (let i = picked.length - 1; i >= 0; i--) {
    const en = picked[i]!, k = by(en), c = seen.get(k) ?? 0
    if (c < n) { keep.add(en); seen.set(k, c + 1) }
  }
  return picked.filter(en => keep.has(en) || pin.has(en))
}
// What the user left to dispatch: "dispatch · note: delegated: <worker or group> · <what> — <scope>" stays open until
// "note: delegation done: <the part before ' — ', letter for letter>". A worker's name puts it on that card, a group's (board.json
// groups) on every card of the group; a line without a name shows on dispatch's card only. Ledger only, no model call.
export type Delegation = { who: string; what: string; scope: string; workers: string[] }
export function openDelegations(list: Entry[], workers: string[] = [], groups: Group[] = []): Delegation[] {
  const open: { key: string; d: Delegation }[] = []
  for (const e of list) {
    const t = e.text.trim()
    if (e.who !== 'dispatch' || e.kind !== 'note') continue
    if (/^delegation done:/.test(t)) { const k = t.replace(/^delegation done:\s*/, '').trim(), i = open.findIndex(o => o.key === k); if (i >= 0) open.splice(i, 1) }
    else if (/^delegated:/.test(t)) {
      const [key = '', ...rest] = t.replace(/^delegated:\s*/, '').split(' — ')
      const i = key.indexOf(' · '), name = i < 0 ? '' : key.slice(0, i).trim(), g = groups.find(x => x.name === name)
      const who = g || workers.includes(name) ? name : ''
      open.push({ key: key.trim(), d: { who, what: (who ? key.slice(i + 3) : key).trim(), scope: rest.join(' — ').trim(), workers: g ? g.workers : who ? [who] : [] } })
    }
  }
  return open.map(o => o.d)
}
/** The standing ones: lines "- Standing delegation: <what>: <scope>" (or " — <scope>") of the project's CLAUDE.md. They show on
 * dispatch's card and in the counts, never on a worker's card; a standing delegation written without that mark does not show,
 * so the skill tells dispatch to mark it. */
export function standingDelegations(md: string): Delegation[] {
  return md.split('\n').flatMap(line => {
    const m = /^\s*[-*]\s*\**standing delegation\**\s*[:：]\s*(.+)$/i.exec(line)
    if (!m) return []
    const t = m[1]!.trim(), i = [t.indexOf(': '), t.indexOf(' — ')].filter(x => x > 0).sort((a, b) => a - b)[0] ?? -1
    return [{ who: 'standing', what: (i < 0 ? t : t.slice(0, i)).trim(), scope: i < 0 ? '' : t.slice(i).replace(/^(: | — )/, '').trim(), workers: [] }]
  })
}
export const delegationLine = (open: Delegation[]) => `🔵 ${open.length} delegated · ${open.map(d => d.what).join('; ')}`
export const decisionLine = (open: string[]) => `${open.length} pending · ${open.join('; ')}`
// dispatch's own long jobs (scp etc., whose pid it cannot see): "dispatch · job: X · 15:40" stays open until
// "dispatch · job done: X" (X = the part before " · <eta>"); several at once. Ledger only, no model call.
export function openJobs(list: Entry[]): { what: string; eta?: string }[] {
  const open: { what: string; eta?: string }[] = []
  for (const e of list) {
    if (e.who !== 'dispatch') continue
    const t = e.text.trim(), i = t.lastIndexOf(' · ')
    if (e.kind === 'job') open.push(i < 0 ? { what: t } : { what: t.slice(0, i), eta: t.slice(i + 3) })
    else if (e.kind === 'job done') { const k = open.findIndex(j => j.what === t); if (k >= 0) open.splice(k, 1) }
  }
  return open
}
export const jobsLine = (open: { what: string; eta?: string }[], now = Date.now()) =>
  `${open.length} running · ${open.map(j => jobLine(j, now)).join('; ')}`
// dispatch card's Now: a question screen first, then put-off decisions, then running jobs
export const dispatchNow = (self: string, decisions: string[], jobs: { what: string; eta?: string }[], now = Date.now()) =>
  self === 'waiting' ? 'waiting for your answer'
    : [decisions.length ? decisionLine(decisions) : '', jobs.length ? jobsLine(jobs, now) : ''].filter(Boolean).join(' / ')
      || (self === 'busy' ? 'relaying and writing up' : 'waiting for your next request')

let polling = false
let boardCache: Board | undefined
let root = '.' // the session's folder, set at session.start
async function readBoardFor($: { fs: { read: (p: string) => Promise<string> } }): Promise<Board | undefined> {
  try {
    boardCache = JSON.parse(await $.fs.read(`${root}/dispatch/board.json`))
  } catch {
    // keep the last good one
  }
  return boardCache
}

// An ended run's result: asked of its worker once, kept in dispatch/codex/<id>.json (the folder ignores itself in git), so
// neither the 15 s status nor board-state.json carries it, and the web board still asks no worker.
// shortcut: the files are never removed (about 10-20 KB a run); clean by age if the folder ever gets big.
const codexFile = (id: string) => `${root}/dispatch/codex/${id}.json`
const codexDir = async ($: EngineInterface) => {
  await $.process.run(['mkdir', '-p', `${root}/dispatch/codex`])
  await $.fs.write(`${root}/dispatch/codex/.gitignore`, '*\n')
}
const CLOSED = () => `${root}/dispatch/codex/closed.json`
async function closeCodex($: EngineInterface, ids: string[]): Promise<void> {
  await update($, codexClosed, old => codexShut(old, ids))
  await codexDir($)
  await $.fs.write(CLOSED(), JSON.stringify(await read($, codexClosed)))
  await snapshot($)
}
const codexAsked = new Set<string>() // once per session: a run whose result cannot be read is not asked again every 15 s
async function keepCodex($: EngineInterface, board: Board, script: string, list: Row[]): Promise<void> {
  for (const r of list) for (const { id } of r.codexLog ?? []) {
    const w = board.workers.find(x => x.name === r.name)
    if (!w || !id || !/^[\w-]+$/.test(id) || codexAsked.has(id)) continue
    codexAsked.add(id)
    if (await $.fs.exists(codexFile(id))) continue
    const args = ['codex', w.pane, '--id', id]
    const got = await $.process.run(
      w.host === 'local' ? ['python3', '-', ...args]
        : remoteCall(w, `codex ${sq(w.pane)} --id ${sq(id)}`),
      { stdin: script, timeoutMs: 25_000 }).catch(() => undefined)
    let text: unknown
    try { text = JSON.parse(got?.stdout.trim().split('\n').pop() || '{}').text } catch { /* not readable: shown as such */ }
    if (typeof text !== 'string') continue
    await codexDir($)
    await $.fs.write(codexFile(id), JSON.stringify({ text }))
  }
}

/** The ledger lines the web page draws: its last n, and of each worker the last asked and done (the "x →" mark) and the last
 * 5 Codex notes. The whole ledger went into board-state.json before: 281 KB of 398 KB, fetched every 3 s. */
export function webLog(list: Entry[], n = 80): Entry[] {
  const keep = new Set(list.slice(-n)), seen = new Map<string, number>()
  for (let i = list.length - 1; i >= 0; i--) {
    const e = list[i]!, codex = e.kind === 'note' && /^Codex/.test(e.text)
    if (!codex && e.kind !== 'asked' && e.kind !== 'done') continue
    const k = `${e.who} ${codex ? 'Codex' : e.kind}`, c = seen.get(k) ?? 0
    if (c < (codex ? 5 : 1)) { keep.add(e); seen.set(k, c + 1) }
  }
  return list.filter(e => keep.has(e))
}

type Store = Parameters<typeof read>[0] & { fs: { write: (p: string, t: string) => Promise<unknown> } }
// The web board is this pane in a browser: it shows exactly what the pane holds, written here, and asks no worker itself.
async function snapshot($: Store): Promise<void> {
  const board = boardCache
  const state = {
    at: Date.now(),
    me: await read($, me),
    rows: await read($, rows),
    codexClosed: await read($, codexClosed),
    info: await read($, info),
    log: webLog(await read($, log)),
    decisions: openDecisions(await read($, log)),
    delegations: [...(await read($, standing)), ...openDelegations(await read($, log), (board?.workers ?? []).map(w => w.name), board?.groups)],
    jobs: openJobs(await read($, log)).map(j => jobLine(j)),
    workers: (board?.workers ?? []).map(({ name, role, host, docker, project }) => ({ name, role, host, docker, project })),
    groups: board?.groups ?? [],
    icon: iconOf(board?.icon),
    codexAccounts: board?.codexAccounts ?? {},
    localEvery: localEvery(board),
  }
  await $.fs.write(`${root}/dispatch/board-state.json`, JSON.stringify(state)).catch(() => undefined)
}

async function reopen($: EngineInterface): Promise<void> {
  const r = await $.ui.open({ id: PANE, title: 'Dispatch', focus: true })
  await update($, closed, () => !r.isPlaced)
}

// /clear starts the session's values over and raises no session.start: the ones that say what is shut are put back
async function restore($: EngineInterface): Promise<void> {
  const shut: unknown = await $.fs.read(CLOSED()).then(s => JSON.parse(s)).catch(() => [])
  await update($, codexClosed, () => (Array.isArray(shut) ? shut.map(String) : []))
  await update($, webOn, () => !!web)
  const up = (await $.ui.panes()).some(p => p.id === PANE && p.isPlaced)
  await update($, closed, () => !up)
}

// opens the pane and starts its looks, once the session's folder is known to be a dispatch folder
// (a function of this file's top level: the engine hands $ to no other)
async function start($: EngineInterface, base: string): Promise<void> {
  root = base
  // a reload or a new session has no server child: the button starts off
  await update($, webOn, () => false)
  const shut: unknown = await $.fs.read(CLOSED()).then(s => JSON.parse(s)).catch(() => [])
  await update($, codexClosed, () => (Array.isArray(shut) ? shut.map(String) : []))
  await $.command.register({ name: 'workers', description: 'Show the dispatch workers pane' })
  const opened = await $.ui.open({ id: PANE, title: 'Dispatch' })
  await update($, closed, () => !opened.isPlaced)

  const readBoard = async (): Promise<Board> =>
    (boardCache = JSON.parse(await $.fs.read(`${root}/dispatch/board.json`)) as Board)

  // only: the workers to look at now (the fast look found them changed, or only their mark has come); the rest keep their row
  const poll = async (only?: string[]): Promise<boolean> => {
    if (polling) return false
    polling = true
    try {
      const board = await readBoard()
      const script = await $.fs.read(board.worker)
      const ledger = await read($, log)
      const fresh = await Promise.all(
        board.workers.map((w, i) => ({ w, i })).filter(x => !only || only.includes(x.w.name)).map(async ({ w, i }): Promise<Row> => {
          // n: the board number (board.json order, from 1); board-state.json carries it so dispatch's status table matches
          const base = { name: w.name, n: i + 1, role: w.role ?? '', checkedAt: Date.now() }
          try {
            const r = await $.process.run(
              w.host === 'local' ? ['python3', '-', 'status', w.pane] : remoteCall(w, `status ${sq(w.pane)}`),
              { stdin: script, timeoutMs: 25_000 },
            )
            const d = withBg(JSON.parse(r.stdout.trim().split('\n').pop() || '{}'))
            if (!d.state) return { ...base, state: 'error', activity: (d.error ?? r.stderr).trim().slice(0, 120) }
            return { ...base, state: d.state, running: running(d), ...(stopped(d) ? { stopped: true } : {}),
              activity: nowLine(d, ledger.filter(e => e.who === w.name)), reply: d.reply ?? '', usage: d.usage,
              ...(d.bg && d.shells?.length ? { shells: shellLine(d.shells) } : {}),
              ...(d.codex?.length ? { codex: d.codex } : {}), ...(d.codex_log?.length ? { codexLog: d.codex_log } : {}), ...(d.codex_usage?.length ? { codexUsage: d.codex_usage } : {}),
              ...(d.state === 'menu' && d.questions?.length ? { questions: d.questions } : {}) }
          } catch (err) {
            return { ...base, state: 'error', activity: String(err).slice(0, 120) }
          }
        }),
      )
      // board order: a worker put on the board shows at its own first look, one taken off goes at the next
      await update($, rows, old => (only ? board.workers.flatMap(w => fresh.find(f => f.name === w.name) ?? old.find(o => o.name === w.name) ?? []) : fresh))
      await snapshot($)
      void keepCodex($, board, script, fresh).catch(() => undefined)
      return true
    } catch (err) {
      $.ui.status(`dispatch-board: ${String(err).slice(0, 80)}`)
      return false
    } finally {
      polling = false
    }
  }

  let sigs: Record<string, string> = {}
  const fastLook = async () => {
    if (polling) return
    try {
      const board = boardCache ?? (await readBoard())
      const local = board.workers.filter(w => w.host === 'local')
      if (!local.length) return
      const r = await $.process.run(['python3', '-', 'peek', local.map(w => w.pane).join(',')], { stdin: await $.fs.read(board.worker), timeoutMs: 5_000 })
      const now = changedPanes(sigs, JSON.parse(r.stdout.trim().split('\n').pop() || '{}'))
      const names = local.filter(w => now.changed.includes(w.pane)).map(w => w.name)
      if (!names.length || (await poll(names))) sigs = now.sigs // a look that could not run is tried again next time
    } catch {
      // an older worker.py without peek, or tmux gone: the full look still runs
    }
  }

  const readStanding = async () => {
    // the project's CLAUDE.md sits beside dispatch/, or one up when the ledger is under docs/
    const md = await $.fs.read(`${root}/CLAUDE.md`).catch(() => $.fs.read(`${root}/../CLAUDE.md`)).catch(() => '')
    const now = standingDelegations(md)
    if (JSON.stringify(now) === JSON.stringify(await read($, standing))) return
    await update($, standing, () => now)
    await snapshot($)
  }
  const readLog = async () => {
    void readStanding().catch(() => undefined)
    try {
      const board = await readBoard()
      const md = await $.fs.read(`${root}/dispatch/log.md`)
      const list = parseLog(md, [...board.workers.map(w => w.name), 'dispatch'])
      const old = await read($, log)
      if (JSON.stringify(old) === JSON.stringify(list)) return // not the count: a line written over keeps it
      await update($, log, () => list)
      await snapshot($)
    } catch {
      // no ledger yet: keep the timeline empty
    }
  }

  const readInfo = async () => {
    try {
      const board = await readBoard()
      const script = await $.fs.read(`${$.plugin.root}/assets/info.py`)
      const ask = async (argv: string[]): Promise<Info> => {
        const r = await $.process.run(argv, { stdin: script, timeoutMs: 40_000 })
        return JSON.parse(r.stdout.trim().split('\n').pop() || '{}')
      }
      const got = await Promise.all([
        ...board.workers.map(async w => {
          const i = await ask(w.host === 'local' ? ['python3', '-', w.pane] : remoteCall(w, sq(w.pane))).catch(() => ({}) as Info)
          return [w.name, { ...i, project: w.project ?? i.project }] as const
        }),
        ...(board.dispatch ? [ask(['python3', '-', board.dispatch.pane]).catch(() => ({}) as Info).then(i => ['dispatch', i] as const)] : []),
      ])
      // a fresh /clear has no model yet: keep the one seen before
      await update($, info, old => Object.fromEntries(got.map(([k, i]) => [k, { ...i, model: i.model ?? old[k]?.model, cc: i.cc ?? old[k]?.cc }])))
      await snapshot($)
    } catch {
      // keep what is there
    }
  }

  void poll()
  void readLog()
  void readInfo()
  $.clock.every(INFO_MS, () => void readInfo())
  // to just past the next mark of either step (+20 ms, so the wait after it is a whole step); the step is read at every
  // mark, so a new choice counts from the next look
  const untilNext = (now: number) => Math.min(untilMark(now, localEvery(boardCache) * 1000), untilMark(now, POLL_MS)) + 20
  let last = await $.clock.now() // the look above was full
  const onMark = async () => {
    const now = await $.clock.now()
    $.clock.after(untilNext(now), () => void onMark())
    const due = looksDue(now, last, localEvery(boardCache) * 1000)
    const names = (boardCache?.workers ?? []).filter(w => (w.host === 'local' ? due.near : due.far)).map(w => w.name)
    // a look still running (a slow SSH worker) would skip this one: `last` stays, so it is taken at the next mark of
    // either step, not a whole chosen step (20 or 60 s) later
    if (names.length && polling) return
    last = now
    if (due.near && due.far) void poll()
    else if (names.length) void poll(names)
    else if (due.fast) void fastLook()
  }
  $.clock.after(untilNext(last), () => void onMark())
  $.clock.every(LOG_MS, () => void readLog())
  // animate only while someone works or waits on a question: an idle board does not redraw,
  // but for motion's coffee, once in 2 s (every second frame, 40 ticks on: the steam turns, the header's spinner stays on its glyph)
  let still = 0
  $.clock.every(FRAME_MS, async () => {
    const now = await read($, rows)
    if ((await read($, me)) === 'busy' || now.some(r => r.state === 'busy' || r.state === 'menu' || r.codex?.length)) await update($, tick, n => (n + 1) % 1000)
    else if (iconOf(boardCache?.icon) === 'motion' && ++still % 2 === 0) await update($, tick, n => (n + 40) % 1000)
  })
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    const cwd = e.cwd
    // loaded in every session (install.sh CLAUDE_CODE_PLUGIN_DIRS): only a dispatch master folder gets the pane
    // the ledger is <folder>/dispatch, or <folder>/docs/dispatch when the project keeps its records in docs/ (SKILL.md)
    const find = async () => (await $.fs.exists(`${cwd}/dispatch/board.json`)) ? cwd
      : (await $.fs.exists(`${cwd}/docs/dispatch/board.json`)) ? `${cwd}/docs` : undefined
    const base = await find()
    if (base) await start($, base)
    else {
      // a session that hands out its first work writes board.json after it started, and /clear does not start it again: keep looking, open the pane when the file appears
      const wait = $.clock.every(WAIT_MS, async () => {
        const found = await find().catch(() => undefined)
        if (!found || root !== '.') return
        wait.cancel()
        await start($, found)
      })
    }
    return next(e)
  })

  // Every session with this plugin, worker or master, leaves its account's limits where worker.py status reads them:
  // "<5h %> <reset> <week %> <reset> <written>", epoch seconds, "-" = none.
  on('session.measure', async ($, e, next) => {
    if (e.changed.includes('rateLimits')) {
      const file = usageFile(await $.env.get('CLAUDE_CONFIG_DIR'), await $.env.get('HOME'))
      if (file) await $.fs.write(file, usageLine(e.rateLimits, Date.now())).catch(() => undefined)
    }
    return next(e)
  })

  on('session.state', async ($, e, next) => {
    const was = await read($, me)
    await update($, me, () => e.status)
    if (root !== '.' && was !== e.status) await snapshot($)
    return next(e)
  })

  on('classic.SessionStart', async ($, e, next) => {
    if (e.source === 'clear' && root !== '.') await restore($)
    return next(e)
  })

  on('command.run', { command: 'workers' }, async $ => {
    await reopen($)
    return { text: 'Dispatch pane opened.' }
  })

  on('ui.close', { id: PANE }, async ($, e, next) => {
    await update($, closed, () => true)
    return next(e)
  })

  // a closed pane leaves one line above the prompt to bring it back
  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    if (root === '.' || e.props.hasSurvey || !(await read($, closed))) return next(e)
    const { Box, Text, Button } = $.ui.resolve(e)
    const list = await read($, rows)
    const n = (st: string) => list.filter(r => r.state === st).length
    const ledger = await read($, log)
    const asks = n('menu') + openDecisions(ledger).length
    const runs = list.filter(r => r.running).length + openJobs(ledger).length
    const dels = (await read($, standing)).length + openDelegations(ledger).length
    return (
      <Box gap={1}>
        <Text wrap="truncate-end">
          <Text color="claude" bold>✻ Dispatch </Text>
          <Text color="warning">✳ {n('busy')}</Text>
          <Text color="error">  ? {asks}</Text>
          <Text color="success">  ✓ {n('idle')}</Text>
          {runs > 0 && <Text color="suggestion">  ▶ {runs}</Text>}
          {dels > 0 && <Text color="suggestion">  🔵 {dels}</Text>}
        </Text>
        <Button key="reopen" hotkey="d" variant="primary" label="Open the dispatch pane" onPress={() => void reopen($)}>
          Open pane (d)
        </Button>
      </Box>
    )
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Text, Button } = $.ui.resolve(e)
    const raw = await read($, rows)
    const list = raw
    const entries = await read($, log)
    const { open, density = 2, codex: codexOpen } = await read($, view)
    const shut = await read($, codexClosed)
    const codexText = codexOpen ? await $.fs.read(codexFile(codexOpen)).then(s => String(JSON.parse(s).text)).catch(() => '') : ''
    const t = await read($, tick)
    const self = await read($, me)
    const infos = await read($, info)
    const board = await readBoardFor($)
    const chipsOf = (name: string) => {
      const w = board?.workers.find(x => x.name === name), i = infos[name] ?? {}, r = raw.find(x => x.name === name)
      const at = w ? { host: w.host === 'local' ? 'this machine' : w.host, docker: w.docker, project: i.project } : { host: 'this machine', project: i.project }
      return chipRows(at, i, r?.usage, r?.codexUsage, density < 2, Date.now(), codexWho(r?.codexUsage, board?.codexAccounts))
    }
    const LABEL: Record<string, string> = { Claude: 'claude', Codex: CODEX_COLOR }
    // width: the card's text cells, so the lines here are the ones the card's height counts (metaRows)
    const metaLines = (name: string, width: number) => chipsOf(name).flatMap(({ label, chips }) => chipLines(chips, width).map((line, k) => ({ label: k ? '' : label, line })))
    const Meta = ({ name, width }: { name: string; width: number }) => (
      <Box flexDirection="column">
        {metaLines(name, width).map(({ label, line }) => (
          <Text wrap="wrap">
            <Text color={LABEL[label]} dimColor={!LABEL[label]}>{label.padEnd(7)}</Text>
            {line.map((c, j) => <Text>{j ? <Text dimColor> │ </Text> : null}<Text color={c.color}>{c.text}</Text></Text>)}
          </Text>
        ))}
      </Box>
    )
    const toggle = (what: string) => update($, view, v => ({ ...v, open: v.open === what ? '' : what }))
    const webIsOn = await read($, webOn)
    const toggleWeb = async () => {
      if (web) {
        await web.return({ code: 0, signal: null } as unknown as ProcessSpawnResult)
        web = undefined
        return update($, webOn, () => false)
      }
      const port = Number((await $.process.run(['python3', '-c', FREE_PORT]).catch(() => undefined))?.stdout.trim()) || WEB_PORT
      const stream = $.process.spawn({ argv: ['python3', `${$.plugin.root}/web/server.py`, root, '--port', String(port)] })
      web = stream
      await update($, webOn, () => true)
      // the loop is the server's life: Stop, the session ending or a reload ends it
      void (async () => {
        try {
          for await (const _ of stream) { /* drain */ }
        } catch (err) {
          $.ui.toast(`web board: ${String(err).slice(0, 80)}`)
        } finally {
          if (web === stream) web = undefined
          await update($, webOn, () => false)
        }
      })()
      const url = `http://127.0.0.1:${port}`
      await $.process.run(['open', url]).catch(() => $.process.run(['xdg-open', url])).catch(() => $.ui.toast(`web board: ${url}`))
    }
    const resize = (d: number) => update($, view, v => ({ ...v, density: Math.min(2, Math.max(0, (v.density ?? 2) + d)) }))
    // board.json is dispatch's file: read as it is now, one key changed, the rest as it was written. watch reads it every round.
    const nextLocal = async () => {
      try {
        const raw = await $.fs.read(`${root}/dispatch/board.json`), now = JSON.parse(raw) as Board
        const n = LOCAL_STEPS[(LOCAL_STEPS.indexOf(localEvery(now)) + 1) % LOCAL_STEPS.length]!
        boardCache = { ...now, localEvery: n }
        await $.fs.write(`${root}/dispatch/board.json`, withLocalEvery(raw, n))
        await snapshot($)
        await update($, tick, n => (n + 1) % 1000) // redraw: the label is read from board.json, no atom holds it
      } catch (err) {
        $.ui.toast(`board.json: ${String(err).slice(0, 80)}`)
      }
    }

    const colorOf = (who: string) => {
      const r = list.find(x => x.name === who)
      return r ? look[r.state].color : 'inactive'
    }
    const kindColor: Record<string, string> = { done: 'success', asked: 'suggestion', note: 'inactive', pending: 'error', decided: 'success', job: 'suggestion', 'job done': 'success' }
    const glyph = (k: string) => (k === 'done' || k === 'decided' || k === 'job done' ? '✓' : k === 'asked' || k === 'job' ? '→' : k === 'pending' ? '!' : '·')
    const hms = (n: number) => new Date(n).toTimeString().slice(0, 8) // local time
    const icon = (st: string) => (st === 'busy' ? SPIN[t % SPIN.length] : st === 'menu' ? '?' : st === 'idle' ? '✓' : '×')
    const decisions = openDecisions(entries)
    const jobs = openJobs(entries)
    const dels = [...(await read($, standing)), ...openDelegations(entries, list.map(r => r.name), board?.groups)]
    const delsOf = (name: string) => (name === 'dispatch' ? dels : dels.filter(d => d.workers.includes(name)))
    const runs = list.filter(r => r.running).length + jobs.length
    // dispatch's open decisions count as questions waiting on the user
    const count = (st: Row['state']) => list.filter(r => r.state === st).length + (st === 'menu' ? decisions.length : 0)

    const lastOf = (who: string, kind: string) =>
      [...entries].reverse().find(en => en.who === who && en.kind === kind)
    const indexOf = (en?: Entry) => (en ? entries.indexOf(en) : -1)

    const Arrow = ({ en }: { en: Entry }) => (
      <Text>
        <Text color={colorOf(en.from)} bold>{short(en.from)}</Text>
        <Text color="suggestion"> → </Text>
        <Text color={colorOf(en.who)} bold>{short(en.who)}</Text>
        <Text> </Text>
      </Text>
    )
    const Mascot = ({ state, color }: { state: string; color: string }) => art === 'none' ? null : !showMascot ? <Box /> : (
      <Box flexDirection="column" flexShrink={0}>
        {art === 'motion' ? motion(state, t).map(line => <Text>{line.map(([s, c]) => <Text color={c}>{s}</Text>)}</Text>)
          : mascot(state, t).map(line => <Text color={color}>{line}</Text>)}
      </Box>
    )

    // dispatch: this session
    const meState = self === 'waiting' || decisions.length ? 'menu' : self === 'busy' ? 'busy' : 'idle'
    const meLook = look[meState]

    const picked = open === '' ? [] : open === 'all' ? entries
      : open === 'dispatch' ? entries.filter(en => en.who === '' || en.from !== '')
      : entries.filter(en => en.who === open || en.from === open)
    const history = recent(picked, pinned(entries), open === 'all' ? en => en.who : () => '')
    const cols = Math.max(20, (e.props.bodyColumns ?? 60) - 1) // one column spare: wide glyphs
    const art = iconOf(board?.icon)
    // mascot 9 (motion 10) + gap 1 + tree 3 + border 2 + padding 2: below this the text would be squeezed out
    const showMascot = art !== 'none' && density >= 1 && cols >= (art === 'motion' ? 59 : 58)
    const artCols = !showMascot ? 0 : art === 'motion' ? 11 : 10
    const showRole = cols >= 46

    // the history of a card opens right under it; all entries, the body scrolls
    const historyBox = (who: string) => open !== who ? null : (
          <Box flexDirection="column" borderStyle="single" borderColor="claude" paddingX={1}>
            <Box justifyContent="space-between" gap={1}>
              <Text bold wrap="truncate-end">{open === 'all' ? 'All history' : `${open} history`}</Text>
              <Button key="close" role="dismiss" hotkey="x" dimColor onPress={() => update($, view, () => ({ open: '' }))}>
                Close
              </Button>
            </Box>
            {who !== 'all' && delsOf(who).map(d => <Text color="suggestion" wrap="wrap">🔵 Delegated{d.who && who === 'dispatch' ? ` (${d.who})` : ''}: {d.what}{d.scope ? ` — ${d.scope}` : ''}</Text>)}
            {(() => {
              // a question screen: the whole question and its options from the state hook (the transcript has it only once answered)
              const r = list.find(x => x.name === who)
              return r?.state === 'menu' && r.questions?.length ? (
                <Box flexDirection="column" borderStyle="round" borderColor="error" paddingX={1}>
                  <Text color="error" bold>Question</Text>
                  <Text wrap="wrap">{questionText(r.questions)}</Text>
                </Box>
              ) : null
            })()}
            {(() => {
              // the worker's last reply in full, read from its transcript by worker.py (no model call)
              const reply = list.find(x => x.name === who)?.reply
              return reply ? (
                <Box flexDirection="column" borderStyle="round" borderColor="suggestion" paddingX={1}>
                  <Text color="suggestion" bold>Last reply</Text>
                  <Text wrap="wrap">{reply}</Text>
                </Box>
              ) : null
            })()}
            {(() => {
              // ended Codex runs and what dispatch wrote of them in the ledger
              const runs = (list.find(x => x.name === who)?.codexLog ?? []).slice(0, 5), notes = codexNotes(entries, who)
              return runs.length || notes.length ? (
                <Box flexDirection="column" borderStyle="round" borderColor={CODEX_COLOR} paddingX={1}>
                  <Text color={CODEX_COLOR} bold>Codex history</Text>
                  {runs.map(c => (
                    <Box flexDirection="column">
                      <Button key={`codex-${c.id}`} label="Codex result" onPress={() => update($, view, v => ({ ...v, codex: v.codex === c.id ? '' : c.id }))}>
                        <Text wrap="wrap" color={c.state === 'completed' ? undefined : 'error'}>{codexOpen === c.id ? '▾' : '▸'} {codexLogLine(c)}</Text>
                      </Button>
                      {codexOpen === c.id && <Text wrap="wrap">{codexText || 'The result could not be read yet.'}</Text>}
                    </Box>
                  ))}
                  {notes.map(n => <Text wrap="wrap"><Text dimColor>ledger {n.time} </Text>{n.text}</Text>)}
                </Box>
              ) : null
            })()}
            {/* a hard line so the reply above never reads as part of the ledger below */}
            <Text dimColor wrap="truncate-end">── Ledger {'─'.repeat(Math.max(4, cols - 16))}</Text>
            {history.length === 0 && <Text dimColor>No entries</Text>}
            {history.length < picked.length && (
              <Text dimColor wrap="truncate-end">last {HISTORY_PER}{open === 'all' ? ' per worker' : ''} + open ones · all {picked.length} in dispatch/log.md</Text>
            )}
            {[...history].reverse().map(en => (
              <Text wrap="wrap">
                <Text dimColor>{en.time.slice(6)} </Text>
                <Text color={kindColor[en.kind] ?? 'inactive'}>{glyph(en.kind)} </Text>
                {en.from ? <Arrow en={en} /> : <Text color={colorOf(en.who)} bold>{en.who ? `${short(en.who)} ` : ''}</Text>}
                <Text>{en.text}</Text>
              </Text>
            ))}
          </Box>
    )

    return (
      <Box flexDirection="column">
        <Box justifyContent="space-between" paddingX={1}>
          <Text bold color="claude" wrap="truncate-end">{self === 'busy' || list.some(r => r.state === 'busy') ? SPIN[t % SPIN.length] : '✻'} Dispatch</Text>
          <Box flexShrink={0} gap={1}>
            <Text>
              <Text color="warning">{SPIN[t % SPIN.length]} {count('busy')}</Text>
              <Text color="error">  ? {count('menu')}</Text>
              <Text color="success">  ✓ {count('idle')}</Text>
              {runs > 0 && <Text color="suggestion">  ▶ {runs}</Text>}
              {dels.length > 0 && <Text color="suggestion">  🔵 {dels.length}</Text>}
            </Text>
            <Button key="web" label={webIsOn ? 'Stop web board' : 'Open web board'} hotkey="w" variant={webIsOn ? 'primary' : 'secondary'} onPress={toggleWeb}>
              {webIsOn ? 'Web ●' : 'Web ○'}
            </Button>
            <Button key="local" label="How often this machine's workers are checked (5, 10, 20, 60 s)" hotkey="l" onPress={nextLocal}>
              {`Local ${localEvery(board)}s`}
            </Button>
            <Button key="smaller" label="−" hotkey="-" dimColor={density === 0} onPress={() => resize(-1)} />
            <Button key="bigger" label="+" hotkey="=" dimColor={density === 2} onPress={() => resize(1)} />
          </Box>
        </Box>

        <Box flexDirection="column" overflowY="scroll">

        {density === 0 ? (
          <Button key="card-dispatch" label="dispatch history" hotkey="0" onPress={() => toggle('dispatch')}>
            <Text wrap="truncate-end">
              <Text color={meLook.color} bold>{icon(meState)} </Text>
              <Text bold>dispatch </Text>
              <Text inverse color={meLook.color}>{meLook.label}</Text>
              {dels.length > 0 && <Text color="suggestion"> {delegationLine(dels)}</Text>}
            </Text>
          </Button>
        ) : (
        <Button key="card-dispatch" label="dispatch history" hotkey="0" onPress={() => toggle('dispatch')}>
          <Box width={cols - 1} borderStyle="double" borderColor={open === 'dispatch' ? 'claude' : meLook.color} paddingX={1} gap={1}>
            <Mascot state={meState} color={meState === 'idle' ? 'inactive' : meState === 'busy' ? 'claude' : 'error'} />
            <Box flexDirection="column" flexGrow={1} flexShrink={1} minWidth={0}>
              <Box justifyContent="space-between" gap={1} height={1}>
                <Box flexShrink={1}>
                  <Text wrap="truncate-end">
                    <Text bold>dispatch</Text>
                    {showRole && <Text dimColor>  this session</Text>}
                    {dels.length > 0 && <Text color="suggestion">  {delegationLine(dels)}</Text>}
                  </Text>
                </Box>
                <Box flexShrink={0} height={1} alignSelf="flex-start">
                  <Text inverse color={meLook.color}>{meLook.label}</Text>
                </Box>
              </Box>
              <Meta name="dispatch" width={cols - 6 - artCols} />
              <Text wrap="truncate-end">
                <Text color={jobs.length ? labelColor('Running') : meLook.color}>{jobs.length ? 'Running' : 'Now'}   </Text>
                <Text>{dispatchNow(self, decisions, jobs)}</Text>
              </Text>
            </Box>
          </Box>
        </Button>
        )}

        {historyBox('dispatch')}
        {list.length === 0 && <Text dimColor>  └─ reading workers…</Text>}
        {arrange(list, board?.groups).map(({ r, n, header, lead }, i) => <Box flexDirection="column">{header && <Text color="suggestion" bold wrap="truncate-end"> {header}</Text>}{(() => {
          const done = lastOf(r.name, 'done')
          const asked = lastOf(r.name, 'asked')
          const pending = asked && indexOf(asked) > indexOf(done) ? asked : undefined
          const color = look[r.state].color
          // Now shows the whole summary, wrapped; the tree beside the card needs its row count
          // shortcut: counts cells, not word breaks, so a word-wrapped line can run one row past the tree; fine for a guide line
          const nowText = `${nowLabel(r.state, r.running, r.stopped)}   ${pending?.from ? `${short(pending.from)} → ${short(pending.who)} ` : ''}${r.activity || '-'}`
          const textCols = Math.max(10, cols - 8 - artCols), rowsOf = (s: string) => Math.max(1, Math.ceil(cells(s) / textCols))
          const nowRows = rowsOf(nowText)
          const metaRows = metaLines(r.name, textCols).length
          // on the box's name line, so no box gets taller
          const left = r.codexUsage?.length ? <Text color={codexUsageColor(r.codexUsage)}>  {codexLeftText(r.codexUsage)}</Text> : null
          // inside the box: margin 2, border 2, padding 2, face 5, gap 1
          const ended = codexShown(r.codexLog, shut).map(c => ({ c, did: c.did ? foldCells(c.did, Math.max(10, textCols - 12)) : [] }))
          // above the boxes: with 20 of them no scrolling to it
          const closeAll = ended.length > 1 && (
            <Box marginLeft={density === 0 ? 1 : 3 + artCols} marginRight={1} justifyContent="space-between" gap={1} height={1}>
              <Text wrap="truncate-end" color={CODEX_COLOR}>{ended.length} Codex runs ended</Text>
              <Button key={`close-all-${r.name}`} label={`Close all ended Codex boxes of ${r.name}`} onPress={() => void closeCodex($, ended.map(x => x.c.id ?? ''))}>Close all</Button>
            </Box>
          )
          const height = 2 + 1 + metaRows + nowRows + (r.shells ? 1 : 0) + (r.codex?.length ?? 0) * 5 + (closeAll ? 1 : 0) + ended.reduce((n, x) => n + 5 + x.did.length, 0)
          const isLast = i === list.length - 1
          if (density === 0) {
            return (
              <Box>
                <Text dimColor>{isLast ? ' └─' : ' ├─'}</Text>
                <Box flexDirection="column" flexShrink={1}>
                <Button key={`card-${r.name}`} label={`${r.name} history`} hotkey={n < 10 ? String(n) : undefined /* one character only: "10" is refused and the whole pane with it (2026-12-22) */} onPress={() => toggle(r.name)}>
                  <Text wrap="wrap">
                    <Text color={color} bold>
                      {icon(r.state)}{' '}
                    </Text>
                    <Text bold>{lead ? '★ ' : ''}{r.name} </Text>
                    {delsOf(r.name).length > 0 && <Text color="suggestion">🔵 Delegated </Text>}
                    <Text inverse color={color}>{look[r.state].label}</Text>
                    <Text> {pending?.from ? `${short(pending.from)}→ ` : ''}{r.activity}</Text>
                    {r.shells ? <Text color="suggestion"> └ {r.shells}</Text> : null}
                    {(r.codex ?? []).map(c => <Text color={CODEX_COLOR}> └ Codex {c.kind} · {c.title} · {codexState(c)}</Text>)}
                    {ended.map(({ c }) => <Text color={c.state === 'completed' ? 'success' : 'error'}> └ Codex {c.kind} · {c.did || c.title} · {codexDone(c)}</Text>)}
                  </Text>
                </Button>
                {closeAll}
                </Box>
              </Box>
            )
          }
          const tree = Array.from({ length: height }, (_, k) => (k === 1 ? (isLast ? ' └─' : ' ├─') : k > 1 && isLast ? '   ' : ' │ '))
          return (
            <Box>
              <Box flexDirection="column" flexShrink={0}>
                {tree.map(line => <Text dimColor>{line}</Text>)}
              </Box>
              {/* the border is outside the card's button: a button cannot hold the Close buttons of the ended Codex boxes.
                  The button brings its own 1-cell padding */}
              <Box flexDirection="column" marginLeft={1} width={cols - 4} borderStyle="round" borderColor={open === r.name ? 'claude' : color}>
              <Button key={`card-${r.name}`} label={`${r.name} history`} hotkey={n < 10 ? String(n) : undefined /* one character only: "10" is refused and the whole pane with it (2026-12-22) */} onPress={() => toggle(r.name)}>
                <Box width={cols - 8} gap={1}>
                  <Mascot state={r.state} color={r.state === 'menu' ? 'error' : r.state === 'busy' ? 'claude' : 'inactive'} />
                  <Box flexDirection="column" flexGrow={1} flexShrink={1} minWidth={0}>
                    <Box justifyContent="space-between" gap={1} height={1}>
                      <Box flexShrink={1}>
                        <Text wrap="truncate-end">
                          <Text dimColor>{n} </Text>
                          <Text bold>{lead ? '★ ' : ''}{r.name}</Text>
                          {delsOf(r.name).length > 0 && <Text color="suggestion">  🔵 Delegated</Text>}
                          {showRole && <Text dimColor>  {r.role}</Text>}
                        </Text>
                      </Box>
                      <Box flexShrink={0} height={1} alignSelf="flex-start">
                        <Text inverse color={color}>{look[r.state].label}</Text>
                      </Box>
                    </Box>
                    <Meta name={r.name} width={textCols} />
                    <Text wrap="wrap">
                      <Text color={labelColor(nowLabel(r.state, r.running, r.stopped))}>{nowLabel(r.state, r.running, r.stopped)}   </Text>
                      {pending?.from ? <Arrow en={pending} /> : <Text />}
                      <Text>{r.activity || '-'}</Text>
                    </Text>
                    {r.shells ? <Text wrap="truncate-end" color="suggestion">└ {r.shells}</Text> : null}
                    {(r.codex ?? []).map(c => (
                      <Box marginLeft={2} borderStyle="round" borderColor={CODEX_COLOR} paddingX={1} gap={1}>
                        <Box flexDirection="column" flexShrink={0}>
                          {codexFace(t).map(line => <Text color={CODEX_COLOR}>{line}</Text>)}
                        </Box>
                        <Box flexDirection="column" flexShrink={1} minWidth={0}>
                          <Text wrap="truncate-end"><Text color={CODEX_COLOR} bold>Codex {c.kind}</Text>{left}</Text>
                          <Text wrap="truncate-end">{c.title || '-'}</Text>
                          <Text color={CODEX_COLOR}>{codexState(c)}</Text>
                        </Box>
                      </Box>
                    ))}
                  </Box>
                </Box>
              </Button>
              {closeAll}
              {ended.map(({ c, did }) => (
                <Box marginLeft={3 + artCols} marginRight={1} borderStyle="round" borderColor={CODEX_COLOR} paddingX={1} gap={1}>
                  <Box flexDirection="column" flexShrink={0}>
                    {codexFace(t, c.state).map(line => <Text color={CODEX_COLOR}>{line}</Text>)}
                  </Box>
                  <Box flexDirection="column" flexGrow={1} flexShrink={1} minWidth={0}>
                    <Text wrap="truncate-end"><Text color={CODEX_COLOR} bold>Codex {c.kind}</Text>{left}</Text>
                    <Text dimColor={did.length > 0} wrap="truncate-end">{c.title || '-'}</Text>
                    {did.map(line => <Text wrap="truncate-end">{line}</Text>)}
                    <Box justifyContent="space-between" gap={1} height={1}>
                      <Text wrap="truncate-end" color={c.state === 'completed' ? 'success' : 'error'}>{codexDone(c)}</Text>
                      <Button key={`close-${c.id}`} label="Close this Codex box" onPress={() => void closeCodex($, [c.id ?? ''])}>Close</Button>
                    </Box>
                  </Box>
                </Box>
              ))}
              </Box>
            </Box>
          )
        })()}{historyBox(r.name)}</Box>)}

        <Box paddingX={1}>
          <Button key="all" hotkey="a" variant={open === 'all' ? 'primary' : 'secondary'} onPress={() => toggle('all')}>
            {open === 'all' ? 'Close history' : `All history (${entries.length})`}
          </Button>
        </Box>
        {historyBox('all')}
        <Box paddingX={1}>
          <Text dimColor wrap="truncate-end">checked {hms(list[0]?.checkedAt ?? Date.now())} · click a card for its history</Text>
        </Box>

        </Box>
      </Box>
    )
  })
}
