import { icon } from './icons.js'
export { icon }
export const $ = (selector, root = document) => root.querySelector(selector)
export const $$ = (selector, root = document) => [...root.querySelectorAll(selector)]
export const store = {
  tab: 'lab',
  view: 'body',
  state: null,
  cfg: null,
  replay: null,
  connected: false,
  port: 9,
  group: 'right_arm',
  joint: 'right_shoulder_pitch_joint',
  showContacts: true,
  showHulls: false,
  showAxes: false,
  showPorts: true,
  stage: null,
}
const bus = new EventTarget()
export const on = (name, fn) => bus.addEventListener(name, (e) => fn(e.detail))
export const emit = (name, value) => bus.dispatchEvent(new CustomEvent(name, { detail: value }))
export const frame = () => store.replay?.frame || store.state?.frame
export const config = () => store.replay?.config || store.cfg
export const num = (x, k = 1) => (Number.isFinite(x) ? x.toFixed(k) : '—')
export const pad = (x) => String(x).padStart(2, '0')
export const portName = (x) => 'P' + pad(x)
export const degrees = (x) => (180 * x) / Math.PI
export const radians = (x) => (x * Math.PI) / 180
export const escape = (s) =>
  String(s).replace(
    /[&<>"']/g,
    (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[ch],
  )
export function txt(sel, value, root = document) {
  const node = typeof sel === 'string' ? $(sel, root) : sel
  if (node && node.textContent !== String(value)) node.textContent = value
}
export function html(sel, value) {
  const node = typeof sel === 'string' ? $(sel) : sel
  if (node && node._markup !== value) {
    node._markup = value
    node.innerHTML = value
  }
}
export const options = (list, selected) =>
  list
    .map(
      ([value, name]) =>
        `<option value="${escape(value)}"${value === selected ? ' selected' : ''}>${escape(name)}</option>`,
    )
    .join('')
export const tool = (name, title, sign, more = '') =>
  `<button class="icon" data-do="${name}" title="${title}" aria-label="${title}" ${more}>${icon(sign)}</button>`
export function meter(slider, value) {
  if (slider.matches(':active') || slider.matches(':focus-visible') || Date.now() < (slider.hold || 0))
    return
  slider.value = value
  fill(slider)
}
export function fill(el) {
  const percent = ((Number(el.value) - Number(el.min)) / (Number(el.max || 100) - Number(el.min))) * 100
  el.style.setProperty('--pos', percent + '%')
}
export function range(label, name, value, min, max, step, more = '') {
  return `<input type="range" aria-label="${label}" data-input="${name}" value="${value}" min="${min}" max="${max}" step="${step}" style="--pos:${((value - min) / (max - min)) * 100}%" ${more}>`
}
export const errorText = (error) =>
  error.message === 'Failed to fetch' ? '后端连接中断，正在重连' : error.message || String(error)
let toastTimer
export function notify(message, failed = false) {
  if (!message) return
  const el = $('#toast')
  clearTimeout(toastTimer)
  el.textContent = message
  el.classList.toggle('failed', failed)
  el.hidden = false
  toastTimer = setTimeout(() => (el.hidden = true), failed ? 5500 : 2700)
}
export function report(error) {
  if (error.name === 'AbortError') return
  const message = errorText(error)
  if ($('#modal').open) txt('#dialogError', message)
  else notify(message, true)
}
export function dialog(title, content, footer = '', wide = false) {
  const node = $('#modal')
  if (node.open) return false
  node.className = wide ? 'wide' : ''
  node.innerHTML = `<div class="dialogHead"><h2 id="modalTitle">${title}</h2>${tool('dismiss', '关闭', 'close')}</div>
    <div class="dialogBody">${content}</div><div class="formError" id="dialogError" role="alert"></div>
    ${footer ? `<div class="dialogFoot">${footer}</div>` : ''}`
  node.showModal()
  return true
}
export function dismiss() {
  if ($('#modal').open) $('#modal').close()
}
export function download(data, name, type = 'application/json') {
  const url = URL.createObjectURL(data instanceof Blob ? data : new Blob([data], { type }))
  const link = document.createElement('a')
  link.download = name
  link.href = url
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 20000)
}
export const api = '/api/v1/'
export async function req(path, body, signal) {
  const result = await fetch(api + path, {
    method: body === undefined ? 'GET' : 'POST',
    headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
    cache: 'no-store',
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  })
  const data = await result.json()
  if (!result.ok) throw new Error(data.error || '请求失败')
  return data
}
export async function command(op, body = {}) {
  if (store.replay && op !== 'hardware') throw new Error('正在查看记录，请先返回实时实验')
  const result = await req('command', { op, ...body })
  if (result.note) notify(result.note)
  return result
}
const pending = new Map()
// Only replace unsent updates for the same slider. Preserve the final value.
export async function sendLatest(key, fn) {
  const slot = pending.get(key)
  if (slot) {
    slot.next = fn
    return
  }
  const job = { next: fn }
  pending.set(key, job)
  try {
    while (job.next) {
      const run = job.next
      job.next = null
      try {
        await run()
      } catch (err) {
        report(err)
      }
    }
  } finally {
    pending.delete(key)
  }
}
export function dispatch(event, attr, actions, root = document) {
  root.addEventListener(event, async (e) => {
    const el = e.target.closest('[' + attr + ']')
    if (!el || el.disabled) return
    const action = actions[el.getAttribute(attr)]
    if (!action) return
    if (el.type === 'range') {
      el.hold = Date.now() + 165
      fill(el)
    }
    const guard = event === 'click' && el.tagName === 'BUTTON'
    if (guard && el.hasAttribute('aria-busy')) return
    if (guard) el.setAttribute('aria-busy', 'true')
    try {
      await action(el, e)
    } catch (err) {
      report(err)
    } finally {
      if (guard) el.removeAttribute('aria-busy')
    }
  })
}
export function setPort(port) {
  store.port = Number(port)
  emit('port', store.port)
}
export function connect() {
  let timer = 0,
    socket
  const lost = () => {
    if (!store.connected) return
    store.connected = false
    emit('connection', false)
  }
  function open() {
    socket = new WebSocket('ws://' + location.host + api + 'stream')
    socket.onclose = () => {
      clearTimeout(timer)
      lost()
      setTimeout(open, 950)
    }
    socket.onmessage = ({ data }) => {
      const state = JSON.parse(data)
      clearTimeout(timer)
      timer = setTimeout(() => socket.close(), 3500)
      const first = !store.cfg
      const changed = store.state?.frame.run && store.state.frame.run !== state.frame.run
      store.state = state
      if (state.config) store.cfg = state.config
      if (!store.connected) {
        store.connected = true
        emit('connection', true)
      }
      if (first) emit('initialize')
      if (changed) emit('restart')
      if (state.config) emit('config')
      emit('live', state)
      if (!store.replay) emit('frame', state.frame)
    }
  }
  open()
}
