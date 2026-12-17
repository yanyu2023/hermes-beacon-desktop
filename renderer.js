const { ipcRenderer } = require('electron')

// 服务端状态 -> 屏幕显示（只保留四种）
// en/zh 给黑屏小屏模式，icon 给仿桌面图标模式（字更短，塞得进方块）
const MAP = {
  // —— 六态：空闲灰 / 工作蓝 / 等你橙呼吸 / 完成绿 / 出错红 / 失联红呼吸 ——
  idle:      { cls: 's-idle',    en: 'IDLE',    zh: '空闲', icon: '空闲' },
  sleeping:  { cls: 's-idle',    en: 'IDLE',    zh: '空闲', icon: '空闲' },
  working:   { cls: 's-working', en: 'WORKING', zh: '工作', icon: '工作' },
  thinking:  { cls: 's-working', en: 'WORKING', zh: '工作', icon: '工作' },
  juggling:  { cls: 's-working', en: 'WORKING', zh: '工作', icon: '工作' },
  waiting:   { cls: 's-waiting', en: 'WAIT',    zh: '等你', icon: '等你' },
  done:      { cls: 's-done',    en: 'DONE',    zh: '完成', icon: '完成' },
  error:     { cls: 's-error',   en: 'ERROR',   zh: '出错', icon: '出错' },
  offline:   { cls: 's-offline', en: 'OFFLINE', zh: '失联', icon: '失联' }
}

// 兼容旧服务端：attention / notification 一律当「等你」
for (const alias of ['attention', 'notification']) MAP[alias] = MAP.waiting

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
// 用「拖动起点 + 绝对偏移」，不再用每次的增量（增量法会把取整误差一路累加）。
// 主进程在 drag-start 时把窗口宽高整份记住，全程只改 x/y —— 之前在 Windows
// 高 DPI 下用 setPosition(getPosition()+delta) 会让方块在拖动过程中一点点变大。
let dragging = false
let startX = 0
let startY = 0

window.addEventListener('mousedown', (ev) => {
  if (ev.button !== 0) return
  dragging = true
  startX = ev.screenX
  startY = ev.screenY
  ipcRenderer.send('drag-start')
})

window.addEventListener('mousemove', (ev) => {
  if (!dragging) return
  ipcRenderer.send('drag-move', ev.screenX - startX, ev.screenY - startY)
})

window.addEventListener('mouseup', () => {
  if (!dragging) return
  dragging = false
  ipcRenderer.send('drag-end')
})

// 鼠标在窗口外松开时 window 收不到 mouseup，靠 blur 兜底把拖动状态收尾
window.addEventListener('blur', () => {
  if (!dragging) return
  dragging = false
  ipcRenderer.send('drag-end')
})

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
