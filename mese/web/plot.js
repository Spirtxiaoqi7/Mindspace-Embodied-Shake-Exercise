import { $, store, config, frame, on, setPort, portName, options, num, txt } from './core.js'
const axisForRole = [-1, 5, 5, -1, 4, 4, -1, 3, 3, -1, 2, 2, 1, 0, 0, 0]
const colors = ['#d95d29', '#147d70', '#5162ad']
const bounds = { l: 46, r: 47, t: 11, b: 24 }
function limits(port, profile) {
  const values = profile.sensors.find((s) => s.port === port).values
  return [
    Math.max(0, Math.floor((Math.min(...values) - 24) / 50) * 50),
    Math.min(4095, Math.ceil((Math.max(...values) + 24) / 50) * 50),
  ]
}

export function initPlot() {
  const canvas = $('#scope'),
    sel = $('#trackSelect'),
    seconds = $('#timeWindow')
  const ctx = canvas.getContext('2d')
  let rows = [],
    wire = [],
    epoch = null,
    lastRun = null,
    width = 0,
    height = 0,
    px = 1,
    cross = null,
    last = 0,
    dirty = true
  function select() {
    const cfg = config()
    if (!cfg) return
    const names = cfg.profile.sensors
      .map((s, i) => [s.port, portName(s.port) + ' · ' + cfg.roles[i]])
      .sort((a, b) => a[0] - b[0])
    sel.innerHTML = options(names, store.port)
    dirty = true
  }
  on('config', select)
  on('playback', select)
  on('port', () => {
    sel.value = store.port
    dirty = true
  })
  on('live', (s) => {
    if (epoch !== s.hardware.epoch) {
      epoch = s.hardware.epoch
      wire = []
    }
    if (s.deviceRows?.length) {
      wire.push(...s.deviceRows)
      if (wire.length > 3400) wire.splice(0, wire.length - 3400)
    }
    // A repeat changes the control epoch, but does not reset simulation time.
    const lastRow = rows.at(-1),
      first = s.rows?.[0]
    if (
      lastRun !== s.frame.run ||
      (lastRow && first && (first[0] !== lastRow[0] + 1 || first[1] < lastRow[1]))
    )
      rows = []
    lastRun = s.frame.run
    if (s.rows?.length) {
      rows.push(...s.rows)
      if (rows.length > 3400) rows = rows.slice(-3250)
    }
    dirty = true
  })
  const rawMode = () =>
    !store.replay &&
    document.body.classList.contains('tuning') &&
    (store.state.hardware.sweep ||
      store.state.paused ||
      !store.state.hardware.active.includes(store.port))
  on('frame', (f) => {
    const fport = store.port
    txt(
      '#trackNumber',
      (rawMode() ? (store.state.hardware.channels[fport - 1].adc ?? '—') : f.adc[fport - 1]) + ' ADC',
    )
    dirty = true
  })
  sel.addEventListener('change', () => setPort(sel.value))
  seconds.addEventListener('change', () => (dirty = true))
  canvas.addEventListener('pointermove', (event) => {
    cross = event.clientX - canvas.getBoundingClientRect().left
    dirty = true
  })
  canvas.addEventListener('pointerleave', () => {
    cross = null
    $('#cross').hidden = true
    dirty = true
  })
  new ResizeObserver(() => {
    px = Math.min(window.devicePixelRatio, 2)
    width = canvas.clientWidth
    height = canvas.clientHeight
    canvas.width = width * px
    canvas.height = height * px
    ctx.setTransform(px, 0, 0, px, 0, 0)
    dirty = true
  }).observe(canvas)
  function draw(stamp) {
    requestAnimationFrame(draw)
    if (!dirty || store.tab !== 'lab' || !width || !config() || stamp - last < 31 || document.hidden)
      return
    dirty = false
    last = stamp
    const raw = !!rawMode()
    const data = raw ? wire : store.replay?.rows || rows
    const { l, r, t, b } = bounds,
      w = width - l - r,
      h = height - t - b
    if (w < 80 || h < 15) return
    const end = raw ? (wire.at(-1)?.[1] ?? 0) : frame().simUs
    const span = Number(seconds.value) * 1e6
    const start = end - span
    const idx = store.port - 1,
      role = frame().input.mapping.indexOf(store.port)
    const axis = axisForRole[role]
    const sub = data.filter((x) => x[1] >= start && x[1] <= end)
    const c = store.state.hardware.channels[idx]
    let [low, high] = limits(store.port, config().profile)
    if (raw && sub.length) {
      const values = sub.map((row) => row[2][idx])
      low = Math.max(0, Math.floor((Math.min(...values) - 12) / 10) * 10)
      high = Math.min(4095, Math.ceil((Math.max(...values) + 12) / 10) * 10)
    } else if (!store.replay && frame().input.sources[idx] !== 'sim' && c.range) {
      low = Math.max(0, c.range[0] - 18)
      high = Math.min(4095, c.range[1] + 18)
    }
    txt('.legend span:first-child', raw ? '设备原始 ADC' : '控制 ADC')
    $('.legend span:nth-child(2)').hidden = raw
    $('.legend span:nth-child(3)').hidden = raw || axis < 0
    $('#cross').hidden = true
    for (const row of sub) {
      const sample = row[2][idx]
      if (sample < low) low = Math.max(0, Math.floor(sample / 100) * 100)
      if (sample > high) high = Math.min(4095, Math.ceil(sample / 100) * 100)
    }
    const x = (row) => l + ((row[1] - start) / span) * w
    const read = [
      (row) => (row[2][idx] - low) / (high - low),
      (row) => row[3][role],
      (row) => row[6][axis],
    ]
    ctx.clearRect(0, 0, width, height)
    ctx.font = '11px Consolas, monospace'
    ctx.strokeStyle = '#e2e6df'
    ctx.fillStyle = '#748079'
    ctx.lineWidth = 1
    ctx.textBaseline = 'middle'
    for (let i = 0; i < 5; i++) {
      const tx = l + Math.round((w * i) / 4) + 0.5
      ctx.beginPath()
      ctx.moveTo(tx, t)
      ctx.lineTo(tx, t + h)
      ctx.stroke()
      ctx.textAlign = 'center'
      ctx.fillText(
        i === 4 ? '0 s' : num(((i - 4) * span) / 4e6, span === 2e6 ? 1 : 0) + ' s',
        tx,
        height - 9,
      )
    }
    for (let i = 0; i <= 2; i++) {
      const y = t + Math.round((h * i) / 2) + 0.5
      ctx.beginPath()
      ctx.moveTo(l, y)
      ctx.lineTo(l + w, y)
      ctx.stroke()
      ctx.textAlign = 'right'
      ctx.fillText(Math.round(high - ((high - low) * i) / 2), l - 8, y)
      ctx.textAlign = 'left'
      if (!raw) ctx.fillText(100 - i * 50 + '%', l + w + 9, y)
    }
    if (!sub.length) return
    ctx.lineJoin = 'round'
    for (const i of raw ? [0] : [2, 1, 0]) {
      if (i === 2 && axis < 0) continue
      const y = (row) => t + h * (1 - Math.max(0, Math.min(1, read[i](row))))
      ctx.beginPath()
      for (const row of sub) ctx.lineTo(x(row), y(row))
      ctx.lineWidth = i === 0 ? 1.8 : 1.55
      ctx.setLineDash(i === 2 ? [5, 4] : [])
      ctx.strokeStyle = colors[i]
      ctx.stroke()
      ctx.setLineDash([])
      const z = sub.at(-1)
      if (!i) {
        ctx.lineTo(x(z), t + h)
        ctx.lineTo(x(sub[0]), t + h)
        ctx.closePath()
        const g = ctx.createLinearGradient(0, t, 0, t + h)
        g.addColorStop(0, '#e7693122')
        g.addColorStop(1, '#e7693100')
        ctx.fillStyle = g
        ctx.fill()
      }
      ctx.fillStyle = colors[i]
      ctx.beginPath()
      ctx.arc(x(z), y(z), 2.6, 0, 2 * Math.PI)
      ctx.fill()
    }
    const label = $('#cross')
    label.hidden = !(cross !== null && cross >= x(sub[0]) && cross <= l + w)
    if (!label.hidden) {
      const p = sub.reduce((a, b) => (Math.abs(x(a) - cross) < Math.abs(x(b) - cross) ? a : b))
      ctx.beginPath()
      ctx.moveTo(cross, t)
      ctx.lineTo(cross, t + h)
      ctx.lineWidth = 1
      ctx.strokeStyle = '#5e6a6688'
      ctx.stroke()
      label.textContent =
        `${num((p[1] - end) / 1e6, 3)} s  ·  ${p[2][idx]} ADC` +
        (raw ? '' : `  ·  ${num(read[1](p) * 100)}%`) +
        (raw || axis < 0 ? '' : `  ·  ${num(read[2](p) * 100)}%`)
      label.style.left =
        Math.max(2, Math.min(width - label.offsetWidth - 2, cross - label.offsetWidth / 2)) + 'px'
    }
  }
  requestAnimationFrame(draw)
}
