import {
  $,
  $$,
  store,
  config,
  req,
  api,
  txt,
  icon,
  on,
  html,
  emit,
  dispatch,
  command,
  escape,
  notify,
  dialog,
  dismiss,
  num,
  report,
  download,
  range,
  meter,
} from './core.js'
import { objects } from './lab.js'
let records = [],
  focused = null,
  task = '抓住物体，抬起后放回并松开',
  last = '',
  loading = false
const time = (iso) => new Date(iso).toLocaleString('zh-CN', { hour12: false })
const source = (e) =>
  e.sources?.includes('serial')
    ? '实测混合'
    : e.sources?.includes('demo')
      ? '试验混合'
      : e.source === 'mixed'
        ? '混合'
        : '全模拟'
const grade = (e) =>
  !e.complete
    ? '未完整结束'
    : e.uprightPlaced
      ? e.item === 'ball'
        ? '放回完成'
        : '直立放回'
      : e.placed
        ? '已放回'
        : '未判放回'

function dataPage() {
  $('#data').innerHTML = `<article class="card padded library">
    <div class="cardHead"><div><div class="eyebrow">01 / EPISODES</div><h2>实验记录</h2></div>
      <div class="row"><button class="plain" data-do="refresh">${icon('reset', 15)}刷新</button>
       <button class="dark" data-do="recordCycle">${icon('loop', 15)}采集整轮</button></div></div>
    <div id="runState"></div>
    <div class="between archiveBar"><input id="filter" type="search" aria-label="搜索记录" placeholder="查找任务或编号">
      <span class="small" id="sessionCount"></span></div>
    <div class="recordRows"><div class="columns"><span>任务 / 时间</span><span>输入</span><span>时长</span><span>结果</span></div>
      <div id="recordList"></div></div>
    <div class="small archiveFoot">保存在本机 · 200 Hz · 原始输入和动作按仿真帧对齐</div>
  </article>
  <article class="card padded dataset" id="details"></article>`
  $('#filter').addEventListener('input', renderList)
}
function renderList() {
  const q = $('#filter').value.toLowerCase().trim()
  const items = records.filter((e) => (e.task + ' ' + e.id).toLowerCase().includes(q))
  txt('#sessionCount', items.length + ' 条记录')
  const rows = items
    .map(
      (
        e,
      ) => `<button data-do="selectRecord" class="columns session" data-id="${e.id}" aria-pressed="${focused === e.id}">
    <div><b>${escape(e.task)}</b><span>${time(e.created)} · ${objects[e.item]}</span></div>
    <span>${source(e)}</span><code>${num(e.n / e.hz, 2)} s</code><span class="chip ${e.placed ? 'ok' : ''}">${grade(e)}</span></button>`,
    )
    .join('')
  html(
    '#recordList',
    rows ||
      `<div class="empty">${icon('data', 38)}<h3>${q ? '没有匹配的实验' : '还没有采集记录'}</h3>
    <p>${q ? '换个关键词试试。' : '从 8.3 秒的抓放实验开始，或在实验台采集自定义动作。'}</p></div>`,
  )
  if (items.length && !items.some((e) => e.id === focused)) selectRecord(items[0].id)
}
function selectRecord(id) {
  focused = id
  for (const node of $$('.session')) node.setAttribute('aria-pressed', node.dataset.id === id)
  const e = records.find((r) => r.id === id)
  if (!e) {
    html(
      '#details',
      `<div class="eyebrow">02 / DATA FORMAT</div><h2>可复现的观测与动作</h2>
      <p>记录手套输入、控制目标和物理反馈。回放可停在指定帧，比较传感器变化与物体接触。</p>
      <div class="fileList">${[
        'manifest.json|实验配置、端口映射、标定曲线和校验值',
        'frames.jsonl|完整时序、三维位姿、接触、动作和事件',
        'signals.csv|16 路控制输入、来源和六轴反馈',
        'device.csv|有设备时按实际接收频率逐包导出 16 路 ADC',
      ]
        .map((x) => x.split('|'))
        .map(
          ([name, label]) =>
            `<div>${icon('file', 20)}<div><b class="mono">${name}</b><p class="small">${label}</p></div></div>`,
        )
        .join('')}</div>
      <button data-do="recordCustom">${icon('record')}自定义采集</button>`,
    )
    return
  }
  const lines = [
    ['编号', e.id],
    ['采集时间', time(e.created)],
    ['物体', objects[e.item]],
    ['控制帧数', e.n.toLocaleString() + ' 帧'],
    ['台架条件', store.cfg.conditions[e.condition] || '标准工况'],
    ...(e.deviceSamples ? [['设备原始数据', e.deviceSamples.toLocaleString() + ' 帧']] : []),
    ['输入来源', source(e)],
    ['本机占用', num(e.bytes / 1048576, 2) + ' MB'],
    ['结束帧结果', grade(e)],
  ]
  const previews = [0.16, 0.45, 0.87].map((p) => Math.floor(e.n * p))
  html(
    '#details',
    `<div class="eyebrow">02 / INSPECT</div><h2 class="selectable">${escape(e.task)}</h2>
   <div class="previewImages">${e.n ? previews.map((i) => `<button data-do="previewAt" data-i="${i}" aria-label="回放第 ${i} 帧"><img src="${api}camera.png?episode=${e.id}&i=${i}&view=hand" alt="第 ${i} 帧"><span>${num(i / e.hz, 2)} s</span></button>`).join('') : ''}</div>
   <div class="diagnose selectable">${lines.map(([k, v]) => `<div class="between"><span>${k}</span><b>${escape(v)}</b></div>`).join('')}</div>
   ${e.error ? `<p class="warn">${escape(e.error)}</p>` : ''}
   <div class="row"><button data-do="playRecord" class="dark" ${e.n ? '' : 'disabled'}>${icon('play', 15)}逐帧回放</button>
    <a class="button" download href="${api}episodes/${e.id}/download">${icon('download', 16)}导出数据集</a></div>
   <p class="small">回放显示当时保存的姿态和接触。预览图按该帧的物理坐标重建。导出包含 JSONL、CSV 和实验配置。</p>`,
  )
}
async function refresh(preferred = null) {
  records = await req('episodes')
  focused = records.find((r) => r.id === (preferred || focused))?.id || records[0]?.id || null
  renderList()
  selectRecord(focused)
}
function askRecord(cycle = false) {
  if (store.replay) throw Error('先返回实时实验再开始采集')
  if (store.state.recording) {
    if (store.state.recording.finalizing) return
    return command('record', { mode: 'stop' })
  }
  dialog(
    '新建采集',
    `<label class="stack"><b>实验任务</b><input id="task" maxlength="240" value="${escape(task)}"></label>
    <div class="recordModes">
      <label><input type="radio" name="recordMode" value="start" ${cycle ? '' : 'checked'}>
        <span><b>从当前状态开始</b><small>${store.state.paused ? '启动仿真并' : ''}连续采集，点顶栏停止。</small></span></label>
      <label><input type="radio" name="recordMode" value="cycle" ${cycle ? 'checked' : ''}>
        <span><b>完整抓放 · 8.3 秒</b><small>复位台架，按 1 倍速运行 1,660 帧，保留混合输入。</small></span></label>
    </div>
    <p class="small">采集包含已启用的外部观测、设备收到的整帧 ADC（含未接管通道）、控制事件和两套物理状态，仅存本机。</p>`,
    '<button data-do="dismiss">取消</button><button class="primary" data-do="beginRecord">开始采集</button>',
  )
}
async function begin() {
  task = $('#task').value.trim()
  const mode = $('input[name=recordMode]:checked').value
  if (!task) throw Error('请填写任务说明')
  await command('record', { mode, task })
  dismiss()
  if (mode === 'cycle') {
    emit('navigate', 'lab')
    emit('view', 'hand')
  }
}
function sync(s) {
  const r = s.recording
  if (r) last = r.id
  else if (last) {
    last = ''
    if (s.captureError) notify(s.captureError, true)
    else notify('已写入本机，可在数据采集页回放')
    if (store.tab === 'data') refresh(s.lastId).catch(report)
  }
  if (store.tab !== 'data') return
  const run = $('#runState')
  run.hidden = !r
  if (r) txt(run, `${r.task}　·　${r.n} 帧　·　${num(r.n / 200, 2)} 秒${s.paused ? '　已暂停' : ''}`)
  for (const b of $$(
    '[data-do=recordCycle],[data-do=recordCustom],[data-do=playRecord],[data-do=previewAt]',
  ))
    b.disabled = !!r
}

function row(f) {
  return [
    f.seq,
    f.simUs,
    f.adc,
    f.roles,
    f.axes,
    f.target,
    f.world.measured,
    f.world.height,
    f.world.gripForceN,
  ]
}
function toolbar(clip) {
  const node = $('#playback')
  node.hidden = false
  node.innerHTML = `<span class="chip hot">回放</span><button class="icon" data-do="playPause" aria-label="播放或暂停回放"></button>
    <button class="icon" data-do="prevFrame" aria-label="上一帧">${icon('back')}</button>
    ${range('回放进度', 'scrub', clip.index, 0, Math.max(1, clip.n - 1), 1)}
    <button class="icon" data-do="nextFrame" aria-label="下一帧">${icon('arrow')}</button>
    <span class="mono" id="clipTime"></span>
    <select aria-label="回放速度" data-change="replaySpeed"><option value=".25">0.25 ×</option><option value=".5">0.5 ×</option><option value="1" selected>1 ×</option><option value="2">2 ×</option></select>
    <button data-do="endReplay">退出回放</button>`
}
function drawClip(clip, f, reset = false) {
  if (store.replay !== clip) return
  clip.index = f.i
  clip.frame = f
  if (reset || clip.rows.at(-1)?.[0] > f.seq || clip.rows.at(-1)?.[1] > f.simUs) clip.rows = []
  if (clip.rows.at(-1)?.[0] !== f.seq) clip.rows.push(row(f))
  if (clip.rows.length > 3400) clip.rows.shift()
  txt('#clipTime', num(f.i / clip.hz, 3) + ' s · ' + f.i)
  meter($('[data-input=scrub]'), f.i)
  html('[data-do=playPause]', icon(clip.playing ? 'pause' : 'play'))
  $('[data-do=prevFrame]').disabled = f.i === 0
  $('[data-do=nextFrame]').disabled = f.i === clip.n - 1
  emit('frame', f)
}
async function windowAt(clip, i, count = 1, stride = 1) {
  return req(`episodes/${clip.id}/frames?from=${i}&count=${count}&stride=${stride}`)
}
function play(clip, playing) {
  clip.playing = playing
  clip.start = performance.now()
  clip.from = clip.index
  drawClip(clip, clip.frame)
}
async function seek(index, playing = false) {
  const c = store.replay
  if (!c) return
  const key = ++c.key
  c.playing = false
  const i = Math.max(0, Math.min(c.n - 1, index))
  const stride = 5,
    count = Math.min(100, Math.floor(i / stride) + 1)
  const window = await windowAt(c, i - (count - 1) * stride, count, stride)
  if (c.key !== key || store.replay !== c) return
  c.rows = window.map(row)
  c.cache = window.slice(-1)
  drawClip(c, c.cache[0])
  play(c, playing)
}
async function startReplay(index = 0, playing = false) {
  if (store.state.recording) throw Error('当前仍在采集，结束后再回放')
  if (loading) return
  loading = true
  try {
    const meta = await req('episodes/' + focused)
    const [f] = await windowAt(meta, index)
    if (!f) throw Error('记录中没有可用帧')
    store.replay = {
      ...meta,
      config: { ...store.cfg, profile: meta.profile, settings: meta.settings, body: meta.body },
      cache: [f],
      index,
      frame: f,
      key: 0,
      loading: false,
      rows: [],
      speed: 1,
      playing: false,
    }
    toolbar(store.replay)
    document.body.classList.add('replaying')
    emit('navigate', 'lab')
    emit('view', 'hand')
    emit('playback', true)
    await seek(index, playing)
  } finally {
    loading = false
  }
}
function endReplay() {
  if (!store.replay) return
  store.replay = null
  $('#playback').hidden = true
  document.body.classList.remove('replaying')
  emit('playback', false)
}
function playPause() {
  const c = store.replay
  if (!c) return
  if (c.index >= c.n - 1) seek(0, true).catch(report)
  else play(c, !c.playing)
}
async function advance(t) {
  requestAnimationFrame(advance)
  const c = store.replay
  if (!c?.playing || c.loading) return
  const target = Math.min(c.n - 1, c.from + Math.floor(((t - c.start) * c.hz * c.speed) / 1000))
  if (target <= c.index) return
  const version = c.key
  c.loading = true
  try {
    if (target > c.cache.at(-1).i || target < c.cache[0].i) {
      const offset = target - c.index > 50 ? target : c.index + 1
      const window = await windowAt(c, offset, 64)
      if (!c.playing || version !== c.key || store.replay !== c) return
      c.cache = window
    }
    const selected = c.cache[target - c.cache[0].i]
    if (!selected) throw Error('无法读取指定帧')
    for (const f of c.cache) if (f.i > c.index && f.i < target) c.rows.push(row(f))
    if (c.rows.length > 3300) c.rows = c.rows.slice(-3200)
    if (target === c.n - 1) c.playing = false
    drawClip(c, selected)
  } catch (error) {
    c.playing = false
    report(error)
  } finally {
    c.loading = false
  }
}

export function initArchive() {
  on('initialize', dataPage)
  on('tab', (tab) => {
    if (tab === 'data') refresh().catch(report)
  })
  on('live', sync)
  on('endReplay', endReplay)
  on('playPause', playPause)
  dispatch('click', 'data-do', {
    capture: () => askRecord(),
    recordCycle: () => askRecord(true),
    recordCustom: () => askRecord(),
    beginRecord: begin,
    refresh: () => refresh(),
    selectRecord: (el) => selectRecord(el.dataset.id),
    playRecord: () => startReplay(),
    previewAt: (el) => startReplay(+el.dataset.i, false),
    playPause,
    endReplay,
    prevFrame: () => seek(store.replay.index - 1),
    nextFrame: () => seek(store.replay.index + 1),
  })
  dispatch('input', 'data-input', { scrub: (el) => seek(+el.value) })
  dispatch('change', 'data-change', {
    replaySpeed: (el) => {
      const c = store.replay
      c.speed = +el.value
      play(c, c.playing)
    },
  })
  requestAnimationFrame(advance)
}
