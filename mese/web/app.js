import {
  $,
  $$,
  store,
  config,
  frame,
  txt,
  html,
  dispatch,
  on,
  emit,
  command,
  connect,
  report,
  icon,
  notify,
  num,
  dialog,
  dismiss,
  escape,
} from './core.js'
import { fillIcons } from './icons.js'
import { initLab, expand } from './lab.js'
import { initDevices } from './devices.js'
import { initControls } from './controls.js'
import { initArchive } from './archive.js'

const pages = ['lab', 'devices', 'controls', 'data']
function navigate(tab) {
  if (!store.cfg || !pages.includes(tab)) return
  if (store.replay && tab !== 'lab') emit('endReplay')
  if (document.body.classList.contains('expanded')) expand(false)
  store.tab = tab
  for (const name of pages) $('#' + name).hidden = name !== tab
  for (const b of $$('nav button'))
    b.setAttribute('aria-current', tab === b.dataset.tab ? 'page' : 'false')
  emit('tab', tab)
}
function help() {
  dialog(
    '实验台使用指南',
    `<div class="guide">
    <h3>01　观察接触</h3>
    <p>在全身视图点击关节，拖动右侧目标角度。点「指尖触柱」查看真实接触对，再点「恢复初始位」。骨盆固定，足底与地面接触单列。</p>
    <h3>02　测试抓放</h3>
    <p>切到 O6 右手，选择物体和动作。橙色点表示握持接触，蓝色点表示桌面支撑。可叠加碰撞体检查几何。台架和全身共用六轴输入，各自计算接触。</p>
    <h3>03　理解霍尔信号</h3>
    <p>中指对应 P07 横摆、P08 近端、P09 指托。选越峰停顿，对比橙色原始电压读数与绿色姿态。佩戴手的三节角度由近端与指托共同估计。</p>
    <h3>04　采集或发送模型动作</h3>
    <p>在感知设备中启用试验信号或接入已定义的手套。科研版动作仅进入仿真。数据采集会保留时间戳、设备原始整帧和每路实际来源。</p>
    <div class="keys"><kbd>Space</kbd>暂停 / 恢复 <kbd>F</kbd>重置视角 <kbd>Esc</kbd>退出专注或回放</div></div>`,
    '<button data-do="dismiss" class="dark">知道了</button>',
    true,
  )
}
function about() {
  dialog(
    'Mindspace - Embodied Shake Exercise',
    `<div class="about">
   <img alt="MESE · Mindspace 科研版概念插画" src="/ui/cover.png">
   <div class="between"><b>MESE Research</b><span class="chip">v${store.cfg.version}</span></div>
   <p>把语言模型带入可以观察、作用和测量的环境。科研版探索感知、动作与物理反馈之间的关系，支持本地仿真、传感器混合输入和同步记录。应用版尚在规划。</p>
   <p class="mono small selectable">github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise</p></div>`,
    '<button data-do="dismiss">返回</button>',
    true,
  )
}
function diagnose() {
  const s = store.state,
    c = store.cfg,
    graphics = store.stage?.info() || {}
  const rows = [
    ['桌面服务', location.origin],
    ['仿真内核', 'MuJoCo ' + c.mujoco],
    ['控制频率', num(s.hz) + ' / ' + c.hz + ' Hz'],
    ['图形渲染', graphics.backend || '装载中'],
    ['渲染帧数', graphics.frames || 0],
    ['时钟重同步', s.late + ' 次'],
    ['运行编号', s.frame.run],
    ['最后一帧', s.frame.seq],
    ['手套来源', s.hardware.mode],
    ['采集', s.recording?.id || '未开始'],
  ]
  dialog(
    '运行信息',
    `<div class="diagnose selectable">${rows.map(([k, v]) => `<div class="between"><span>${k}</span><b class="mono">${escape(v)}</b></div>`).join('')}</div>`,
    '<button class="dark" data-do="dismiss">关闭</button>',
  )
}
function pause() {
  if (store.replay) {
    emit('playPause')
    return
  }
  return command('pause', { value: !store.state.paused })
}
function sync(s) {
  const f = frame(),
    r = s.recording,
    replay = store.replay
  const paused = replay ? !replay.playing : s.paused
  txt('#engine', 'MuJoCo ' + config().mujoco)
  txt('#rate', replay ? '记录回放' : s.paused ? '已暂停' : Math.round(s.hz) + ' Hz')
  txt('#version', 'v' + store.cfg.version)
  txt('#frameId', 'FRAME  ' + String(f.seq).padStart(6, '0'))
  txt(
    '#authority',
    replay
      ? '记录帧'
      : Object.keys(s.leases).length
        ? [...new Set(Object.values(s.leases).map((o) => o.owner.split('/')[0].toUpperCase()))].join(
            ' + ',
          ) + ' 控制'
        : '本地控制',
  )
  const n = f.input.active.length
  const kind = f.input.mode === 'demo' ? '试验' : '霍尔'
  txt('#sensorStatus', n ? kind + ' ' + n + '  ·  模拟 ' + (16 - n) : '模拟 16 路')
  $('#deviceDot').hidden = !s.hardware.connected
  txt('#linkText', s.paused ? '已暂停' : '仿真在线')
  const capture = $('#capture')
  capture.classList.toggle('recording', Boolean(r))
  capture.disabled = Boolean(replay || r?.finalizing)
  html(
    capture,
    r
      ? icon('stop', 15) + (r.finalizing ? '写入中' : num(r.n / 200, 1) + ' s · 停止')
      : icon('record') + '开始采集',
  )
  const play = $('#pause')
  html(play, icon(paused ? 'play' : 'pause'))
  play.setAttribute('aria-label', paused ? '恢复' : '暂停')
  $('[data-do=advance]').disabled = !paused || Boolean(replay)
  $('[data-do=restart]').disabled = Boolean(replay || r)
  if (s.error) {
    $('#blocker').hidden = false
    txt('#blocker', s.error)
  } else $('#blocker').hidden = true
}
function boot() {
  fillIcons()
  initLab()
  initDevices()
  initControls()
  initArchive()
  dispatch('click', 'data-tab', Object.fromEntries(pages.map((page) => [page, () => navigate(page)])))
  dispatch('click', 'data-do', { dismiss, about, help, diagnostics: diagnose, pause })
  on('navigate', navigate)
  on('live', sync)
  on('connection', (ok) => {
    $('#link').classList.toggle('online', ok)
    if (!ok) {
      txt('#linkText', '重连中')
      notify('本机服务已断开，正在重连', true)
    }
  })
  on('restart', () => {
    notify('服务已重启')
    emit('endReplay')
    navigate('lab')
  })
  window.addEventListener('keydown', (e) => {
    if (
      e.altKey ||
      e.ctrlKey ||
      e.metaKey ||
      e.repeat ||
      $('#modal').open ||
      store.tab !== 'lab' ||
      !store.state
    )
      return
    if (e.key === 'Escape') {
      if (document.body.classList.contains('expanded')) expand(false)
      else if (store.replay) emit('endReplay')
      return
    }
    if (e.target.matches('input,select,textarea,button,a,[contenteditable=true]')) return
    if (e.code === 'Space') {
      e.preventDefault()
      Promise.resolve(pause()).catch(report)
    }
    if (e.code === 'KeyF') store.stage?.reset()
  })
  $('#modal').addEventListener('click', (e) => {
    if (e.target !== $('#modal')) return
    const rect = e.target.getBoundingClientRect()
    if (
      e.clientX < rect.left ||
      e.clientX > rect.right ||
      e.clientY < rect.top ||
      e.clientY > rect.bottom
    )
      dismiss()
  })
  document.addEventListener('pointerup', (e) => {
    const button = e.target.closest('button')
    if (button && e.pointerType === 'mouse') requestAnimationFrame(() => button.blur())
  })
  connect()
}
boot()
