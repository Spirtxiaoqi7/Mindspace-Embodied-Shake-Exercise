import {
  $,
  $$,
  api,
  store,
  txt,
  icon,
  on,
  html,
  emit,
  dispatch,
  frame,
  config,
  req,
  command,
  escape,
  notify,
  dialog,
  dismiss,
  num,
  options,
  download,
} from './core.js'
const paths = {
  vla: ['视觉语言动作', '给定当前观测，提交一帧六轴手部行程、关节目标或升降量。'],
  wam: ['世界动作模型', '在动作之外提交预测高度和时间窗口，自动与物体实际离台高度比较。'],
  llm: ['语言模型', '使用结构化意图 open、close、pinch、point 或 home。选择强度时范围为 0 至 1。'],
  agent: ['智能体', '携带任务语义与动作。红外和 Wi-Fi 输出只记录设备事件，供适配器读取。'],
}
const external = {
  imu: [
    'IMU',
    '姿态四元数、角速度与加速度',
    { quaternion: [1, 0, 0, 0], gyroRad: [0.02, 0, 0.01], accelMps2: [0, 0, 9.81] },
  ],
  gps: ['GPS', '经纬度与海拔，单位为度和米', { lat: 0, lon: 0, altM: 15, accuracyM: 4 }],
  radar: [
    '雷达',
    '传感器坐标 x y z 和径向速度',
    {
      points: [
        [1, 0, 0, 0.2],
        [0.65, 0.4, 0.12, -0.05],
      ],
    },
  ],
  vision: [
    '视觉',
    '帧编号与归一化目标框',
    {
      frameId: 'test-1',
      width: 448,
      height: 336,
      objects: [{ class: 'can', xyxy: [0.4, 0.42, 0.58, 0.83], score: 0.91 }],
    },
  ],
}
const names = { hand: '右手', lift: '升降台', body: '全身' }
const views = [
  ['body', '全身'],
  ['wrist', '右腕近景'],
  ['hand', '抓握台'],
  ['side', '台架侧面'],
]
let route = 'vla',
  drafts = {},
  refreshAt = 0,
  controller = null,
  latestObservation = null,
  pauseImage = false
const pretty = (data) => JSON.stringify(data, null, 2)
const short = (json) =>
  '{\n' +
  Object.entries(json)
    .map(
      ([k, v]) =>
        '  ' + JSON.stringify(k) + ': ' + JSON.stringify(v).replaceAll(',', ', ').replaceAll('":', '": '),
    )
    .join(',\n') +
  '\n}'
function render() {
  const tabs = Object.keys(paths)
    .map(
      (k) =>
        `<button data-do="adapter" data-adapter="${k}">${k === 'agent' ? 'Agent' : k.toUpperCase()}</button>`,
    )
    .join('')
  const sensors = Object.entries(external)
    .map(
      ([k, [name, info]]) => `<button class="sensorCell" data-do="inputDetail" data-sensor="${k}">
   <div><b>${name}</b><span>${info}</span></div><i class="led"></i>${icon('next', 15)}</button>`,
    )
    .join('')
  $('#controls').innerHTML = `<div class="stack">
    <article class="card padded observationCard">
      <div class="cardHead"><div><div class="eyebrow">01 / OBSERVATION</div><h2>模型观测</h2></div>
        <div class="row"><select id="obsView" aria-label="观测镜头" data-change="obsView">${options(views, 'hand')}</select>
        <button data-do="obsDetails" class="plain">原始帧 ${icon('next', 14)}</button></div></div>
      <div class="images">
        <figure><img id="rgb" alt="同步 RGB 图像"><figcaption>RGB</figcaption></figure>
        <figure><canvas id="depth" width="448" height="336" aria-label="相对深度可视化"></canvas><figcaption>DEPTH</figcaption></figure>
      </div>
      <div class="between small"><span id="obsSeq" class="mono">装载观测</span>
      <button class="plain" data-do="freezeImage">冻结图像</button></div>
      <div id="obsMeasures" class="measurement"></div>
      <p class="small">两幅图来自同一帧碰撞几何，深度单位为毫米。冻结图像时仿真继续，恢复图像后可发送新动作。</p>
    </article>
    <article class="card padded">
      <div class="cardHead"><div><div class="eyebrow">EXTERNAL INPUTS</div><h2>外部感知</h2></div><span class="chip" id="inputCount"></span></div>
      <div id="extraSensors">${sensors}</div>
      <p class="small">按需启用本机接收接口，超过 1 秒的样本退出当前观测。</p>
    </article></div>
    <div class="stack">
    <article class="card padded modelCard">
      <div class="cardHead"><div><div class="eyebrow">02 / ACTION</div><h2>控制接口</h2></div>
        <button data-do="rules" class="plain">${icon('help', 16)}控制规则</button></div>
      <div class="segment">${tabs}</div>
      <div class="between"><b id="routeTitle"></b><span class="chip mono">POST /api/v1/act</span></div>
      <p class="small" id="routeIntro"></p>
      <div class="editorLabel between"><label for="payload">动作参数 · JSON</label>
        <div class="row"><button class="plain" data-do="example">还原示例</button>
        <button class="plain" data-do="copyCall">${icon('copy', 14)}复制请求</button></div></div>
      <textarea id="payload" spellcheck="false" autocapitalize="off"></textarea>
      <div class="between runRow"><label class="row">有效时间<select id="ttl" aria-label="有效时间">
        <option value="500">0.5 s</option><option value="1500">1.5 s</option><option selected value="3000">3 s</option><option value="8000">8 s</option></select></label>
        <button class="primary" data-do="sendAction">${icon('play', 15)}发送到仿真</button></div>
      <div id="requestState" class="small" role="status">按当前观测发送示例指令，此处不加载模型权重。</div>
    </article>
    <article class="card padded">
      <div class="cardHead"><div><div class="eyebrow">03 / FEEDBACK</div><h2>控制反馈</h2></div>
        <button data-do="release" class="plain">释放控制</button></div>
      <div id="leaseInfo"></div><div id="score"></div>
      <div class="between small"><span>最近事件</span><button class="plain" data-do="events">全部事件 ${icon('next', 14)}</button></div>
      <div id="recent"></div>
    </article></div>`
  choose(route, false)
}
function choose(next, save = true) {
  if (save) drafts[route] = $('#payload').value
  route = next
  for (const b of $$('[data-adapter]')) b.setAttribute('aria-pressed', b.dataset.adapter === route)
  const [name, intro] = paths[next]
  txt('#routeTitle', name)
  txt('#routeIntro', intro)
  $('#payload').value = drafts[next] ?? short(config().examples[next])
  txt('#requestState', '按当前观测发送示例指令，此处不加载模型权重。')
  $('#requestState').className = 'small'
}

const packet = (observation) => ({
  adapter: route,
  client: 'workbench',
  ttlMs: +$('#ttl').value,
  observation,
  payload: JSON.parse($('#payload').value),
})
async function sendAction() {
  const el = $('#requestState')
  try {
    if (pauseImage) throw Error('先恢复实时图像，再发送动作。')
    if (store.state.paused) throw Error('仿真已暂停，请先恢复实验。')
    const request = packet(null)
    const { observation } = await req('observe')
    const { accepted: a } = await req('act', { ...request, observation })
    $('#toast').hidden = true
    el.className = 'small ok'
    txt(
      el,
      `已接收 ${request.adapter.toUpperCase()} 动作 #${a.id} · 观测帧 ${a.observation.seq} · ${
        Object.keys(a.action)
          .map((x) => names[x])
          .join('、') || '事件已记录'
      }`,
    )
  } catch (e) {
    el.className = 'small warn'
    txt(el, e instanceof SyntaxError ? 'JSON 格式错误，请检查括号和逗号。' : e.message)
  }
}
function redrawDepth(data) {
  if (!data.depthMmPng) return
  // Browser canvas truncates 16-bit grayscale PNG. Decode PNG scanlines directly
  // with the browser's built-in deflate stream before visualizing metric depth.
  const bytes = Uint8Array.from(atob(data.depthMmPng), (c) => c.charCodeAt(0))
  const length = new DataView(bytes.buffer).getUint32(33)
  const stream = new Blob([bytes.slice(41, 41 + length)])
    .stream()
    .pipeThrough(new DecompressionStream('deflate'))
  return new Response(stream).arrayBuffer().then((raw) => {
    const d = new DataView(raw),
      w = data.width,
      h = data.height
    const ctx = $('#depth').getContext('2d')
    const img = ctx.createImageData(w, h),
      pixels = img.data
    const [near, far] = { body: [1.4, 3.8], wrist: [0.19, 0.96], hand: [0.2, 0.55], side: [0.2, 0.55] }[
      data.view
    ]
    for (let i = 0; i < w * h; i++) {
      const mm = d.getUint16(i * 2 + Math.floor(i / w) + 1)
      const u = Math.min(1, Math.max(0, (mm * 0.001 - near) / (far - near)))
      pixels[i * 4] = 23 + 206 * (1 - u) ** 3
      pixels[i * 4 + 1] = 35 + 177 * (1 - u)
      pixels[i * 4 + 2] = 37 + 142 * (1 - u)
      pixels[i * 4 + 3] = 255
    }
    ctx.putImageData(img, 0, 0)
  })
}
async function loadObs() {
  if (controller || store.tab !== 'controls' || pauseImage || document.hidden) return
  const view = $('#obsView').value
  controller = new AbortController()
  try {
    const obs = await req('observe?view=' + view + '&depth=1', undefined, controller.signal)
    if (view !== $('#obsView').value || pauseImage) return
    latestObservation = obs
    const f = obs.frame,
      w = f.world
    $('#rgb').src = 'data:image/png;base64,' + obs.image.rgbPng
    await redrawDepth(obs.image)
    txt('#obsSeq', `FRAME ${f.seq} · ${obs.image.width} × ${obs.image.height}`)
    const scene = view === 'body' || view === 'wrist'
    const values = scene
      ? [
          [
            '右肘',
            num(f.body.q[config().body.joints.findIndex((j) => j.name === 'right_elbow_joint')], 3) +
              ' rad',
          ],
          ['非地面接触', f.body.contacts.filter((c) => ![c.a, c.b].includes('floor')).length + ' 对'],
          ['仿真时间', num(f.body.time) + ' s'],
        ]
      : [
          ['离台高度', num(w.height) + ' mm'],
          ['法向力之和', num(w.gripForceN) + ' N'],
          ['接触点', w.contactCount + ' 个'],
        ]
    html('#obsMeasures', values.map(([k, v]) => `<div><span>${k}</span><b>${v}</b></div>`).join(''))
  } catch (error) {
    if (error.name !== 'AbortError') txt('#obsSeq', error.message)
  } finally {
    controller = null
  }
}
function displayJSON(title, value) {
  dialog(
    title,
    `<pre class="payloadPreview">${escape(pretty(value))}</pre>`,
    '<button data-do="exportJSON">下载 JSON</button><button class="dark" data-do="dismiss">关闭</button>',
    true,
  )
  $('[data-do=exportJSON]').onclick = () => download(pretty(value), 'MESE-observation.json')
}
function inputDetail(el) {
  const kind = el.dataset.sensor,
    [name, info, demo] = external[kind],
    s = store.state.inputs[kind]
  dialog(
    name + ' · 外部观测',
    `<label class="between">允许接收此类观测<label class="switch">
    <input id="allow" type="checkbox" aria-label="允许接收" data-change="allow" data-kind="${kind}" ${s.enabled ? 'checked' : ''}></label></label>
    <p class="small">${info}。数据仅从本地接口进入，不主动读取硬件。采集时会保留已启用的输入。</p>
    <div class="mono endpoint">POST ${location.origin}${api}sensors</div>
    <pre class="payloadPreview">${escape(short({ kind, device: 'ui-demo', tUs: Date.now() * 1000, value: demo }))}</pre>
    <div id="sampleState" class="small">${s.sample ? '最近一次来自 ' + escape(s.sample.device) : '尚未接收样本'}</div>`,
    `<button data-do="dismiss">关闭</button><button class="dark" data-kind="${kind}" data-do="sendSample" ${s.enabled ? '' : 'disabled'}>发送合成样本</button>`,
  )
}
function refresh(s) {
  if (store.tab !== 'controls') return
  const h = performance.now()
  if (h - refreshAt < 95) return
  refreshAt = h
  const leases = Object.entries(s.leases)
  const score = s.score
  const send = $('[data-do=sendAction]')
  send.disabled = pauseImage || s.paused || !store.connected
  send.title = pauseImage ? '请先恢复实时图像' : s.paused ? '请先恢复仿真' : '以发送时的最新状态为观测'
  $('[data-do=release]').disabled = !leases.length
  html(
    '#leaseInfo',
    leases.length
      ? leases
          .map(
            ([k, l]) =>
              `<span class="chip ok">${names[k]} · ${escape(l.owner)} · ${num(l.remainingMs / 1000)} s</span>`,
          )
          .join('')
      : '<span class="chip">本地控制</span>',
  )
  txt(
    '#score',
    score
      ? `WAM 预测 ${score.predictedMm} mm，测得 ${score.actualMm} mm，绝对误差 ${score.errorMm} mm`
      : '',
  )
  const events = s.events
    .filter((e) => e.kind !== 'operator')
    .slice(-3)
    .reverse()
  html(
    '#recent',
    events
      .map((e) => {
        const label =
          e.kind === 'action'
            ? e.owner + (e.output ? ' · ' + e.output.transport : '')
            : {
                release: '释放控制',
                prediction: '预测评分',
                prediction_cancelled: '预测取消',
                cycle: '切换轮次',
              }[e.kind] || e.kind
        return `<div class="between"><span>${escape(label)}</span><code>#${e.id}　·　${e.seq}</code></div>`
      })
      .join('') || '<p class="small">等待首个动作</p>',
  )
  for (const [k, v] of Object.entries(s.inputs)) {
    const i = $('[data-sensor=' + k + '] i')
    i.classList.toggle('ok', v.enabled)
    i.classList.toggle('fresh', v.enabled && v.sample && v.ageMs <= 1000)
    const label = v.sample
      ? `样本 ${v.sample.id} · ${v.ageMs <= 1000 ? '有效' : '已过期'}`
      : v.enabled
        ? '等待输入'
        : external[k][1]
    txt('[data-sensor=' + k + '] span', label)
  }
  txt('#inputCount', Object.values(s.inputs).filter((v) => v.enabled).length + ' / 4 已启用')
}
function rules() {
  dialog(
    '控制规则',
    `<div class="guide"><h3>观测和动作</h3>
   <p>客户端先读 GET /api/v1/observe，提交当前 run、epoch、seq。一次提交只指定当前目标。两秒前的观测、重复帧、上轮帧会被拒绝。</p>
   <h3>动作单位</h3>
   <p>hand 按拇指屈伸、拇指对掌、食指、中指、无名指、小指排列，0 张开，1 闭合。lift 为台架升降比例。body 使用弧度，只有指定关节会更改。</p>
   <h3>冲突与到期</h3>
   <p>全身、手部和升降台分别授予控制权。不同客户端不能同时占用同一项，冲突时整条命令拒绝。本地拖动可取回相应控制。租期按墙钟计时，到期后手部和升降台恢复输入，全身保持最后目标。</p>
   <h3>模型职责</h3>
   <p>模型在外部进程运行，本页用于检查接口。预测只参与评分。物品位置、接触反馈和落桌结果由物理引擎计算。</p></div>`,
    '<button class="dark" data-do="dismiss">关闭</button>',
    true,
  )
}
export function initControls() {
  on('initialize', render)
  on('live', refresh)
  on('tab', (tab) => {
    if (tab === 'controls') loadObs()
    else controller?.abort()
  })
  setInterval(loadObs, 375)
  dispatch('click', 'data-do', {
    adapter: (el) => choose(el.dataset.adapter),
    rules,
    sendAction,
    example: () => {
      $('#payload').value = short(config().examples[route])
    },
    copyCall: async () => {
      const f = frame()
      const v = packet({ run: f.run, seq: f.seq, epoch: f.epoch })
      await navigator.clipboard.writeText(pretty(v))
      notify('已复制请求体，运行前请刷新观测编号')
    },
    release: () => command('release'),
    obsDetails: () => {
      if (!latestObservation) throw Error('等待观测')
      const { image, ...obs } = latestObservation
      displayJSON('原始观测 · ' + obs.frame.seq, {
        ...obs,
        image: { ...image, rgbPng: undefined, depthMmPng: undefined },
      })
    },
    events: async () => displayJSON('最近 128 条事件', await req('events')),
    freezeImage: (el) => {
      pauseImage = !pauseImage
      txt(el, pauseImage ? '恢复图像' : '冻结图像')
      if (!pauseImage) loadObs()
    },
    inputDetail,
    sendSample: async (el) => {
      const kind = el.dataset.kind
      const { id } = await req('sensors', {
        kind,
        device: 'ui-demo',
        tUs: Math.floor(performance.timeOrigin * 1000 + performance.now() * 1000),
        value: external[kind][2],
      })
      txt('#sampleState', '已接收合成样本 #' + id)
    },
  })
  dispatch('change', 'data-change', {
    obsView: () => {
      controller?.abort()
      latestObservation = null
      pauseImage = false
      txt('[data-do=freezeImage]', '冻结图像')
      loadObs()
    },
    allow: async (el) => {
      await command('sensor', { kind: el.dataset.kind, enabled: el.checked })
      $('[data-do=sendSample]').disabled = !el.checked
      txt('#sampleState', el.checked ? '等待输入' : '已关闭并清除最近输入')
    },
  })
}
