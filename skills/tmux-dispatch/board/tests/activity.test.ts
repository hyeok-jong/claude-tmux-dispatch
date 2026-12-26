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

import { stopped, withBg as bgState } from '../hooks/register'

test('a turn cut by a usage limit, Esc or a hook is Stopped with why, not Done with the reply before', async () => {
  const mine = parseLog('- 2026-01-05 10:00 · w1 · asked: old job\n- 2026-01-05 11:00 · w1 · done(abc): old job finished\n- 2026-01-05 12:00 · w1 · asked: new job', ['w1'])
  const limit = { state: 'idle', failed: "You've hit your usage limit · resets Jan 9 at 8am", task: 'new job', reply: '…\nSummary: finished the old job', bg: 1 }
  expect(nowLine(limit, mine)).toBe("You've hit your usage limit · resets Jan 9 at 8am · new job")
  expect([stopped(limit), nowLabel('idle', false, stopped(limit)), labelColor('Stopped')]).toEqual([true, 'Stopped', 'error'])
  expect(bgState(limit).state).toBe('idle')   // its left-over shells do not turn it back to Working
  expect(nowLine({ state: 'idle', interrupted: true, task: 'new job', reply: 'Summary: finished the old job' }, mine)).toBe('stopped with Esc · new job')
  expect(nowLine({ state: 'idle', interrupted: true, blocked: 'another window was opened first', task: 'new job' }, mine)).toBe('blocked by a hook: another window was opened first · new job')
  expect([stopped({}), nowLabel('idle', true, false), nowLabel('busy', false, true)]).toEqual([false, 'Running', 'Working'])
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

import { usageFile } from '../hooks/register'

test('limits are written to the session\'s own config folder', async () => {
  expect(usageFile(undefined, '/home/u')).toBe('/home/u/.claude/dispatch-usage')
  expect(usageFile('/home/u/.claude-two/', '/home/u')).toBe('/home/u/.claude-two/dispatch-usage')   // a second login on one machine
  expect(usageFile('', '')).toBe('')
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
  expect(cells('Now 学習')).toBe(8)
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
  const lines = foldCells('画面 fix and one more test added', 12, 2)
  expect(lines.length).toBe(2); expect(lines.every(l => wide(l) <= 12)).toBe(true); expect(lines[1]!.endsWith('…')).toBe(true)
  expect(foldCells('short', 12)).toEqual(['short'])
})
import { resetText, usageText as limits } from '../hooks/register'
test('limits show when they reset, local time; no value, no parentheses', async () => {
  const now = Date.parse('2026-01-05T18:43:00'), at = (s: string) => Date.parse(s) / 1000
  expect(limits({ five: 87, five_reset: at('2026-01-05T18:50:00'), week: 37, week_reset: at('2026-01-09T17:00:00') }, now)).toBe('5h 87% (resets 18:50) · Week 37% (resets Fri 17:00)')
  expect(codexUsageText([{ name: '30d', pct: 17, reset: at('2026-02-04T09:05:00') }], now)).toBe('Codex 30d 17% (resets 2/4)')
  expect(limits({ five: 87, week: 37 }, now)).toBe('5h 87% · Week 37%')
  expect(resetText(at('2026-01-06T00:10:00'), now)).toBe(' (resets 00:10)')       // the 5-hour window past midnight
  expect(resetText(at('2026-01-06T17:00:00'), now)).toBe(' (resets Tue 17:00)')    // tomorrow: the day too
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

import { codexLeftText, codexWho } from '../hooks/register'
test("each card shows its own Codex reading, like Claude's, with its account and when Codex wrote it", () => {
  const wrote = Date.parse('2026-12-21T20:33:00') / 1000   // local time, whatever the machine zone
  const u = (pct: number, at?: number, acct?: string) => [{ name: '30d', pct, reset: Date.parse('2027-01-20T09:05:00') / 1000, at, acct, plan: 'free' }]
  expect(codexWho(u(20, wrote, '1a2b3c4d'))).toEqual({ acct: 'acct 1a2b · free', last: 'last run 12/21 20:33' })
  expect(codexWho(u(20, wrote, '1a2b3c4d'), { '1a2b3c4d': 'main' }).acct).toBe('main · free')
  expect(codexWho(u(20))).toEqual({ acct: 'free', last: '' })
  expect(codexWho([])).toEqual({ acct: '', last: '' })
  const now = Date.parse('2026-12-21T20:50:00')
  expect(codexLeftText(u(25), now)).toBe('30d 25% used · 75% left (resets 1/20)')
  expect(codexLeftText([{ name: '5h', pct: 100 }, { name: 'Week', pct: 9 }])).toBe('5h 100% used · 0% left')
  expect(codexLeftText([])).toBe('')
})

import { pinned, recent, HISTORY_PER } from '../hooks/register'
test('history keeps the last 10 per worker, and open pending, job and delegation lines however old', () => {
  const md = [
    '- 2026-12-01 01:00 · dispatch · pending: release date',
    '- 2026-12-01 01:01 · dispatch · job: scp results · 03:00',
    '- 2026-12-01 01:02 · dispatch · note: delegated: review fixes — all bundles',
    '- 2026-12-01 01:03 · dispatch · note: delegated: meeting slides — all wording',
    '- 2026-12-01 01:04 · dispatch · pending: to be closed',
    ...Array.from({ length: 30 }, (_, i) => `- 2026-12-02 0${i % 10}:${String(i).padStart(2, '0')} · api · done: answer ${i}`),
    ...Array.from({ length: 30 }, (_, i) => `- 2026-12-03 0${i % 10}:${String(i).padStart(2, '0')} · dispatch · note: memo ${i}`),
    '- 2026-12-04 01:00 · dispatch · decided: to be closed → picked',
    '- 2026-12-04 01:01 · dispatch · note: delegation done: meeting slides',
  ].join('\n')
  const list = parseLog(md, ['api', 'dispatch'])
  const pin = pinned(list)
  expect([...pin].map(e => e.text)).toEqual(['release date', 'scp results · 03:00', 'delegated: review fixes — all bundles'])
  const all = recent(list, pin, en => en.who)
  expect(all.filter(e => e.who === 'api').map(e => e.text)).toEqual(Array.from({ length: HISTORY_PER }, (_, i) => `answer ${20 + i}`))
  expect(all.filter(e => e.who === 'dispatch').length).toBe(HISTORY_PER + pin.size)
  expect(all.slice(0, 3).map(e => e.text)).toEqual([...pin].map(e => e.text))   // old open ones first, in order
  const card = recent(list.filter(e => e.who === 'api'), pin, () => '')
  expect(card.length).toBe(HISTORY_PER)
})

import { mock } from 'claude-code/testing'
test('All history stays within the pane limit with a ledger 5x the usual size (5,600 lines)', async ($, on) => {
  mock.store(on)
  const clock = mock.clock(on)
  const names = ['w1', 'w2', 'w3', 'w4', 'w5', 'w6']
  const board = { worker: '/w.py', workers: names.map(n => ({ name: n, host: 'local', pane: `${n}:0.0` })) }
  const kinds = ['asked: please do this job '.repeat(4), 'done: one line of summary '.repeat(5), 'note: memo '.repeat(6)]
  const log = Array.from({ length: 5600 }, (_, i) =>
    `- 2026-12-22 ${String(10 + (i % 12)).padStart(2, '0')}:${String(i % 60).padStart(2, '0')} · ${i % 7 === 6 ? 'dispatch' : names[i % 6]} · ${kinds[i % 3]}${i}`).join('\n')
  const status = JSON.stringify({ state: 'idle', screen: ['❯'], reply: 'Summary:\nDone', job: {} })
  on('process.run', () => ({ value: { exitCode: 0, stdout: status, stderr: '' } }) as never)
  on('fs.exists', ($, e) => ({ value: e.path.endsWith('/dispatch/board.json') }) as never)
  on('fs.read', ($, e) => (e.path.endsWith('/log.md') ? { value: log } : e.path.endsWith('board.json') ? { value: JSON.stringify(board) }
    : e.path.endsWith('.py') ? { value: '' } : { deny: 'missing' }) as never)
  on('fs.write', () => ({ value: undefined }) as never)
  on('fs.list', () => ({ value: [] }) as never)
  on('ui.open', () => ({ value: { isPlaced: true } }) as never)
  on('ui.status', () => ({ value: undefined }) as never)
  on('command.register', () => ({ value: undefined }) as never)
  on('session.start', ($, e) => ({ cwd: e.cwd }) as never)
  await $.session.start({ cwd: '/m', surface: null } as never)
  await clock.advance(21_000)
  const ui = await $.ui.mount({ plugin: 'dispatch-board', surface: 'terminal', component: 'Pane', requestId: 'dispatch-board',
    props: { bodyColumns: 100, maxRows: 60, scroll: { offset: 0, bodyRows: 60 }, view: {} } } as never)
  await ui.press({ key: 'all' })
  expect(await ui.find({ key: 'close' })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /all 5600 in dispatch\/log\.md/ })).toBeDefined()
  await ui.unmount()
})

test('more than 9 workers: the pane still draws, cards from the 10th have no hotkey ("10" is refused, the whole pane went blank)', async ($, on) => {
  mock.store(on)
  const clock = mock.clock(on)
  const names = Array.from({ length: 12 }, (_, i) => `w${i + 1}`)
  const board = { worker: '/w.py', workers: names.map(n => ({ name: n, host: 'local', pane: `${n}:0.0` })) }
  const status = JSON.stringify({ state: 'idle', screen: ['❯'], reply: 'Summary:\nDone', job: {} })
  on('process.run', () => ({ value: { exitCode: 0, stdout: status, stderr: '' } }) as never)
  on('fs.exists', ($, e) => ({ value: e.path.endsWith('/dispatch/board.json') }) as never)
  on('fs.read', ($, e) => (e.path.endsWith('/log.md') ? { value: '' } : e.path.endsWith('board.json') ? { value: JSON.stringify(board) }
    : e.path.endsWith('.py') ? { value: '' } : { deny: 'missing' }) as never)
  on('fs.write', () => ({ value: undefined }) as never)
  on('fs.list', () => ({ value: [] }) as never)
  on('ui.open', () => ({ value: { isPlaced: true } }) as never)
  on('ui.status', () => ({ value: undefined }) as never)
  on('command.register', () => ({ value: undefined }) as never)
  on('session.start', ($, e) => ({ cwd: e.cwd }) as never)
  await $.session.start({ cwd: '/m', surface: null } as never)
  await clock.advance(21_000)
  for (const density of [0, 1]) {
    const ui = await $.ui.mount({ plugin: 'dispatch-board', surface: 'terminal', component: 'Pane', requestId: 'dispatch-board',
      props: { bodyColumns: 100, maxRows: 200, scroll: { offset: 0, bodyRows: 200 }, view: {} } } as never)
    expect(await ui.find({ key: 'card-w9' })).toBeDefined()
    expect(await ui.find({ key: 'card-w12' })).toBeDefined()
    await ui.press({ key: 'card-w12' })
    expect(await ui.find({ key: 'close' })).toBeDefined()
    await ui.press({ key: 'close' })
    if (density === 0) await ui.press({ key: 'smaller' }).catch(() => undefined)
    await ui.unmount()
  }
})

import { changedPanes } from '../hooks/register'
test('the fast look takes a full status only of panes whose hook state changed (questions showed up to 20 s late)', () => {
  const first = changedPanes({}, { 'a:0.0': ['idle', 3, 3, 1], 'b:0.0': ['busy', 5, 4, 0] })
  expect(first.changed).toEqual([])                                  // the full poll has just read them
  const same = changedPanes(first.sigs, { 'a:0.0': ['idle', 3, 3, 1], 'b:0.0': ['busy', 5, 4, 0] })
  expect(same.changed).toEqual([])                                   // busy and still on the same turn: nothing to run
  const asked = changedPanes(first.sigs, { 'a:0.0': ['idle', 3, 3, 1], 'b:0.0': ['menu', 5, 4, 1] })
  expect(asked.changed).toEqual(['b:0.0'])
  expect(changedPanes(first.sigs, { 'a:0.0': null, 'b:0.0': ['busy', 5, 4, 0], 'c:0.0': ['idle', 1, 1, 0] }).changed).toEqual(['a:0.0', 'c:0.0'])
})

import { untilMark, looksDue, localEvery, withLocalEvery, openDelegations, delegationLine } from '../hooks/register'
test('looks fall on the machine clock\'s marks: far workers every 15 s, this machine\'s on the chosen step', () => {
  const at = (s: string) => Date.parse(`2026-12-22T14:${s}Z`)
  expect(untilMark(at('00:03.250'), 10_000)).toBe(6750)  // from :03.25 to :10, whenever the pane was opened
  expect(untilMark(at('00:10.020'), 15_000)).toBe(4980)  // and to :15 for the far ones
  const due = (from: string, to: string, local: number) => looksDue(at(to), at(from), local * 1000)
  expect(looksDue(at('00:03.000'), undefined, 10_000)).toEqual({ fast: true, near: true, far: true })    // the first look: all
  // 10 s (the default): :10 only the hooks' state of this machine's panes, :15 a full status of all
  expect(due('00:00.020', '00:10.020', 10)).toEqual({ fast: true, near: false, far: false })
  expect(due('00:10.020', '00:15.020', 10)).toEqual({ fast: false, near: true, far: true })
  expect(due('00:15.020', '00:20.020', 10)).toEqual({ fast: true, near: false, far: false })
  expect(due('00:20.020', '00:30.020', 10)).toEqual({ fast: true, near: true, far: true })
  // 5 s: the same full looks, the light one twice as often
  expect(due('00:00.020', '00:05.020', 5)).toEqual({ fast: true, near: false, far: false })
  expect(due('00:10.020', '00:15.020', 5)).toEqual({ fast: true, near: true, far: true })
  // 20 s, 60 s: this machine's workers only on their own marks (a full status), the far ones still every 15 s
  expect(due('00:00.020', '00:15.020', 20)).toEqual({ fast: false, near: false, far: true })
  expect(due('00:15.020', '00:20.020', 20)).toEqual({ fast: true, near: true, far: false })
  expect(due('00:45.020', '01:00.020', 60)).toEqual({ fast: true, near: true, far: true })
  expect(due('00:30.020', '00:45.020', 60)).toEqual({ fast: false, near: false, far: true })
  // board.json "localEvery": a number of seconds, else 10 (worker.py local_every reads the same)
  expect([{}, { localEvery: 5 }, { localEvery: '20' }, { localEvery: 0 }, { localEvery: 'x' }, { localEvery: true }, undefined].map(localEvery)).toEqual([10, 5, 20, 10, 10, 10, 10])
})

test('an open delegation shows on its worker\'s card, a group\'s on every card of the group, a nameless one on dispatch only', () => {
  const groups = [{ name: 'group a', lead: 'w1', workers: ['w1', 'w2'] }]
  const names = ['w1', 'w2', 'w3', 'w4']
  const led = (text: string) => ({ time: '', who: 'dispatch', kind: 'note', text, from: '' })
  const list = [
    led('delegated: w3 · pick the first fixes — dispatch picks the low ones'),
    led('delegated: group a · set up M1 — figure numbers and wording too'),
    led('delegated: a job without a name — scope'),
    led('delegated: w4 · finished job — scope'),
    led('delegation done: w4 · finished job'),
  ]
  const open = openDelegations(list as never, names, groups)
  expect(open.map(d => [d.who, d.what, d.workers])).toEqual([
    ['w3', 'pick the first fixes', ['w3']],
    ['group a', 'set up M1', ['w1', 'w2']],
    ['', 'a job without a name', []],
  ])
  expect(open[0]!.scope).toBe('dispatch picks the low ones')
  expect(delegationLine(open)).toBe('🔵 3 delegated · pick the first fixes; set up M1; a job without a name')
  expect(openDelegations([led('delegated: w3 · A — b'), led('delegation done: A')] as never, names, groups).length).toBe(1) // the closing line names the whole part before " — "
})

test('the pane draws 🔵 Delegated on the worker\'s card and the count on dispatch\'s', async ($, on) => {
  mock.store(on)
  const clock = mock.clock(on)
  const board = { worker: '/w.py', workers: ['w1', 'w2'].map(n => ({ name: n, host: 'local', pane: `${n}:0.0` })) }
  const log = '- 2026-12-22 23:00 · dispatch · note: delegated: w2 · pick the figures — colors and order too'
  on('process.run', () => ({ value: { exitCode: 0, stdout: JSON.stringify({ state: 'idle', screen: ['❯'], reply: 'Summary:\nDone', job: {} }), stderr: '' } }) as never)
  on('fs.exists', ($, e) => ({ value: e.path.endsWith('/dispatch/board.json') }) as never)
  on('fs.read', ($, e) => (e.path.endsWith('/log.md') ? { value: log } : e.path.endsWith('board.json') ? { value: JSON.stringify(board) }
    : e.path.endsWith('.py') ? { value: '' } : { deny: 'missing' }) as never)
  on('fs.write', () => ({ value: undefined }) as never)
  on('fs.list', () => ({ value: [] }) as never)
  on('ui.open', () => ({ value: { isPlaced: true } }) as never)
  on('ui.status', () => ({ value: undefined }) as never)
  on('command.register', () => ({ value: undefined }) as never)
  on('session.start', ($, e) => ({ cwd: e.cwd }) as never)
  await $.session.start({ cwd: '/m', surface: null } as never)
  await clock.advance(21_000)
  const ui = await $.ui.mount({ plugin: 'dispatch-board', surface: 'terminal', component: 'Pane', requestId: 'dispatch-board',
    props: { bodyColumns: 100, maxRows: 100, scroll: { offset: 0, bodyRows: 100 }, view: {} } } as never)
  expect(await ui.find({ type: 'Text', text: /🔵 1 delegated · pick the figures/ })).toBeDefined()
  await ui.press({ key: 'card-w2' })
  expect(await ui.find({ type: 'Text', text: /colors and order too/ })).toBeDefined()
  await ui.unmount()
})

import { FRAME_MS } from '../hooks/register'
test('the pane redraws for motion once a second, not four times (12-18% of a core at 250 ms)', () => {
  expect(FRAME_MS).toBe(1000)
})

import { standingDelegations } from '../hooks/register'
test('standing delegations come from the project CLAUDE.md lines marked "- Standing delegation:"', () => {
  const md = ['# p', '## Decided differently', '- Standing delegation: clearing worker chats is the dispatch\'s call: only when the chat is long and idle',
    '- **Standing delegation**: carry review fixes through — to the end', '- a line with only the word delegation', '- standing without the colon'].join('\n')
  expect(standingDelegations(md)).toEqual([
    { who: 'standing', what: 'clearing worker chats is the dispatch\'s call', scope: 'only when the chat is long and idle', workers: [] },
    { who: 'standing', what: 'carry review fixes through', scope: 'to the end', workers: [] },
  ])
  expect(standingDelegations('')).toEqual([])
})

test('the pane shows a standing delegation on dispatch\'s card, not on a worker\'s', async ($, on) => {
  mock.store(on)
  const clock = mock.clock(on)
  const board = { worker: '/w.py', workers: [{ name: 'w1', host: 'local', pane: 'w1:0.0' }] }
  on('process.run', () => ({ value: { exitCode: 0, stdout: JSON.stringify({ state: 'idle', screen: ['❯'], reply: '', job: {} }), stderr: '' } }) as never)
  on('fs.exists', ($, e) => ({ value: e.path.endsWith('/dispatch/board.json') }) as never)
  on('fs.read', ($, e) => (e.path.endsWith('/m/CLAUDE.md') ? { value: '- Standing delegation: carry review fixes through — to the end' } : e.path.endsWith('/log.md') ? { value: '' }
    : e.path.endsWith('board.json') ? { value: JSON.stringify(board) } : e.path.endsWith('.py') ? { value: '' } : { deny: 'missing' }) as never)
  on('fs.write', () => ({ value: undefined }) as never)
  on('fs.list', () => ({ value: [] }) as never)
  on('ui.open', () => ({ value: { isPlaced: true } }) as never)
  on('ui.status', () => ({ value: undefined }) as never)
  on('command.register', () => ({ value: undefined }) as never)
  on('session.start', ($, e) => ({ cwd: e.cwd }) as never)
  await $.session.start({ cwd: '/m', surface: null } as never)
  await clock.advance(21_000)
  const ui = await $.ui.mount({ plugin: 'dispatch-board', surface: 'terminal', component: 'Pane', requestId: 'dispatch-board',
    props: { bodyColumns: 100, maxRows: 100, scroll: { offset: 0, bodyRows: 100 }, view: {} } } as never)
  expect(await ui.find({ type: 'Text', text: /🔵 1 delegated · carry review fixes through/ })).toBeDefined()
  await ui.press({ key: 'card-dispatch' })
  expect(await ui.find({ type: 'Text', text: /\(standing\): carry review fixes through — to the end/ })).toBeDefined()
  await ui.unmount()
})

import { chipLines, chipRows } from '../hooks/register'
test('the info line: ⌂ / Claude model │ account │ version / its limits / Codex, nothing blank, no padding', () => {
  const a = chipRows({ host: 'box1', docker: 'x', project: 'p' }, { model: 'claude-opus-5-5', email: 'e@x', plan: 'Max', cc: '2.1.355', codex: '0.179.0' }, { five: 75 },
    [{ name: '30d', pct: 2 }], false, 0)
  expect(a.map(r => r.label)).toEqual(['⌂', 'Claude', '', 'Codex'])
  expect(a.map(r => r.chips.map(c => c.text))).toEqual([['box1', 'docker x', 'p'], ['Opus 5.5', 'e@x · Max', 'v2.1.355'], ['5h 75%'], ['v0.179.0', '30d 2%']])
  expect(a[2]!.chips[0]!.color).toBe('warning')
  const b = chipRows({ host: 'this machine', project: 'q' }, { model: 'claude-sonnet-5-5' })
  expect(b.map(r => r.label)).toEqual(['⌂', 'Claude'])  // no limits, no Codex: no rows for them
  expect(b[1]!.chips.map(c => c.text)).toEqual(['Sonnet 5.5'])
  expect(chipRows({ host: 'h' }, {}, undefined, undefined, true)).toHaveLength(1)  // compact: one row
  expect(chipLines(a[1]!.chips, 74)).toHaveLength(1)
  const narrow = chipLines(a[1]!.chips, 7 + 'Opus 5.5 │ e@x · Max'.length)
  expect(narrow.map(l => l.map(c => c.text))).toEqual([['Opus 5.5', 'e@x · Max'], ['v2.1.355']])  // whole pieces move down
  // limits: one piece per window, so a narrow card never splits "Week 23% (resets …)"
  const w = chipRows({ host: 'h' }, { codex: '1' }, { five: 24, five_reset: 1, week: 23, week_reset: 2 }, [{ name: '5h', pct: 1 }, { name: 'Week', pct: 2 }], false, 0)
  expect(w[2]!.chips.map(c => c.text)).toEqual(['5h 24% (resets 09:00)', 'Week 23% (resets 09:00)'])
  expect(w[3]!.chips.map(c => c.text)).toEqual(['v1', '5h 1%', 'Week 2%'])
  expect(chipLines(w[2]!.chips, 7 + 30).map(l => l.map(c => c.text))).toEqual([['5h 24% (resets 09:00)'], ['Week 23% (resets 09:00)']])
})

test('the pane draws the versions in the card info rows, pieces split by a faint bar', async ($, on) => {
  mock.store(on)
  const clock = mock.clock(on)
  const board = { worker: '/w.py', workers: [{ name: 'w1', host: 'local', pane: 'w1:0.0' }] }
  on('process.run', ($, e) => ({ value: { exitCode: 0, stdout: JSON.stringify((e as { argv: string[] }).argv[1] === '-'
    ? { model: 'claude-opus-5-5', cc: '2.1.355', codex: '0.179.0' } : { state: 'idle', screen: ['❯'], reply: 'Summary:\ndone', job: {} }), stderr: '' } }) as never)
  on('fs.exists', ($, e) => ({ value: e.path.endsWith('/dispatch/board.json') }) as never)
  on('fs.read', ($, e) => (e.path.endsWith('board.json') ? { value: JSON.stringify(board) } : e.path.endsWith('.py') ? { value: '' } : { deny: 'missing' }) as never)
  on('fs.write', () => ({ value: undefined }) as never)
  on('fs.list', () => ({ value: [] }) as never)
  on('ui.open', () => ({ value: { isPlaced: true } }) as never)
  on('ui.status', () => ({ value: undefined }) as never)
  on('command.register', () => ({ value: undefined }) as never)
  on('session.start', ($, e) => ({ cwd: e.cwd }) as never)
  await $.session.start({ cwd: '/m', surface: null } as never)
  await clock.advance(21_000)
  const ui = await $.ui.mount({ plugin: 'dispatch-board', surface: 'terminal', component: 'Pane', requestId: 'dispatch-board',
    props: { bodyColumns: 100, maxRows: 100, scroll: { offset: 0, bodyRows: 100 }, view: {} } } as never)
  expect(await ui.find({ type: 'Text', text: /^v2\.1\.355$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^v0\.179\.0$/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^Codex/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /^ │ $/ })).toBeDefined()
  await ui.unmount()
})

test('board.json written after the session started: the pane opens at the next look, once', async ($, on) => {
  mock.store(on)
  const clock = mock.clock(on)
  let there = false
  let opened = 0
  const board = { worker: '/w.py', workers: [{ name: 'w1', host: 'local', pane: 'w1:0.0' }] }
  const status = JSON.stringify({ state: 'idle', screen: ['❯'], reply: '', job: {} })
  on('process.run', () => ({ value: { exitCode: 0, stdout: status, stderr: '' } }) as never)
  on('fs.exists', ($, e) => ({ value: there && e.path.endsWith('/dispatch/board.json') }) as never)
  on('fs.read', ($, e) => (e.path.endsWith('/log.md') ? { value: '' } : e.path.endsWith('board.json') ? { value: JSON.stringify(board) }
    : e.path.endsWith('.py') ? { value: '' } : { deny: 'missing' }) as never)
  on('fs.write', () => ({ value: undefined }) as never)
  on('fs.list', () => ({ value: [] }) as never)
  on('ui.open', () => (opened++, { value: { isPlaced: true } }) as never)
  on('ui.status', () => ({ value: undefined }) as never)
  on('command.register', () => ({ value: undefined }) as never)
  on('session.start', ($, e) => ({ cwd: e.cwd }) as never)
  await $.session.start({ cwd: '/m', surface: null } as never)
  await clock.advance(41_000)
  expect(opened).toBe(0)
  there = true
  await clock.advance(21_000)
  expect(opened).toBe(1)
  await clock.advance(61_000)
  expect(opened).toBe(1)
})

// ---- what the pane sends out and writes down ----
import { webLog, sq } from '../hooks/register'
type Sent = { runs: string[][]; spawns: string[][]; boards: string[]; state: () => { log: Entry[]; localEvery?: number } }
/** a dispatch folder /m with one worker; files: what fs.read answers by path ending (read again on every look) */
async function boardOf($: Parameters<Parameters<typeof test>[1]>[0], on: Parameters<Parameters<typeof test>[1]>[1], worker: object, files: Record<string, () => string>, port = '', wait?: (argv: string[]) => Promise<void> | undefined): Promise<Sent & { clock: ReturnType<typeof mock.clock> }> {
  mock.store(on)
  const clock = mock.clock(on)
  const runs: string[][] = [], spawns: string[][] = [], boards: string[] = []
  let written = '{}'
  const status = JSON.stringify({ state: 'idle', screen: ['❯'], reply: '', job: {} })
  on('process.run', ($, e) => {
    const argv = (e as { argv: string[] }).argv, v = { value: { exitCode: 0, stdout: argv[1] === '-c' ? port : status, stderr: '' } }
    runs.push(argv)
    const slow = wait?.(argv)  // a run that takes its time (a slow SSH worker)
    return (slow ? slow.then(() => v) : v) as never
  })
  on('process.spawn', async function* ($, e) { spawns.push((e as { argv: string[] }).argv); return { value: { code: 0, signal: null } } as never } as never)
  on('fs.exists', ($, e) => ({ value: e.path.endsWith('/dispatch/board.json') }) as never)
  on('fs.read', ($, e) => { const k = Object.keys(files).find(x => e.path.endsWith(x)); return (k ? { value: files[k]!() } : e.path.endsWith('board.json') ? { value: JSON.stringify({ worker: '/w.py', workers: [worker] }) } : e.path.endsWith('.py') ? { value: '' } : { deny: 'missing' }) as never })
  on('fs.write', ($, e) => { const w = e as { path: string; text: string }; if (w.path.endsWith('board-state.json')) written = w.text; else if (w.path.endsWith('/dispatch/board.json')) boards.push(w.text); return { value: undefined } as never })
  on('fs.list', () => ({ value: [] }) as never)
  on('ui.open', () => ({ value: { isPlaced: true } }) as never)
  on('ui.status', () => ({ value: undefined }) as never)
  on('ui.toast', () => ({ value: undefined }) as never)
  on('command.register', () => ({ value: undefined }) as never)
  on('session.start', ($, e) => ({ cwd: e.cwd }) as never)
  await $.session.start({ cwd: '/m', surface: null } as never)
  await clock.advance(21_000)
  return { clock, runs, spawns, boards, state: () => JSON.parse(written) }
}

test('a remote worker\'s pane name goes into the SSH command quoted (unquoted, "a b:0.0; id" is two commands to the remote shell)', async ($, on) => {
  const { runs } = await boardOf($, on, { name: 'w1', host: 'gpu', pane: 'a b:0.0; id' }, { '/log.md': () => '' })
  const remote = runs.filter(a => a[0] === 'ssh').map(a => a.at(-1))
  expect(remote).toContain("python3 - status 'a b:0.0; id'")
  expect(remote).toContain("python3 - 'a b:0.0; id'")
  expect(remote.filter(c => !c!.includes("'a b:0.0; id'"))).toEqual([])
  expect(sq("it's")).toBe("'it'\\''s'")
})

test('a remote worker\'s docker name is quoted and its host comes after "--" (unquoted, "box; id" is two commands to the remote shell, and a host "-oProxyCommand=…" was an ssh option)', async ($, on) => {
  const { runs } = await boardOf($, on, { name: 'w1', host: '-oProxyCommand=x', docker: 'box; id', pane: 'w1:0.0' }, { '/log.md': () => '' })
  const ssh = runs.filter(a => a[0] === 'ssh')
  expect(ssh.length > 0).toBe(true)
  expect(ssh.filter(a => a.at(-3) !== '--' || a.at(-2) !== '-oProxyCommand=x')).toEqual([])
  expect(ssh.filter(a => !a.at(-1)!.startsWith("docker exec -i 'box; id' python3 - "))).toEqual([])
})

test('the Web button takes a free port when 8787 is taken, and opens that one', async ($, on) => {
  const { clock, runs, spawns } = await boardOf($, on, { name: 'w1', host: 'local', pane: 'w1:0.0' }, { '/log.md': () => '' }, '50123\n')
  const ui = await $.ui.mount({ plugin: 'dispatch-board', surface: 'terminal', component: 'Pane', requestId: 'dispatch-board',
    props: { bodyColumns: 100, maxRows: 100, scroll: { offset: 0, bodyRows: 100 }, view: {} } } as never)
  await ui.press({ key: 'web' })
  await clock.advance(1000)
  expect(spawns.map(a => a.slice(-2))).toEqual([['--port', '50123']])
  expect(runs.filter(a => a[0] === 'open')).toEqual([['open', 'http://127.0.0.1:50123']])
  await ui.unmount()
})

test('the Local button: this machine\'s workers are checked as often as chosen, the choice is in board.json, far workers every 15 s', async ($, on) => {
  const board = { worker: '/w.py', workers: [{ name: 'here', host: 'local', pane: 'here:0.0' }, { name: 'far', host: 'gpu', pane: 'far:0.0' }] }
  let wrote: string[] = []   // what the pane wrote to board.json: read back as the file
  const { clock, runs, state, boards } = await boardOf($, on, {}, { '/log.md': () => '', 'board.json': () => wrote.at(-1) ?? JSON.stringify(board) })
  wrote = boards
  const looks = (from: number) => runs.slice(from).map(a => (a[0] === 'ssh' ? `far ${a.at(-1)!.split(' ')[2]}` : a.slice(2, 3).join(''))).filter(k => /status|peek/.test(k))
  expect(state().localEvery).toBe(10)
  let n = runs.length
  await clock.advance(60_000)                                    // 10 s: peek on the :10 marks between the full looks, the far worker 4 times a minute
  expect(looks(n).filter(k => k === 'far status').length).toBe(4)
  expect(looks(n).filter(k => k === 'status').length).toBe(4)
  expect(looks(n).filter(k => k === 'peek').length).toBe(4)      // :10 :20 :40 :50 (at :00 and :30 the full look stands for it)
  const ui = await $.ui.mount({ plugin: 'dispatch-board', surface: 'terminal', component: 'Pane', requestId: 'dispatch-board',
    props: { bodyColumns: 100, maxRows: 100, scroll: { offset: 0, bodyRows: 100 }, view: {} } } as never)
  expect((await ui.find({ key: 'local' }))?.text).toBe('Local 10s')
  expect((await ui.find({ key: 'local' }))?.props.hotkey).toBe('l')   // one character, as the Web button's
  await ui.press({ key: 'local' })                               // 10 → 20
  expect(JSON.parse(wrote.at(-1)!)).toEqual({ ...board, localEvery: 20 })
  expect(wrote.at(-1)).toBe(`{"localEvery": 20, ${JSON.stringify(board).slice(1)}`)  // the file's own text, one key put in (not a rewrite in 2-space shape)
  expect(state().localEvery).toBe(20)
  expect((await ui.find({ key: 'local' }))?.text).toBe('Local 20s')
  await clock.advance(20_000)                                    // the timer set before the choice runs out
  n = runs.length
  await clock.advance(60_000)                                    // 20 s: this machine's worker 3 times a minute and no peek, the far one still 4
  expect(looks(n).filter(k => k === 'far status').length).toBe(4)
  expect(looks(n).filter(k => k === 'status').length).toBe(3)
  expect(looks(n).filter(k => k === 'peek').length).toBe(0)
  await ui.press({ key: 'local' }); await ui.press({ key: 'local' })   // 20 → 60 → 5
  expect(state().localEvery).toBe(5)
  await clock.advance(15_000)
  n = runs.length
  await clock.advance(60_000)                                    // 5 s: the full looks as at 10 s, the light one on the 8 marks between them
  expect(looks(n).filter(k => k === 'status').length).toBe(4)
  expect(looks(n).filter(k => k === 'peek').length).toBe(8)
  await ui.unmount()
})

test('a look skipped because a slow one was still running is taken at the next mark, not a whole chosen step later', async ($, on) => {
  const board = { worker: '/w.py', localEvery: 20, workers: [{ name: 'here', host: 'local', pane: 'here:0.0' }, { name: 'far', host: 'gpu', pane: 'far:0.0' }] }
  let slow: Promise<void> | undefined, free = () => {}
  const { clock, runs } = await boardOf($, on, {}, { '/log.md': () => '', 'board.json': () => JSON.stringify(board) }, '',
    argv => (argv[0] === 'ssh' && argv.at(-1)!.includes(' status ') ? slow : undefined))
  const here = (from: number) => runs.slice(from).filter(a => a[0] !== 'ssh' && a[2] === 'status').length
  const to = (sec: number) => clock.advance((sec * 1000 - (clock.now() % 60_000) + 60_000) % 60_000)
  await to(21)                                   // past :20, this machine's own mark
  slow = new Promise(r => (free = r))
  await to(31)                                   // :30 the far worker's look starts and does not come back
  const n = runs.length
  await to(41)                                   // :40 this machine's mark: that look cannot run
  expect(here(n)).toBe(0)
  free(); slow = undefined
  await to(46)                                   // :45 the far worker's mark: the skipped look goes with it (not at :00)
  expect(here(n)).toBe(1)
  await to(59)
  expect(here(n)).toBe(1)                        // and :60 is the next one, as ever
})

test('board-state.json carries the ledger lines the web page draws, not the whole ledger; a line written over reaches it', async ($, on) => {
  const line = (i: number, who: string, body: string) => `- 2026-12-2${1 + Math.floor(i / 250)} ${String(10 + Math.floor(i / 60) % 12).padStart(2, '0')}:${String(i % 60).padStart(2, '0')} · ${who} · ${body}`
  const lines = Array.from({ length: 400 }, (_, i) => line(i, 'dispatch', `note: memo ${i}`))
  lines[3] = line(3, 'w1', 'asked: old job'); lines[5] = line(5, 'w1', 'asked: last job asked'); lines[9] = line(9, 'w1', 'done: old end')
  for (let i = 20; i < 27; i++) lines[i] = line(i, 'w1', `note: Codex review ${i}`)
  const all = parseLog(lines.join('\n'), ['w1', 'dispatch'])
  const kept = webLog(all)
  expect(kept.slice(-80)).toEqual(all.slice(-80))                                   // the page's timeline: the last 80, in order
  expect(kept.slice(0, -80).map(e => e.text)).toEqual(['last job asked', 'old end', ...[22, 23, 24, 25, 26].map(i => `Codex review ${i}`)])
  expect(webLog(all.slice(0, 30))).toEqual(all.slice(0, 30))                         // a short ledger: all of it

  const { clock, state } = await boardOf($, on, { name: 'w1', host: 'local', pane: 'w1:0.0' }, { '/log.md': () => lines.join('\n') })
  expect(state().log).toEqual(JSON.parse(JSON.stringify(kept)))
  lines[399] = line(399, 'dispatch', 'note: a line written over')                              // same count of lines
  await clock.advance(6_000)
  expect(state().log.at(-1)!.text).toBe('a line written over')
})

test('the Local button changes board.json\'s localEvery and leaves the rest of the text as it was written', async () => {
  const hand = '{\n  "worker": "w.py",\n  "workers": [\n    { "name": "a", "host": "local", "pane": "1" }, { "name": "b", "host": "x", "pane": "2" }\n  ],\n  "localEvery": "5"\n}\n'
  expect(withLocalEvery(hand, 10)).toBe(hand.replace('"5"', '10'))
  const none = '{\n  "workers": [{ "name": "a", "host": "local", "pane": "1" }]\n}\n'
  expect(withLocalEvery(none, 5)).toBe('{\n  "localEvery": 5,\n  "workers": [{ "name": "a", "host": "local", "pane": "1" }]\n}\n')
  expect(JSON.parse(withLocalEvery('{"workers": []}', 20))).toEqual({ workers: [], localEvery: 20 })
  expect(withLocalEvery('{}', 5)).toBe('{\n  "localEvery": 5\n}\n')  // the edited text does not parse: the whole board written anew
})

test("/clear starts the session's values over and raises no session.start: a pane shut before it keeps its line above the prompt, and the closed Codex boxes stay closed", async ($, on) => {
  let shut = '[]'
  on('ui.panes', () => ({ value: [] }) as never)  // the pane is shut, and the values say it is not: as /clear leaves them
  on('classic.SessionStart', () => ({}) as never)
  const { clock, state } = await boardOf($, on, { name: 'w1', host: 'local', pane: 'w1:0.0' }, { '/log.md': () => '', 'closed.json': () => shut })
  const band = () => $.ui.mount({ plugin: 'dispatch-board', surface: 'terminal', component: 'AbovePrompt',
    props: { hasSurvey: false, isCollapsed: false, isWorking: false, maxRows: 10, bodyColumns: 120, scroll: { offset: 0, bodyRows: 10 }, view: {} } } as never)
  let ui = await band()
  expect(await ui.find({ key: 'reopen' })).toBeUndefined()
  await ui.unmount()
  shut = '["abc"]'
  await $.classic.SessionStart({ source: 'startup' } as never)  // any other start changes nothing
  ui = await band()
  expect(await ui.find({ key: 'reopen' })).toBeUndefined()
  await ui.unmount()
  await $.classic.SessionStart({ source: 'clear' } as never)
  ui = await band()
  expect((await ui.find({ key: 'reopen' }))?.text).toBe('Open pane (d)')
  await ui.unmount()
  await clock.advance(21_000)
  expect((state() as { codexClosed?: string[] }).codexClosed).toEqual(['abc'])
})
