import {
  store,
  $,
  $$,
  icon,
  tool,
  command,
  frame,
  config,
  dispatch,
  on,
  emit,
  html,
  txt,
  range,
  meter,
  degrees,
  radians,
  options,
  num,
  sendLatest,
  setPort,
  portName,
  notify,
  report,
  escape,
} from './core.js'
import { makeStage } from './views/stage.js'
import { initPlot } from './plot.js'

export const axisNames = ['拇指屈伸', '拇指对掌', '食指', '中指', '无名指', '小指']
export const fingers = ['拇指', '食指', '中指', '无名指', '小指', '手掌']
export const objects = { can: '圆罐', box: '方盒', ball: '球体' }
export const experiments = {
  grasp: '抓取与放回',
  turn: '半握返回',
  pause: '越峰停顿',
  fast: '快速开合',
  manual: '手动调节',
}
const views = {
  body: ['01   /   WHOLE BODY', 'G1  ·  O6', '固定骨盆  /  29 个关节 + 6 个驱动'],
  hand: ['02   /   MANIPULATION', 'O6 右手', '独立升降台  /  自由物体'],
  wearer: ['03   /   WEARER', '佩戴手', '16 路霍尔  /  21 个估计关键点'],
}
let demoChoice = 'grasp'
let showFixture = false,
  showContactList = false

function chooseScene(view) {
  store.view = view
  for (const el of $$('button[data-view]')) el.setAttribute('aria-pressed', el.dataset.view === view)
  const [k, t, d] = views[view]
  txt('#stageKicker', k)
  txt('#sceneTitle', t)
  txt('#sceneCaption', d)
  const toggles = {
    body: `<button data-do="axes" aria-pressed="${store.showAxes}">${icon('axis', 15)}关节轴</button>`,
    hand: `<button data-do="contacts" aria-pressed="${store.showContacts}">${icon('target', 15)}接触点</button>
       <button data-do="hulls" aria-pressed="${store.showHulls}">${icon('box', 15)}碰撞体</button>`,
    wearer: `<button data-do="showPorts" aria-pressed="${store.showPorts}">${icon('signal', 15)}通道示意</button>`,
  }
  html('#stageToggles', toggles[view])
  renderInspector()
  update(frame())
  emit('scene', view)
}

function jointRows() {
  const cfg = config().body
  const parts = cfg.joints.map((j, i) => ({ ...j, i })).filter((j) => j.group === store.group)
  return parts
    .map((j) => {
      const v = frame().body.target[j.i]
      return `<div class="joint" data-joint="${j.name}" data-idx="${j.i}">
       <div class="between"><button class="plain" data-do="locate" title="定位关节轴">${j.label}</button>
       <span class="mono actual" title="反馈值"></span></div>
       <div class="row">${range(j.label, 'joint', degrees(v), degrees(j.min), degrees(j.max), 'any')}
       <label class="angle"><input type="number" aria-label="${j.label}角度" step="any"
        data-change="angle" value="${num(degrees(v))}"><span>°</span></label></div></div>`
    })
    .join('')
}

function bodyPanel() {
  const spec = config().body
  const f = frame().body.fixture
  const order = ['right_arm', 'left_arm', 'waist', 'right_leg', 'left_leg']
  const groups = order.map((id) => spec.groups.find((g) => g.id === id))
  const fixtureSliders = Object.entries(spec.fixture.range)
    .map(([k, [min, max]]) => {
      const label = { x: '前后 X', y: '左右 Y', height: '柱高' }[k]
      return `<label class="slim"><span>${label}</span>${range(label, 'post', f[k], min, max, 0.005, `data-key="${k}"`)}
      <output>${num(f[k] * 1000, 0)}</output></label>`
    })
    .join('')
  return `<div class="sideHead"><div class="between"><h2>关节控制</h2>
      <button class="plain" data-do="home">${icon('reset', 15)}恢复站姿</button></div>
    <div class="segment limb">${groups
      .map(
        (g) => `<button data-do="group" data-group="${g.id}"
      aria-pressed="${store.group === g.id}">${g.label}</button>`,
      )
      .join('')}</div>
    <div class="between small"><span>目标角度</span><span class="feedbackKey">实时反馈</span></div></div>
    <div class="jointList">${jointRows()}</div>
    <div class="subblock"><div class="between"><h3>碰撞测试柱</h3>
      <label class="switch"><span class="small" id="postState"></span>
      <input type="checkbox" aria-label="碰撞测试柱" data-change="post" id="post" ${f.enabled ? 'checked' : ''}></label></div>
      <div class="row actions"><button data-do="testPost">${icon('target', 15)}指尖触柱</button>
      <button data-do="clearPost">恢复初始位</button><button class="plain" data-do="postParams">${icon('adjust', 15)}尺寸</button></div>
      <div id="postParams" ${showFixture ? '' : 'hidden'}><p class="small">位置和高度 · mm</p>${fixtureSliders}</div>
      <p class="small">触柱试验会打开右手并设置右肩目标角度。</p>
    </div>`
}

function handPanel() {
  const f = frame(),
    cfg = config(),
    s = cfg.settings,
    wearer = store.view === 'wearer'
  const manual = axisNames
    .map(
      (name, i) =>
        `<label class="slim"><span>${name}</span>${range(name, 'dial', f.dials[i], 0, 1, 0.005, `data-key="${i}"`)}<output></output></label>`,
    )
    .join('')
  const lateral = fingers
    .slice(1, 5)
    .reverse()
    .map(
      (name, i) =>
        `<label class="slim"><span>${name}横摆</span>${range(name + '横摆', 'splay', f.lateral[i], 0, 1, 0.005, `data-key="${i}"`)}<output></output></label>`,
    )
    .join('')
  return `<div class="sideHead"><div class="between"><h2>${wearer ? '手套姿态' : '抓握实验'}</h2><button class="plain" data-do="defaultHand">${icon('reset', 15)}还原手套</button></div>
   ${
     wearer
       ? ''
       : `<div class="segment limb objects">${Object.entries(objects)
           .map(
             ([k, label]) =>
               `<button data-do="object" data-item="${k}" aria-pressed="${k === f.world.item}">${label}</button>`,
           )
           .join('')}</div>`
   }
   <div id="liveModes"><button data-do="tune" class="jump">${icon('signal', 15)}<span id="liveSummary"></span>${icon('next', 15)}</button></div>
   <div class="runDemo"><select aria-label="演示动作" id="mode" data-change="mode">${options(
     Object.entries(experiments).filter(([id]) => id !== 'manual'),
     demoChoice,
   )}</select>
    <button class="dark" data-do="demoPlay" id="demoPlay">播放一次</button></div>
   ${wearer ? '' : `<label class="field"><span>台架条件</span><select id="condition" data-change="condition">${options(Object.entries(cfg.conditions), f.world.condition || 'nominal')}</select></label>`}
   <div class="two"><label class="field"><span>采样率</span><select data-change="hz" id="simHz">${options(
     [200, 100, 55, 25, 10].map((v) => [v, v + ' Hz']),
     s.hz,
   )}</select></label>
    <label class="field"><span>速度</span><select data-change="speed" id="simSpeed">${options(
      [0.25, 0.5, 1, 1.5, 2].map((v) => [v, v + ' ×']),
      s.speed,
    )}</select></label></div>
  </div>
  <div class="subblock manual">
   <div class="between"><h3>手动输入</h3><div class="row">
      <button data-do="openHand" class="plain">张开</button>
      <button data-do="closeHand" class="plain">握紧</button></div></div>
   <label class="slim master"><span>整体屈伸</span>${range('整体屈伸', 'dial', 0, 0, 1, 0.005, 'data-key="all"')}<output></output></label>
   ${manual}
   ${wearer ? lateral : `<label class="slim lift"><span>升降台</span>${range('升降台', 'dial', 0, 0, 1, 0.005, 'data-key="lift"')}<output></output></label>`}
   <p class="small">拖动滑杆切换到手动。启用的霍尔通道保留设备输入。</p>
   <button class="jump" data-do="goSignals">${icon('signal')}调节 16 路信号<span class="grow"></span>${icon('next', 15)}</button>
  </div>`
}
function renderInspector() {
  if (!frame()) return
  const side = $('#inspector')
  const scrolling = side.scrollTop
  const view = store.view
  const markup = view === 'body' ? bodyPanel() : handPanel()
  side.innerHTML = `<fieldset>${markup}</fieldset>
    <div id="collisionStats" class="subblock"></div>`
  side.scrollTop = scrolling
  guardPanel()
}
function guardPanel() {
  const recording = store.state.recording
  const replay = !!store.replay
  const locked = replay || !!recording?.single
  for (const node of $$(
    '#inspector fieldset input, #inspector fieldset select, #inspector fieldset button',
  )) {
    if (['group', 'locate', 'postParams'].includes(node.dataset.do)) continue
    const reset = node.matches(
      '#condition, #mode, #demoPlay, [data-do=tune], [data-do=object], [data-do=defaultHand], [data-do=testPost], [data-do=clearPost]',
    )
    const sim = node.matches(
      '[data-input=dial], [data-input=splay], #simHz, #simSpeed, [data-do=openHand], [data-do=closeHand]',
    )
    node.disabled = replay || (reset && !!recording) || (sim && locked)
  }
}
function selectGroup(id, joint) {
  store.group = id
  store.joint = joint || config().body.joints.find((j) => j.group === id).name
  for (const b of $$('#inspector [data-group]')) b.setAttribute('aria-pressed', b.dataset.group === id)
  const list = $('.jointList')
  if (list) {
    list.innerHTML = jointRows()
    guardPanel()
    list.scrollIntoView({ block: 'nearest' })
    update(frame())
  }
}
function setAxis(state) {
  store.showAxes = state
  $('[data-do=axes]')?.setAttribute('aria-pressed', state)
}
function updateJoints(b) {
  for (const container of $$('.joint')) {
    const i = +container.dataset.idx,
      target = degrees(b.target[i]),
      actual = degrees(b.q[i])
    container.classList.toggle('chosen', store.showAxes && container.dataset.joint === store.joint)
    const slider = $('[type=range]', container)
    meter(slider, target)
    const field = $('[type=number]', container)
    if (document.activeElement !== field && Date.now() > (field.hold || 0)) field.value = num(target)
    txt($('.actual', container), num(actual) + '°')
  }
  $('#post').checked = b.fixture.enabled
  txt('#postState', b.fixture.enabled ? '已启用' : '已关闭')
  for (const s of $$('[data-input=post]')) {
    meter(s, b.fixture[s.dataset.key])
    txt(s.nextElementSibling, num(s.value * 1000, 0))
  }
}
function updateHand(f) {
  const cfg = config()
  const h = store.state.hardware
  $('#liveModes').hidden = !h.selected.length || !!store.replay
  txt(
    '#liveSummary',
    h.sweep
      ? '标定进行中'
      : store.state.paused
        ? '标定与实时跟随'
        : h.active.length
          ? '跟随 ' + h.active.length + ' 路 · 查看标定'
          : '等待标定 · 打开向导',
  )
  const demo = f.mode !== 'manual'
  txt('#demoPlay', demo ? '停止演示' : '播放一次')
  $('#mode').disabled = demo || !!store.replay || !!store.state.recording
  for (const el of $$('[data-input=dial],[data-input=splay]')) {
    const k = el.dataset.key
    const side = el.dataset.input === 'splay'
    const linked = side
      ? f.input.sources[f.input.mapping[Number(k) * 3] - 1] !== 'sim'
      : !isNaN(k) && f.input.axisSources[k] !== 'sim'
    const live = linked || (!side && k !== 'all' && !!store.state.leases[k === 'lift' ? 'lift' : 'hand'])
    el.disabled = !!(store.replay || store.state.recording?.single || live)
    el.parentElement.classList.toggle('physical', !!linked)
    el.title = linked ? '此轴由设备驱动，可在感知设备中切换回模拟' : ''
    const v =
      k === 'all'
        ? f.target.reduce((n, x, i) => n + (i === 1 ? 0 : x), 0) / 5
        : k === 'lift'
          ? f.lift
          : side
            ? linked
              ? f.roles[+k * 3]
              : f.lateral[k]
            : live
              ? f.target[k]
              : f.dials[k]
    meter(el, v)
    txt(
      el.nextElementSibling,
      k === 'lift' ? num(cfg.stroke * el.value * 1000, 0) + ' mm' : num(el.value * 100, 0) + '%',
    )
  }
  if (demo && $('#mode').value !== f.mode) $('#mode').value = f.mode
  const sets = { simHz: cfg.settings.hz, simSpeed: cfg.settings.speed }
  if ($('#condition')) sets.condition = f.world.condition || 'nominal'
  for (const [id, value] of Object.entries(sets)) {
    const el = $('#' + id)
    if (document.activeElement !== el && el.value !== String(value)) el.value = value
  }
  for (const el of $$('[data-item]')) el.setAttribute('aria-pressed', el.dataset.item === f.world.item)
}
const niceLink = (name) => name.replace(/^rh_/, '').replace(/_link$/, '')
const facts = (rows) => rows.map(([k, v]) => `<div><span>${k}</span><b>${escape(v)}</b></div>`).join('')
function update(f) {
  if (!f || store.tab !== 'lab' || !$('#collisionStats')) return
  const b = f.body,
    w = f.world,
    body = store.view === 'body',
    hand = store.view === 'hand'
  if (body) updateJoints(b)
  else updateHand(f)
  const pairs = b.contacts.filter((c) => c.a !== 'floor' && c.b !== 'floor')
  const post = pairs.filter((c) => [c.a, c.b].includes('fixture'))
  const status = w.lost
    ? '脱手'
    : w.placed
      ? w.item === 'ball'
        ? '放回完成'
        : w.uprightPlaced
          ? '直立放回'
          : '倾斜放回'
      : w.onTable && w.lifted
        ? '放回中'
        : w.lifted
          ? '已抬起'
          : w.opposed
            ? '对向接触'
            : w.contact.length
              ? '接触中'
              : '待接触'
  const src = f.input.active.length
  const role = f.input.mapping.indexOf(store.port)
  const name = config().roles[role] || ''
  const raw =
    !store.replay &&
    document.body.classList.contains('tuning') &&
    (store.state.hardware.sweep ||
      store.state.paused ||
      !store.state.hardware.active.includes(store.port))
  const c = store.state.hardware.channels[store.port - 1]
  const lines = body
    ? [
        ['非地面接触', pairs.length + ' 对'],
        ['右手输入', src ? src + ' / 16 路' : '模拟'],
        ['仿真时间', num(b.time, 2) + ' s'],
      ]
    : hand
      ? [
          ['抓握状态', status],
          ['物体离台', num(w.height, 1) + ' mm'],
          ['握持法向力之和', num(w.gripForceN, 1) + ' N'],
        ]
      : [
          [portName(store.port), name],
          raw ? ['设备读数', (c.adc ?? '—') + ' ADC'] : ['控制输入', f.adc[store.port - 1] + ' ADC'],
          raw
            ? [
                '当前画面',
                store.state.paused ? '姿态冻结' : c.source === 'sim' ? '模拟输入' : '沿用原标定',
              ]
            : ['估计行程', num(f.roles[role] * 100, 1) + ' %'],
        ]
  if (hand) {
    const last = f.lastCycle
    const result =
      last &&
      (last.lost
        ? '脱手'
        : last.uprightPlaced
          ? '完成放回'
          : last.placed
            ? '侧倒放回'
            : last.lifted
              ? '未释放'
              : '未抬起')
    txt(
      '#sceneCaption',
      last
        ? '上一轮 · ' + result + ' / 最高 ' + num(last.highest) + ' mm'
        : config().conditions[w.condition] || views.hand[2],
    )
  }
  html('#sceneFacts', facts(lines))
  if (store.view === 'wearer') {
    const digit = role >= 12 ? 0 : 4 - Math.floor(role / 3)
    const angles = f.wearer.joints[digit]
    html(
      '#collisionStats',
      `<div class="between"><h3>${fingers[digit]} · 姿态估计</h3><span class="chip">°</span></div>
      <div class="measurement">${facts(angles.map((a, i) => [['横摆', '根节', '中节', '远节'][i], num(a)]))}</div>
      <p class="small">${digit === 0 ? '屈伸与两处指托共同估计拇指姿态。' : '近端和指托共同估计三节屈伸，横摆独立。'}图中标记表示输入分工，不代表实际安装位置。</p>`,
    )
    return
  }
  const measure = body
    ? [
        ['立柱接触', post.length + ' 对'],
        ['自身接触', pairs.length - post.length + ' 对'],
        ['支撑接触', b.contacts.length - pairs.length + ' 对'],
      ]
    : [
        ['总接触', w.contactCount + ' 点'],
        ['最大压入', num(w.maxDepthMm, 3) + ' mm'],
        ['最高离台', num(w.highest) + ' mm'],
      ]
  const rows = body
    ? b.contacts.map((c) => [c.a, c.b, c.depth_mm, c.force_n])
    : w.contactPoints.map((c) => [c.a, c.b, c.depthMm, c.forceN])
  const content = showContactList
    ? `<div class="pairList">${
        rows
          .map(
            ([a, b, d, f]) => `<div>
     <div>${escape(niceLink(a))} · ${escape(niceLink(b))}</div>
     <span>${num(d, 3)} mm &nbsp; ${num(f, 2)} N</span></div>`,
          )
          .join('') || '当前无接触'
      }</div>`
    : ''
  const el = $('#collisionStats')
  if (!$('.measurement', el)) {
    el.innerHTML = `<div class="between"><h3>接触检测</h3><button data-do="pairs" class="plain"></button></div>
      <div class="measurement"></div><div class="contactInfo"></div><p class="small">力与压入深度均为仿真值。</p>`
  }
  txt('[data-do=pairs]', showContactList ? '收起' : '查看明细', el)
  html($('.measurement', el), facts(measure))
  html($('.contactInfo', el), content)
}

function sendJoint(el, val) {
  const name = el.closest('[data-joint]').dataset.joint
  const j = config().body.joints.find((k) => k.name === name)
  if (!Number.isFinite(val)) throw new Error('请输入角度')
  const clamped = Math.max(j.min, Math.min(j.max, radians(val)))
  if (Math.abs(radians(val) - clamped) > 0.001)
    notify(`超出该关节范围，已限制到 ${num(degrees(clamped))}°`)
  store.joint = name
  const angle = $('[type=number]', el.closest('[data-joint]'))
  angle.value = num(degrees(clamped))
  angle.hold = Date.now() + 180
  return sendLatest('joint' + name, () => command('body', { joints: { [name]: clamped } }))
}
function dial(key, value, index) {
  return sendLatest('dial' + key + index, () => command('dial', { key, value, index }))
}
function fixture(enabled = true, override = {}) {
  const state = { enabled }
  for (const el of $$('[data-input=post]')) state[el.dataset.key] = Number(el.value)
  return command('fixture', { ...state, ...override })
}
async function postExperiment(test) {
  if (store.state.recording) throw Error('采集期间可手动调节关节，完成采集后再运行触柱试验')
  if (store.state.hardware.active.length)
    throw Error('当前手套已接管部分手指，转为全模拟后再运行固定触柱试验')
  await fixture(false)
  await command('home')
  await command('mode', { mode: 'manual' })
  await command('dial', { key: 'all', value: 0 })
  await command('dial', { key: 'lift', value: 0 })
  const pose = config().body.fixture
  if (test) {
    await fixture(true, { x: pose.x, y: pose.y, height: pose.height })
    await command('body', { joints: { right_shoulder_pitch_joint: -0.27 } })
    selectGroup('right_arm')
    store.stage?.focusFixture()
  } else store.stage?.reset()
}
export function expand(force) {
  const value = typeof force === 'boolean' ? force : !document.body.classList.contains('expanded')
  document.body.classList.toggle('expanded', value)
  html('[data-do="expand"]', icon(value ? 'shrink' : 'expand'))
}
export function initLab() {
  initPlot()
  on('initialize', async () => {
    chooseScene(store.view)
    try {
      store.stage = await makeStage()
      $('#loading').hidden = true
    } catch (error) {
      $('#loading').textContent = '场景装载失败 · ' + error.message
      report(error)
      console.error(error)
    }
  })
  on('frame', update)
  let recordingState
  on('live', (s) => {
    const current = s.recording?.id || ''
    if (current !== recordingState) {
      recordingState = current
      guardPanel()
    }
  })
  on('tab', (tab) => {
    if (tab === 'lab') update(frame())
  })
  on('view', chooseScene)
  on('playback', () => chooseScene(store.view))
  on('pick', (name) => {
    if (store.view === 'body') {
      const joint = config().body.joints.find((j) => j.link === name)
      if (joint) {
        selectGroup(joint.group, joint.name)
        setAxis(true)
      } else if (name.startsWith('rh_')) chooseScene('hand')
    } else if (store.view === 'wearer' && name.startsWith('digit-')) {
      const d = Number(name.slice(6))
      setPort(frame().input.mapping[d === 0 ? 15 : (4 - d) * 3 + 2])
    } else if (store.view === 'hand') {
      const k = ['pinky', 'ring', 'middle', 'index', 'thumb'].findIndex((v) => name.includes(v))
      if (k >= 0) setPort(frame().input.mapping[k === 4 ? 15 : k * 3 + 2])
    }
  })
  dispatch(
    'click',
    'data-view',
    Object.fromEntries(Object.keys(views).map((k) => [k, () => chooseScene(k)])),
  )
  dispatch('click', 'data-do', {
    grid: (el) => el.setAttribute('aria-pressed', !!store.stage?.grid()),
    frame: () => store.stage?.reset(),
    cameraPreset: () => store.stage?.reset(true),
    snapshot: () => store.stage?.snapshot(),
    expand: () => expand(),
    axes: () => setAxis(!store.showAxes),
    showPorts: (el) => el.setAttribute('aria-pressed', (store.showPorts = !store.showPorts)),
    contacts: (el) => el.setAttribute('aria-pressed', (store.showContacts = !store.showContacts)),
    hulls: (el) => el.setAttribute('aria-pressed', (store.showHulls = !store.showHulls)),
    group: (el) => selectGroup(el.dataset.group),
    home: () => command('home'),
    locate: (el) => {
      store.joint = el.closest('[data-joint]').dataset.joint
      setAxis(true)
      update(frame())
    },
    postParams: () => {
      $('#postParams').hidden = !(showFixture = !showFixture)
      if (showFixture) $('#postParams').scrollIntoView({ block: 'nearest' })
    },
    testPost: () => postExperiment(true),
    clearPost: () => postExperiment(false),
    pairs: () => {
      showContactList = !showContactList
      update(frame())
      if (showContactList) $('#collisionStats').scrollIntoView({ block: 'nearest' })
    },
    object: (el) => command('item', { item: el.dataset.item }),
    defaultHand: () => command('defaults'),
    demoPlay: () =>
      frame().mode === 'manual'
        ? command('mode', { mode: $('#mode').value, port: store.port })
        : command('stopDemo'),
    openHand: () => dial('all', 0),
    closeHand: () => dial('all', 1),
    goSignals: () => emit('navigate', 'devices'),
    restart: () => command('reset'),
    advance: () => command('step'),
  })
  dispatch('input', 'data-input', {
    joint: (el) => sendJoint(el, Number(el.value)),
    dial: (el) => {
      const key = el.dataset.key
      return dial(isNaN(key) ? key : Number(key), Number(el.value))
    },
    splay: (el) => dial('lateral', Number(el.value), Number(el.dataset.key)),
    post: (el) => {
      txt(el.nextElementSibling, num(el.value * 1000, 0))
      return sendLatest('fixture', () => fixture($('#post').checked))
    },
  })
  dispatch('change', 'data-change', {
    angle: (el) => sendJoint(el, el.valueAsNumber),
    post: (el) => fixture(el.checked),
    hz: (el) => command('settings', { hz: +el.value }),
    speed: (el) => command('settings', { speed: +el.value }),
    condition: async (el) => {
      try {
        await command('item', { condition: el.value })
      } finally {
        el.blur()
      }
    },
    mode: (el) => {
      demoChoice = el.value
      el.blur()
    },
  })
}
