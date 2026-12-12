// The same 24 px stroke vocabulary is used by navigation, tools and status icons.
const paths = {
  lab: 'M4 5h16a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1ZM8 21h8m-4-4v4M6 12h3l2-4 3 6 1-2h3',
  signal: 'M2 12h4l3-9 5 18 3-9h5',
  api: 'm8 6-6 6 6 6m8-12 6 6-6 6m-2-15-4 18',
  data: 'M4 6a8 3 0 1 0 16 0 8 3 0 1 0-16 0Zm0 0v12a8 3 0 0 0 16 0V6M4 12a8 3 0 0 0 16 0',
  help: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0Zm-13-3a3 3 0 1 1 4.5 2.6C12 12.5 12 13 12 14m0 3v.1',
  open: 'm7 10 5 5 5-5',
  close: 'M6 6l12 12M6 18 18 6',
  arrow: 'M4 12h16m-7-7 7 7-7 7',
  back: 'M20 12H4m7-7-7 7 7 7',
  check: 'm4 12 5 5L20 6',
  plus: 'M5 12h14M12 5v14',
  minus: 'M5 12h14',
  stack: 'm12 3 10 5-10 5L2 8Zm-10 9 10 5 10-5M2 16l10 5 10-5',
  play: 'M6 4v16l13-8Z',
  pause: 'M7 5h3v14H7zM14 5h3v14h-3z',
  step: 'm5 5 11 7-11 7ZM19 5v14',
  reset: 'M4 11a8 8 0 1 1 2 6M4 5v6h6',
  record: 'M21 12a9 9 0 1 0-18 0 9 9 0 1 0 18 0ZM15 12a3 3 0 1 0-6 0 3 3 0 1 0 6 0Z',
  box: 'M12 2 3 7v10l9 5 9-5V7ZM3 7l9 5 9-5M12 12v10m-5-17 9 5',
  axis: 'M5 4v13l14 3M5 17 18 6M3 6l2-2 2 2m9 11 3 3-4 1m-1-15h4v4',
  focus:
    'M9 3H4a1 1 0 0 0-1 1v5M15 3h5a1 1 0 0 1 1 1v5M3 15v5a1 1 0 0 0 1 1h5m12-6v5a1 1 0 0 1-1 1h-5M15 12a3 3 0 1 0-6 0 3 3 0 1 0 6 0Z',
  expand: 'M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6',
  shrink: 'M9 3v6H3m12-6v6h6m0 6h-6v6m-6 0v-6H3',
  camera: 'M3 7h4l2-3h6l2 3h4v13H3ZM16 13a4 4 0 1 0-8 0 4 4 0 1 0 8 0Z',
  grid: 'M3 3h18v18H3zM3 9h18M3 15h18M9 3v18m6-18v18',
  adjust: 'M3 7h3m5 0h10M3 17h10m5 0h3M6 5h5v4H6Zm7 10h5v4h-5Z',
  cable: 'M7 3v5m5-5v5M5 8h9v3a4.5 4.5 0 0 1-9 0Zm4.5 7.5v2a3.5 3.5 0 0 0 7 0V16a3 3 0 0 1 3-3H21',
  body: 'M14 4a2 2 0 1 1-4 0 2 2 0 1 1 4 0ZM3 8l9 1 9-1m-9 1v5m-5 7 5-7 5 7',
  hand: 'M9 13V5a1.5 1.5 0 0 0-3 0v9l-2-2a1.45 1.45 0 1 0-2 2l5 6q1 1 4 1h4q5 0 5-6V8a1.5 1.5 0 0 0-3 0v4m0-4V5a1.5 1.5 0 0 0-3 0v7m0-7V3a1.5 1.5 0 0 0-3 0v9',
  mouse: 'M6 9a6 6 0 0 1 12 0v6a6 6 0 1 1-12 0Zm6-2v3',
  download: 'M4 16v4h16v-4M12 3v12m-5-5 5 5 5-5',
  copy: 'M8 8h12v13H8zM4 16V4h11',
  file: 'M5 2h10l4 4v16H5ZM14 2v5h5m-11 5h8m-8 4h6',
  graph: 'M4 4v16h16M8 16v-4m5 4V6m5 10V9',
  target: 'M21 12a9 9 0 1 0-18 0 9 9 0 1 0 18 0Zm-6 0a3 3 0 1 0-6 0 3 3 0 1 0 6 0Z',
  loop: 'M3 10V8a2 2 0 0 1 2-2h14m-3-3 3 3-3 3M21 14v2a2 2 0 0 1-2 2H5m3 3-3-3 3-3',
  marks: 'M3 5h18v14H3zM7 5v4m4-4v3m4-3v4m-8 5h4',
  stop: 'M5 5h14v14H5Z',
  next: 'm9 6 6 6-6 6',
  spark: 'm12 3 2 7 7 2-7 2-2 7-2-7-7-2 7-2z',
  link: 'M10 14 14 10m-6 1-3 3a4.3 4.3 0 0 0 6 6l3-3m-4-10 3-3a4.3 4.3 0 0 1 6 6l-3 3',
  rotate: 'M4 11c0-6 16-6 16 0s-16 6-16 0Zm12 3 3 2-1 3M12 3v4m0 9v5',
}
export function icon(name, size = 17) {
  return `<svg aria-hidden="true" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`
}
export function fillIcons(root = document) {
  for (const el of root.querySelectorAll('[data-icon]'))
    el.innerHTML = icon(el.dataset.icon, el.dataset.size || 17)
}
