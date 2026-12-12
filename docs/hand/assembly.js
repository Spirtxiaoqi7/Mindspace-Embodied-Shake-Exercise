import { makeAssembly, groups } from './model.js'
const $ = (s) => document.querySelector(s)
const buttons = (s, fn) => document.querySelectorAll(s).forEach(fn)
const root = 'https://github.com/Spirtxiaoqi7/Mindspace-Embodied-Shake-Exercise'
let ctx,
  group = 0,
  item = null,
  isolated = false,
  revision = 0
const instructions = $('#detail').innerHTML
const name = (x) => (x.kind === 'print' ? x.id + '　' + x.label : x.label)
function setPressed(selector, field, value) {
  buttons(selector, (el) => el.setAttribute('aria-pressed', el.dataset[field] === String(value)))
}
function renderItem() {
  setPressed('[data-part]', 'part', item?.id)
  $('#selected').textContent = item ? name(item) : ''
  const panel = $('#detail')
  if (!item) {
    panel.innerHTML = instructions
    return
  }
  const { id, kind, port, magnet, size } = item
  panel.innerHTML = ''
  const title = document.createElement('b')
  title.textContent = name(item)
  panel.append(title)
  const details = document.createElement('p')
  if (kind === 'print') {
    details.textContent = 'STL 外廓　' + size.map((n) => n.toFixed(2)).join(' × ') + ' mm'
    panel.append(details)
    const pos = document.createElement('p')
    pos.textContent = [
      port ? '霍尔 P' + String(port).padStart(2, '0') + ' → C' + (port - 1) : '',
      magnet ? '磁铁 Ø3 × 2 mm' : '',
    ]
      .filter(Boolean)
      .join('　·　')
    if (pos.textContent) panel.append(pos)
  } else {
    details.textContent =
      kind === 'imu'
        ? '25.4 × 22.86 mm 占位。实际模块按孔距和排针方向核对。'
        : kind === 'green'
          ? 'SOIC-24 外接板，垂直排针朝外。卸下 6-2 和 6-3 后从上方装入。'
          : kind === 'r1' || kind === 'xiao'
            ? '主板承托面高 12 mm。元件朝外，丝印朝掌背。'
            : '名义安装位置，尺寸以实际采购件为准。'
    panel.append(details)
  }
  const row = document.createElement('div')
  row.className = 'controls'
  const solo = document.createElement('button')
  solo.textContent = isolated ? '显示同组' : '单独查看'
  solo.id = 'solo'
  solo.onclick = () => {
    isolated = !isolated
    refresh(true)
  }
  row.append(solo)
  if (kind === 'print') {
    const a = document.createElement('a')
    a.href = root + '/raw/refs/heads/main/hardware/right-hand/parts/' + id + '.stl'
    a.textContent = '下载 STL ↓'
    row.append(a)
  }
  panel.append(row)
}
function select(x, center = false) {
  const was = isolated
  if (!isolated && item === x) item = null
  else item = x
  isolated = false
  refresh(was)
  if (center && item?.kind === 'print')
    $('#parts [aria-pressed=true]')?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
}
function refresh(fit = false, view) {
  revision++
  const distance = $('#explode').checked && !isolated ? 1 : 0
  ctx.configure({
    group,
    id: item?.id || '',
    only: isolated,
    hardware: $('#hardware').checked,
    fit,
    view,
    distance,
  })
  if (view) setPressed('[data-view]', 'view', view)
  renderItem()
}
function choose(n) {
  group = n
  item = null
  isolated = false
  setPressed('[data-group]', 'group', group)
  const records = ctx.entries.filter((x) => x.kind === 'print' && (!group || x.group === group))
  $('#section').textContent = groups[group]
  $('#count').textContent = records.length + ' 件'
  const list = $('#parts')
  list.replaceChildren()
  for (const x of records) {
    const li = document.createElement('li'),
      b = document.createElement('button')
    b.dataset.part = x.id
    const code = document.createElement('b')
    code.textContent = x.id
    const text = document.createElement('span')
    text.textContent = x.label
    b.append(code, text)
    b.onclick = () => select(x)
    li.append(b)
    list.append(li)
  }
  list.scrollTop = 0
  refresh(true, 'iso')
}
function separate() {
  if (isolated) {
    isolated = false
    refresh(true, 'iso')
    return
  }
  const forward = $('#explode').checked
  const token = ++revision
  const start = performance.now()
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) {
    refresh(true)
    return
  }
  // Frame the larger pose before separation so parts stay in view.
  if (forward) ctx.configure({ distance: 1 })
  function next(now) {
    if (token !== revision) return
    const u = Math.max(0, Math.min(1, (now - start) / 430)),
      d = u * u * (3 - 2 * u)
    ctx.configure({ distance: forward ? d : 1 - d, fit: false })
    if (u < 1) requestAnimationFrame(next)
    else refresh(true)
  }
  requestAnimationFrame(next)
}
try {
  ctx = await makeAssembly($('#chart'), { pick: (x) => select(x, true) })
  $('#fallback').hidden = true
  $('#tools').hidden = false
  $('#legend').hidden = false
  groups.forEach((v, i) => {
    const b = document.createElement('button')
    b.dataset.group = i
    b.textContent = (i ? i + ' ' : '') + v
    b.onclick = () => choose(i)
    $('#groups').append(b)
  })
  buttons('[data-view]', (el) => (el.onclick = () => refresh(true, el.dataset.view)))
  $('#reset').onclick = () => {
    $('#explode').checked = false
    $('#hardware').checked = true
    $('#legend').hidden = false
    choose(0)
  }
  $('#hardware').onchange = () => {
    $('#legend').hidden = !$('#hardware').checked
    if (item && item.kind !== 'print') {
      item = null
      isolated = false
    }
    refresh(true)
  }
  $('#explode').onchange = separate
  choose(0)
  document.body.dataset.ready = 'true'
} catch (error) {
  $('#load').textContent = '当前显示静态装配图。可打开图册，或下载 GLB 查看。'
  $('#fallback').hidden = false
  $('aside').innerHTML =
    '<h2>离线查看</h2><p>图册包含五指、安装方向和接线表。</p><a class="primary" href="MESE-R73.pdf">打开图册</a>'
  document.body.dataset.ready = 'fallback'
  console.warn(error)
}
