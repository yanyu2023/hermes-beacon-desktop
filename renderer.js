const { ipcRenderer } = require('electron')

// 服务端状态 -> 屏幕显示（只保留四种）
// en/zh 给黑屏小屏模式，icon 给仿桌面图标模式（字更短，塞得进方块）
const MAP = {
  working:      { cls: 's-working',   en: 'WORKING', zh: '工作中', icon: '工作' },
  thinking:     { cls: 's-working',   en: 'WORKING', zh: '工作中', icon: '工作' },
  juggling:     { cls: 's-working',   en: 'WORKING', zh: '工作中', icon: '工作' },
  error:        { cls: 's-error',     en: 'ERROR',   zh: '出错了', icon: '出错' },
  idle:         { cls: 's-idle',      en: 'IDLE',    zh: '空闲',   icon: '空闲' },
  sleeping:     { cls: 's-idle',      en: 'IDLE',    zh: '空闲',   icon: '空闲' },
  // 球在你这边（回合答完 / 等你回答）：文字仍是空闲，绿色慢呼吸
  attention:    { cls: 's-attention', en: 'IDLE',    zh: '空闲',   icon: '空闲' },
  notification: { cls: 's-attention', en: 'IDLE',    zh: '空闲',   icon: '空闲' },
  offline:      { cls: 's-offline',   en: 'OFFLINE', zh: '失联',   icon: '失联' }
}

const $en = document.getElementById('en')
const $zh = document.getElementById('zh')
const $tileZh = document.getElementById('tile-zh')

let currentCls = 's-idle'
let currentStyle = 'screen'   // 'screen' 黑屏小屏 / 'icon' 仿桌面图标

function paintBody() {
  const prefix = currentStyle === 'icon' ? 'style-icon' : 'style-screen'
  document.body.className = prefix + ' ' + currentCls
}

function apply(state) {
  const spec = MAP[state] || MAP.idle
  currentCls = spec.cls
  $en.textContent = spec.en
  $zh.textContent = spec.zh
  if ($tileZh) $tileZh.textContent = spec.icon
  paintBody()
}

// 主进程切换外观时调用（不重载页面）
window.__setStyle = (style) => {
  currentStyle = style === 'icon' ? 'icon' : 'screen'
  paintBody()
}

ipcRenderer.on('pet-state', (e, payload) => {
  apply(payload && payload.state ? payload.state : 'idle')
})

// —— 拖动窗口 ——
let dragging = false
let lastX = 0
let lastY = 0

window.addEventListener('mousedown', (ev) => {
  if (ev.button !== 0) return
  dragging = true
  lastX = ev.screenX
  lastY = ev.screenY
})

window.addEventListener('mousemove', (ev) => {
  if (!dragging) return
  const dx = ev.screenX - lastX
  const dy = ev.screenY - lastY
  if (dx || dy) {
    lastX = ev.screenX
    lastY = ev.screenY
    ipcRenderer.send('move-window', dx, dy)
  }
})

window.addEventListener('mouseup', () => { dragging = false })

// —— 滚轮缩放 ——
window.addEventListener('wheel', (ev) => {
  ev.preventDefault()
  ipcRenderer.send('zoom-window', ev.deltaY < 0 ? 1 : -1)
}, { passive: false })

// —— 右键：屏蔽默认菜单，不做任何动作（设置改从托盘菜单进）——
window.addEventListener('contextmenu', (ev) => {
  ev.preventDefault()
})

// 初始化：先画默认态，再问主进程当前外观
apply('idle')
ipcRenderer.invoke('get-style').then((s) => {
  window.__setStyle(s)
}).catch(() => paintBody())
