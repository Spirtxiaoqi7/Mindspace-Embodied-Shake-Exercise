/* Indexed mesh rasterizer for laptops / embedded browsers without WebGL2.
   Uses the same robot & item poses, camera and meshes as the GPU path. */
import * as T from '/vendor/three.module.js'

export function cpuRenderer(canvas) {
  const ctx = canvas.getContext('2d'),
    buffer = document.createElement('canvas'),
    out = buffer.getContext('2d')
  const vp = new T.Matrix4(),
    transform = new T.Matrix4(),
    norm = new T.Matrix3()
  let w = 0,
    h = 0,
    z,
    pixels,
    image
  const cache = new WeakMap()
  function raster(m, V) {
    if (!m.visible || !m.parent.visible) return
    const g = m.geometry,
      P = g.attributes.position.array,
      N = g.attributes.normal.array,
      F = g.index?.array
    const B = transform.multiplyMatrices(vp, m.matrixWorld).elements
    const A = norm.getNormalMatrix(m.matrixWorld).elements
    const col = m.material.color.getHex(),
      R = col >> 16,
      G = (col >> 8) & 255,
      L = col & 255
    for (let i = 0, k = 0; i < P.length; i += 3, k += 4) {
      const x = P[i],
        y = P[i + 1],
        a = P[i + 2]
      const iw = 1 / (B[3] * x + B[7] * y + B[11] * a + B[15])
      V[k] = (1 + iw * (B[0] * x + B[4] * y + B[8] * a + B[12])) * w * 0.5
      V[k + 1] = (1 - iw * (B[1] * x + B[5] * y + B[9] * a + B[13])) * h * 0.5
      V[k + 2] = iw
      const s = N[i],
        t = N[i + 1],
        r = N[i + 2]
      const nx = A[0] * s + A[3] * t + A[6] * r,
        ny = A[1] * s + A[4] * t + A[7] * r,
        nz = A[2] * s + A[5] * t + A[8] * r
      const dif = Math.max(0, -nx * 0.38 - ny * 0.5 + nz * 0.78)
      V[k + 3] =
        0.56 +
        0.52 * dif +
        0.18 * Math.max(0, ny + 0.4 * nz) +
        0.35 * Math.pow(Math.max(0, -nx * 0.31 - ny * 0.75 + nz * 0.58), 22)
    }
    const length = F ? F.length : P.length / 3
    for (let j = 0; j < length; j += 3) {
      const a = 4 * (F ? F[j] : j),
        b = 4 * (F ? F[j + 1] : j + 1),
        c = 4 * (F ? F[j + 2] : j + 2)
      const ax = V[a],
        ay = V[a + 1],
        bx = V[b],
        by = V[b + 1],
        cx = V[c],
        cy = V[c + 1]
      const den = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
      if (den > -0.02 || V[a + 2] <= 0 || V[b + 2] <= 0 || V[c + 2] <= 0) continue
      const x1 = Math.max(0, Math.ceil(Math.min(ax, bx, cx))),
        x2 = Math.min(w - 1, Math.floor(Math.max(ax, bx, cx)))
      const y1 = Math.max(0, Math.ceil(Math.min(ay, by, cy))),
        y2 = Math.min(h - 1, Math.floor(Math.max(ay, by, cy)))
      for (let y = y1; y <= y2; y++)
        for (let x = x1; x <= x2; x++) {
          const s = ((by - cy) * (x - cx) + (cx - bx) * (y - cy)) / den
          const t = ((cy - ay) * (x - cx) + (ax - cx) * (y - cy)) / den
          const u = 1 - s - t
          if (s < 0 || t < 0 || u < 0) continue
          const d = s * V[a + 2] + t * V[b + 2] + u * V[c + 2],
            idx = y * w + x
          if (d <= z[idx] && m.material.depthTest) continue
          if (m.material.wireframe && Math.min(s, t, u) > 0.075) continue
          if (m.material.depthWrite) z[idx] = d
          const shade = s * V[a + 3] + t * V[b + 3] + u * V[c + 3],
            shine = Math.max(0, shade - 0.93) * 80
          pixels[idx * 4] = R * shade + shine
          pixels[idx * 4 + 1] = G * shade + shine
          pixels[idx * 4 + 2] = L * shade + shine
          pixels[idx * 4 + 3] = 255
        }
    }
  }
  function project(x, y) {
    const p = new T.Vector3(x, y, 0).applyMatrix4(vp)
    return [(p.x + 1) * w * 0.5, (1 - p.y) * h * 0.5]
  }
  function shadow(x, y, r, alpha) {
    const [u, v] = project(x, y)
    ctx.save()
    ctx.translate(u, v)
    ctx.scale(r, r * 0.43)
    const g = ctx.createRadialGradient(0, 0, 0, 0, 0, 1)
    g.addColorStop(0, 'rgba(24,49,74,' + alpha + ')')
    g.addColorStop(1, 'rgba(24,49,74,0)')
    ctx.fillStyle = g
    ctx.fillRect(-1, -1, 2, 2)
    ctx.restore()
  }

  const info = { render: { triangles: 0 } }
  return {
    info,
    shadowMap: {},
    setPixelRatio() {},
    setSize(width, height) {
      const size = Math.min(1, 1000 / width, 760 / height)
      canvas.width = Math.round(width * size)
      canvas.height = Math.round(height * size)
    },
    render(scene, camera) {
      if (w !== canvas.width || h !== canvas.height) {
        w = canvas.width
        h = canvas.height
        buffer.width = w
        buffer.height = h
        z = new Float32Array(w * h)
        image = out.createImageData(w, h)
        pixels = image.data
      }
      scene.updateMatrixWorld()
      camera.updateMatrixWorld()
      vp.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse)
      pixels.fill(0)
      z.fill(0)
      ctx.clearRect(0, 0, w, h)
      const meshes = []
      scene.traverseVisible((m) => {
        if (m.isMesh && m.material.color && !m.material.isShadowMaterial && !m.material.map)
          meshes.push(m)
        if (m.isMesh && m.material.isShaderMaterial) {
          const step = m.scale.x * 0.025
          ctx.strokeStyle = '#7d94aa32'
          ctx.lineWidth = 0.8
          for (let k = -8; k <= 8; k++) {
            ctx.beginPath()
            ctx.moveTo(...project(k * step, -8 * step))
            ctx.lineTo(...project(k * step, 8 * step))
            ctx.moveTo(...project(-8 * step, k * step))
            ctx.lineTo(...project(8 * step, k * step))
            ctx.stroke()
          }
        }
      })
      shadow(0.01, 0.014, h * 0.41, 0.24)
      info.render.triangles = 0
      for (const mesh of meshes.sort((a, b) => a.renderOrder - b.renderOrder)) {
        const geo = mesh.geometry
        if (!geo.attributes.normal) geo.computeVertexNormals()
        if (!cache.has(mesh)) cache.set(mesh, new Float32Array(geo.attributes.position.count * 4))
        info.render.triangles += (geo.index?.count || geo.attributes.position.count) / 3
        raster(mesh, cache.get(mesh))
      }
      out.putImageData(image, 0, 0)
      ctx.drawImage(buffer, 0, 0)
      scene.traverseVisible((o) => {
        if (!o.isAxesHelper && !o.isLine) return
        const coords = o.geometry.attributes.position
        const p = (idx) =>
          new T.Vector3().fromBufferAttribute(coords, idx).applyMatrix4(o.matrixWorld).applyMatrix4(vp)
        for (let i = 1; i < coords.count; i += 2) {
          const a = p(i - 1),
            b = p(i)
          ctx.strokeStyle = o.isLineSegments ? ['#c15c38', '#247868', '#466e9a'][(i - 1) / 2] : '#e95722'
          ctx.lineWidth = o.isLineSegments ? 2 : 1.5
          ctx.beginPath()
          ctx.moveTo((1 + a.x) * w * 0.5, (1 - a.y) * h * 0.5)
          ctx.lineTo((1 + b.x) * w * 0.5, (1 - b.y) * h * 0.5)
          ctx.stroke()
        }
      })
    },
  }
}
