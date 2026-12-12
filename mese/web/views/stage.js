import * as T from '/vendor/three.module.js'
import { OrbitControls } from '/vendor/OrbitControls.js'
import { createBody } from '/body/view.js'
import { store, $, frame, config, download, emit, report } from '../core.js'
import { glove } from './glove.js'
import { roleOverlay } from './ports.js'
import { makeBench } from './bench.js'
import { v, environment, benchGrid, softCircle } from './objects.js'

const shots = {
  body: [
    [
      [2.28, -1.62, 1.14],
      [0.04, 0, 0.68],
    ],
    [
      [2.9, -0.002, 0.95],
      [0.04, 0, 0.68],
    ],
    [
      [1.38, -2.36, 1.24],
      [0.08, 0, 0.66],
    ],
    [
      [0.45, -1.62, 1.29],
      [0, 0, 0.92],
    ],
  ],
  hand: [
    [
      [-0.19, -0.293, 0.257],
      [0.015, 0.009, 0.087],
    ],
    [
      [-0.34, -0.063, 0.197],
      [0.015, 0.009, 0.087],
    ],
    [
      [0.014, 0.005, 0.493],
      [0.015, 0.009, 0.087],
    ],
    [
      [0.326, -0.195, 0.221],
      [0.014, 0.008, 0.087],
    ],
  ],
  wearer: [
    [
      [-0.169, -0.36, 0.157],
      [0.002, -0.02, 0.087],
    ],
    [
      [0.404, 0.014, 0.125],
      [0.009, -0.017, 0.087],
    ],
    [
      [0.088, 0.36, 0.158],
      [0.001, -0.012, 0.084],
    ],
  ],
}
function drawAxes(camera) {
  const c = $('#orientation canvas'),
    ctx = c.getContext('2d')
  const axes = [
    ['X', v(1, 0, 0), '#c15c38'],
    ['Y', v(0, 1, 0), '#247868'],
    ['Z', v(0, 0, 1), '#466e9a'],
  ]
  const rot = camera.quaternion.clone().invert()
  ctx.clearRect(0, 0, c.width, c.height)
  for (const [, d] of axes) d.applyQuaternion(rot)
  ctx.save()
  ctx.translate(c.width / 2, c.height / 2)
  ctx.textAlign = 'center'
  ctx.textBaseline = 'middle'
  ctx.font = 'bold 17px Consolas, monospace'
  for (const [name, d, color] of axes.sort((a, b) => a[1].z - b[1].z)) {
    ctx.beginPath()
    ctx.moveTo(0, 0)
    ctx.lineTo(d.x * 39, -d.y * 39)
    ctx.lineWidth = 3.6
    ctx.strokeStyle = color
    ctx.stroke()
    ctx.fillStyle = color
    if (Math.hypot(d.x, d.y) > 0.35) ctx.fillText(name, d.x * 52, -d.y * 52)
  }
  ctx.beginPath()
  ctx.arc(0, 0, 4.2, 0, 2 * Math.PI)
  ctx.fillStyle = '#455250'
  ctx.fill()
  ctx.restore()
}

function studio(scene, gpu, soft) {
  scene.environment = environment()
  scene.environmentIntensity = 0.61
  const light = (color, p, pos) => {
    const l = new T.DirectionalLight(color, p)
    l.position.copy(pos)
    scene.add(l)
    return l
  }
  const sun = light(0xffefd9, 2.25, v(-0.25, -0.28, 0.6))
  sun.castShadow = !soft
  sun.shadow.mapSize.set(1536, 1536)
  sun.shadow.bias = -0.00015
  sun.shadow.radius = 3
  light(0xfffaff, 0.68, v(0.4, -0.23, 0.155))
  light(0xe4f0ff, 1.77, v(0.08, 0.27, 0.43))
  scene.add(new T.HemisphereLight(0xfffaff, 0x899a9c, 0.72))
  const floor = new T.Mesh(
    new T.PlaneGeometry(12, 12),
    new T.ShadowMaterial({ opacity: 0.16, color: 0x39463d }),
  )
  floor.position.z = -0.00012
  floor.receiveShadow = true
  floor.renderOrder = -1
  const grid = benchGrid()
  const shade = softCircle()
  const blob = () =>
    new T.Mesh(
      new T.PlaneGeometry(1, 1),
      new T.MeshBasicMaterial({ map: shade, transparent: true, depthWrite: false }),
    )
  const big = blob(),
    small = blob()
  scene.add(floor, grid, big, small)
  function setup(view) {
    const body = view === 'body'
    const s = body ? 9 : 1
    grid.scale.setScalar(s)
    sun.position.copy(body ? v(2.4, -2.3, 4.9) : v(-0.25, -0.28, 0.6))
    const z = 0.24 * s
    Object.assign(sun.shadow.camera, {
      left: -z,
      right: z,
      bottom: -z,
      top: z,
      near: 0.04,
      far: 1.55 * s,
    })
    sun.shadow.camera.updateProjectionMatrix()
    sun.shadow.normalBias = 0.00045 * s
    big.position.set(body ? 0.06 : 0.01, 0, 0.0001)
    big.scale.set(body ? 1.22 : 0.25, body ? 0.95 : 0.135, 1)
  }
  function update(view, w) {
    const body = view === 'body',
      hand = view === 'hand'
    big.material.opacity = body ? 0.45 : hand ? 0.26 - w.lift * 0.115 : 0.16
    small.visible = hand || body
    small.scale.set(body ? 0.52 : 0.104, body ? 0.64 : 0.092, 1)
    if (hand) {
      const p = w.poses.at(-1)
      small.position.set(p[0], p[1], 0.00025)
      small.material.opacity = 0.58 - Math.min(0.45, Math.max(0, w.height * 0.01))
    } else {
      small.position.set(0.03, 0, 0.00025)
      small.material.opacity = 0.34
    }
  }
  return { grid, setup, update }
}

function raycast(canvas, root, camera) {
  const ray = new T.Raycaster(),
    point = new T.Vector2()
  let start
  canvas.addEventListener('pointerdown', (e) => (start = [e.clientX, e.clientY]))
  canvas.addEventListener('pointerup', (e) => {
    if (!start || Math.hypot(start[0] - e.clientX, start[1] - e.clientY) > 4 || e.button !== 0) return
    const box = canvas.getBoundingClientRect()
    point.set(((e.clientX - box.x) / box.width) * 2 - 1, (-(e.clientY - box.y) / box.height) * 2 + 1)
    ray.setFromCamera(point, camera)
    const result = ray
      .intersectObjects(root().children, true)
      .find((x) => x.object.visible && x.object.userData.link)
    if (result) emit('pick', result.object.userData.link)
  })
}

export async function makeStage() {
  const cfg = config()
  const parent = $('#render'),
    canvas = document.createElement('canvas')
  const gl = canvas.getContext('webgl2', {
    antialias: true,
    alpha: true,
    powerPreference: 'high-performance',
  })
  const info = gl?.getExtension('WEBGL_debug_renderer_info')
  const soft =
    !gl ||
    (info && /swiftshader|llvmpipe|basic render/i.test(gl.getParameter(info.UNMASKED_RENDERER_WEBGL)))
  const gpu = gl
    ? new T.WebGLRenderer({ canvas, context: gl, alpha: true, antialias: true })
    : (await import('./software.js')).cpuRenderer(canvas)
  gpu.setPixelRatio(Math.min(window.devicePixelRatio, soft ? 1 : 1.5))
  gpu.shadowMap.enabled = !soft
  gpu.shadowMap.type = T.PCFSoftShadowMap
  gpu.toneMapping = T.ACESFilmicToneMapping
  gpu.toneMappingExposure = 1.0
  parent.appendChild(canvas)
  const scene = new T.Scene(),
    camera = new T.PerspectiveCamera(33, 1, 0.005, 20)
  camera.up.set(0, 0, 1)
  const controls = new OrbitControls(camera, canvas)
  controls.enablePan = false
  controls.enableDamping = true
  controls.dampingFactor = 0.15
  controls.maxPolarAngle = Math.PI * 0.51
  controls.rotateSpeed = 0.82
  const studioLight = studio(scene, gpu, soft)
  const [body, hand] = await Promise.all([createBody(T, scene, cfg.body), makeBench(cfg)])
  const human = glove()
  const annotate = roleOverlay()
  scene.add(hand.group, human.group)
  const groups = { body, hand, wearer: human }
  let mode = null,
    shot = 0,
    dirty = true,
    standard = true,
    lastTime = 0,
    last = null,
    lastKey = '',
    count = 0
  const anchor = v(0, 0, 0)
  const axes = new T.AxesHelper(0.1)
  axes.material.depthTest = false
  axes.material.transparent = true
  axes.renderOrder = 10
  scene.add(axes)
  const selection = new T.Mesh(
    new T.SphereGeometry(0.014, 20, 12),
    new T.MeshBasicMaterial({
      color: 0xf7783b,
      transparent: true,
      opacity: 0.85,
      depthTest: false,
      depthWrite: false,
    }),
  )
  selection.renderOrder = 12
  scene.add(selection)
  const enhanced = window.matchMedia('(prefers-reduced-motion: no-preference)')
  let transition = null
  function move(pos, look, animate) {
    const at = v(...look),
      eye = v(...pos)
    const aspect = camera.aspect
    const factor = Math.max(1, (mode === 'body' ? 0.67 : 1.16) / aspect)
    const end = eye.sub(at).multiplyScalar(factor).add(at)
    anchor.copy(at)
    if (animate && enhanced.matches) {
      transition = {
        begin: performance.now(),
        eye: camera.position.clone(),
        look: controls.target.clone(),
        end,
        at,
      }
    } else {
      transition = null
      controls.target.copy(at)
      camera.position.copy(end)
    }
    dirty = true
  }
  function reset(next = false, animate = true) {
    if (!mode) return
    standard = true
    const body = mode === 'body'
    controls.minDistance = body ? 0.19 : 0.115
    controls.maxDistance = body ? 7 : 1.45
    camera.near = body ? 0.01 : 0.002
    camera.updateProjectionMatrix()
    shot = next ? (shot + 1) % shots[mode].length : 0
    move(...shots[mode][shot], animate)
  }
  function focusFixture() {
    standard = false
    move([0.372, -0.766, 0.895], [0.38, -0.22, 0.765], true)
  }
  function resize() {
    const w = parent.clientWidth,
      h = parent.clientHeight
    if (!w || !h) return
    camera.aspect = w / h
    camera.updateProjectionMatrix()
    gpu.setSize(w, h, false)
    if (standard) reset(false, false)
    dirty = true
  }
  new ResizeObserver(resize).observe(parent)
  resize()
  raycast(canvas, () => groups[mode || 'body'].group, camera)
  function update() {
    const f = frame()
    if (!f) return
    const key = [
      f.seq,
      f.run,
      store.view,
      store.showHulls,
      store.showContacts,
      store.joint,
      store.showAxes,
      store.port,
      store.showPorts,
    ].join('|')
    if (lastKey === key) return
    lastKey = key
    if (mode !== store.view) {
      mode = store.view
      for (const [k, obj] of Object.entries(groups)) obj.group.visible = k === mode
      studioLight.setup(mode)
      reset(false, false)
    }
    const w = f.world
    selection.visible = false
    axes.visible = store.showAxes && mode === 'body'
    if (mode === 'body') {
      body.update(f.body, w)
      const idx = cfg.body.joints.find((j) => j.name === store.joint)?.linkIndex
      if (idx != null) {
        const p = f.body.poses[idx]
        selection.position.fromArray(p)
        selection.visible = store.showAxes
        axes.position.copy(selection.position)
        axes.quaternion.set(p[4], p[5], p[6], p[3])
      }
    } else if (mode === 'hand') {
      hand.update(w, store.showHulls, store.showContacts)
    } else {
      const k = f.input.mapping.indexOf(store.port)
      const finger = k >= 12 ? 0 : 4 - Math.floor(k / 3)
      human.update(f.wearer, finger)
    }
    studioLight.update(mode, w)
    last = f
    dirty = true
  }
  function paint(now) {
    requestAnimationFrame(paint)
    if (document.hidden || store.tab !== 'lab' || now - lastTime < (soft ? 48 : 13)) return
    lastTime = now
    update()
    if (transition) {
      const t = transition,
        p = Math.min(1, (now - t.begin) / 400),
        u = p * p * (3 - 2 * p)
      camera.position.lerpVectors(t.eye, t.end, u)
      controls.target.lerpVectors(t.look, t.at, u)
      if (p === 1) transition = null
    } else if (last && mode === 'hand' && standard) {
      const z = anchor.z + 0.044 * last.world.lift
      camera.position.z += z - controls.target.z
      controls.target.z = z
    }
    controls.update()
    if (!dirty || !last) return
    gpu.render(scene, camera)
    annotate(camera, mode, last, parent.clientWidth, parent.clientHeight)
    const distance = camera.position.distanceTo(controls.target)
    $('#stage').classList.toggle('magnified', distance < (mode === 'body' ? 1.5 : 0.31))
    drawAxes(camera)
    dirty = false
    count++
  }
  controls.addEventListener('change', () => (dirty = true))
  controls.addEventListener('start', () => {
    standard = false
    transition = null
  })
  canvas.addEventListener('dblclick', () => reset())
  canvas.addEventListener('webglcontextlost', (e) => {
    e.preventDefault()
    report(Error('图形设备正在恢复'))
  })
  canvas.addEventListener('webglcontextrestored', () => (dirty = true))
  requestAnimationFrame(paint)
  return {
    reset,
    focusFixture,
    grid() {
      dirty = true
      return (studioLight.grid.visible = !studioLight.grid.visible)
    },
    snapshot() {
      gpu.render(scene, camera)
      const out = document.createElement('canvas')
      out.width = canvas.width
      out.height = canvas.height
      const ctx = out.getContext('2d')
      ctx.fillStyle = '#f0f1eb'
      ctx.fillRect(0, 0, out.width, out.height)
      ctx.drawImage(canvas, 0, 0)
      out.toBlob((blob) => download(blob, `MESE-${mode}-${frame().seq}.png`))
    },
    info: () => ({
      frames: count,
      backend: !gl ? 'CPU · Canvas' : soft ? 'WebGL 2 · 软件' : 'WebGL 2',
      triangles: gpu.info.render.triangles,
    }),
  }
}
