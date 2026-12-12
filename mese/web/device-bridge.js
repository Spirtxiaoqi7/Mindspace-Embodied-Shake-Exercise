import {
  $,
  store,
  txt,
  icon,
  on,
  html,
  emit,
  dispatch,
  portName,
  options,
  command,
  req,
  download,
  escape,
  notify,
} from './core.js'
const patterns = [
  ['middle', '中指 P07–09'],
  ['partial', '分散四路'],
  ['drop', '中指 P08 掉线'],
  ['all', '全 16 路'],
  ['raw', '待标定中指'],
  ['noisy', '异常信号'],
  ['none', '无信号'],
]
const ports = (nums) => nums.map(portName).join('、')
const hw = (op, params = {}) => command('hardware', { data: { op, ...params } })
export const sources = { demo: '试验', serial: '霍尔', sim: '模拟' }
export const health = {
  offline: '离线',
  probing: '辨识中',
  empty: '无信号',
  bounce: '跳零',
  noise: '噪声',
  duplicate: '重复',
  spike: '尖峰',
  range: '超范围',
  uncalibrated: '待标定',
  ambiguous: '分支未明',
  ready: '可用',
}
export const sourceEditor = () => `
  <div class="between"><h2>接入方式</h2><span id="hubState" class="chip"></span></div>
  <div class="field"><label for="hubMode">手套输入</label>
    <select id="hubMode" data-change="hubMode">
      <option value="auto">自动发现 XIAO</option>
      <option value="manual">指定串口</option>
      <option value="demo">试验设备</option>
      <option value="off">仅模拟</option>
    </select></div>
  <div class="field" id="patternWrap" hidden><label for="pattern">试验数据</label>
    <select id="pattern" data-change="pattern">${options(patterns, 'middle')}</select></div>
  <div class="row" id="portWrap" hidden><select id="serialPort" aria-label="串口"></select>
    <button data-do="connectPort">连接</button></div>
  <p class="small" id="hubDetail"></p>
  <div class="row controlsRow">
    <button data-do="useAvailable">接入有效通道</button>
    <button data-do="useSim">全部恢复模拟</button>
  </div>
  <div id="hubWarning" class="small warn" hidden></div>
  <details open id="calibrate">
    <summary>传感器标定 <span id="calInfo"></span></summary>
    <p class="small" id="calHelp"></p>
    <div class="row" id="startCalibration">
      <button data-do="flex" class="dark">标定屈伸</button><button data-do="spread">标定横摆</button>
      <button data-do="watchHand">查看跟随</button>
    </div>
    <div class="row">
      <button class="plain" data-do="saveProfile">${icon('download', 15)}导出标定</button>
      <button class="plain" data-do="loadProfile">载入标定</button>
      <input id="profileFile" data-change="loadProfile" type="file" accept=".json" hidden>
    </div>
  </details>`

const needsCalibration = (c) => !c.calibrated || c.status === 'range'
function prompt(s) {
  const box = $('#devicePrompt'),
    h = s.hardware,
    p = h.prompt
  if (!p || h.sweep || s.recording?.single || store.replay || $('#modal').open || !store.connected) {
    box.hidden = true
    return
  }
  const keys = p.ports,
    base = h.active.filter((k) => !keys.includes(k)).length
  const missing = keys.filter((i) => !h.channels[i - 1].calibrated)
  const outside = keys.filter((i) => h.channels[i - 1].status === 'range')
  const isDemo = h.mode === 'demo'
  const title = isDemo ? '试验设备检测到信号' : '检测到霍尔信号'
  const desc = keys.length > 7 ? keys.length + ' 路新信号' : ports(keys)
  const describe = (ns) => (ns.length > 3 ? ns.length + ' 路' : ports(ns))
  const detail = [
    missing.length ? describe(missing) + ' 待标定。' : '',
    outside.length
      ? describe(outside) +
        ' 超出旧曲线' +
        (outside.length === 1 ? '（' + h.channels[outside[0] - 1].range.join('–') + '）' : '') +
        '。'
      : '',
    missing.length || outside.length
      ? '通过前这些通道继续模拟。'
      : `${16 - base - keys.length} 路继续模拟。单路失效时自动回退。`,
  ].join('')
  html(
    box,
    `<div class="row"><i>${icon('signal', 20)}</i><b>${title}</b><span class="grow"></span>
     <span class="chip">${isDemo ? '合成数据' : 'USB'}</span></div>
    <p>${desc}，是否切换为${isDemo ? '试验输入' : '真实霍尔输入'}？${detail}</p>
    <div class="row"><button data-do="declinePorts" data-id="${p.id}">保持当前输入</button>
      <button data-do="acceptPorts" class="dark" data-id="${p.id}">${missing.length || outside.length ? '选择并标定' : '切换 ' + keys.length + ' 路'}</button>
    </div>`,
  )
  box.hidden = false
}
let choosing = false
function refreshHub(h) {
  if (store.tab !== 'devices') return
  const activeMode = choosing ? 'manual' : h.mode
  const mode = $('#hubMode')
  if (document.activeElement !== mode && mode.value !== activeMode) mode.value = activeMode
  $('#patternWrap').hidden = h.mode !== 'demo' || choosing
  const demo = $('#pattern')
  if (document.activeElement !== demo && h.pattern) demo.value = h.pattern
  $('#portWrap').hidden = activeMode !== 'manual'
  const serial = $('#serialPort')
  if (activeMode === 'manual' && document.activeElement !== serial) {
    const labels = h.ports.map((p) => [p.port, p.port + (p.xiao ? ' · XIAO' : '')])
    if (h.mode === 'manual' && h.device && !labels.some(([p]) => p === h.device))
      labels.push([h.device, h.device])
    if (!labels.length) labels.push(['', '未发现串口'])
    html(serial, options(labels, serial.value || h.device))
    $('[data-do=connectPort]').disabled = !serial.value
  }
  const state = h.connected
    ? h.mode === 'demo'
      ? '合成数据'
      : h.device || '已连接'
    : h.mode === 'off'
      ? '模拟中'
      : '等待设备'
  txt('#hubState', state)
  $('#hubState').classList.toggle('ok', h.connected)
  txt(
    '#hubDetail',
    h.connected
      ? `${h.protocol || 'H16'}  ·  ${Math.round(h.hz)} Hz  ·  ${h.available.length} 路有信号  ·  ${h.active.length} 路就绪`
      : h.mode === 'off'
        ? '所有通道由模拟器提供。可用试验设备验证混合输入。'
        : '收到完整的 16 路帧后自动辨识。仅接管你同意且完成标定的通道。',
  )
  const warning = [
    h.error,
    h.awaiting.length ? ports(h.awaiting) + ' 等待标定。' : '',
    ...h.problem.map((p) => {
      const c = h.channels[p - 1]
      return (
        portName(p) +
        ' ' +
        health[c.status] +
        (c.status === 'range' && c.range ? '（' + c.adc + '，曲线 ' + c.range.join('–') + '）' : '') +
        '。'
      )
    }),
  ]
    .filter(Boolean)
    .join(' ')
  txt('#hubWarning', warning)
  $('#hubWarning').hidden = !warning
  for (const [op, disabled] of Object.entries({
    useAvailable: !h.available.length || h.sweep,
    useSim: !h.selected.length || h.sweep,
    flex:
      !!store.state.recording ||
      !h.selected.some(
        (p) =>
          h.available.includes(p) && ![0, 3, 6, 9].includes(store.state.frame.input.mapping.indexOf(p)),
      ),
    spread:
      !!store.state.recording ||
      !h.selected.some(
        (p) =>
          h.available.includes(p) && [0, 3, 6, 9].includes(store.state.frame.input.mapping.indexOf(p)),
      ),
    watchHand: !h.selected.length || !h.connected || store.state.recording?.single,
    loadProfile: !h.connected || h.sweep || store.state.recording,
    saveProfile: !h.connected,
  }))
    $('[data-do="' + op + '"]').disabled = !!disabled
  txt(
    '#calInfo',
    h.sweep
      ? `${h.sweep.spread ? '横摆' : '屈伸'} · ${h.sweep.n} 帧`
      : h.awaiting.length
        ? h.awaiting.length + ' 路待标定'
        : '',
  )
  txt(
    '#calHelp',
    h.selected.length
      ? '自动采集会判断起点、变化量和终点。也可手动记点。通过后直接驱动佩戴手。'
      : '选择有信号的端口，再标定屈伸和横摆。',
  )
}
export function initBridge() {
  on('live', (s) => {
    prompt(s)
    refreshHub(s.hardware)
  })
  const select = (ports) => hw('select', { ports })
  dispatch('click', 'data-do', {
    acceptPorts: async (el) => {
      const h = store.state.hardware
      const calibrate = h.prompt?.ports.filter((i) => needsCalibration(h.channels[i - 1])) || []
      await hw('accept', { id: +el.dataset.id })
      $('#devicePrompt').hidden = true
      if (calibrate.length && !store.state.recording)
        emit(
          'tune',
          calibrate.every((i) => [0, 3, 6, 9].includes(store.state.frame.input.mapping.indexOf(i))),
        )
      else {
        emit('navigate', 'lab')
        emit('view', 'wearer')
      }
    },
    declinePorts: (el) => hw('dismiss', { id: +el.dataset.id }),
    connectPort: async () => {
      await hw('mode', { mode: 'manual', port: $('#serialPort').value })
      choosing = false
    },
    useAvailable: () => select(store.state.hardware.available),
    useSim: () => select([]),
    selectOne: () => {
      const k = store.port,
        p = store.state.hardware.selected
      return select(p.includes(k) ? p.filter((n) => n !== k) : [...p, k])
    },
    flex: () => emit('tune', false),
    spread: () => emit('tune', true),
    watchHand: async () => {
      await hw('follow')
      emit('tune')
    },
    saveProfile: async () => download(JSON.stringify(await req('profile'), null, 2), 'MESE-Hall.json'),
    loadProfile: () => $('#profileFile').click(),
  })
  dispatch('change', 'data-change', {
    hubMode: async (el) => {
      const mode = el.value
      choosing = mode === 'manual'
      if (!choosing) await hw('mode', { mode })
      el.blur()
    },
    pattern: (el) => hw('demo', { pattern: el.value }),
    loadProfile: async (input) => {
      const file = input.files[0]
      input.value = ''
      if (!file) return
      if (file.size > 300000) throw Error('标定文件过大')
      await hw('profile', { data: JSON.parse(await file.text()) })
    },
  })
}
