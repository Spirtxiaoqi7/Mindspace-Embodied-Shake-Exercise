/* Continuous, deforming glove geometry in the wrist-local palm frame. */
import * as T from '/vendor/three.module.js'
const V = (x, y, z) => new T.Vector3(x, y, z)
const count = 24,
  turn = (2 * Math.PI) / count
function skin(n, color) {
  const tri = []
  for (let j = 0; j < n - 1; j++)
    for (let i = 0; i < count; i++) {
      const a = j * count + i,
        b = j * count + ((i + 1) % count)
      tri.push(a, b, b + count, a, b + count, a + count)
    }
  const geo = new T.BufferGeometry()
  geo.setAttribute('position', new T.BufferAttribute(new Float32Array(n * count * 3), 3))
  geo.setIndex(tri)
  const mesh = new T.Mesh(
    geo,
    new T.MeshStandardMaterial({ color, roughness: 0.63, metalness: 0.1, side: T.DoubleSide }),
  )
  mesh.frustumCulled = false
  mesh.castShadow = true
  mesh.receiveShadow = true
  return mesh
}
function writeRing(mesh, j, center, side, back, rx, ry, power = 1) {
  const a = mesh.geometry.attributes.position
  for (let i = 0; i < count; i++) {
    const c = Math.cos(i * turn),
      s = Math.sin(i * turn)
    const x = rx * Math.sign(c) * Math.pow(Math.abs(c), power),
      y = ry * Math.sign(s) * Math.pow(Math.abs(s), power)
    a.setXYZ(
      j * count + i,
      (center.x + side.x * x + back.x * y) * 0.001,
      (center.y + side.y * x + back.y * y) * 0.001,
      (center.z + side.z * x + back.z * y) * 0.001,
    )
  }
}
function finish(mesh) {
  mesh.geometry.attributes.position.needsUpdate = true
  mesh.geometry.computeVertexNormals()
  if (mesh.userData.link) mesh.geometry.computeBoundingSphere()
}
function palm(group) {
  const rings = [
    [-6, 0, 1, 0.6],
    [-5, 0, 22, 12],
    [0, 0, 24, 12],
    [14, -1, 24, 12],
    [30, 0.5, 32, 14.2],
    [42, 0, 38, 15.2],
    [55, 0, 39.4, 14],
    [70, 0, 39.3, 12],
    [77, 0, 38.5, 10.5],
    [82, 1, 35.8, 9],
    [86, 3, 32, 7.4],
    [89, 4, 22, 5.2],
    [90.8, 6, 12, 2],
    [91, 6, 1, 0.3],
  ]
  const mesh = skin(rings.length, 0x3c504f)
  rings.forEach(([z, x, w, h], j) => writeRing(mesh, j, V(x, 0, z), V(1, 0, 0), V(0, 1, 0), w, h, 0.78))
  finish(mesh)
  group.add(mesh)
  const cuff = new T.Mesh(
    new T.CylinderGeometry(0.025, 0.024, 0.013, 48).rotateX(Math.PI / 2).scale(1, 0.57, 1),
    new T.MeshStandardMaterial({ color: 0x172b3c, roughness: 0.7 }),
  )
  cuff.position.z = 0.0004
  cuff.castShadow = true
  group.add(cuff)
  const seam = new T.Mesh(
    new T.CylinderGeometry(0.0255, 0.0255, 0.0018, 48).rotateX(Math.PI / 2).scale(1, 0.57, 1),
    new T.MeshStandardMaterial({ color: 0x12a397, roughness: 0.5 }),
  )
  seam.position.z = 0.0048
  group.add(seam)
}
// Knit compression on either side of the interphalangeal bends.
const bands = [
  [0, 1],
  [0.3, 1.015],
  [0.64, 1],
  [0.78, 1],
  [0.795, 1.017],
  [0.834, 1.013],
  [0.851, 1],
  [1, 0.96],
  [1.24, 1],
  [1.51, 0.99],
  [1.66, 1],
  [1.681, 1.017],
  [1.74, 1.015],
  [1.76, 1],
  [2, 0.935],
  [2.25, 1],
  [2.49, 0.99],
  [2.66, 0.97],
  [2.79, 0.925],
  [2.89, 0.8],
  [2.955, 0.58],
  [2.995, 0.28],
  [3, 0.025],
]
function knit(mesh) {
  const attr = new T.BufferAttribute(new Float32Array(mesh.geometry.attributes.position.count * 3), 3)
  attr.array.fill(1)
  for (const [k, [position]] of bands.entries()) {
    const seam = (position > 0.78 && position < 0.851) || (position > 1.66 && position < 1.76)
    for (let i = 0; i < count; i++) {
      const shade = seam ? 0.47 : position > 2.66 ? 0.84 : 1
      attr.setXYZ((k + 1) * count + i, shade, shade, shade)
    }
  }
  mesh.geometry.setAttribute('color', attr)
  mesh.material.vertexColors = true
}
function tube(mesh, points, rad, thumb) {
  const axes = [0, 1, 2].map((j) => points[j + 1].clone().sub(points[j]).normalize())
  let side = thumb ? V(0.2, 1, -0.2) : V(1, 0, 0)
  const socket = points[0].clone().add(thumb ? V(-15, 3, -7) : V(0, 0, -12))
  writeRing(mesh, 0, socket, V(1, 0, 0), V(0, 1, 0), rad * 0.7, rad * 0.66)
  const radii = thumb ? [1.38, 1.07, 0.91, 0.78] : [1.04, 0.92, 0.78, 0.7]
  bands.forEach(([s, m], k) => {
    const segment = Math.min(2, Math.floor(s)),
      frac = s - segment
    const center = points[segment].clone().lerp(points[segment + 1], frac)
    const axis = axes[segment].clone()
    if (frac === 0 && segment > 0) axis.add(axes[segment - 1]).normalize()
    if (frac === 0 && segment === 0 && !thumb) axis.add(V(0, 0, 1)).normalize()
    side.addScaledVector(axis, -side.dot(axis)).normalize()
    const back = axis.clone().cross(side).normalize()
    const width = rad * (radii[segment] * (1 - frac) + radii[segment + 1] * frac) * m
    writeRing(mesh, k + 1, center, side, back, width, width * (frac === 0 ? 0.81 : 0.91), 0.9)
  })
  finish(mesh)
}
export function glove() {
  const group = new T.Group()
  palm(group)
  const fingers = [11.6, 9.25, 9.1, 8.9, 8.1].map((r, index) => {
    const mesh = skin(bands.length + 1, 0x3c504f)
    mesh.userData.link = 'digit-' + index
    knit(mesh)
    mesh.userData.radius = r
    group.add(mesh)
    return mesh
  })
  return {
    group,
    update(data, highlight) {
      if (!data) return
      const points = data.points.map(([x, y, z]) => V(x, -z, y))
      fingers.forEach((f, j) => {
        f.material.color.setHex(j === highlight ? 0x188c79 : 0x485c5d)
        tube(f, points.slice(1 + j * 4, 5 + j * 4), f.userData.radius, j === 0)
      })
    },
  }
}
