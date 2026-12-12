'use strict'

const $ = (selector) => document.querySelector(selector)
const reduced = matchMedia('(prefers-reduced-motion: reduce)')
function appear(node) {
  if (!reduced.matches && node.animate)
    node.animate(
      [
        { opacity: 0.55, transform: 'translateY(3px)' },
        { opacity: 1, transform: 'none' },
      ],
      { duration: 245, easing: 'ease-out' },
    )
}

const views = {
  whole: '固定骨盆的 G1 有 29 个身体关节，右腕搭载六轴 O6。可调节目标并查看实际关节状态。',
  grasp: '圆罐由手指与物体之间的接触力抬起。换成球、方盒，或改变初始偏移量，观察抓握何时失效。',
  hulls: '切换到碰撞几何，核对接触位置。表面装饰、物理碰撞体和传输的接触点分别验证。',
  wearer: 'P07 对应中指横摆，P08 与 P09 共同估计三节屈伸。点击其他手指可查看相应端口。',
  prompt: '试验设备只发出三路有效信号。确认前可看原始输入，控制保持模拟。',
  automatic: '从张开到握紧，面板同步显示起点、变化量、每路门槛和剩余时间。自动到时停止。',
  manual: '自己记录两个端点，过峰时可补记一个中点。试验设备有独立信号滑块，真实手套直接读取传感器。',
  following: '试验输入通过后，P08 与 P09 开始驱动中指屈伸。观察佩戴手的弯曲与 O6 的实际反馈。',
  hybrid: '三路已标定的试验信号接管中指，其余十三路继续模拟。可以单独取消或恢复任意一路。',
  control: '固定一次观测，查看相机与姿态并提交单步动作。不同模型若抢占同一部位，界面会显示冲突。',
  playback: '回到采集时的场景，按记录检查输入、动作与接触。回放不会向硬件写入数据。',
}
function tour() {
  const tabs = [...document.querySelectorAll('#screens button')]
  const sheet = $('#sheet'),
    shot = $('#shot'),
    modal = $('#zoom'),
    img = $('#preview')
  function select(index, focus = false) {
    const active = tabs[index]
    const name = active.dataset.view
    for (const tab of tabs) {
      tab.setAttribute('aria-selected', String(tab === active))
      tab.tabIndex = tab === active ? 0 : -1
    }
    sheet.setAttribute('aria-labelledby', active.id)
    shot.src = `assets/${name}.png`
    shot.alt = `MESE 科研版 · ${active.textContent}`
    $('#counter').textContent =
      `${String(index + 1).padStart(2, '0')} / ${String(tabs.length).padStart(2, '0')}`
    $('#explain').textContent = views[name]
    if (focus) active.focus()
  }
  tabs.forEach((tab, i) => {
    tab.id = `view-${tab.dataset.view}`
    tab.setAttribute('aria-controls', 'sheet')
    tab.addEventListener('click', () => select(i))
    tab.addEventListener('keydown', (event) => {
      const idx = {
        ArrowRight: (i + 1) % tabs.length,
        ArrowLeft: (i + tabs.length - 1) % tabs.length,
        Home: 0,
        End: tabs.length - 1,
      }[event.key]
      if (idx !== undefined) {
        event.preventDefault()
        select(idx, true)
      }
    })
  })
  shot.addEventListener('load', () => appear(shot))
  select(0)
  $('#full').addEventListener('click', () => {
    img.src = shot.src
    img.alt = shot.alt
    modal.showModal()
    appear(img)
  })
  modal.querySelector('button').addEventListener('click', () => modal.close())
  modal.addEventListener('click', (e) => {
    if (e.target === modal) modal.close()
  })
}

const phases = {
  near: [
    '手指靠近，尚未接触',
    '手指和立柱之间留有空隙。即便从某个角度看起来重叠，仿真里也没有产生接触。',
  ],
  touch: [
    '食指和中指碰到立柱',
    '立柱挡住了两根手指，右肩也未到达目标角度。手上发生的事，改变了整条手臂的状态。',
  ],
  release: [
    '手指离开，接触解除',
    '恢复最初的右肩目标，两根手指都离开了立柱。从接近到离开，手指收到的指令始终相同。',
  ],
}
async function inspectBody() {
  const response = await fetch('assets/body-contact.json')
  if (!response.ok) throw Error('missing body dataset')
  const rows = await response.json()
  const toggles = [...document.querySelectorAll('#bodySelect button')]
  const figure = $('#bodyFigure')
  const rad = (value) => value.toFixed(3).replace('-', '−') + ' rad'
  let latest = 0
  async function inspect(key) {
    const n = ++latest
    const row = rows.find((v) => v.key === key)
    const preview = new Image()
    preview.src = `assets/body-${key}.png`
    try {
      await preview.decode()
    } catch {
      if (n === latest) $('#interpretation').textContent = '画面加载失败，请重新选择状态。'
      return
    }
    if (n !== latest) return
    for (const button of toggles) button.setAttribute('aria-pressed', String(button.dataset.pose === key))
    const [label, caption] = phases[key]
    figure.src = preview.src
    figure.alt = '同一时刻的 G1 与 O6 · ' + label
    $('#bodyStatus').textContent = label
    $('#interpretation').textContent = caption
    $('#targetQ').textContent = rad(row.target)
    $('#actualQ').textContent = rad(row.actual)
    $('#pairsQ').textContent = row.contacts.length
    appear(figure)
    appear($('#bodyRead'))
  }
  for (const button of toggles) {
    button.addEventListener('click', () => inspect(button.dataset.pose))
    button.disabled = false
  }
  $('#bodySelect').dataset.ready = 'true'
}
function svg(tag, params, parent) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag)
  for (const [name, value] of Object.entries(params)) node.setAttribute(name, value)
  parent.append(node)
  return node
}

async function setupTrace() {
  const response = await fetch('assets/trace.json')
  if (!response.ok) throw Error('trace missing')
  const { samples, sampleHz, videoHz, columns } = await response.json()
  if (columns[2] !== 'P09' || samples.length !== 1660 || sampleHz !== 200 || videoHz !== 20)
    throw Error('incompatible trace')
  const last = samples.length - 1,
    span = samples.length / sampleHz
  const video = $('#footage'),
    play = $('#play'),
    slider = $('#seek'),
    clock = $('#clock')
  const cursor = $('#cursor'),
    chart = $('#chart'),
    text = $('#description')
  const jumps = [...document.querySelectorAll('#player [data-frame]')]
  const frameNote = {
    307: 'P09 经过峰值，达到 1303。此刻中指目标闭合约一半，接下来仍在收拢。',
    480: 'P09 已降到 1065，P08 升至 1637。屈伸目标继续升到 98.7%，圆罐使关节停在约 56.5%。',
    760: '圆罐离开桌面 64.8 mm。目标与反馈仍然分开，手指在接触中维持握持。',
    1500: '物体已回到桌面，手指松开。现在可以比较相同 ADC 读数在伸展和收拢时的不同含义。',
  }
  const normal = '拖动时间轴、点击曲线或按方向键逐帧查看。每个数据点对应一帧仿真记录。'
  const x = (i) => (i * 640) / last
  const series = ['prox', 'dist', 'guide', 'read'].map((id, j) => {
    const y = (i) => 186 - 176 * (j < 2 ? (samples[i][j + 1] - 900) / 800 : samples[i][j + 1])
    const path = samples
      .map((_, i) => `${i === 0 ? 'M' : 'L'}${x(i).toFixed(2)} ${y(i).toFixed(2)}`)
      .join('')
    svg('path', { class: id, d: path }, $('#curves'))
    const dot = svg('circle', { class: id, r: 4 }, $('#points'))
    return { dot, y, number: $('#' + ['prox', 'dist', 'aim', 'joint'][j]) }
  })
  let index = -1,
    playing = false,
    request = 0,
    base = 0,
    videoMissing = Boolean(video.error)
  function note(s) {
    if (text.textContent !== s) text.textContent = s
  }
  function draw(i) {
    const value = Math.min(last, Math.max(0, Math.round(i)))
    if (index === value) return
    index = value
    const frame = samples[index],
      sec = (index / sampleHz).toFixed(3)
    const pos = x(index)
    series.forEach(({ dot, y, number }, j) => {
      dot.setAttribute('cx', pos)
      dot.setAttribute('cy', y(index))
      number.textContent = j < 2 ? frame[j + 1] : `${(frame[j + 1] * 100).toFixed(1)}%`
    })
    cursor.setAttribute('x1', pos)
    cursor.setAttribute('x2', pos)
    $('#air').textContent = `离桌 ${frame[5].toFixed(1)} mm`
    clock.textContent = `${sec} s`
    slider.value = String(index)
    slider.style.setProperty('--pos', `${(100 * index) / last}%`)
    slider.setAttribute(
      'aria-valuetext',
      `${sec} 秒，P08 为 ${frame[1]}，P09 为 ${frame[2]}，目标闭合度 ${(frame[3] * 100).toFixed(1)}%`,
    )
    jumps.forEach((b) => b.setAttribute('aria-pressed', String(index === Number(b.dataset.frame))))
  }
  function setFrame(i) {
    draw(i)
    if (!videoMissing) video.currentTime = index / sampleHz
    note(
      videoMissing
        ? '浏览器无法解码此视频。可继续查看曲线，或下载桌面操作视频。'
        : frameNote[index] || normal,
    )
  }
  function transport(on) {
    playing = on
    play.setAttribute('aria-label', on ? '暂停' : '播放')
    play.querySelector('use').setAttribute('href', on ? '#stop' : '#start')
  }
  function pause() {
    cancelAnimationFrame(request)
    video.pause()
    transport(false)
  }
  function fallback() {
    videoMissing = true
    video.style.visibility = 'hidden'
    $('#player .badge').textContent = '仅曲线'
    note('浏览器无法解码此视频。可继续查看曲线，或下载桌面操作视频。')
    base = performance.now() - (1000 * index) / sampleHz
  }
  function tick() {
    if (!playing) return
    const t = videoMissing ? (performance.now() - base) / 1000 : video.currentTime
    draw(Math.floor(t * sampleHz + 1e-6))
    if (t >= span || (!videoMissing && video.ended)) {
      pause()
      draw(last)
      return
    }
    request = requestAnimationFrame(tick)
  }
  play.addEventListener('click', () => {
    if (playing) {
      pause()
      return
    }
    if (index >= last) setFrame(0)
    transport(true)
    base = performance.now() - (1000 * index) / sampleHz
    if (!videoMissing) {
      note(normal)
      video.play().catch((err) => {
        if (playing && err.name !== 'AbortError') fallback()
      })
    }
    tick()
  })
  slider.addEventListener('input', () => {
    const i = Number(slider.value)
    pause()
    setFrame(i)
  })
  function showReplay() {
    const film = $('.reel').getBoundingClientRect()
    const top = $('header').getBoundingClientRect().bottom
    const bottom = $('.jump').getBoundingClientRect().bottom
    if (bottom - film.top <= innerHeight - top - 8 && (film.top < top || bottom > innerHeight))
      $('.reel').scrollIntoView({ block: 'start' })
  }
  jumps.forEach((b) =>
    b.addEventListener('click', () => {
      pause()
      setFrame(Number(b.dataset.frame))
      showReplay()
      appear(text)
    }),
  )
  function scrub(e) {
    const rect = chart.getBoundingClientRect()
    setFrame(((e.clientX - rect.left) * last) / rect.width)
  }
  chart.addEventListener('pointerdown', (e) => {
    if (e.button !== 0) return
    pause()
    chart.setPointerCapture(e.pointerId)
    scrub(e)
  })
  chart.addEventListener('pointermove', (e) => {
    if (chart.hasPointerCapture(e.pointerId)) scrub(e)
  })
  video.addEventListener('error', fallback)
  video.addEventListener('ended', () => {
    if (playing) {
      pause()
      draw(last)
    }
  })
  document.addEventListener('visibilitychange', () => {
    if (document.hidden && playing) pause()
  })
  // Loading the small clip as a Blob also permits exact seeking on static hosts
  // that serve the full file in response to every byte-range request.
  try {
    const clip = await fetch(video.dataset.src)
    if (!clip.ok) throw Error('clip unavailable')
    const src = URL.createObjectURL(await clip.blob())
    video.addEventListener(
      'loadedmetadata',
      () => {
        if (!playing && index >= 0) video.currentTime = index / sampleHz
      },
      { once: true },
    )
    video.src = src
    window.addEventListener('pagehide', (event) => {
      if (!event.persisted) URL.revokeObjectURL(src)
    })
  } catch {
    videoMissing = true
  }
  slider.disabled = false
  play.disabled = false
  if (videoMissing) fallback()
  setFrame(760)
}
tour()
inspectBody().catch(() => {
  $('#interpretation').textContent = '当前显示触碰一帧。其他数据暂时无法载入，可查看原始数值。'
  for (const button of document.querySelectorAll('#bodySelect button')) button.disabled = true
})
setupTrace().catch(() => {
  $('#description').textContent = '未能加载同步数据。请从页面上方下载样本，或刷新后重试。'
  document.querySelectorAll('[data-frame]').forEach((b) => (b.disabled = true))
  $('#footage').src = $('#footage').dataset.src
  $('#footage').controls = true
  $('#footage').style.pointerEvents = 'auto'
})
