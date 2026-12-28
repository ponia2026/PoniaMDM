<script setup>
// Arcade check page: source / settings / status, like the conversion pages.
import { ref, computed, onMounted, onUnmounted, watch } from 'vue'
import { t } from '../i18n.js'

const props = defineProps({ cfg: { type: Object, required: true }, pegasusPath: { type: String, default: '' },
  autostart: { type: Boolean, default: false } })
const emit = defineEmits(['dot', 'started'])

const st = ref({ rows: [], files: {}, plays: {}, job: {}, cores: [], ident: false, runner: false })
const err = ref('')
const filter = ref('all')
const query = ref('')
const group = ref('folder')
const open = ref('')               // path of the row shown in the detail card
const openCore = ref('')
const chosen = ref(new Set())
let pendingRun = false
let timer = null

const api = async (url, body) => {
  const r = await fetch(url, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {})
  if (!r.ok) { const e = await r.json().catch(() => ({})); throw new Error(e.detail || r.statusText) }
  return r.json()
}
const errText = e => { const [k, ...a] = String(e.message).split('|'); return k.startsWith('err.') ? t(k, { arg: a.join('|') }) : e.message }
const native = () => window.pywebview && window.pywebview.api
async function browse() { const p = await window.pywebview.api.pick_folder(); if (p) props.cfg.path = p }
// The optional buildbot build of mamearcade: ticking it downloads it first when needed.
const ad = ref({})
let adTimer = null
async function loadAd() {
  try { ad.value = await api('/api/addon/status') } catch (e) { return }
  clearTimeout(adTimer)
  if (ad.value.state === 'downloading' || ad.value.state === 'extracting') adTimer = setTimeout(loadAd, 700)
}
async function toggleFull(ev) {
  err.value = ''
  try { await api('/api/addon/mame_full', { on: ev.target.checked }) } catch (e) { err.value = errText(e) }
  await loadAd()
}
const fullBusy = computed(() => ['downloading', 'extracting'].includes(ad.value.state) && ad.value.core === 'mamearcade_full')
const fullPct = computed(() => ad.value.total ? Math.floor(100 * ad.value.done / ad.value.total) : 0)
const fullErr = computed(() => ad.value.state === 'error' && ad.value.error ? t('addon.err.' + ad.value.error) : '')
async function browseBios() { const p = await window.pywebview.api.pick_folder(); if (p) props.cfg.bios = p }

// ---- state polling while a job runs
async function load() {
  try { st.value = await api('/api/verify/state') } catch (e) { return }
  emit('dot', dotState.value)
  if (st.value.job.running) { timer = setTimeout(load, 700); return }
  if (pendingRun && st.value.job.kind === 'scan') { pendingRun = false; await runDefault() }
}
async function openRoot() {
  if (!props.cfg.path) return
  try { st.value = await api('/api/verify/open', { path: props.cfg.path }) } catch (e) { /* ignore */ }
  emit('dot', dotState.value)
}
watch(() => props.cfg.path, openRoot)

async function start() {
  err.value = ''
  try {
    if (props.cfg.l2) {
      pendingRun = props.cfg.l3
      await api('/api/verify/scan', { path: props.cfg.path, system: props.cfg.system || '' })
    } else if (props.cfg.l3) { await runDefault(); return }
    load()
  } catch (e) { err.value = errText(e) }
}
// Default selection for real runs: files that look right, not yet run.
const runnable = r => r.cores.length && ['complete', 'missing', 'needs', 'unknown'].includes(r.files)
async function runDefault() {
  const paths = st.value.rows.filter(r => runnable(r) && !r.verdict).map(r => r.path)
  if (paths.length) await runPaths(paths)
}
async function runPaths(paths) {
  err.value = ''; exported.value = null; wrote.value = ''
  try { await api('/api/verify/run', { paths, all_cores: props.cfg.cores === 'all', bios_dir: props.cfg.bios || '' }); load() }
  catch (e) { err.value = errText(e) }
}
const runChosen = () => runPaths([...chosen.value])
// Run again what is not known to play: files that failed, were never run, or were not recognised.
const rerunRows = computed(() => st.value.rows.filter(r => runnable(r) && r.verdict !== 'ok'))
const rerunTested = () => {
  // A second round is where the other cores are worth trying (files already known to play are skipped).
  props.cfg.cores = 'all'
  return runPaths(rerunRows.value.map(r => r.path))
}
const foldSrc = ref(false)
const foldSet = ref(false)
// BIOS archives are not games: they stay out of every count and of the list.
const games = computed(() => st.value.rows.filter(r => r.files !== 'bios'))
const biosN = computed(() => st.value.rows.length - games.value.length)
const runnableN = computed(() => games.value.filter(runnable).length)
// Where the listed files stand: proven by published runs, run here, or still waiting for a run.
const ranHere = r => Object.keys(r.runs || {}).length > 0
const provenN = computed(() => games.value.filter(r => r.proven && !ranHere(r)).length)
const testedN = computed(() => games.value.filter(ranHere).length)
const todoN = computed(() => games.value.filter(r => runnable(r) && !r.proven && !ranHere(r)).length)
const cancel = () => api('/api/verify/cancel', {}).catch(() => {})
const wrote = ref('')
async function writeback() {
  err.value = ''
  try {
    const d = await api('/api/verify/writeback', {})
    wrote.value = t('v.wrote', { n: d.written, files: d.files }) + (d.no_meta ? ' ' + t('v.wrote_no_meta', { n: d.no_meta }) : '')
  } catch (e) { err.value = errText(e) }
}

// ---- list: filters, search, groups, virtual scrolling
const FILTERS = ['all', 'ok', 'fail', 'review', 'unknown']
const reviewed = r => Object.values(r.runs || {}).some(x => x.human)
// Did not play, and the only thing the cores said was that ROM files are missing.
const noRom = r => r.verdict === 'fail' && Object.values(r.runs || {}).some(x => x.fail_stage === 'missing_rom')
  && !Object.values(r.runs || {}).some(x => x.auto === 'fails')
const match = (r, f) => f === 'all' ? true
  : f === 'fail' ? (r.verdict === 'fail' || (r.verdict !== 'ok' && ['missing', 'needs'].includes(r.files)))
  : f === 'review' ? !!r.review
  : f === 'ok' ? r.verdict === 'ok'
  : f === 'unknown' ? r.files === 'unknown' && !r.verdict : true
const counts = computed(() => Object.fromEntries(FILTERS.map(f => [f, games.value.filter(r => match(r, f)).length])))
const shown = computed(() => {
  const q = query.value.trim().toLowerCase()
  return games.value.filter(r => match(r, filter.value) && (!q || r.file.toLowerCase().includes(q) || (r.set || '').includes(q)))
})
const ROW = 28
const flat = computed(() => {
  const out = []
  if (group.value === 'none') { for (const r of shown.value) out.push({ row: r }); return out }
  const key = r => group.value === 'folder' ? (r.folder || '.') : (r.verdict || 'untested')
  const groups = new Map()
  for (const r of shown.value) { const k = key(r); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(r) }
  for (const [k, rows] of groups) {
    out.push({ head: k, n: rows.length, bad: rows.filter(r => r.verdict === 'fail').length })
    for (const r of rows) out.push({ row: r })
  }
  return out
})
const scrollTop = ref(0)
const viewH = ref(320)
const listEl = ref(null)
const first = computed(() => Math.max(0, Math.floor(scrollTop.value / ROW) - 5))
const slice = computed(() => flat.value.slice(first.value, first.value + Math.ceil(viewH.value / ROW) + 10))
function onScroll(e) { scrollTop.value = e.target.scrollTop }
function measure() { if (listEl.value) viewH.value = listEl.value.clientHeight || 320 }
// The list changes height when a card above it is folded or the window is resized.
const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(measure) : null
watch(listEl, (el, old) => { if (!ro) return; if (old) ro.unobserve(old); if (el) ro.observe(el); measure() })

function toggle(r) { const s = new Set(chosen.value); s.has(r.path) ? s.delete(r.path) : s.add(r.path); chosen.value = s }
// The box in the list header ticks or clears the rows that are listed right now; ticks elsewhere stay.
const shownRunnable = computed(() => shown.value.filter(runnable))
const allChosen = computed(() => shownRunnable.value.length > 0 && shownRunnable.value.every(r => chosen.value.has(r.path)))
const someChosen = computed(() => shownRunnable.value.some(r => chosen.value.has(r.path)))
function toggleAll() {
  const s = new Set(chosen.value)
  if (allChosen.value) shownRunnable.value.forEach(r => s.delete(r.path))
  else shownRunnable.value.forEach(r => s.add(r.path))
  chosen.value = s
}

// ---- labels
const filesText = r => r.files === 'missing' ? t('vf.missing', { n: r.missing.length || 1 })
  : r.files === 'needs' ? t('vf.needs', { set: r.needs.join(', ') }) : t('vf.' + r.files)
const filesCls = r => ({ complete: 'ok', missing: 'warn', needs: 'err', unknown: 'mut', bios: 'mut' })[r.files]
const playText = r => {
  if (!r.verdict) return t('vr.untested')
  if (r.proven && !Object.keys(r.runs || {}).length) return t('vp.proven', { core: r.proven })
  const good = Object.entries(r.runs).filter(([, x]) => (x.human || x.auto) === 'ok').map(([c]) => c)
  if (r.verdict === 'ok') return t(Object.values(r.runs).some(x => x.human === 'ok') ? 'vp.ok' : 'vp.started', { core: good[0] })
  if (r.verdict !== 'fail') return t('vr.' + r.verdict)
  return t('vr.fail') + ' · ' + failWhy(r) + ' · ' + t('v.tried', { n: Object.keys(r.runs).length, m: r.cores.length })
}
// Why a file does not play: what the cores said (once per kind), or a person's verdict.
const failWhy = r => {
  const why = new Set()
  for (const x of Object.values(r.runs || {})) {
    if (x.human === 'fail') why.add(t('v.human_fail'))
    else if (!x.human && (x.auto === 'fails' || x.fail_stage === 'missing_rom')) why.add(t(x.fail_stage ? 'stage.' + x.fail_stage : 'vr.run_fails'))
  }
  if (noRom(r)) return t('stage.missing_rom_short')
  return [...why].join(' / ') || t('vr.run_fails')
}
// One mark per core that was run, so every core's result is visible next to the verdict.
const SHORT = { mame2003_plus: '2003+', mame2010: '2010', mamearcade: 'arcade' }
const MARK = { ok: '✓', fail: '✗', fails: '✗', partial: '△' }
const coreMarks = r => Object.entries(r.runs || {}).map(([c, x]) => (SHORT[c] || c) + ' ' + (MARK[x.human || x.auto] || '—')).join(' · ')
const playCls = r => ({ ok: 'ok', partial: 'warn', fail: 'err' })[r.verdict] || 'mut'
const headText = h => group.value === 'folder' ? (h === '.' ? t('v.root') : h) : t('vr.' + h)

// The pictures worth showing: the first, one from the middle and the last one of those the runner saved.
const SHOT_SECS = { s1: 1, s3: 3, s4: 4, s5: 5, s6: 6, s7: 7, s9: 9, s12: 12, s15: 15 }
const shotNames = r => {
  const all = Object.keys(SHOT_SECS).filter(n => r.shots.includes(n)).sort((a, b) => SHOT_SECS[a] - SHOT_SECS[b])
  if (r.shots.includes('last') && !r.shots.includes('s7')) all.push('last')     // older runs saved the final frame twice
  return all.length <= 3 ? all : [all[0], all[Math.floor(all.length / 2)], all[all.length - 1]]
}

// ---- detail card
const detail = computed(() => st.value.rows.find(r => r.path === open.value))
function show(r) {
  open.value = open.value === r.path ? '' : r.path
  const cores = Object.keys(r.runs || {})
  openCore.value = cores.includes(openCore.value) ? openCore.value : (cores[0] || '')
}
const run = computed(() => detail.value && detail.value.runs[openCore.value])
const shotUrl = n => '/api/verify/shot?' + new URLSearchParams({ path: open.value, core: openCore.value, name: n,
  v: run.value ? run.value.report_id + run.value.frames : '' })
const playCore = ref('')
const playError = ref(null)         // why a play window did not open, shown in a dialog like the window itself would be
watch(() => [open.value, openCore.value], () => {
  const d = detail.value
  playCore.value = d && d.cores.includes(openCore.value) ? openCore.value : (d && d.cores[0]) || ''
}, { immediate: true })
async function playGame() {
  try {
    const d = await api('/api/verify/play', { path: open.value, core: playCore.value || (detail.value.cores[0] || ''),
      bios_dir: props.cfg.bios || '' })
    if (!d.started) {
      const key = 'stage.' + d.stage
      const why = d.stage === 'load' ? t('v.play_why_load') : t(key) !== key ? t(key) : t('v.play_why_other')
      playError.value = { core: playCore.value, why, reason: d.reason || '' }
    }
  } catch (e) { err.value = errText(e) }
}
async function confirm(v) {
  try {
    const row = await api('/api/verify/confirm', { path: open.value, core: openCore.value, verdict: v })
    const i = st.value.rows.findIndex(r => r.path === row.path)
    if (i >= 0) st.value.rows[i] = row
    emit('dot', dotState.value)
  } catch (e) { err.value = errText(e) }
}

// ---- export the runs made here as a batch for PoniaIdent (runs.csv + scan.json)
const ranAny = computed(() => st.value.rows.some(r => Object.keys(r.runs || {}).length))
const exported = ref(null)
async function exportRuns() {
  err.value = ''; exported.value = null
  try { exported.value = await api('/api/verify/export', {}) } catch (e) { err.value = errText(e) }
}
const openExported = () => api('/api/open_folder', { path: exported.value.folder }).catch(e => { err.value = errText(e) })

// ---- PoniaIdent's published runs (L3) for one core of a row
// By the counts, not the verdict: a run on another build is capped at medium by the engine, yet it did start.
const l3mark = (r, c) => { const x = (r.l3 || {})[c]; return !x ? '' : !x.fails ? 'good' : !x.ok ? 'bad' : 'some' }
const l3text = (r, c) => {
  const x = (r.l3 || {})[c]
  return x ? t('v.l3_line', { core: c, ok: x.ok, fails: x.fails, targets: (x.targets || []).join(', ') || '—' }) : ''
}

const dotState = computed(() => !st.value.rows.length ? 'unset' : st.value.rows.some(r => r.verdict === 'fail' || ['missing', 'needs'].includes(r.files)) ? 'offline' : 'done')
const progress = computed(() => {
  const j = st.value.job
  if (!j.running) return ''
  if (j.kind === 'scan') return t('v.scanning', { n: j.done, file: j.current })
  const line = t('v.running2', { f: Math.min(j.files_done + 1, j.files), ft: j.files, n: Math.min(j.done + 1, j.total), total: j.total, what: j.current })
  return j.proven ? line + ' · ' + t('v.proven_skipped', { n: j.proven }) : line
})

onMounted(async () => {
  await openRoot(); await load(); loadAd(); measure(); window.addEventListener('resize', measure)
  if (props.autostart && props.cfg.path && !st.value.job.running) { emit('started'); start() }
})
onUnmounted(() => { clearTimeout(timer); window.removeEventListener('resize', measure); if (ro) ro.disconnect() })
</script>

<template>
  <section class="card">
    <h2 class="foldh" @click="foldSrc = !foldSrc">{{ t('card.source') }}<span class="fold">{{ foldSrc ? '▸ ' + t('v.fold_show') : '▾ ' + t('v.fold_hide') }}</span><span class="mut foldsum" v-if="foldSrc">{{ cfg.path }}</span></h2>
    <div class="row" v-show="!foldSrc">
      <input class="grow" v-model="cfg.path" :placeholder="t('v.ph')" />
      <button v-if="native()" @click="browse">{{ t('src.browse') }}</button>
      <button v-if="pegasusPath && pegasusPath !== cfg.path" @click="cfg.path = pegasusPath">{{ t('v.use_pegasus') }}</button>
    </div>
    <p class="hint" v-show="!foldSrc">{{ t('v.intro') }}</p>
    <p class="hint warn" v-if="!st.ident && !foldSrc">{{ t('v.no_ident') }}</p>
  </section>

  <section class="card">
    <h2 class="foldh" @click="foldSet = !foldSet">{{ t('card.settings') }}<span class="fold">{{ foldSet ? '▸ ' + t('v.fold_show') : '▾ ' + t('v.fold_hide') }}</span></h2>
    <div class="row" v-show="!foldSet">
      <label><input type="checkbox" v-model="cfg.l2" /> {{ t('v.l2') }}</label>
      <label :title="st.runner ? '' : t('v.no_runner')"><input type="checkbox" v-model="cfg.l3" :disabled="!st.runner" /> {{ t('v.l3') }}</label>
      <label>{{ t('v.cores') }} <select v-model="cfg.cores"><option value="first">{{ t('v.cores_first') }}</option><option value="all">{{ t('v.cores_all') }}</option></select></label>
      <label :title="t('opt.engine_tip')">{{ t('v.system') }} <select v-model="cfg.system"><option value="">{{ t('v.system_auto') }}</option><option value="mame">MAME</option><option value="fbneo">FBNeo</option></select></label>
    </div>
    <div class="row" v-show="!foldSet">
      <label class="grow bios" :title="t('v.bios_tip')">{{ t('v.bios') }}
        <input class="grow" v-model="cfg.bios" :placeholder="t('v.bios_ph')" />
      </label>
      <button v-if="native()" @click="browseBios">{{ t('src.browse') }}</button>
    </div>
    <div class="row" v-show="!foldSet">
      <label :title="t('v.full_tip')"><input type="checkbox" :checked="ad.full_on" :disabled="fullBusy || st.job.running" @change="toggleFull" /> {{ t('v.full') }}</label>
      <span class="hint" v-if="fullBusy">{{ t('v.full_dl', { pct: fullPct }) }}</span>
      <span class="hint err" v-else-if="fullErr">{{ fullErr }}</span>
    </div>
    <div class="row">
      <button class="primary" :disabled="!cfg.path || st.job.running || (!cfg.l2 && !cfg.l3)" @click="start">{{ t('v.start') }}</button>
      <button :disabled="!chosen.size || st.job.running || !st.runner" @click="runChosen">{{ t('v.run_chosen', { n: chosen.size }) }}</button>
      <button :disabled="!rerunRows.length || st.job.running || !st.runner" :title="t('v.rerun_tip')" @click="rerunTested">{{ t('v.rerun') }}</button>
      <button v-if="st.job.running" class="stop" @click="cancel">{{ t('v.cancel') }}</button>
      <button :disabled="st.job.running || !st.plays.ok" :title="t('v.writeback_tip')" @click="writeback">{{ t('v.writeback') }}</button>
      <button :disabled="st.job.running || !ranAny" :title="t('v.export_tip')" @click="exportRuns">{{ t('v.export') }}</button>
      <span class="hint" v-if="st.runner && st.cores.length">{{ t('v.cores_have', { list: st.cores.join(', ') }) }}</span>
    </div>
  </section>

  <section class="card grow-card">
    <h2>{{ t('card.status') }}</h2>
    <div class="vstatus">
      <p class="line" v-if="progress"><span class="pill busy">{{ t('v.busy') }}</span> {{ progress }}</p>
      <p class="line err" v-if="err || st.job.error">{{ err || st.job.error }}</p>
      <p class="line" v-if="wrote">{{ wrote }}</p>
      <p class="line" v-if="exported">
        <template v-if="exported.runs">{{ t('v.exported', { n: exported.runs, folder: exported.folder }) }} <button class="link" @click="openExported">{{ t('v.open_folder') }}</button></template>
        <template v-else>{{ t('v.export_none') }}</template>
        <span v-if="exported.skipped"> {{ t('v.export_skipped', { n: exported.skipped }) }}</span>
      </p>
      <p class="hint" v-if="st.rows.length">{{ t('v.breakdown2', { total: games.length, bios: biosN, proven: provenN, tested: testedN, todo: todoN }) }}<template v-if="games.length - runnableN"> {{ t('v.nocore_note', { n: games.length - runnableN }) }}</template><template v-if="st.ignored"> {{ t('v.ignored', { n: st.ignored }) }}</template></p>
      <div class="row chips">
        <button v-for="f in FILTERS" :key="f" class="chip" :class="['c-' + f, { on: filter === f }]" @click="filter = f">{{ t('vfl.' + f) }} {{ counts[f] }}</button>
      </div>
      <div class="row">
        <span class="hint count">{{ t('v.shown', { n: shown.length, total: st.rows.length }) }}</span>
        <select v-model="group"><option value="folder">{{ t('v.group_folder') }}</option><option value="verdict">{{ t('v.group_verdict') }}</option><option value="none">{{ t('v.group_none') }}</option></select>
        <input class="search" v-model="query" :placeholder="t('v.search')" />
        <span class="grow"></span>
        <button class="link" v-if="chosen.size" @click="chosen = new Set()">{{ t('v.clear_chosen', { n: chosen.size }) }}</button>
      </div>
      <div class="vsplit" :class="{ two: !!detail }">
      <div class="vleft">
      <div class="vlist box tall" ref="listEl" @scroll="onScroll">
        <div class="vhead"><span><input type="checkbox" :title="t('v.choose_shown')" :checked="allChosen" :indeterminate.prop="someChosen && !allChosen" :disabled="!shownRunnable.length" @change="toggleAll" /></span><span>{{ t('col.file') }}</span><span>{{ t('v.col_files') }}</span><span>{{ t('v.col_cores') }}</span><span>{{ t('v.col_play') }}</span></div>
        <div :style="{ height: flat.length * ROW + 'px', position: 'relative' }">
          <div :style="{ position: 'absolute', top: first * ROW + 'px', left: 0, right: 0 }">
            <template v-for="(it, i) in slice" :key="first + i">
              <div v-if="it.head" class="vgroup">{{ headText(it.head) }} · {{ t('v.group_n', { n: it.n, bad: it.bad }) }}</div>
              <div v-else class="vrow" :class="{ sel: open === it.row.path }" @click="show(it.row)">
                <span @click.stop><input type="checkbox" :checked="chosen.has(it.row.path)" :disabled="!runnable(it.row)" @change="toggle(it.row)" /></span>
                <span class="file" :title="it.row.path">{{ it.row.file }}<span class="mut" v-if="it.row.set && it.row.set + '.zip' !== it.row.file.toLowerCase()"> · {{ it.row.set }}</span></span>
                <span :class="filesCls(it.row)">{{ filesText(it.row) }}</span>
                <span class="mut" :title="it.row.cores.join(' · ')"><template v-for="(c, ci) in it.row.cores" :key="c"><template v-if="ci"> · </template><span :class="'l3-' + l3mark(it.row, c)" :title="l3text(it.row, c)">{{ c }}<template v-if="l3mark(it.row, c) === 'good'"> ✓</template><template v-else-if="l3mark(it.row, c) === 'bad'"> ✗</template></span></template><template v-if="!it.row.cores.length">—</template></span>
                <span :class="playCls(it.row)" :title="playText(it.row) + ' · ' + coreMarks(it.row)">{{ playText(it.row) }}<span v-if="reviewed(it.row)"> ✓</span><span class="mut" v-if="Object.keys(it.row.runs || {}).length > 1"> ({{ coreMarks(it.row) }})</span></span>
              </div>
            </template>
          </div>
        </div>
      </div>
      </div>

      <div class="detail box" v-if="detail">
        <div class="row between">
          <b class="dname" :title="detail.title || detail.file">{{ detail.title || detail.file }}</b>
          <button class="x" :aria-label="t('about.close')" @click="open = ''">×</button>
        </div>
        <p class="hint">{{ detail.path }}</p>
        <div class="row" v-if="Object.keys(detail.runs).length > 1">
          <button v-for="c in Object.keys(detail.runs)" :key="c" class="chip" :class="{ on: openCore === c }" @click="openCore = c">{{ c }}</button>
        </div>
        <div class="row wrap" v-if="detail.cores.length || run">
          <template v-if="detail.cores.length">
            <select v-model="playCore"><option v-for="c in detail.cores" :key="c" :value="c">{{ c }}</option></select>
            <button :title="t('v.play_tip')" @click="playGame">▶ {{ t('v.play') }}</button>
          </template>
          <template v-if="run">
            <button :class="{ primary: run.human === 'ok' }" @click="confirm('ok')">{{ t('v.human_ok') }}</button>
            <button :class="{ primary: run.human === 'fail' }" @click="confirm('fail')">{{ t('v.human_fail') }}</button>
            <button v-if="run.human" @click="confirm('')">{{ t('v.human_clear') }}</button>
          </template>
        </div>
        <template v-if="run">
          <div class="shots">
            <figure v-for="n in shotNames(run)" :key="n">
              <img :src="shotUrl(n)" alt="" />
              <figcaption>{{ t('v.shot_' + n) }}</figcaption>
            </figure>
          </div>
          <p class="hint">{{ t('v.evidence', { core: openCore, auto: t('vr.run_' + run.auto), ms: run.first_frame_ms >= 0 ? run.first_frame_ms : '—', changes: run.changes, frames: run.frames }) }}<span v-if="run.fail_stage"> · {{ t('stage.' + run.fail_stage) }}</span> · {{ t('v.ev_' + (run.evidence || 'black')) }}</p>
          <p class="hint" v-if="!run.shots.length">{{ t('v.no_shot') }}</p>
          <p class="hint" v-if="run.reason">{{ run.reason }}</p>
        </template>
        <p class="hint" v-else>{{ t('v.not_run') }}</p>
        <p class="hint" v-if="detail.missing.length">{{ t('v.missing_list', { list: detail.missing.join(', ') }) }}</p>
        <p class="hint" v-if="detail.needs.length">{{ t('v.needs_tip', { list: detail.needs.join(', ') }) }}</p>
        <p class="hint" v-for="(files, dep) in ((detail.incomplete || {})[playCore] || {})" :key="'short' + dep">{{ t('v.bios_short', { dep, core: playCore, list: files.slice(0, 8).join(', ') + (files.length > 8 ? ', …' : '') }) }}</p>
        <p class="hint" v-if="(detail.deps || []).some(d => d.needed === 'maybe')">{{ t('v.deps_maybe', { list: detail.deps.filter(d => d.needed === 'maybe').map(d => d.name).join(', ') }) }}</p>
        <p class="hint" v-for="c in detail.cores.filter(c => (detail.l3 || {})[c])" :key="'l3' + c">{{ l3text(detail, c) }}<span v-if="detail.l3[c].other_target"> {{ t('v.l3_other') }}</span></p>
      </div>
      </div>

    </div>
    <div v-if="playError" class="modal" @click.self="playError = null">
      <div class="dialog" style="width:min(560px, 92vw)">
        <div class="dtitle"><span>{{ t('v.play_fail_title') }}</span><button class="x" :aria-label="t('about.close')" @click="playError = null">×</button></div>
        <div style="padding:16px 20px">
          <p style="margin:0 0 10px">{{ t('v.play_fail_body', { core: playError.core, why: playError.why }) }}</p>
          <p class="hint" v-if="playError.reason" style="margin:0; max-height:120px; overflow-y:auto; word-break:break-word">{{ playError.reason }}</p>
          <div class="row" style="justify-content:flex-end; margin-top:12px"><button class="primary" @click="playError = null">{{ t('about.close') }}</button></div>
        </div>
      </div>
    </div>
  </section>
</template>

<style>
.vstatus { display:flex; flex-direction:column; min-height:0; flex:1; overflow-y:auto; padding-bottom:2px }
button.stop { background:var(--err); border-color:var(--err); color:#fff; font-weight:600 }
button.stop:hover:not(:disabled) { background:var(--err); color:#fff; filter:brightness(1.15) }
.foldh { cursor:pointer; display:flex; align-items:baseline; gap:10px }
.fold { font-size:12px; font-weight:400; color:var(--mut) }
.foldsum { font-size:12px; font-weight:400; overflow:hidden; text-overflow:ellipsis; white-space:nowrap }
.chips { gap:6px }
.bios { display:flex; align-items:center; gap:6px }
.chip { height:24px; border-radius:12px; padding:0 10px; font-size:12px }
.chip.on { border-color:var(--acc); color:var(--acc); background:var(--sel) }
.vlist, .vlist.box.tall { flex:1 1 0; min-height:120px; overflow-x:hidden; overflow-y:auto; position:relative }
.vhead, .vrow { display:grid; grid-template-columns:26px minmax(0,1.1fr) minmax(0,0.6fr) minmax(0,1.1fr) minmax(0,2fr); align-items:center; gap:6px; padding:0 8px; height:28px }
.vhead { position:sticky; top:0; z-index:1; background:var(--card); border-bottom:1px solid var(--line); font-weight:600 }
.vrow { border-bottom:1px solid var(--line); cursor:pointer }
.vrow:hover, .vrow.sel { background:var(--sel) }
.vrow > span { overflow:hidden; text-overflow:ellipsis; white-space:nowrap }
.vgroup { height:28px; line-height:28px; padding:0 10px; background:var(--bg); color:var(--mut); font-size:12px; border-bottom:1px solid var(--line) }
.ok { color:var(--ok) } .warn { color:var(--off) } .err { color:var(--err) } .mut { color:var(--mut) }
.search { flex:0 1 280px; min-width:140px }
.count { margin:0; white-space:nowrap }
.vsplit { display:flex; gap:10px; flex:1 1 0; min-height:220px }
.vleft { flex:1 1 0; min-width:0; min-height:0; display:flex; flex-direction:column }
.vsplit.two .vleft { flex:1 1 52% }
.detail .dname { flex:1 1 0; min-width:0; max-height:3.2em; overflow-y:auto; word-break:break-word }
.detail .x { flex:0 0 auto; align-self:flex-start }
.vsplit .detail { flex:0 0 46%; min-width:0; margin-top:0; overflow-y:auto }
.between { justify-content:space-between }
.shots { display:grid; grid-template-columns:repeat(auto-fit, minmax(110px,1fr)); gap:8px; margin:6px 0 }
.shots figure { margin:0 }
.shots img, .noshot { width:100%; aspect-ratio:4/3; object-fit:contain; background:#000; border-radius:4px; display:flex; align-items:center; justify-content:center; color:#999; font-size:12px; image-rendering:pixelated }
.shots figcaption { text-align:center; font-size:12px; color:var(--mut) }
.l3-good { color:var(--ok) } .l3-bad { color:var(--err); text-decoration:line-through } .l3-some { color:var(--off) }
button.link { border:0; background:none; color:var(--acc); padding:0 4px; height:auto; text-decoration:underline }
</style>
