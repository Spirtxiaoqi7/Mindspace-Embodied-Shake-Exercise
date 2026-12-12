import {
  $,
  $$,
  store,
  config,
  frame,
  portName,
  options,
  setPort,
  icon,
  html,
  txt,
  on,
  emit,
  dispatch,
  range,
  meter,
  command,
  notify,
  sendLatest,
  dialog,
  dismiss,
  num,
} from './core.js'
import { health, sources, sourceEditor, initBridge } from './device-bridge.js'

function portsPanel() {
  const cell = (
    p,
  ) => `<button class="channel" data-do="selectChannel" data-port="${p}" aria-pressed="false">
    <div><b>${portName(p)}</b><span class="src">模拟</span></div>
    <div class="role"></div><canvas width="308" height="70"></canvas>
    <div><span class="adc mono"></span><span class="status"></span></div></button>`
  return `<article class="card channelsPanel">
    <div class="cardHead"><div><div class="eyebrow">01 / HALL ARRAY</div>
      <h2>霍尔通道</h2></div><div class="row channelTools">
      <div class="segment" id="adcSource" aria-label="波形来源" role="group" hidden>
        <button data-do="rawADC">设备原始</button><button data-do="mixedADC">控制输入</button>
      </div>
      <button data-do="trace">在实验台查看 ${icon('arrow', 15)}</button></div></div>
    <div class="portGrid">${Array.from({ length: 16 }, (_, i) => cell(i + 1)).join('')}</div>
    <div class="between portFoot small"><span id="portLegend"></span><span class="chip" id="portCount"></span></div>
  </article>
  <div class="stack deviceSettings">
    <article class="card padded" id="sourceEditor">${sourceEditor()}</article>
    <article class="card padded" id="channelEditor"></article>
  </div>`
}
const channelName = (i) => config().roles[frame().input.mapping.indexOf(i)] || '未知角色'
function selected() {
  if (!$('#channelEditor') || !config()) return
  const p = store.port
  const manual = config().settings.overrides[p]
  const val = manual ?? frame().simAdc[p - 1]
  const opts = Array.from({ length: 16 }, (_, i) => [i + 1, portName(i + 1) + ' · ' + channelName(i + 1)])
  const s = config().settings
  $('#channelEditor').innerHTML =
    `<div class="between"><h2><span class="mono">${portName(p)}</span>　${channelName(p)}</h2>
      <button class="plain" data-do="selectOne"></button></div>
    <div class="measurement" id="signals"></div>
    <div class="between"><label for="lockAdc">固定模拟读数</label>
      <label class="switch"><input type="checkbox" id="lockAdc" data-change="lockAdc" ${manual != null ? 'checked' : ''}></label></div>
    <div class="row adcEdit">${range('固定 ADC', 'fixedAdc', val, 0, 4095, 1)}<input type="number" aria-label="输入 ADC" id="adcValue" min="0" max="4095" value="${val}" data-change="fixedAdc"></div>
    <p class="small" id="adcExplain"></p>
    <div class="row editButtons"><button data-do="curve">${icon('signal', 15)}响应曲线</button>
    <button data-do="resetInputs" class="plain">还原手套</button></div>
    <details id="setupSignal"><summary>噪声、时差与端口映射</summary>
      <label class="slim"><span>噪声 σ</span>${range('噪声', 'noise', s.noise, 0, 18, 0.1)}<output>${num(s.noise)}</output></label>
      <label class="slim"><span>中指时差</span>${range('中指时差', 'skewMs', s.skewMs, -180, 180, 5)}<output>${s.skewMs} ms</output></label>
      <p class="small">正数延后指托，负数延后近端。噪声单位为 ADC 计数。</p>
      <div class="row"><select id="swapWith" aria-label="目标端口">${options(
        opts.filter(([k]) => k !== p),
        p === 9 ? 16 : 9,
      )}</select><button data-do="swap">交换映射</button></div>
      <p class="small">映射改变后清除原接管选择，实测标定跟随物理端口。</p>
    </details>`
  for (const node of $$('.channel')) {
    node.setAttribute('aria-pressed', +node.dataset.port === p)
    txt($('.role', node), channelName(+node.dataset.port))
  }
}

function editCurve() {
  const port = store.port
  const c = config().profile.sensors.find((s) => s.port === port)
  const [start, last] = [c.values[0], c.values.at(-1)]
  const span = (c.values[c.peak] ?? last) - start
  const fall = c.peak != null ? 1 - (last - start) / span : 0.8
  const item = (key, caption, value, min, max, step = 1) => `<label class="field"><span>${caption}</span>
    <input type="number" required id="curve-${key}" value="${value}" min="${min}" max="${max}" step="${step}"></label>`
  dialog(
    portName(port) + ' · 模拟响应曲线',
    `<div id="curveForm">
    <canvas id="curveCanvas" width="780" height="220"></canvas>
    ${item('start', '张开时读数', Math.round(start), 0, 4095)}
    ${item('span', '变化量 · 负数表示反向', Math.round(span), -4095, 4095)}
    <label class="field">越过磁极后回落<input type="checkbox" id="curve-peakOn" ${c.peak != null ? 'checked' : ''}></label>
    ${item('peak', '峰值所在行程 (%)', c.peak != null ? Number(num((c.peak * 100) / (c.values.length - 1))) : 50, 20, 85, 0.5)}
    ${item('fall', '回落占变化量 (%)', Math.round(fall * 100), 15, 100)}
    <p class="small">变化量的绝对值至少 60。应用后重新开始台架实验，实测标定保持独立。</p></div>`,
    '<button data-do="dismiss">取消</button><button class="dark" data-do="setCurve">应用曲线</button>',
  )
  $('#curveForm').addEventListener('input', drawCurve)
  drawCurve()
}
function curveParams() {
  const val = (k) => $('#curve-' + k).valueAsNumber
  return {
    port: store.port,
    start: val('start'),
    span: val('span'),
    peak: $('#curve-peakOn').checked ? val('peak') / 100 : null,
    fall: val('fall') / 100,
  }
}
function drawCurve() {
  const { start, span, peak, fall } = curveParams()
  $('#curve-peak').disabled = $('#curve-fall').disabled = peak == null
  const canvas = $('#curveCanvas'),
    g = canvas.getContext('2d')
  g.clearRect(0, 0, 780, 220)
  g.fillStyle = '#758079'
  g.font = '21px Consolas'
  g.fillText('ADC', 16, 33)
  const points = [start, start + span, start + span * (1 - fall)]
  if (!points.every(Number.isFinite)) return
  const y = (v) => 172 - ((v - Math.min(...points)) / Math.max(1, Math.abs(span))) * 120
  g.strokeStyle = '#dfded8'
  g.lineWidth = 2
  g.beginPath()
  g.moveTo(20, 190)
  g.lineTo(760, 190)
  g.stroke()
  g.strokeStyle = '#c75021'
  g.lineWidth = 4
  g.beginPath()
  g.moveTo(30, y(start))
  if (peak != null) {
    const x = 30 + 720 * peak
    g.lineTo(x, y(points[1]))
    g.lineTo(750, y(points[2]))
    g.fillText(Math.round(points[1]), x - 24, y(points[1]) - 12)
  } else g.lineTo(750, y(points[1]))
  g.stroke()
  g.fillText('0%', 22, 214)
  g.fillText('100%', 697, 214)
}
let lastTime = 0,
  raw = false,
  stream = '',
  previousMode = ''
let measured = [],
  mixed = []
function retain(rows, more) {
  if (!more?.length) return rows
  const last = rows.at(-1),
    first = more[0]
  if (last && (first[0] !== last[0] + 1 || first[1] < last[1])) rows = []
  rows.push(...more)
  const end = rows.at(-1)[1]
  while (rows.length > 1 && (rows[0][1] < end - 4000000 || rows.length > 1600)) rows.shift()
  return rows
}
function preview(chosen) {
  raw = chosen
  lastTime = 0
  refresh(store.state, true)
}
function spark(canvas, rows, index, muted) {
  const values = rows.map((r) => r[2][index])
  const ctx = canvas.getContext('2d'),
    n = values.length
  ctx.clearRect(0, 0, 308, 70)
  if (!n) return
  const lo = Math.min(...values),
    hi = Math.max(...values),
    diff = Math.max(80, hi - lo)
  const y = (v) => 35 - ((v - (hi + lo) / 2) * 54) / diff
  ctx.strokeStyle = index === store.port - 1 ? '#c75429' : muted ? '#b8beb9' : '#258675'
  ctx.beginPath()
  const x = (i) => 306 - ((rows[n - 1][1] - rows[i][1]) * 306) / 4000000
  ctx.moveTo(x(0), y(values[0]))
  for (let i = 0; i < n; i++) ctx.lineTo(x(i), y(values[i]))
  ctx.lineWidth = 2.7
  ctx.lineJoin = 'round'
  ctx.stroke()
  ctx.lineTo(306, 70)
  ctx.lineTo(x(0), 70)
  ctx.closePath()
  const fill = ctx.createLinearGradient(0, 0, 0, 70)
  fill.addColorStop(0, ctx.strokeStyle + '38')
  fill.addColorStop(1, ctx.strokeStyle + '02')
  ctx.fillStyle = fill
  ctx.fill()
}
function refresh(s, repaint = false) {
  const h = s.hardware,
    f = s.frame
  const id = f.run + '-' + h.epoch
  if (stream !== id) {
    stream = id
    measured = []
    raw = h.connected
  }
  if (!repaint) {
    if (h.connected && !previousMode) raw = true
    previousMode = h.connected ? h.mode : ''
    if (!h.connected) raw = false
    measured = retain(measured, s.deviceRows)
    mixed = retain(mixed, s.rows)
  }
  if (store.tab !== 'devices' || !$('#hubState') || (!repaint && performance.now() - lastTime < 56))
    return
  lastTime = performance.now()
  $('#adcSource').hidden = !h.connected
  $('[data-do=rawADC]').setAttribute('aria-pressed', raw)
  $('[data-do=mixedADC]').setAttribute('aria-pressed', !raw)
  txt(
    '#portLegend',
    raw
      ? (h.mode === 'demo' ? '试验设备' : 'USB 实测') + ' · 最近 4 秒 · 查看原始值不会切换控制权'
      : '控制输入 · 最近 4 秒 · 点击端口调整模拟值',
  )
  txt(
    '#portCount',
    raw
      ? h.available.length + ' 路有信号  /  ' + h.frames.toLocaleString() + ' 帧'
      : h.active.length + ' 路接管  /  ' + (16 - h.active.length) + ' 路模拟',
  )
  for (const [i, el] of $$('.channel').entries()) {
    const ch = h.channels[i],
      source = f.input.sources[i]
    const present = h.available.includes(i + 1)
    el.dataset.source = raw ? (present ? (h.mode === 'demo' ? 'demo' : 'serial') : 'none') : source
    txt($('.src', el), raw ? (h.mode === 'demo' ? '试验' : 'USB') : sources[source])
    txt($('.adc', el), raw ? (ch.adc ?? '—') : f.adc[i])
    txt(
      $('.status', el),
      raw
        ? health[ch.status]
        : source !== 'sim'
          ? '已接管'
          : config().settings.overrides[i + 1] != null
            ? '已固定'
            : '模拟 ADC',
    )
    el.classList.toggle('bad', h.problem.includes(i + 1))
    spark($('canvas', el), raw ? measured : mixed, i, raw && !present)
  }
  const i = store.port - 1,
    ch = h.channels[i]
  const role = f.input.mapping.indexOf(i + 1)
  html(
    '#signals',
    `<div><span>设备 ADC</span><b>${ch.adc ?? '—'}</b></div>
    <div><span>模拟 ADC</span><b>${f.simAdc[i]}</b></div>
    <div><span>${sources[f.input.sources[i]]}行程</span><b>${num(f.roles[role] * 100)}%</b></div>`,
  )
  const pick = $('[data-do=selectOne]')
  pick.disabled = !h.connected || (!ch.selected && !h.available.includes(i + 1)) || !!h.sweep
  txt(pick, ch.selected ? '取消接入' : '接入此路')
  const manual = config().settings.overrides[i + 1] != null
  const el = $('[data-input=fixedAdc]'),
    field = $('#adcValue')
  if (Date.now() > ($('#lockAdc').hold || 0)) $('#lockAdc').checked = manual
  if (!manual) {
    meter(el, f.simAdc[i])
    if (document.activeElement !== field) field.value = f.simAdc[i]
  }
  txt(
    '#adcExplain',
    ch.source !== 'sim'
      ? '该路已接管。调整模拟读数只影响回退值。'
      : manual
        ? '关闭固定读数即可跟随手部动作。'
        : '拖动或输入 0–4095，自动固定此路模拟读数。',
  )
  for (const k of ['curve', 'resetInputs', 'swap']) $('[data-do=' + k + ']').disabled = !!s.recording
  for (const field of $$(
    '#lockAdc,#adcValue,[data-input=fixedAdc],[data-input=skewMs],[data-input=noise]',
  ))
    field.disabled = !!s.recording?.single
}
function fixed(value) {
  const port = store.port
  $('#lockAdc').hold = Date.now() + 250
  $('#lockAdc').checked = value != null
  if (value != null) {
    $('#adcValue').value = value
    meter($('[data-input=fixedAdc]'), value)
  }
  return sendLatest('fixed' + port, () => command('override', { port, value }))
}
function setting(key, el) {
  const value = +el.value
  txt(el.nextElementSibling, value + (key === 'skewMs' ? ' ms' : ''))
  return sendLatest(key, () => command('settings', { [key]: value }))
}
export function initDevices() {
  initBridge()
  on('initialize', () => {
    $('#devices').innerHTML = portsPanel()
    selected()
  })
  on('live', refresh)
  on('port', selected)
  on('tab', (tab) => {
    if (tab === 'devices') selected()
  })
  dispatch('click', 'data-do', {
    rawADC: () => preview(true),
    mixedADC: () => preview(false),
    selectChannel: (el) => setPort(el.dataset.port),
    trace: () => {
      emit('navigate', 'lab')
      emit('view', 'wearer')
    },
    resetInputs: async () => {
      await command('defaults')
      setTimeout(selected, 90)
    },
    curve: editCurve,
    setCurve: async () => {
      if (!$$('#curveForm input').every((el) => el.reportValidity())) return
      await command('curve', curveParams())
      dismiss()
      notify('已应用模拟曲线')
    },
    swap: async () => {
      await command('swap', { a: store.port, b: +$('#swapWith').value })
      setTimeout(selected, 90)
    },
  })
  dispatch('input', 'data-input', {
    fixedAdc: (el) => fixed(+el.value),
    noise: (el) => setting('noise', el),
    skewMs: (el) => setting('skewMs', el),
  })
  dispatch('change', 'data-change', {
    fixedAdc: (el) => {
      if (el.value && el.reportValidity()) return fixed(+el.value)
    },
    lockAdc: (el) => fixed(el.checked ? +$('#adcValue').value : null),
  })
}
