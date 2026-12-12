import * as T from '/vendor/three.module.js'

const v = (x, y, z) => new T.Vector3(x, y, z)
const surface = (color, metalness = 0.1, roughness = 0.38) =>
  new T.MeshStandardMaterial({ color, metalness, roughness })
const extruded = (r1, r2, z, n = 64) => new T.CylinderGeometry(r1, r2, z, n).rotateX(Math.PI / 2)
function part(parent, geometry, mat, x = 0, y = 0, z = 0) {
  const m = new T.Mesh(geometry, mat)
  m.position.set(x, y, z)
  m.castShadow = true
  m.receiveShadow = true
  parent.add(m)
  return m
}
function softCircle() {
  const c = document.createElement('canvas')
  c.width = c.height = 256
  const g = c.getContext('2d'),
    r = g.createRadialGradient(128, 128, 0, 128, 128, 128)
  r.addColorStop(0, '#1a2e47cc')
  r.addColorStop(0.38, '#1a2e4777')
  r.addColorStop(1, '#1a2e4700')
  g.fillStyle = r
  g.fillRect(0, 0, 256, 256)
  return new T.CanvasTexture(c)
}
function environment() {
  const canvas = document.createElement('canvas')
  canvas.width = 768
  canvas.height = 384
  const ctx = canvas.getContext('2d')
  const g = ctx.createLinearGradient(0, 0, 0, 384)
  for (const [k, c] of [
    [0, '#fbfcff'],
    [0.35, '#c7d4e4'],
    [0.51, '#445069'],
    [0.52, '#d7e1ed'],
    [1, '#8fa5bc'],
  ])
    g.addColorStop(k, c)
  ctx.fillStyle = g
  ctx.fillRect(0, 0, 768, 384)
  for (const [x, y, w, h] of [
    [0, 18, 130, 130],
    [212, 100, 24, 160],
    [300, 10, 218, 122],
    [615, 98, 36, 212],
  ]) {
    ctx.fillStyle = '#ffffff'
    ctx.fillRect(x, y, w, h)
  }
  const map = new T.CanvasTexture(canvas)
  map.mapping = T.EquirectangularReflectionMapping
  map.colorSpace = T.SRGBColorSpace
  return map
}
function benchGrid() {
  const g = new T.PlaneGeometry(1.75, 1.75)
  const m = new T.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    vertexShader:
      'varying vec2 p; void main(){p=position.xy;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}',
    fragmentShader: `varying vec2 p;
    void main(){
      vec2 q=p/.025;
      vec2 z=abs(fract(q-.5)-.5)/max(fwidth(q),vec2(.0001));
      float a=1.-min(min(z.x,z.y),1.);
      float fade=1.-smoothstep(.06,.32,length(p));
      gl_FragColor=vec4(.31,.35,.32,.14*fade*a);
    }`,
  })
  const grid = new T.Mesh(g, m)
  grid.renderOrder = -2
  return grid
}
function roundedBox(s) {
  // Keep the beveled shell inside the analytic collider, including its corners.
  const [x, y, z] = s,
    r = 0.00035,
    b = 0.00024,
    w = x - b,
    h = y - b,
    shape = new T.Shape()
  shape.moveTo(-w, -h + r)
  shape.quadraticCurveTo(-w, -h, -w + r, -h)
  shape.lineTo(w - r, -h)
  shape.quadraticCurveTo(w, -h, w, -h + r)
  shape.lineTo(w, h - r)
  shape.quadraticCurveTo(w, h, w - r, h)
  shape.lineTo(-w + r, h)
  shape.quadraticCurveTo(-w, h, -w, h - r)
  shape.closePath()
  return new T.ExtrudeGeometry(shape, {
    depth: 2 * (z - b),
    bevelThickness: b,
    bevelSize: b,
    bevelSegments: 4,
    curveSegments: 5,
  }).translate(0, 0, b - z)
}
function workpiece(name, spec) {
  const group = new T.Group(),
    [r, h, z] = spec.size
  const bronze = surface(0xee7828, 0.27, 0.29),
    aluminum = surface(0xc5cbd0, 0.83, 0.26),
    white = surface(0xffe6af, 0.12, 0.43)
  if (name === 'can') {
    // Match the analytic sidewall. The top pull and bottom rim fit within ±h.
    part(group, extruded(r, r, 2 * (h - 0.0011), 96), bronze)
    for (const dir of [-1, 1]) {
      part(group, extruded(r * 0.94, r * 0.94, 0.00055, 96), aluminum, 0, 0, dir * (h - 0.00095))
      part(group, new T.TorusGeometry(r * 0.92, 0.001, 12, 96), aluminum, 0, 0, dir * (h - 0.001))
      part(group, extruded(r + 0.00001, r + 0.00001, 0.001, 96), white, 0, 0, dir * (h - 0.009))
    }
    const lid = part(
      group,
      new T.TorusGeometry(0.0065, 0.0013, 12, 48),
      surface(0x858f99, 0.84, 0.21),
      0,
      -0.002,
      h - 0.00045,
    )
    lid.scale.set(0.74, 1.2, 0.32)
    part(group, extruded(0.0024, 0.0024, 0.0006, 32), aluminum, 0, 0.002, h - 0.00042)
    part(group, new T.TorusGeometry(0.015, 0.0003, 8, 64), aluminum, 0, 0, h - 0.00053)
  } else if (name === 'box') {
    part(group, roundedBox(spec.size), surface(0xf29242, 0.05, 0.6))
    part(group, roundedBox([r + 0.00001, h + 0.00001, z * 0.2]), white, 0, 0, 0.016)
    for (const delta of [-0.018, 0.018])
      part(group, new T.BoxGeometry(0.0007, 0.036, 0.00015), white, delta, 0, z - 0.000065)
  } else {
    part(group, new T.SphereGeometry(r, 96, 64), surface(0xeb7826, 0.03, 0.52))
    // Paint two spherical bands instead of adding raised toroidal ridges.
    const width = 0.0009 / r,
      start = Math.acos(0.493) - width / 2
    for (const delta of [-0.55, 0.55]) {
      const arc = new T.SphereGeometry(r + 0.00002, 128, 4, 0, Math.PI * 2, start, width)
      part(group, arc.rotateX(Math.PI / 2).rotateY(delta), white)
    }
  }
  group.traverse((o) => {
    if (o.isMesh) o.userData.item = true
  })
  return group
}
async function loadSurface(key, partData) {
  const response = await fetch('/model/' + key + '.mesh')
  if (!response.ok) throw Error('模型文件不存在')
  const raw = await response.arrayBuffer()
  const geo = new T.BufferGeometry()
  geo.setAttribute('position', new T.BufferAttribute(new Float32Array(raw, 0, partData.vertices * 3), 3))
  geo.setIndex(new T.BufferAttribute(new Uint32Array(raw, partData.vertices * 12), 1))
  geo.computeVertexNormals()
  geo.computeBoundingSphere()
  return geo
}
function setPose(obj, p) {
  obj.position.set(p[0], p[1], p[2])
  obj.quaternion.set(p[4], p[5], p[6], p[3]).normalize()
}

export { v, surface, extruded, part, softCircle, environment, benchGrid, workpiece, setPose, loadSurface }
