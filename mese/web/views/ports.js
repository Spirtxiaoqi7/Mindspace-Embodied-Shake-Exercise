/* Schematic roles on the reconstructed finger. Labels remain tied to physical ports. */
import * as T from '/vendor/three.module.js'
import { $, store, portName, setPort } from '../core.js'

export function roleOverlay() {
  const pane = document.createElement('div')
  pane.id = 'sensorOverlay'
  pane.hidden = true
  $('#stage').appendChild(pane)
  let previous = ''
  let tags = []
  const a = new T.Vector3(),
    b = new T.Vector3()
  return (camera, mode, frame, width, height) => {
    pane.hidden = mode !== 'wearer' || !store.showPorts
    if (pane.hidden) return
    const map = frame.input.mapping
    const index = map.indexOf(store.port)
    const first = index >= 12 ? 12 : Math.floor(index / 3) * 3
    const digit = first === 12 ? 0 : 4 - first / 3
    const thumb = digit === 0
    const ref = frame.wearer.points
    const names = thumb ? ['横摆', '屈伸', '第一指托', '第二指托'] : ['横摆', '近端', '指托']
    const key = [first, ...map].join('-')
    if (previous !== key) {
      previous = key
      pane.replaceChildren()
      const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg')
      pane.appendChild(svg)
      tags = names.map((label, i) => {
        const port = map[first + i]
        const button = document.createElement('button')
        button.innerHTML = `<b>${portName(port)}</b><span>${label}</span>`
        button.dataset.pickPort = port
        button.title = '选择 ' + portName(port) + ' · 联动示意'
        button.addEventListener('click', () => setPort(port))
        const guide = document.createElementNS(svg.namespaceURI, 'g')
        const line = document.createElementNS(svg.namespaceURI, 'path')
        const dot = document.createElementNS(svg.namespaceURI, 'circle')
        guide.append(line, dot)
        svg.append(guide)
        pane.appendChild(button)
        return { port, button, guide, line, dot }
      })
    }
    const narrow = width < 570
    const startY = height > 470 ? 202 : Math.min(height * 0.42, 167)
    const step = Math.max(32, Math.min(49, (height - startY - 80) / tags.length))
    const x0 = width > 720 ? 26 : 14,
      labelW = narrow ? 51 : thumb ? 112 : 91
    const anchors = thumb ? [0.04, 0.92, 1.66, 2.52] : [0.02, 0.66, 2.39]
    for (const [i, t] of tags.entries()) {
      const u = anchors[i],
        j = Math.floor(u)
      const idx = 1 + digit * 4 + j
      const x = ref[idx],
        y = ref[idx + 1]
      a.set(x[0], -x[2], x[1])
        .lerp(b.set(y[0], -y[2], y[1]), u - j)
        .multiplyScalar(0.001)
        .project(camera)
      const tx = ((1 + a.x) * width) / 2,
        ty = ((1 - a.y) * height) / 2
      const lx = x0 + labelW,
        ly = startY + (tags.length - 1 - i) * step + 12
      const active = store.port === t.port
      t.button.style.cssText = `top:${ly - 14}px;left:${x0}px;width:${labelW}px`
      t.button.setAttribute('aria-pressed', active)
      t.guide.setAttribute('class', active ? 'selected' : '')
      t.guide.style.display = a.z > 1 || a.z < -1 || tx < lx + 18 || ty < 0 || ty > height ? 'none' : ''
      const elbow = lx + (tx - lx) * 0.37
      t.line.setAttribute('d', `M ${lx} ${ly} H ${elbow} L ${tx - 9} ${ty} H ${tx}`)
      t.dot.setAttribute('cx', tx)
      t.dot.setAttribute('cy', ty)
      t.dot.setAttribute('r', active ? 5.3 : 3.5)
    }
  }
}
