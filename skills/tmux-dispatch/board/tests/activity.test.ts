import { expect, test } from 'claude-code/testing'
import { activity } from '../hooks/register'

test('picks the line that says what the worker is doing', async () => {
  expect(activity('busy', ['● text', '· Sprouting… (45s · thinking)', '❯'])).toBe('working')   // no screen guess: the hook's step says what
  expect(activity('idle', ['✻ Sautéed for 28s · done 1:37 AM', '❯'])).toBe('✻ Sautéed for 28s · done 1:37 AM')
  expect(activity('menu', ['Do you want to run this?', '❯ 1. Yes'])).toBe('Do you want to run this?')
})

import { parseLog } from '../hooks/register'

test('reads the ledger into timeline entries', async () => {
  const md = [
    '# dispatch ledger',
    '- 2026-01-05 01:44 · web · done(commit 2de1f61): fixed the login redirect',
    '- 2026-01-05 01:45 UTC+0900 · asked: compare the two benchmark runs',
    '- 2026-01-05 01:46 · gpu · asked: train the baseline',
  ].join('\n')
  const list = parseLog(md, ['gpu-box', 'web-app', 'docs-site'])
  expect(list.length).toBe(3)
  expect(list[0]).toEqual({ time: '01-05 01:44', who: 'web-app', kind: 'done', text: 'fixed the login redirect', from: '' })
  expect(list[1]?.kind).toBe('asked')
  expect(list[1]?.who).toBe('')
  expect(list[2]).toEqual({ time: '01-05 01:46', who: 'gpu-box', kind: 'asked', text: 'train the baseline', from: '' })
})

test('an arrow comes from the (← x) mark', async () => {
  const [a] = parseLog('- 2026-01-05 02:00 · docs · asked(← gpu): write up the results', ['gpu-box', 'web-app', 'docs-site'])
  expect(a?.from).toBe('gpu-box')
  expect(a?.text).toBe('write up the results')
})

import { mascot } from '../hooks/register'

test('the mascot walks only while busy', async () => {
  expect(mascot('idle', 0)).toEqual(mascot('idle', 1))
  expect(mascot('busy', 0)[2]).not.toBe(mascot('busy', 1)[2])
  expect(mascot('busy', 0).length).toBe(3)
})

import { iconOf, motion } from '../hooks/register'

test('board.json icon: claude unless it says motion or none', async () => {
  expect([undefined, 'claude', 'motion', 'none', 'cat', 3].map(iconOf)).toEqual(['claude', 'claude', 'motion', 'none', 'claude', 'claude'])
  expect(mascot('idle', 0)).toEqual([' ▐▛███▛█ ', '▝▜██████▀', ' ▝▝   ▝▝ '])   // the default picture stays as it was
})

test('motion drawings are 3 lines of 10 cells in every frame; the coffee turns every 8 ticks', async () => {
  for (const st of ['busy', 'menu', 'idle', 'error']) for (let t = 0; t < 1000; t++)
    expect(motion(st, t).map(line => cells(line.map(([s]) => s).join('')))).toEqual([10, 10, 10])
  expect(motion('busy', 0)).not.toEqual(motion('busy', 1))
  expect(motion('menu', 0)).not.toEqual(motion('menu', 1))
  expect(motion('idle', 0)).toEqual(motion('idle', 7))
  expect(motion('idle', 0)).not.toEqual(motion('idle', 8))
  expect(motion('idle', 0)).not.toEqual(motion('idle', 40))   // the idle board's step
  expect(motion('error', 0)).toEqual(motion('error', 5))
})

import { shortModel } from '../hooks/register'

test('model ids read short', async () => {
  expect(shortModel('claude-opus-5-5')).toBe('Opus 5.5')
  expect(shortModel('claude-sonnet-4-5-20250929')).toBe('Sonnet 4.5')
  expect(shortModel(undefined)).toBe('')
})

test('a status line is not what the worker is doing', async () => {
  expect(activity('idle', ['● Done, pushed abc123.', '● full  $0.00  0s', '❯'])).toBe('● Done, pushed abc123.')
  expect(activity('idle', ['● full  $0.00  0s', '❯'])).toBe('idle')
})

import { nowLine, nowLabel } from '../hooks/register'

test('Now: working shows what was asked, answered shows the reply Summary, a menu shows its question', async () => {
  const mine = parseLog('- 2026-01-05 10:00 · web · asked: make the table\n- 2026-01-05 11:00 · web · done(abc): table done\n- 2026-01-05 12:00 · web · asked(← gpu): report outline', ['web', 'gpu'])
  expect(nowLine({ state: 'busy', task: '[dispatch header] report…' }, mine)).toBe('report outline')
  expect(nowLine({ state: 'busy', task: 'fix the post', by: 'user' }, mine)).toBe('fix the post')
  expect(nowLine({ state: 'busy', task: 'old request', by: 'self' }, mine.slice(0, 2))).toBe('table done')   // woke on its own: its last done
  expect(nowLine({ state: 'idle', task: 'x', reply: 'Long reply.\n\nSummary:\nMade the table.\nCommit abc.' }, mine)).toBe('Made the table. Commit abc.')
  expect(nowLine({ state: 'idle', task: 'x', reply: 'No summary.' }, mine.slice(0, 2))).toBe('table done')
  expect(nowLine({ state: 'idle', task: 'fix the post', reply: 'Done.' })).toBe('done · fix the post')
  const restarted = parseLog('- 2026-01-05 11:00 · web · done(abc): saved, Claude exited\n- 2026-01-05 12:00 · web · note: restarted, carries on', ['web'])
  expect(nowLine({ state: 'busy', task: 'old', by: 'self' }, restarted)).toBe('restarted, carries on')   // a note after the last done wins
  expect([nowLabel('busy'), nowLabel('menu'), nowLabel('idle')]).toEqual(['Working', 'Done', 'Done'])
  expect(nowLine({ state: 'menu', screen: ['Do you want to run this?'], task: 'x' })).toBe('Do you want to run this?')
  expect(nowLine({ state: 'idle', screen: ['✻ Sautéed for 28s · done 1:37 AM'] })).toBe('✻ Sautéed for 28s · done 1:37 AM')
})

test('a reply ending in ? is not read as a question', async () => {
  expect(nowLine({ state: 'idle', task: 'fix bug', reply: 'Fixed.\n\nRelease 0.14.67-beta?' })).toBe('done · fix bug')   // a reply ending in ? is no question
})

import { arrange } from '../hooks/register'

test('groups keep board numbers, members gather at the first one, the lead only gets a star', async () => {
  const list = ['gpu', 'docs', 'api', 'eval'].map(name => ({ name }))
  const out = arrange(list, [{ name: 'model', lead: 'eval', workers: ['gpu', 'api', 'eval', 'gone'] }])
  expect(out.map(o => [o.r.name, o.n])).toEqual([['gpu', 1], ['api', 3], ['eval', 4], ['docs', 2]])
  expect(out[0]?.header).toBe('▾ model · 3')
  expect(out[2]?.lead).toBe(true)
  expect(arrange(list).map(o => o.n)).toEqual([1, 2, 3, 4])
})

import { withBg } from '../hooks/register'

test('idle at the prompt with a background shell still running reads as working', async () => {
  const d = withBg({ state: 'idle', task: 'run exp A', step: 'Bash: old', bg: 1 })
  expect(d.state).toBe('busy')
  expect(nowLine(d)).toBe('run exp A')   // the request only, no step
  expect(withBg({ state: 'idle', bg: 0 }).state).toBe('idle')
  expect(withBg({ state: 'menu', bg: 2 }).state).toBe('menu')
})

test('background shells idle with no CPU for long read as waiting on the user', async () => {
  const d = withBg({ state: 'idle', task: 'run exp A', bg: 1, stalled: '1 background shell(s) 369m with no CPU' })
  expect(d.state).toBe('menu')
  expect(nowLine(d)).toBe('stuck? · 1 background shell(s) 369m with no CPU · run exp A')
  expect(withBg({ state: 'idle', bg: 1, stalled: '' }).state).toBe('busy')
})

import { usageColor, usageText } from '../hooks/register'

test('shows a worker\'s account limits', async () => {
  expect(usageText({ five: 78, week: 25 })).toBe('5h 78% · Week 25%')
  expect(usageText({ week: 25 })).toBe('Week 25%')
  expect(usageText(undefined)).toBe('')
  expect(usageColor({ five: 40, week: 25 })).toBe('success')
  expect(usageColor({ five: 70 })).toBe('warning')
  expect(usageColor({ five: 10, week: 92 })).toBe('error')
})

import { usageLine } from '../hooks/register'

test('the usage line worker.py reads', async () => {
  const l = [{ kind: 'five_hour', percentUsed: 77.6, resetsAt: '2026-01-05T10:00:00Z' }, { kind: 'seven_day', percentUsed: 25 }]
  expect(usageLine(l, 1_767_600_000_000)).toBe('78 1767607200 25 - 1767600000')
  expect(usageLine([], 1000)).toBe('- - - - 1')
})

import { cells } from '../hooks/register'
test('a ledger line goes to the worker with that exact name before one sharing its short name', () => {
  expect(parseLog('- 2026-01-05 03:11 · lab-eval · note: carries on', ['lab-train', 'lab-eval'])[0]?.who).toBe('lab-eval')
})
test('cells counts Hangul as two terminal columns', () => {
  expect(cells('Now 학습')).toBe(8)
})

import { jobLine, running } from '../hooks/register'
test('Claude idle with a live Still running job: badge stays BREAK, the label says Running, late? once its eta passed', async () => {
  const job = { where: 'pid=42', pid: 42, what: 'model training', eta: '14:30', alive: true }
  const d = withBg({ state: 'idle', task: 'train M3', reply: 'Started.\n\nSummary:\nTraining started.', bg: 0, job })
  expect([d.state, running(d), nowLabel(d.state, running(d))]).toEqual(['idle', true, 'Running'])
  const at = (hm: string) => new Date(2026, 0, 5, +hm.slice(0, 2), +hm.slice(3)).getTime()  // local time
  expect(jobLine(job, at('13:00'))).toBe('model training · 14:30')
  expect(jobLine(job, at('15:00'))).toBe('model training · 14:30 · late?')
  expect(nowLine(d).startsWith('model training · 14:30')).toBe(true)
  expect(nowLabel('busy', true)).toBe('Working')                         // Claude working wins
  const ended = { state: 'idle', task: 'train M3', reply: 'Started.\n\nSummary:\nTraining started.', job: { ...job, alive: false } }
  expect([running(ended), nowLabel(ended.state, running(ended)), nowLine(ended)]).toEqual([false, 'Done', 'Training started.'])
  // status sends job {} without a Still running line (cards went OFFLINE on j.eta)
  const none = { state: 'idle', reply: 'Summary:\nDone.', job: {} as never }
  expect([running(none), nowLine(none)]).toEqual([false, 'Done.'])
  expect(jobLine({ where: 'pid=7', what: 'python train.py', eta: undefined as never, alive: true })).toBe('python train.py')
  const far = { state: 'idle', job: { where: 'gpu-box:pid=4242', what: 'rsync results back', eta: '06:10', alive: null } }
  expect([running(far), jobLine(far.job, at('05:00'))]).toEqual([true, 'rsync results back · 06:10 · unchecked'])
})
import { look, labelColor } from '../hooks/register'
test('the Now label has its own color: Working orange, Running blue, Done green', () => {
  expect(['Working', 'Running', 'Done'].map(labelColor)).toEqual(['claude', 'suggestion', 'success'])
})
test("Claude's badge reads WORKING or BREAK, a question screen Need!", () => {
  expect([look.busy.label, look.idle.label, look.menu.label]).toEqual([' WORKING ', ' BREAK ', ' Need! '])
})

import { openDecisions, decisionLine } from '../hooks/register'
test("dispatch's pending lines stay open until a decided line names the same thing", () => {
  const md = [
    '- 2026-01-05 05:00 · dispatch · pending: when to release',
    '- 2026-01-05 05:01 · dispatch · pending: eval model',
    '- 2026-01-05 05:02 · web · note: pending: not dispatch',
    '- 2026-01-05 05:03 · dispatch · decided: when to release → tomorrow',
  ].join('\n')
  const list = parseLog(md, ['web', 'dispatch'])
  expect(list.map(e => e.kind)).toEqual(['pending', 'pending', 'note', 'decided'])
  expect(openDecisions(list)).toEqual(['eval model'])
  expect(decisionLine(openDecisions(list))).toBe('1 pending · eval model')
  expect(openDecisions(list.slice(0, 2))).toEqual(['when to release', 'eval model'])
})

import { openJobs, jobsLine, dispatchNow } from '../hooks/register'
test("dispatch's job lines stay open until a job done names the same thing; several at once, late? each", () => {
  const md = [
    '- 2026-01-05 15:00 · dispatch · job: fetching checkpoints · 15:40',
    '- 2026-01-05 15:01 · dispatch · job: copying data · 16:10',
    '- 2026-01-05 15:02 · dispatch · job: finished one · 15:05',
    '- 2026-01-05 15:05 · gpu · note: job: not dispatch · 15:00',
    '- 2026-01-05 15:06 · dispatch · job done: finished one',
  ].join('\n')
  const list = parseLog(md, ['gpu', 'dispatch'])
  expect(list.map(e => e.kind)).toEqual(['job', 'job', 'job', 'note', 'job done'])
  const jobs = openJobs(list)
  expect(jobs).toEqual([{ what: 'fetching checkpoints', eta: '15:40' }, { what: 'copying data', eta: '16:10' }])
  const at = new Date(2026, 11, 20, 15, 50).getTime() // 15:50 local: the first is past its eta
  expect(jobsLine(jobs, at)).toBe('2 running · fetching checkpoints · 15:40 · late?; copying data · 16:10')
  expect(dispatchNow('idle', ['model'], jobs.slice(1), at)).toBe('1 pending · model / 1 running · copying data · 16:10')
  expect(dispatchNow('waiting', ['model'], jobs, at)).toBe('waiting for your answer')
  expect(dispatchNow('idle', [], [], at)).toBe('waiting for your next request')
})

import { questionText } from '../hooks/register'
test('a Need! card shows every question and option from the state hook, numbered as choose counts', () => {
  const qs = [
    { header: 'Format', question: 'Which format should the results file use?', options: [{ label: 'Existing CSV (Recommended)', description: 'one row per run' }, { label: 'Wait for the other server' }] },
    { header: 'Subsets', question: 'Which subsets should it cover?', multiSelect: true, options: [{ label: 'test' }, { label: 'all' }] },
  ]
  expect(questionText(qs)).toBe(
    '1/2 Format — Which format should the results file use?\n  1. Existing CSV (Recommended) — one row per run\n  2. Wait for the other server\n\n' +
    '2/2 Subsets — Which subsets should it cover? (several allowed)\n  1. test\n  2. all')
  expect(questionText([{ question: 'Run it?', options: [{ label: 'Yes' }] }])).toBe('Run it?\n  1. Yes')   // one question: no 1/1
})

import { codexFace, codexState, codexUsageText, codexUsageColor } from '../hooks/register'
test('a Codex run is a small box in its worker card: moving prompt and minutes, only while it runs', async () => {
  const now = Date.parse('2026-01-05T05:12:00Z')
  expect(codexState({ kind: 'coding', since: '2026-01-05T05:00:00Z' }, now)).toBe('Running · 12 min')
  expect(codexState({ kind: 'review' }, now)).toBe('Running')
  expect(codexFace(0)[1]).not.toBe(codexFace(1)[1])   // it moves while running
})
import { cells as wide, codexDone, codexShown, codexShut, foldCells } from '../hooks/register'
test('an ended Codex box stays 30 min unless closed, and its line is cut to a known height', async () => {
  const now = Date.parse('2026-01-05T19:50:00')
  const run = (id: string, ended: string, state: 'completed' | 'failed' = 'completed') => ({ id, kind: 'coding', state, since: '2026-01-05T19:28:00', ended: `2026-01-05T${ended}` })
  const all = [run('a', '19:40:00'), run('b', '19:21:00'), run('c', '19:19:00'), run('d', '19:45:00')]
  expect(codexShown(all, ['d'], now).map(c => c.id)).toEqual(['a', 'b'])
  // Close all: the ended boxes of one worker go, one that ends later shows again, another worker's stay
  const shut = codexShut(['d', 'old'], codexShown(all, ['d'], now).map(c => c.id!))
  expect(shut).toEqual(['d', 'old', 'a', 'b'])
  expect(codexShown([...all, run('new', '19:49:00')], shut, now).map(c => c.id)).toEqual(['new'])
  expect(codexShown([run('other', '19:45:00')], shut, now).length).toBe(1)
  expect(codexDone(run('a', '19:40:00'))).toBe('Done · 19:40 · took 12 min')
  expect(codexDone(run('a', '19:28:20', 'failed'))).toBe('Failed · 19:28 · took <1 min')
  const lines = foldCells('화면 fix and one more test added', 12, 2)
  expect(lines.length).toBe(2); expect(lines.every(l => wide(l) <= 12)).toBe(true); expect(lines[1]!.endsWith('…')).toBe(true)
  expect(foldCells('short', 12)).toEqual(['short'])
})
import { resetText, usageText as limits } from '../hooks/register'
test('limits show when they reset, local time; no value, no parentheses', async () => {
  const now = Date.parse('2026-01-05T18:43:00'), at = (s: string) => Date.parse(s) / 1000
  expect(limits({ five: 87, five_reset: at('2026-01-05T18:50:00'), week: 37, week_reset: at('2026-01-09T17:00:00') }, now)).toBe('5h 87% (18:50) · Week 37% (Fri 17:00)')
  expect(codexUsageText([{ name: '30d', pct: 17, reset: at('2026-02-04T09:05:00') }], now)).toBe('Codex 30d 17% (2/4)')
  expect(limits({ five: 87, week: 37 }, now)).toBe('5h 87% · Week 37%')
  expect(resetText(at('2026-01-06T00:10:00'), now)).toBe(' (00:10)')       // the 5-hour window past midnight
  expect(resetText(at('2026-01-06T17:00:00'), now)).toBe(' (Tue 17:00)')    // tomorrow: the day too
})
import { codexLogLine, codexNotes } from '../hooks/register'
test('an opened card lists ended Codex runs and dispatch\'s ledger lines on them', async () => {
  const run = { id: 't', kind: 'review', title: 'SCOPE (bundle 1 of 4)', since: '2026-01-05T16:18:40', ended: '2026-01-05T16:23:00' }
  expect(codexLogLine({ ...run, state: 'completed' })).toBe('review · SCOPE (bundle 1 of 4) · 01-05 16:23 · 4 min')
  expect(codexLogLine({ ...run, state: 'failed', ended: '2026-01-05T16:18:50' })).toBe('review · SCOPE (bundle 1 of 4) · 01-05 16:18 · <1 min · Failed')
  expect(codexLogLine({ kind: 'coding', state: 'cancelled' })).toBe('coding · - · Cancelled')
  const md = ['- 2026-01-05 16:20 · eval · asked: Codex review', '- 2026-01-05 16:35 · eval · note: Codex review, 4 fixes made', '- 2026-01-05 16:36 · web · note: Codex something else',
    '- 2026-01-05 16:37 · eval · note: another thing'].join('\n')
  expect(codexNotes(parseLog(md, ['eval', 'web']), 'eval').map(e => e.text)).toEqual(['Codex review, 4 fixes made'])
})
test('Codex limits sit beside Claude\'s, same 70/90 colors', async () => {
  expect(codexUsageText([{ name: '30d', pct: 2 }])).toBe('Codex 30d 2%')
  expect(codexUsageText([{ name: '5h', pct: 75 }, { name: 'Week', pct: 10 }])).toBe('Codex 5h 75% · Week 10%')
  expect(codexUsageText([])).toBe('')
  expect([codexUsageColor([{ name: '30d', pct: 2 }]), codexUsageColor([{ name: '5h', pct: 75 }]), codexUsageColor([{ name: '5h', pct: 95 }])]).toEqual(['success', 'warning', 'error'])
})

import { shellLine } from '../hooks/register'
test('Claude\'s own shells left after its reply: one line with count, oldest age and CPU', async () => {
  expect(shellLine([{ min: 23, cpu: 0 }])).toBe('Shells 1 · 23 min · CPU 0%')
  expect(shellLine([{ min: 3, cpu: 12.5 }, { min: 40, cpu: 0.2 }])).toBe('Shells 2 · 40 min · CPU 12.7%')
  expect(shellLine([])).toBe('')
})

import { codexLeftText, shareCodex } from '../hooks/register'
test('one Codex account shows one number on every card, used and left in the box', async () => {
  const row = (name: string, codexUsage?: { name: string; pct: number; reset?: number; at?: number }[]) => ({ name, role: '', state: 'idle', activity: '', checkedAt: 0, codexUsage }) as never
  const pct = (list: { codexUsage?: { pct: number }[] }[]) => list.map(r => r.codexUsage?.map(u => u.pct))
  const u = (p: number, at?: number, reset = 1_800_378_311, name = '30d') => [{ name, pct: p, reset, at }]
  const list = [row('mac', u(17, 100)), row('gpu', u(20, 200)), row('far', u(25, 300)), row('none')]
  expect(pct(shareCodex(list))).toEqual([[25], [25], [25], undefined])
  expect(pct(shareCodex(list.slice(0, 2), shareCodex(list)))).toEqual([[25], [25]])                        // the newest machine dropped out
  expect(pct(shareCodex([row('a', u(20, 300)), row('b', u(25))]))).toEqual([[25], [25]])                   // a time is missing: the highest
  expect(pct(shareCodex([row('a', u(17, 1)), row('b', u(90, 2, 1_800_400_000)), row('c', u(60, 3, 1_800_378_311, 'Week'))]))).toEqual([[17], [90], [60]]) // other account, other window
  const now = Date.parse('2026-12-21T20:50:00+09:00')
  expect(codexLeftText(u(25), now)).toBe('30d 25% used · 75% left (1/20)')
  expect(codexLeftText([{ name: '5h', pct: 100 }, { name: 'Week', pct: 9 }])).toBe('5h 100% used · 0% left')
  expect(codexLeftText([])).toBe('')
})
