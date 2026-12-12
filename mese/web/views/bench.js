import * as T from '/vendor/three.module.js'
import { workpiece, extruded, loadSurface, part, surface, setPose } from './objects.js'

const get = async (name) => {
  const r = await fetch('/model/' + name + '.json')
  if (!r.ok) throw Error('模型文件缺失 ' + name)
  return r.json()
}
function hullGeometry(data) {
  const geom = new T.BufferGeometry()
  geom.setAttribute('position', new T.Float32BufferAttribute(data.vertices.flat(), 3))
  geom.setIndex(data.triangles.flat())
  return geom
}
function hulls(data, links, bones, objects) {
  const material = new T.MeshBasicMaterial({
    color: 0x118978,
    wireframe: true,
    transparent: true,
    opacity: 0.38,
    depthWrite: false,
  })
  const all = []
  const add = (parent, geometry, at = [0, 0, 0]) => {
    const mesh = new T.Mesh(geometry, material)
    mesh.position.fromArray(at)
    mesh.visible = false
    mesh.renderOrder = 3
    parent.add(mesh)
    all.push(mesh)
  }
  links.forEach((name, i) => {
    for (const key of data.components[name] || [data.links[name]])
      add(bones[i], hullGeometry(data.parts[key]))
  })
  for (const [name, shapes] of Object.entries(data.objects)) {
    for (const { kind, size, at } of shapes) {
      const shape =
        kind === 'box'
          ? new T.BoxGeometry(...size.map((n) => n * 2))
          : kind === 'sphere'
            ? new T.SphereGeometry(size[0], 14, 10)
            : extruded(size[0], size[0], size[1] * 2, 32)
      add(objects[name], shape, at)
    }
  }
  const skin = [...bones]
  for (const obj of Object.values(objects))
    obj.traverse((x) => {
      if (x.userData.item) skin.push(x)
    })
  let last = false
  return (visible) => {
    if (visible === last) return
    for (const mesh of all) mesh.visible = visible
    for (const { material: m } of skin) {
      m.transparent = visible
      m.depthWrite = !visible
      m.opacity = visible ? 0.2 : 1
      m.needsUpdate = true
    }
    last = visible
  }
}
function contacts(group) {
  const points = []
  const shape = new T.SphereGeometry(0.0025, 12, 10)
  const colors = { grip: 0xf46129, self: 0xd43d65, support: 0x197db2, bench: 0xe79826 }
  return (list, visible) => {
    for (const marker of points) marker.visible = false
    if (!visible) return
    for (const [i, c] of list.entries()) {
      if (!points[i]) {
        const marker = new T.Group()
        const bubble = new T.Mesh(shape, new T.MeshBasicMaterial({ depthTest: false, depthWrite: false }))
        bubble.renderOrder = 6
        const axis = new T.ArrowHelper(
          new T.Vector3(0, 0, 1),
          new T.Vector3(),
          0.008,
          0xfe6627,
          0.003,
          0.0018,
        )
        axis.line.renderOrder = axis.cone.renderOrder = 5
        axis.line.material.depthTest = axis.cone.material.depthTest = false
        marker.add(bubble, axis)
        group.add(marker)
        points.push(marker)
      }
      const m = points[i],
        [bubble, axis] = m.children
      m.position.fromArray(c.p)
      m.visible = true
      const loaded = c.forceN >= (c.kind === 'support' ? 0.0001 : 0.01)
      bubble.material.color.setHex(loaded ? colors[c.kind] : 0x87908d)
      bubble.scale.setScalar(loaded ? 0.6 + Math.min(c.forceN, 12) / 20 : 0.32)
      axis.visible = loaded
      axis.setDirection(new T.Vector3(...c.normal).normalize())
      axis.setLength(0.008 + Math.min(c.forceN, 12) * 0.001, 0.003, 0.002)
      axis.setColor(bubble.material.color)
    }
  }
}
export async function makeBench(cfg) {
  const [data, collision] = await Promise.all([get('meshes'), get('collision')])
  const shapes = Object.fromEntries(
    await Promise.all(
      Object.entries(data.parts).map(async ([name, meta]) => [name, await loadSurface(name, meta)]),
    ),
  )
  const group = new T.Group()
  const items = Object.fromEntries(
    Object.entries(cfg.specs).map(([name, spec]) => {
      const obj = workpiece(name, spec)
      group.add(obj)
      return [name, obj]
    }),
  )
  const bones = cfg.links.map((name) => {
    const distal = name.endsWith('distal'),
      base = name === 'rh_hand_base_link'
    const color = base ? 0x314241 : distal ? 0x465958 : name.endsWith('base2') ? 0x485352 : 0xdcded8
    const obj = part(
      group,
      shapes[data.links[name]],
      surface(color, base ? 0.48 : 0.29, base ? 0.4 : 0.36),
    )
    obj.userData = { link: name, color }
    return obj
  })
  const setHulls = hulls(collision, cfg.links, bones, items)
  const setContacts = contacts(group)
  return {
    group,
    update(world, hullVisible, pointVisible) {
      for (const [name, obj] of Object.entries(items)) obj.visible = name === world.item
      setPose(items[world.item], world.poses.at(-1))
      const touching = new Set(
        world.contactLinks ??
          world.contactPoints
            .filter((p) => p.kind === 'grip' && p.forceN >= 0.01)
            .flatMap((p) => [p.a, p.b])
            .map((name) => name.split('__')[0]),
      )
      bones.forEach((b, j) => {
        setPose(b, world.poses[j])
        const { link, color } = b.userData
        const touch = touching.has(link)
        b.material.color.setHex(touch ? 0x118373 : color)
        b.material.emissive.setHex(touch ? 0x07362f : 0)
      })
      setHulls(hullVisible)
      setContacts(world.contactPoints, pointVisible)
    },
  }
}
