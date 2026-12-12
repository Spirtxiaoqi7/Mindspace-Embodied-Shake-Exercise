// The server owns every threshold and terminal state. This view never writes
// endpoints, starts a new attempt on refresh, or infers success from a timer.
import {
  $,
  $$,
  req,
  dispatch,
  emit,
  escape,
  frame,
  html,
  icon,
  on,
  portName,
  setPort,
  store,
  txt,
  range,
  sendLatest,
  meter,
} from './core.js'
import { health } from './device-bridge.js'

let visible = false,
  spread = false,
  screen = '',
  lastEpoch = null
const hset = (op, params = {}) => req('command', { op: 'hardware', data: { op, ...params } })
const act = (phase, params = {}) =>
  hset('calibrate', { phase, id: store.state.hardware.calibration?.id, ...params })
const lateral = (p) => [0, 3, 6, 9].includes(frame().input.mapping.indexOf(p))
const selected = (h, side) => h.selected.filter((p) => lateral(p) === side)
const valid = (h, side) => selected(h, side).filter((p) => h.available.includes(p))
const adc = (v) => (v == null ? '—' : Math.round(v))
const sideName = (side) => (side ? '横摆' : '屈伸')
const label = (p) => store.cfg.roles[frame().input.mapping.indexOf(p)]
const trial = (h) => h.mode === 'demo'
const action = (op, title, style = '', attrs = '') =>
  `<button data-do="${op}" class="${style}" ${attrs}>${title}</button>`

function show(side) {
  if (store.replay) emit('endReplay')
  visible = true
  $('#toast').hidden = true
  screen = ''
  const h = store.state.hardware
  spread =
    h.sweep?.spread ??
    side ??
    h.calibration?.spread ??
    (!valid(h, false).length && !!valid(h, true).length)
  emit('navigate', 'lab')
  emit('view', 'wearer')
  $('#tunePane').hidden = false
  $('#inspector').hidden = true
  document.body.classList.add('tuning')
  const ports = selected(h, spread)
  setPort(ports.at(-1) ?? store.port)
  render(store.state)
}
function hide() {
  visible = false
  $('#tunePane').replaceChildren()
  screen = ''
  $('#tunePane').hidden = true
  $('#inspector').hidden = false
  document.body.classList.remove('tuning')
}
function picker(h) {
  return [false, true]
    .map((side) => {
      const ps = selected(h, side),
        n = valid(h, side).length
      const saved = ps.filter((p) => h.channels[p - 1].calibrated).length
      return action(
        'calGroup',
        `${sideName(side)} <small>${saved}/${ps.length}</small>`,
        '',
        `data-group="${+side}" aria-pressed="${spread === side}" ${n || ps.length ? '' : 'disabled'}`,
      )
    })
    .join('')
}
function head(h, g, active) {
  return `<div class="tuneHead"><div class="between"><div><div class="kicker">HALL  /  ${trial(h) ? 'TEST' : 'LIVE'}</div><h2>手套标定</h2></div>
    ${active ? action('calAbort', '取消本轮', 'plain') : action('calClose', '返回手控 ' + icon('next', 14), 'plain')}</div>
    <div class="between"><span id="tuneSource" class="chip"></span><span id="tuneRate" class="mono small"></span></div>
    <div class="segment limb" id="calGroups" ${active ? 'hidden' : ''}>${picker(h)}</div>
    ${active ? `<p class="small">${sideName(g.spread)}　·　${g.method === 'auto' ? '自动采集' : '手动取点'}　·　${g.ports.map(portName).join(' ')}</p>` : ''}
    </div>`
}
function instructions(h, g, active) {
  const [first, last] = spread ? ['一侧', '另一侧'] : ['张开', '握紧']
  if (active) {
    const auto = g.method === 'auto'
    const hint = auto
      ? (trial(h) ? '试验设备自动模拟动作。' : '等起点亮起后连续移动，到达终点再停住。') +
        '稳定 0.8 秒后自动检查，也可以提前确认。'
      : (trial(h) ? '拖动下方试验信号源，待稳定后逐个记点。' : '动作稳定后再记点。') +
        '若信号先升后降或先降后升，在转折处记中点。'
    return `<div class="tuneInfo" data-stage="${g.stage}">
    <div class="between"><div class="calSteps"><span>起点</span><span>移动</span><span>终点</span></div><b class="mono" id="calRemain"></b></div>
    <h3 id="calMessage" role="status"></h3><div class="calBar"><i id="calProgress"></i></div>
    <div class="between small"><span id="calStable"></span><span id="calCount"></span></div>
    <p>${hint}</p>
    ${!auto && trial(h) ? `<label class="trialPose"><span>${first}</span>${range('试验信号源', 'testPose', h.testPose, 0, 1, 0.005, 'id="testPose"')}<span>${last}</span></label>` : ''}
    <div class="calActions">${
      auto
        ? action('confirmEnd', '确认终点', 'dark', 'disabled')
        : action('calPoint', '记' + first, 'dark', 'data-point="start" disabled') +
          action('calPoint', '记中点', '', 'data-point="middle" disabled') +
          action('calPoint', '记' + last, 'dark', 'data-point="end" disabled')
    }</div>
    <div class="small" id="calNote"></div></div>`
  }
  if (g?.stage === 'partial')
    return `<div class="tuneInfo" data-stage="partial">
    <h3>${escape(g.message)}</h3><p>${escape(g.note)}</p><div class="calActions">
    ${action('calApply', '只保存 ' + g.passed.map(portName).join('、'), 'dark')}
    ${action('calAbort', '放弃本轮')}</div></div>`
  const success = g?.stage === 'saved'
  const msg = g?.message || (spread ? '从一侧移到另一侧' : '从张开到握紧')
  const description =
    g?.note ||
    (trial(h)
      ? '自动模式会生成一次完整动作。手动模式可拖动试验信号源。'
      : '自动采集先锁定起点，再等你连续移动到终点。想自己决定姿势时，选手动取点。')
  return `<div class="tuneInfo" data-stage="${g?.stage || 'prepare'}">
    <h3 id="calMessage" role="status">${escape(msg)}</h3><p>${escape(description)}</p>
    <div class="calActions" id="calMethods">${action('autoCal', success ? '重新自动标定' : '自动采集', success ? '' : 'dark') + action('manualCal', '手动取点')}</div>
    </div>`
}
function reading(p) {
  return `<button type="button" class="calChannel" data-do="calPort" data-port="${p}">
    <span class="between"><b><span class="mono">${portName(p)}</span>　${escape(label(p))}</b><strong class="mono"></strong></span>
    <span class="calBar"><i></i></span><span class="between small"><span class="measure"></span><b class="quality"></b></span>
    <span class="calPoints small"></span><span class="calReason small"></span></button>`
}
function layout(h, g, ps, active) {
  const panel = $('#tunePane')
  panel.innerHTML =
    head(h, g, active) +
    instructions(h, g, active) +
    `<div class="calOutputs"><div class="between"><h3>${active ? '采样检验' : '实时信号'}</h3><span class="small" id="signalSummary"></span></div>
       <div class="calChannels">${ps.map(reading).join('')}</div>
       <div id="calLegend" class="small"></div></div>
     <div class="calFoot" ${active ? 'hidden' : ''}><b id="calLive"></b><p class="small" id="calHint"></p>
        <div class="calActions">${action('followNow', '实时跟随', 'dark') + action('nextGroup', '标定' + sideName(!spread)) + action('calDevices', '管理设备', 'plain')}</div></div>`
  panel.scrollTop = 0
}
function updateCapture(h, g) {
  const start = g.stage === 'start'
  const title =
    g.method === 'manual' && !start
      ? spread
        ? '移到另一侧，稳定后记终点'
        : '握紧并稳定后，点「记握紧」'
      : g.message
  txt('#calMessage', title)
  txt('#calRemain', Math.max(0, Math.ceil(g.timeout - g.elapsed)) + ' s')
  txt('#calCount', g.n + ' 帧')
  txt('#calNote', g.note)
  const hold = Math.min(g.goalMs, g.holdMs)
  const waiting = !start && !g.finishable
  $('#calProgress').style.width = (waiting ? 0 : (100 * hold) / g.goalMs) + '%'
  txt(
    '#calStable',
    waiting
      ? g.ready
        ? '保持稳定，继续移动至终点'
        : '移动中，等待停稳'
      : `稳定 ${hold} / ${g.goalMs} ms`,
  )
  const progress = start ? 0 : g.finishable ? 2 : 1
  $$('.calSteps span').forEach((el, i) => el.classList.toggle('done', i <= progress))
  if (g.method === 'auto') $('[data-do=confirmEnd]').disabled = !g.finishable
  else {
    if ($('#testPose')) meter($('#testPose'), h.testPose)
    for (const el of $$('[data-do=calPoint]')) {
      const p = el.dataset.point
      el.hidden = p === 'start' ? !start : start
      el.disabled =
        !g.ready ||
        (p === 'end' && !g.finishable) ||
        (p === 'middle' && !g.rows.some((r) => Math.abs(r.adc - r.start) >= 10))
      if (p === 'middle') txt(el, g.hasMid ? '重记中点' : '记中点')
    }
  }
}
function output(node, s, g, active) {
  const p = Number(node.dataset.port)
  const h = s.hardware,
    c = h.channels[p - 1],
    r = g?.rows.find((r) => r.port === p),
    f = s.frame
  const role = f.input.mapping.indexOf(p)
  const online = !s.paused && h.active.includes(p) && f.input.active.includes(p) && !s.leases.hand
  const pct = Math.round(f.roles[role] * 100)
  node.setAttribute('aria-pressed', p === store.port)
  node.classList.toggle('good', active ? !!r?.stable : online)
  txt($('strong', node), adc(c.adc) + ' ADC')
  let info = c.range ? `曲线 ${c.range.join(' – ')}` : '未保存曲线'
  let status = online
    ? '跟随 ' + pct + '%'
    : h.active.includes(p)
      ? '输入就绪'
      : health[c.status] || '模拟'
  let ratio = online ? pct : 0
  if (r && active) {
    if (r.start == null) {
      info = `波动 ${r.jitter ?? '—'} / ≤ ${r.limit} ADC`
      ratio = 100 * Math.min(1, g.holdMs / g.goalMs)
    } else {
      info = `变化 ${r.span} / 需 ${r.needed} ADC`
      ratio = Math.min(100, (100 * r.span) / r.needed)
    }
    status = r.stable ? '已稳定' : '等待稳定'
  }
  $('i', node).style.width = Math.max(0, ratio) + '%'
  txt($('.quality', node), status)
  txt($('.measure', node), info)
  txt(
    $('.calPoints', node),
    r?.start != null
      ? `起 ${adc(r.start)}　${r.mid == null ? '' : '中 ' + adc(r.mid) + '　'}终 ${adc(r.end)}${r.folded ? '　过峰' : ''}${!active ? '　变化 ' + r.span + '/' + r.needed : ''}`
      : '',
  )
  txt($('.calReason', node), r?.reason || '')
}
function render(s) {
  if (!visible || store.tab !== 'lab' || store.replay) return
  const h = s.hardware,
    active = !!h.sweep
  const g = h.calibration?.spread === spread ? h.calibration : null
  if (active && !g) {
    spread = h.sweep.spread
    return
  }
  const ps = selected(h, spread),
    eligible = valid(h, spread)
  const key = [
    spread,
    g?.id,
    active ? 'collect' : g?.stage,
    h.epoch,
    h.selected.join(','),
    s.frame.input.mapping.join(','),
  ].join('|')
  if (screen !== key) {
    layout(h, g, ps, active)
    screen = key
  }
  txt('#tuneSource', trial(h) ? '试验信号' : h.connected ? 'USB · ' + h.device : '设备已断开')
  txt('#tuneRate', Math.round(h.hz) + ' Hz　' + h.available.length + ' 路有信号')
  txt('#signalSummary', active ? '选择通道查看原始波形' : '选中 ' + ps.length + ' 路')
  $$('.calChannel').forEach((node) => output(node, s, g, active))
  if (active) {
    updateCapture(h, g)
  } else {
    html('#calGroups', picker(h))
    for (const el of $$('#calMethods button')) el.disabled = !eligible.length || !!s.recording
    const live = h.active.filter((p) => s.frame.input.active.includes(p))
    const running = !s.paused && !s.leases.hand && live.length
    const remaining = valid(h, !spread).filter((p) => !h.active.includes(p))
    txt(
      '#calLive',
      running
        ? `${trial(h) ? '试验' : '霍尔'}跟随 ${live.length} 路　·　模拟 ${16 - live.length} 路`
        : !h.connected
          ? '等待设备连接'
          : s.paused
            ? '仿真待机'
            : s.leases.hand
              ? '模型正在控制手部'
              : '当前由模拟信号驱动',
    )
    txt(
      '#calHint',
      running
        ? `${live.map(portName).join('、')} 正在驱动。横摆显示在佩戴手，屈伸同步到 O6。`
        : !h.connected
          ? '信号恢复后可重新选择端口。'
          : h.selected.length
            ? '标定通过后自动开始跟随。缺失或超出曲线的通道继续模拟。'
            : '请在感知设备中选择通道。',
    )
    $('[data-do=followNow]').hidden = !!running || !h.active.length
    $('[data-do=nextGroup]').hidden = !remaining.length || g?.stage === 'partial'
  }
  txt(
    '#calLegend',
    active
      ? '变化量取本轮最高与最低读数之差。终点须稳定且达到下限。'
      : g?.stage === 'failed'
        ? '检查各通道的变化量与失败原因，再选择重试方式。'
        : '读数来自设备。选择通道可在下方查看波形。',
  )
}
export function initCalibration() {
  on('live', (s) => {
    if (lastEpoch !== s.hardware.epoch) {
      lastEpoch = s.hardware.epoch
      screen = ''
    }
    if (s.hardware.sweep && !visible && store.tab === 'lab' && !store.replay)
      show(s.hardware.sweep.spread)
    render(s)
  })
  on('tune', show)
  on('tab', (tab) => {
    if (tab !== 'lab' && visible) hide()
  })
  on('playback', (playing) => {
    if (playing && visible) hide()
  })
  on('restart', hide)
  const start = (method) => act('start', { method, spread })
  dispatch('click', 'data-do', {
    tune: () => show(),
    calGroup: (el) => show(!!+el.dataset.group),
    nextGroup: () => show(!spread),
    autoCal: () => start('auto'),
    manualCal: () => start('manual'),
    calPoint: (el) => act('point', { point: el.dataset.point }),
    confirmEnd: () => act('finish'),
    calApply: () => act('apply'),
    calAbort: () => act('cancel'),
    calClose: hide,
    calDevices: () => emit('navigate', 'devices'),
    calPort: (el) => setPort(+el.dataset.port),
    followNow: () => hset('follow'),
  })
  dispatch('input', 'data-input', {
    testPose: (el) => {
      const value = +el.value
      return sendLatest('testPose', () => hset('testPose', { value }))
    },
  })
}
