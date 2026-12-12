// R7.3 is a single scene of untransformed indexed triangles, in metres.
// Import just this subset of glTF 2.0. No user-provided asset URLs or scripts.
import * as T from './vendor/three.module.js'
import { OrbitControls } from './vendor/OrbitControls.js'

export const groups = ['整手', '小指', '无名指', '中指', '食指', '拇指', '电子托架', '掌背框']
const axes = {
  iso: [-0.8, 1.3, 1.22],
  top: [0, 1, 0],
  side: [1, 0, 0],
  bottom: [0, -1, 0],
  front: [0, 0.16, -1],
}
function unpack(buf) {
  const info = new DataView(buf)
  if (
    info.getUint32(0, true) !== 0x46546c67 ||
    info.getUint32(4, true) !== 2 ||
    buf.byteLength !== info.getUint32(8, true)
  )
    throw Error('装配文件不完整')
  const bytes = info.getUint32(12, true),
    js = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 20, bytes)))
  const read = (index) => {
    const def = js.accessors[index],
      view = js.bufferViews[def.bufferView]
    const Type = { 5126: Float32Array, 5123: Uint16Array, 5125: Uint32Array }[def.componentType]
    return new Type(buf, bytes + 28 + view.byteOffset, view.byteLength / Type.BYTES_PER_ELEMENT)
  }
  return js.nodes.map((node) => {
    const geo = new T.BufferGeometry(),
      p = js.meshes[node.mesh].primitives[0],
      a = read(p.attributes.POSITION)
    for (let i = 0; i < a.length; i++) a[i] *= 1000
    geo.setAttribute('position', new T.BufferAttribute(a, 3))
    geo.setIndex(new T.BufferAttribute(read(p.indices), 1))
    geo.computeBoundingBox()
    const center = geo.boundingBox.getCenter(new T.Vector3())
    return { id: node.name, geo, center, ...node.extras }
  })
}
function offset(x, focus) {
  const group = x.group
  if (group <= 5) {
    const shift = group === 5 ? [-38, -15, -6] : [(2.5 - group) * 31, 3, -12]
    const part = x.id.split('_').at(-1).split('-'),
      order = Number(part[1])
    const cap = group === 5 ? [3, 5, 8, 12] : [2, 4, 7]
    const mag = x.kind === 'magnet',
      hall = x.kind === 'hall'
    const gap = new T.Vector3(...shift)
    if (focus === group) {
      gap.set(0, 0, 0)
      const v = group === 5 ? new T.Vector3(-0.23, -0.08, -1.05) : new T.Vector3(0, 0, -1)
      gap.addScaledVector(v, (order - (group === 5 ? 6 : 4)) * 11)
      if (cap.includes(order)) gap.add(new T.Vector3(-14, 14, 0))
      if (mag || hall) gap.add(new T.Vector3(mag ? 12 : 18, mag ? -11 : 13, 0))
    } else if (mag || hall) gap.y += mag ? 7 : 13
    return gap
  }
  if (group === 7) return new T.Vector3(0, x.id === '7-1' ? -19 : 0, 0)
  const shift =
    x.kind === 'r1'
      ? 50
      : x.kind === 'xiao'
        ? 76
        : x.kind === 'imu'
          ? 37
          : x.kind === 'green'
            ? 46
            : x.id === '6-1'
              ? 19
              : 71
  return new T.Vector3(x.id === '6-2' ? -18 : x.id === '6-3' ? 18 : 0, shift, x.kind === 'green' ? 10 : 0)
}
export async function makeAssembly(node, opts = {}) {
  const response = await fetch(new URL('./R73.glb', import.meta.url))
  if (!response.ok) throw Error('无法载入装配图')
  const entries = unpack(await response.arrayBuffer())
  const gl = new T.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: !!opts.capture })
  gl.setPixelRatio(opts.dpr || Math.min(devicePixelRatio, 2))
  gl.outputColorSpace = T.SRGBColorSpace
  gl.domElement.setAttribute('aria-label', 'R7.3 右手装配模型，拖动旋转，滚轮缩放')
  node.appendChild(gl.domElement)
  const scene = new T.Scene(),
    cam = new T.OrthographicCamera(-1, 1, 1, -1, 0.1, 3000)
  const controls = new OrbitControls(cam, gl.domElement)
  controls.enableDamping = false
  controls.enablePan = true
  controls.minZoom = 0.42
  controls.maxZoom = 14
  let focus = 0,
    isolated = false,
    current = '',
    t = 0,
    view = 'iso',
    hardware = true,
    footprint = null
  const shot = () => gl.render(scene, cam)
  const light = (pos, color, power) => {
    const l = new T.DirectionalLight(color, power)
    l.position.set(...pos)
    scene.add(l)
  }
  light([-330, 340, 155], 0xfff8eb, 1.83)
  light([180, 190, -300], 0xd4f3ff, 1.25)
  light([-40, -250, -45], 0xffffff, 0.56)
  scene.add(new T.HemisphereLight(0xfffcf2, 0xd7e9ef, 1.49))
  const edgeColor = 0x203535
  for (const x of entries) {
    x.base = new T.Color(x.color)
    x.mesh = new T.Mesh(
      x.geo,
      new T.MeshStandardMaterial({
        color: x.base,
        metalness: 0.08,
        roughness: 0.7,
        flatShading: true,
        side: T.DoubleSide,
        polygonOffset: true,
        polygonOffsetFactor: 1,
        polygonOffsetUnits: 1,
      }),
    )
    x.mesh.userData.part = x
    if (
      x.kind === 'print' ||
      x.kind === 'green' ||
      x.kind === 'xiao' ||
      x.kind === 'imu' ||
      x.kind === 'magnet' ||
      x.kind === 'hall' ||
      x.id === 'R1_PCB'
    ) {
      const edges = new T.EdgesGeometry(x.geo, 36)
      x.outline = new T.LineSegments(
        edges,
        new T.LineBasicMaterial({
          color: edgeColor,
          transparent: true,
          opacity: 0.32,
          depthWrite: false,
        }),
      )
      x.outline.renderOrder = 2
      x.mesh.add(x.outline)
    }
    scene.add(x.mesh)
  }
  function style() {
    for (const x of entries) {
      const selected = x.id === current
      const enabled = !focus || focus === x.group
      x.mesh.visible = enabled && (hardware || x.kind === 'print') && (!isolated || selected)
      x.mesh.material.color.copy(selected ? new T.Color('#f37b38') : x.base)
      if (x.outline) x.outline.material.opacity = selected ? 0.52 : 0.32
      x.mesh.position.copy(offset(x, focus)).multiplyScalar(t)
    }
  }
  function update() {
    const w = node.clientWidth,
      h = node.clientHeight
    if (!w || !h || !footprint) return
    gl.setSize(w, h, false)
    const { right, top, scale } = footprint
    const half = Math.max(top, (right * h) / w, 1) * scale
    cam.left = (-half * w) / h
    cam.right = -cam.left
    cam.top = half
    cam.bottom = -half
    cam.updateProjectionMatrix()
    shot()
  }
  function fit(angle = view, pad = 1.13) {
    view = angle
    if(angle==='iso'&&focus>0&&focus<=5)angle=focus===5?[1,1.08,-.65]:[1,.51,.28]
    const dir = new T.Vector3(...(Array.isArray(angle) ? angle : axes[angle])).normalize()
    const up = Math.abs(dir.y) > 0.999 ? new T.Vector3(0, 0, dir.y > 0 ? -1 : 1) : new T.Vector3(0, 1, 0)
    const right = new T.Vector3().crossVectors(up, dir).normalize()
    const vertical = new T.Vector3().crossVectors(dir, right).normalize()
    const v = new T.Vector3(),
      coord = new T.Vector3(),
      mins = new T.Vector3(Infinity, Infinity, Infinity),
      maxs = mins.clone().negate()
    for (const x of entries) {
      if (!x.mesh.visible) continue
      const pts = x.geo.attributes.position
      for (let i = 0; i < pts.count; i++) {
        v.fromBufferAttribute(pts, i).add(x.mesh.position)
        coord.set(v.dot(right), v.dot(vertical), v.dot(dir))
        mins.min(coord)
        maxs.max(coord)
      }
    }
    if (!Number.isFinite(mins.x)) return
    const mid = mins.clone().lerp(maxs, 0.5)
    const center = right
      .clone()
      .multiplyScalar(mid.x)
      .addScaledVector(vertical, mid.y)
      .addScaledVector(dir, mid.z)
    footprint = { right: (maxs.x - mins.x) / 2, top: (maxs.y - mins.y) / 2, scale: pad }
    cam.zoom = 1
    controls.target.copy(center)
    cam.position.copy(center).addScaledVector(dir, 700)
    cam.up.set(0, 1, 0)
    // Near-pole views are expressed as a small polar offset for OrbitControls.
    if (Math.abs(dir.y) > 0.999) cam.position.z += 0.01
    cam.lookAt(center)
    controls.update()
    update()
  }
  function configure(args = {}) {
    if (args.group !== undefined) focus = args.group
    if (args.id !== undefined) current = args.id
    if (args.only !== undefined) isolated = !!args.only
    if (args.hardware !== undefined) hardware = !!args.hardware
    if (args.distance !== undefined) t = args.distance
    style()
    if (args.fit !== false) fit(args.view ?? view, args.pad)
    else shot()
  }
  controls.addEventListener('change', shot)
  new ResizeObserver(update).observe(node)
  const hit = new T.Raycaster(),
    ndc = new T.Vector2()
  let start
  gl.domElement.addEventListener('pointerdown', (e) => {
    start = [e.clientX, e.clientY]
  })
  gl.domElement.addEventListener('pointerup', (e) => {
    if (!start || Math.hypot(e.clientX - start[0], e.clientY - start[1]) > 4 || e.button !== 0) return
    const r = gl.domElement.getBoundingClientRect()
    ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1)
    hit.setFromCamera(ndc, cam)
    const result = hit.intersectObjects(
      entries.filter((x) => x.mesh.visible).map((x) => x.mesh),
      false,
    )[0]
    if (result) opts.pick?.(result.object.userData.part)
  })
  configure()
  return { configure, fit, entries, gl, cam, shot, controls }
}
