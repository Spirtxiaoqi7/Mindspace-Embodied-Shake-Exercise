// World-space, metre-scaled poses come from the same MuJoCo model as the contacts.
// The caller supplies THREE and owns the scene, camera, environment and render loop.
async function fetchAsset(url, kind = 'json') {
  const response = await fetch(url)
  if (!response.ok) throw new Error('MESE body ' + response.status + ' ' + url)
  return response[kind]()
}

function geometry(T, buffer, { offset = 0, vertices, triangles }) {
  const data = new T.BufferGeometry()
  const coords = new Float32Array(buffer, offset, vertices * 3)
  const indices = new Uint32Array(buffer, offset + coords.byteLength, triangles * 3)
  data.setAttribute('position', new T.BufferAttribute(coords, 3))
  data.setIndex(new T.BufferAttribute(indices, 1))
  data.computeVertexNormals()
  data.computeBoundingSphere()
  return data
}

function finish(T) {
  const pbr = (color, roughness, metalness) => new T.MeshStandardMaterial({ color, roughness, metalness })
  return {
    shell: pbr(0xe7e6df, 0.45, 0.23),
    metal: pbr(0xb9c2c1, 0.37, 0.57),
    carbon: pbr(0x273337, 0.55, 0.19),
    boot: pbr(0x303a40, 0.65, 0.08),
    glass: pbr(0x18272e, 0.22, 0.42),
    scanner: pbr(0x183137, 0.28, 0.35),
    lens: pbr(0x0b161b, 0.13, 0.39),
    led: new T.MeshStandardMaterial({
      color: 0x32b39b,
      emissive: 0x15cabe,
      emissiveIntensity: 1.15,
    }),
    accent: pbr(0x28b1a0, 0.32, 0.36),
    finger: pbr(0x39464c, 0.56, 0.18),
    contact: pbr(0x11a390, 0.5, 0.18),
  }
}

// Menagerie ships the head frame with empty sensor recesses. These visual
// inserts stay inside its existing contact hull, with no synthetic observations.
function optics(T, head, attach) {
  const frame = head.link
  const [x, y, z] = head.pos
  const cylinder = (top, bottom, height, surface, name, horizontal = false) => {
    const shape = new T.CylinderGeometry(top / 1000, bottom / 1000, height / 1000, 48)
    const part = attach(frame, shape, surface, name)
    if (horizontal) part.rotation.z = -Math.PI / 2
    else part.rotation.x = Math.PI / 2
    return part
  }
  // Rounded scanner with a narrow azimuth stripe and a recessed stereo pair.
  for (const [bottom, top, lo, hi, surface] of [
    [28, 40, 383, 399, 'carbon'],
    [40, 41, 399, 405, 'metal'],
    [41, 42, 405, 408, 'lens'],
    [42, 42, 408, 424, 'scanner'],
    [42, 42, 424, 426, 'led'],
    [42, 42, 426, 449, 'scanner'],
    [42, 43, 449, 452, 'lens'],
    [43, 45, 452, 462, 'carbon'],
  ]) {
    const ring = cylinder(top, bottom, hi - lo, surface, 'scanner-' + lo)
    ring.position.set(x - 0.003, y, z + (hi + lo) / 2000)
  }
  for (const side of [-1, 1]) {
    for (const [radius, back, front, surface] of [
      [7, 45, 60, 'carbon'],
      [5.2, 60, 60.5, 'metal'],
      [4.5, 60.5, 61, 'lens'],
      [2.4, 61, 61.2, 'scanner'],
    ]) {
      const lens = cylinder(radius, radius, front - back, surface, 'optic-' + side + '-' + radius, true)
      lens.position.set(x + (front + back) / 2000, y + side * 0.024, z + 0.474)
    }
  }
}

function finishOf(part) {
  const { name, material } = part
  if (name === 'head_link') return 'glass'
  if (name === 'left_rubber_hand' || name.endsWith('ankle_roll_link')) return 'boot'
  if (name === 'right_wrist_yaw_link') return 'accent'
  if (
    material === 'black' ||
    /(elbow|shoulder_pitch|ankle_pitch|waist_roll|wrist_pitch)_link$/.test(name)
  ) {
    return 'carbon'
  }
  if (/(waist_yaw|wrist_yaw|hip_roll|shoulder_roll)_link$/.test(name)) return 'metal'
  return 'shell'
}

async function handData() {
  const meta = await fetchAsset('/model/meshes.json')
  const files = await Promise.all(
    Object.keys(meta.parts).map(async (key) => [
      key,
      await fetchAsset('/model/' + key + '.mesh', 'arrayBuffer'),
    ]),
  )
  return { meta, files }
}

// Exact metric cylinder. Height only scales the exposed part above the floor.
function makeFixture(T, group, resources) {
  const post = new T.Group()
  post.name = 'fixture'
  post.visible = false
  group.add(post)
  const shaft = new T.MeshStandardMaterial({ color: 0x647679, roughness: 0.48, metalness: 0.32 })
  const band = new T.MeshStandardMaterial({ color: 0xe9a456, roughness: 0.47, metalness: 0.18 })
  const cap = new T.MeshStandardMaterial({ color: 0xefbd7e, roughness: 0.48 })
  const shape = new T.CylinderGeometry(1, 1, 1, 64)
  shape.rotateX(Math.PI / 2)
  for (const asset of [shaft, band, cap, shape]) resources.add(asset)
  const parts = [shaft, band, shaft, cap].map((material) => {
    const piece = new T.Mesh(shape, material)
    piece.castShadow = piece.receiveShadow = true
    post.add(piece)
    return piece
  })
  return ({ fixture: f, contacts = [], time = 0 }) => {
    post.visible = Boolean(f?.enabled)
    if (!post.visible) return
    post.position.set(f.x, f.y, 0)
    const heights = [0, f.height - 0.052, f.height - 0.03, f.height - 0.007, f.height]
    for (let i = 0; i < parts.length; i++) {
      parts[i].position.z = (heights[i] + heights[i + 1]) / 2
      parts[i].scale.set(f.radius, f.radius, heights[i + 1] - heights[i])
    }
    const touched = contacts.some((c) => (c.a === 'fixture' || c.b === 'fixture') && c.force_n >= 0.01)
    for (const m of [band, cap]) {
      m.emissive.setHex(touched ? 0xf87921 : 0x000000)
      m.emissiveIntensity = touched ? 0.68 + 0.15 * Math.sin(time * 10) : 0
    }
  }
}

export async function createBody(THREE, scene, spec) {
  const T = THREE
  const [visual, payload, hand] = await Promise.all([
    fetchAsset('/body/assets/visual.json'),
    fetchAsset('/body/assets/g1.mesh', 'arrayBuffer'),
    handData(),
  ])
  const group = new T.Group()
  group.name = 'MESE / G1 + O6'
  const frames = spec.links.map((name) => {
    const frame = new T.Group()
    frame.name = name
    group.add(frame)
    return frame
  })
  const byName = new Map(frames.map((frame) => [frame.name, frame]))
  const palette = finish(T)
  const resources = new Set(Object.values(palette))
  const updateFixture = makeFixture(T, group, resources)
  const surfaces = new Map()
  const highlights = new Map()
  const amber = new T.Color(0xef913e)
  const teal = new T.Color(0x10baaa)
  function highlight(base, onPost) {
    if (onPost && base === palette.finger) return palette.contact
    const id = base.id + (onPost ? 'p' : 's')
    if (!highlights.has(id)) {
      const shade = base.clone()
      const color = onPost ? teal : amber
      shade.color.lerp(color, 0.52)
      shade.emissive.copy(color)
      shade.emissiveIntensity = 0.12
      highlights.set(id, shade)
      resources.add(shade)
    }
    return highlights.get(id)
  }
  function attach(link, shape, surface, name = link) {
    const mesh = new T.Mesh(shape, palette[surface])
    mesh.name = name
    mesh.userData.link = link
    mesh.castShadow = mesh.receiveShadow = true
    byName.get(link).add(mesh)
    resources.add(shape)
    surfaces.set(name, { mesh, base: mesh.material })
    return mesh
  }
  for (const part of visual.parts) {
    const mesh = attach(part.link, geometry(T, payload, part), finishOf(part), part.name)
    const [w, x, y, z] = part.quat
    mesh.position.fromArray(part.pos)
    mesh.quaternion.set(x, y, z, w)
    if (part.name === 'head_link') optics(T, part, attach)
  }
  const shapes = new Map(hand.files.map(([key, data]) => [key, geometry(T, data, hand.meta.parts[key])]))
  for (const [link, key] of Object.entries(hand.meta.links)) {
    const distal = link.endsWith('_distal')
    attach(link, shapes.get(key), distal ? 'finger' : 'shell')
  }
  group.visible = false
  scene.add(group)

  function update(snapshot, handWorld) {
    // Use body poses even at the fingertips. The independent object bench has
    // different world coordinates and may have different active contacts.
    if (!snapshot?.poses || snapshot.poses.length !== frames.length) return
    for (let i = 0; i < frames.length; ++i) {
      const [x, y, z, qw, qx, qy, qz] = snapshot.poses[i]
      frames[i].position.set(x, y, z)
      frames[i].quaternion.set(qx, qy, qz, qw)
    }
    const contacts = snapshot.contacts || []
    updateFixture(snapshot)
    for (const { mesh, base } of surfaces.values()) mesh.material = base
    for (const c of contacts) {
      const pair = [c.a, c.b]
      if (c.force_n < 0.01) continue
      if (pair.includes('floor') && pair.some((n) => n.endsWith('_ankle_roll_link'))) continue
      for (const name of c.surfaces || pair) {
        const part = surfaces.get(name)
        if (part) part.mesh.material = highlight(part.base, pair.includes('fixture'))
      }
    }
    group.visible = true
  }
  function dispose() {
    group.removeFromParent()
    for (const resource of resources) resource.dispose()
    highlights.clear()
    surfaces.clear()
    resources.clear()
    group.clear()
  }
  return { group, update, dispose }
}
