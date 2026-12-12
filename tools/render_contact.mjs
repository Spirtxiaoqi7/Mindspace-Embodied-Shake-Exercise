// Two cameras on one snapshot. Capture the live renderer and its contact highlighting.
import * as T from '/three.js'
import { createBody } from '/body/view.js'

export async function render({ spec, frames }) {
  const scene = new T.Scene()
  const renderer = new T.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true })
  renderer.shadowMap.enabled = true
  renderer.shadowMap.type = T.PCFSoftShadowMap
  const model = await createBody(T, scene, spec)
  const sky = new T.HemisphereLight(0xfffaf0, 0xacc5cf, 1.68)
  sky.position.set(0, 0, 1)
  scene.add(sky)
  function light(pos, power, col, shadows) {
    const key = new T.DirectionalLight(col, power)
    key.position.fromArray(pos)
    key.castShadow = shadows
    key.target.position.set(0.1, 0, 0.62)
    if (shadows) {
      Object.assign(key.shadow.camera, {
        top: 1.55,
        bottom: -1.55,
        left: -1.55,
        right: 1.55,
        near: 0.1,
        far: 10,
      })
      key.shadow.mapSize.set(2048, 2048)
      key.shadow.normalBias = 0.001
      key.shadow.bias = -0.00015
    }
    scene.add(key, key.target)
  }
  light([2, -3, 4], 2.42, 0xfffcf8, true)
  light([-2, 2, 1.5], 2.6, 0xbcece9, false)
  const plane = new T.Mesh(
    new T.PlaneGeometry(5, 5),
    new T.ShadowMaterial({ opacity: 0.18, color: 0x264042 }),
  )
  plane.receiveShadow = true
  plane.position.z = -0.004
  scene.add(plane)
  const grid = new T.GridHelper(3, 30, 0x8eaba8, 0x9bb7b1)
  grid.rotation.x = Math.PI / 2
  grid.position.z = -0.005
  grid.material.transparent = true
  grid.material.opacity = 0.26
  scene.add(grid)
  const canvas = document.createElement('canvas')
  canvas.width = 1600
  canvas.height = 880
  const ctx = canvas.getContext('2d')
  const field = ctx.createLinearGradient(0, 0, 300, 880)
  field.addColorStop(0, '#f1f3ed')
  field.addColorStop(1, '#dce9e5')
  function draw(cx, cy, w, h, look, vector, height, bg) {
    const width = (w * height) / h
    const cam = new T.OrthographicCamera(-width / 2, width / 2, height / 2, -height / 2, 0.01, 8)
    cam.up.set(0, 0, 1)
    cam.position.fromArray(look).add(new T.Vector3(...vector))
    cam.lookAt(...look)
    cam.updateMatrixWorld()
    renderer.setSize(w, h)
    renderer.render(scene, cam)
    ctx.fillStyle = bg
    ctx.fillRect(cx, cy, w, h)
    ctx.drawImage(renderer.domElement, cx, cy)
    return (p) => {
      const v = new T.Vector3(...p).project(cam)
      return [cx + (w * (1 + v.x)) / 2, cy + (h * (1 - v.y)) / 2]
    }
  }
  const result = []
  for (const shot of frames) {
    model.update(shot)
    grid.visible = plane.visible = true
    const at = draw(0, 0, 673, 880, [0.16, 0, 0.656], [1.7, -2.8, 0.62], 1.61, field)
    grid.visible = plane.visible = false
    draw(675, 0, 925, 880, [0.39, -0.236, 0.79], [0.5, -2.6, 1.25], 0.273, '#f4f4ed')
    ctx.fillStyle = '#fffcf5'
    ctx.fillRect(673, 0, 2, 880)
    const [x, y] = at([0.43, -0.23, 0.78])
    ctx.lineWidth = 2.5
    ctx.strokeStyle = '#bd490e'
    for (const a of [-1, 1])
      for (const b of [-1, 1]) {
        ctx.beginPath()
        ctx.moveTo(x + 58 * a, y + 74 * b)
        ctx.lineTo(x + 82 * a, y + 74 * b)
        ctx.lineTo(x + 82 * a, y + 50 * b)
        ctx.stroke()
      }
    ctx.setLineDash([6, 8])
    ctx.lineWidth = 2
    ctx.beginPath()
    ctx.moveTo(x + 86, y)
    ctx.lineTo(668, y)
    ctx.stroke()
    ctx.setLineDash([])
    ctx.fillStyle = '#244744'
    ctx.font = '600 22px Consolas, monospace'
    ctx.fillText('A   /   G1', 36, 51)
    ctx.fillText('B   /   O6', 712, 51)
    ctx.textAlign = 'right'
    ctx.fillText(shot.time.toFixed(3) + ' s', 1564, 51)
    ctx.textAlign = 'left'
    result.push(canvas.toDataURL('image/png'))
  }
  model.dispose()
  renderer.dispose()
  return result
}
