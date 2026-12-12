/**
 * Exercise MESE's actual Three.js scene without a GPU or a serial device.
 * Run through python -m mese.hand.collision_visual from the project root.
 */
import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import { registerHooks } from 'node:module'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'

const { cfg, frames, threshold } = JSON.parse(readFileSync(0, 'utf8'))
const vendor = ['mese/web/vendor', 'mese/hand/web/vendor', 'mese/vendor']
  .map((dir) => resolve(dir, 'three.module.js'))
  .find(existsSync)
assert(vendor, 'Missing local Three.js module')
registerHooks({
  resolve(id, context, next) {
    if (id === '/vendor/three.module.js') {
      return { url: pathToFileURL(vendor).href, shortCircuit: true }
    }
    return next(id, context)
  },
})

// Match the application's local /model/ routes. No network is used.
globalThis.fetch = async (path) => {
  const match = /^\/model\/([a-z0-9_]+\.(?:mesh|json))$/i.exec(path)
  assert(match, 'Unexpected asset route ' + path)
  return new Response(readFileSync(resolve('mese/hand/model', match[1])))
}
const T = await import('/vendor/three.module.js')
const { makeBench } = await import(pathToFileURL(resolve('mese/web/views/bench.js')).href)
const bench = await makeBench(cfg)
const group = bench.group
const links = new Map(group.children.filter((x) => x.userData.link).map((x) => [x.userData.link, x]))
const items = group.children.filter((x) => x.children.some((y) => y.userData.item))
assert.equal(links.size, cfg.links.length)
assert.equal(items.length, Object.keys(cfg.specs).length)
group.updateMatrixWorld(true)

function triangles(mesh) {
  const {
    index,
    attributes: { position },
  } = mesh.geometry
  const vertices = Array.from({ length: position.count }, (_, i) =>
    new T.Vector3().fromBufferAttribute(position, i).applyMatrix4(mesh.matrixWorld),
  )
  const get = (i) => vertices[index ? index.getX(i) : i]
  const result = []
  for (let i = 0; i < (index || position).count; i += 3) {
    result.push(new T.Triangle(get(i), get(i + 1), get(i + 2)))
  }
  return result
}

// Cache triangles while the body transforms are still identity.
const surfaces = new Map()
for (const link of links.values()) {
  if (!surfaces.has(link.geometry)) surfaces.set(link.geometry, triangles(link))
}
const objectSurfaces = new Map(
  items.map((item) => [item, item.children.filter((x) => x.userData.item).flatMap(triangles)]),
)
const temp = new T.Vector3()
function nearest(point, body, faces) {
  const p = body.worldToLocal(point.clone())
  let best = Infinity
  for (const face of faces) {
    face.closestPointToPoint(p, temp)
    best = Math.min(best, p.distanceToSquared(temp))
  }
  return Math.sqrt(best) * 1000
}
function dimensions(mesh) {
  const box = new T.Box3()
  for (const child of mesh.children.filter((x) => x.userData.item)) {
    box.expandByObject(child, true)
  }
  return box.getSize(new T.Vector3()).multiplyScalar(1000).toArray()
}
const sizes = new Map(items.map((x) => [x, dimensions(x)]))
const overlay = [...links.values(), ...items].flatMap((x) =>
  x.children.filter((y) => y.material?.wireframe),
)
const contactMarkers = () =>
  group.children.filter((x) => x.isGroup && x.visible && x.children[1]?.type === 'ArrowHelper')
const result = {
  node: process.version,
  three: T.REVISION,
  frames: frames.length,
  loadedHullMeshes: overlay.length,
  markerCount: 0,
  maxNormalError: 0,
  cases: {},
}

for (const frame of frames) {
  bench.update(frame, true, true)
  group.updateMatrixWorld(true)
  assert(
    overlay.every((x) => x.visible),
    'A collision mesh did not appear',
  )
  const visible = items.filter((x) => x.visible)
  assert.equal(visible.length, 1, 'Exactly one test object must be visible')
  const item = visible[0]
  const row = (result.cases[frame.item] ??= {
    sizeWithDecorationMm: sizes.get(item),
    frames: 0,
    objectDistancesMm: [],
    handDistancesMm: [],
  })
  row.frames++
  const markers = contactMarkers()
  assert.equal(markers.length, frame.contactPoints.length)
  for (const [name, link] of links) {
    assert.equal(link.material.emissive.getHex() !== 0, frame.contactLinks.includes(name))
  }
  for (const [i, contact] of frame.contactPoints.entries()) {
    const marker = markers[i]
    const point = new T.Vector3(...contact.p)
    assert(marker.position.distanceTo(point) < 1e-8)
    const arrow = marker.children[1]
    assert.equal(arrow.visible, contact.forceN >= (contact.kind === 'support' ? 0.0001 : threshold))
    const dir = new T.Vector3(0, 1, 0).applyQuaternion(arrow.quaternion)
    const diff = dir.distanceTo(new T.Vector3(...contact.normal).normalize())
    result.maxNormalError = Math.max(result.maxNormalError, diff)
    result.markerCount++
    if (contact.kind !== 'grip' || contact.forceN < threshold) continue
    const link = links.get((contact.a === 'item' ? contact.b : contact.a).split('__')[0])
    assert(link, 'Missing contact link')
    row.objectDistancesMm.push(nearest(point, item, objectSurfaces.get(item)))
    row.handDistancesMm.push(nearest(point, link, surfaces.get(link.geometry)))
  }
  bench.update(frame, false, false)
  assert.equal(contactMarkers().length, 0, 'A marker survived hiding contacts')
  assert(
    overlay.every((x) => !x.visible),
    'A collision mesh survived hiding the overlay',
  )
}
assert(result.maxNormalError < 1e-5, 'Incorrect rendered normal')
process.stdout.write(JSON.stringify(result))
