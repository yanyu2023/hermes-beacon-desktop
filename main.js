// Hermes 桌面宠物 —— 主进程
const { app, BrowserWindow, Tray, Menu, ipcMain, nativeImage, screen, shell } = require('electron')
const path = require('path')
const fs = require('fs')
const http = require('http')
const https = require('https')
const { URL } = require('url')

// 固定配置目录：不用 app.getName()（它取 productName），
// 否则改产品名会换目录、旧配置跟着走，看起来像「程序里内置了地址」
app.setPath('userData', path.join(app.getPath('appData'), 'hermes-beacon'))

const DEFAULT_SIZE = 120        // 黑屏小屏模式：边长
const MIN_SIZE = 60
const MAX_SIZE = 560

const ICON_DEFAULT = 48         // 仿桌面图标模式：方块边长（Windows 桌面默认图标大小）
const ICON_MIN = 32
const ICON_MAX = 256
const LABEL_RATIO = 0.30        // 标签区高度 ≈ 边长 × 此系数

function clampSize(n, lo, hi, def) {
  const v = Number(n)
  return Math.min(hi, Math.max(lo, Number.isFinite(v) && v > 0 ? v : def))
}

function curStyle() {
  return config.style === 'icon' ? 'icon' : 'screen'
}

function sizeOf() {
  if (curStyle() === 'icon') return clampSize(config.iconSize, ICON_MIN, ICON_MAX, ICON_DEFAULT)
  return clampSize(config.size, MIN_SIZE, MAX_SIZE, DEFAULT_SIZE)
}

// 标签区高度：字号跟着尺寸走，但有上下限，别让 48px 配个 30px 的字
function labelHeightOf(w) {
  const font = Math.min(18, Math.max(10, w * 0.22))
  return Math.round(font * 1.45 + w * 0.06)
}

function totalHeightOf(w) {
  return curStyle() === 'icon' ? w + labelHeightOf(w) : w
}

const DEFAULT_CONFIG = {
  url: '',                  // 不内置任何服务器地址，首次运行由用户填
  token: '',
  interval: 1000,
  style: 'screen',          // 'screen' 黑屏小屏 / 'icon' 仿桌面图标
  size: DEFAULT_SIZE,
  iconSize: ICON_DEFAULT,
  x: null,
  y: null,
  alwaysOnTop: true,
  launchAtLogin: false
}

let win = null
let tray = null
let settingsWin = null
let config = { ...DEFAULT_CONFIG }
let configPath = ''
let timer = null
let failures = 0
let lastState = ''
let lastTool = ''
let paused = false

function loadConfig() {
  configPath = path.join(app.getPath('userData'), 'config.json')
  try {
    const raw = JSON.parse(fs.readFileSync(configPath, 'utf8'))
    config = { ...DEFAULT_CONFIG, ...raw }
  } catch (e) {
    config = { ...DEFAULT_CONFIG }
  }
  // 首次运行：贴到主屏右下角
  if (config.x == null || config.y == null) {
    const w = sizeOf()
    const area = screen.getPrimaryDisplay().workAreaSize
    config.x = Math.round(area.width - w - 40)
    config.y = Math.round(area.height - totalHeightOf(w) - 70)
  }
}

function saveConfig() {
  try {
    fs.mkdirSync(path.dirname(configPath), { recursive: true })
    fs.writeFileSync(configPath, JSON.stringify(config, null, 2), 'utf8')
  } catch (e) { /* 忽略 */ }
}

// 安全加固：本地页面不许导航到外部地址、不许开新窗口。
// nodeIntegration 开着时，页面一旦被导航到远程站点，那边的脚本就拿到完整的 Node 权限。
function hardenWebContents(wc) {
  wc.on('will-navigate', (e) => e.preventDefault())
  wc.on('will-attach-webview', (e) => e.preventDefault())
  wc.setWindowOpenHandler(() => ({ action: 'deny' }))
}

function createWindow() {
  const w = sizeOf()
  win = new BrowserWindow({
    width: w,
    height: totalHeightOf(w),
    x: config.x,
    y: config.y,
    transparent: true,
    frame: false,
    resizable: false,
    maximizable: false,
    minimizable: false,
    fullscreenable: false,
    skipTaskbar: true,
    hasShadow: false,
    alwaysOnTop: !!config.alwaysOnTop,
    focusable: true,
    webPreferences: {
      nodeIntegration: true,
      contextIsolation: false,
      backgroundThrottling: false
    }
  })
  win.setAlwaysOnTop(!!config.alwaysOnTop, 'screen-saver')
  hardenWebContents(win.webContents)
  win.loadFile(path.join(__dirname, 'index.html'))
  win.webContents.on('did-finish-load', () => applyStyleToRenderer())
  win.setIgnoreMouseEvents(false)

  win.on('move', () => {
    if (!win) return
    const [x, y] = win.getPosition()
    config.x = x
    config.y = y
    clearTimeout(win.__savePosTimer)
    win.__savePosTimer = setTimeout(saveConfig, 600)
  })

  win.on('closed', () => { win = null })
}

function schedulePoll() {
  if (timer) clearInterval(timer)
  timer = setInterval(poll, Math.max(500, Number(config.interval) || 1000))
  poll()
}

function requestState() {
  return new Promise((resolve, reject) => {
    let target
    try {
      target = new URL(config.url)
      if (config.token) target.searchParams.set('k', config.token)
    } catch (e) {
      return reject(e)
    }
    const mod = target.protocol === 'https:' ? https : http
    const req = mod.get(target, {
      timeout: 6000,
      rejectUnauthorized: true,
      headers: { 'User-Agent': 'hermes-beacon/1.0' }
    }, (res) => {
      let buf = ''
      let bytes = 0
      res.setEncoding('utf8')
      res.on('data', (c) => {
        bytes += Buffer.byteLength(c)
        // 正常响应只有几百字节；超过 64KB 一定是异常服务器，直接断掉，别把内存撑爆
        if (bytes > 64 * 1024) { req.destroy(new Error('response too large')); return }
        buf += c
      })
      res.on('end', () => {
        if (res.statusCode !== 200) return reject(new Error('HTTP ' + res.statusCode))
        try { resolve(JSON.parse(buf)) } catch (e) { reject(e) }
      })
    })
    req.on('timeout', () => req.destroy(new Error('timeout')))
    req.on('error', reject)
  })
}

// 托盘图标：按状态切换（同一造型，只换颜色）
const TRAY_ICON = {
  idle: 'tray-idle',
  sleeping: 'tray-idle',
  working: 'tray-working',
  thinking: 'tray-working',
  juggling: 'tray-working',
  waiting: 'tray-waiting',
  done: 'tray-done',
  error: 'tray-error',
  offline: 'tray-offline'
}
let trayIconName = ''
let blinkTimer = null
let lastTrayState = ''

function setTrayIcon(state) {
  if (!tray) return
  if (state === lastTrayState) return
  lastTrayState = state

  // 先停掉上一种状态的闪烁
  if (blinkTimer) { clearInterval(blinkTimer); blinkTimer = null }

  const name = TRAY_ICON[state] || 'tray-idle'
  if (name !== trayIconName) {
    const img = nativeImage.createFromPath(path.join(__dirname, 'assets', name + '.png'))
    if (!img.isEmpty()) {
      tray.setImage(img)
      trayIconName = name
    }
  }

  // 等你 / 失联：圆点和右下斜杠一起闪（1.2 秒一轮，跟主窗口呼吸同节奏）
  const BLINK = { waiting: 'tray-waiting', offline: 'tray-offline' }
  if (BLINK[state]) {
    const base = BLINK[state]
    let dim = false
    blinkTimer = setInterval(() => {
      if (!tray) return
      dim = !dim
      const f = dim ? base + '-dim.png' : base + '.png'
      const im = nativeImage.createFromPath(path.join(__dirname, 'assets', f))
      if (!im.isEmpty()) tray.setImage(im)
    }, 1200)
  }
}

function pushToRenderer(payload) {
  if (win && !win.isDestroyed()) win.webContents.send('pet-state', payload)
  if (tray) tray.setToolTip(payload.tooltip || 'Hermes 信使灯')
  setTrayIcon(payload.state)
}

async function poll() {
  if (paused) return
  try {
    const data = await requestState()
    failures = 0
    const state = String(data.state || 'idle')
    const tool = String(data.tool || '')
    if (state !== lastState || tool !== lastTool) {
      lastState = state
      lastTool = tool
      pushToRenderer({
        state,
        tool,
        event: data.event || '',
        age: data.age,
        platform: data.platform || '',
        online: true,
        tooltip: tooltipFor(state, tool, true)
      })
    }
  } catch (err) {
    failures += 1
    if (failures >= 2 && lastState !== 'offline') {
      lastState = 'offline'
      lastTool = ''
      pushToRenderer({
        state: 'offline',
        tool: '',
        event: 'RequestFailed',
        online: false,
        tooltip: 'Hermes 信使灯 · 连不上服务器'
      })
    }
  }
}

const STATE_TEXT = {
  idle: '空闲',
  sleeping: '空闲',
  working: '工作',
  thinking: '工作',
  juggling: '工作',
  waiting: '等你',
  done: '完成',
  error: '出错',
  offline: '失联'
}

function tooltipFor(state, tool, online) {
  const label = STATE_TEXT[state] || state
  if (!online) return 'Hermes · 失联（连不上 ' + hostOf(config.url) + '）'
  return 'Hermes · ' + label
}

function setSize(next) {
  const st = curStyle()
  const s = st === 'icon'
    ? Math.round(clampSize(next, ICON_MIN, ICON_MAX, ICON_DEFAULT))
    : Math.round(clampSize(next, MIN_SIZE, MAX_SIZE, DEFAULT_SIZE))
  const key = st === 'icon' ? 'iconSize' : 'size'
  const h = totalHeightOf(s)
  if (!win) { config[key] = s; saveConfig(); return }
  const b = win.getBounds()
  // 以中心为锚点缩放，视觉上更自然
  const cx = b.x + b.width / 2
  const cy = b.y + b.height / 2
  config[key] = s
  config.x = Math.round(cx - s / 2)
  config.y = Math.round(cy - h / 2)
  win.setBounds({ x: config.x, y: config.y, width: s, height: h })
  saveConfig()
}

// 把当前外观模式推给页面（不重载，避免闪一下）
function applyStyleToRenderer() {
  if (!win) return
  win.webContents.executeJavaScript(
    'window.__setStyle && window.__setStyle(' + JSON.stringify(curStyle()) + ')'
  ).catch(() => {})
}

// 切换外观：黑屏小屏 ↔ 仿桌面图标
function setStyle(style) {
  const next = style === 'icon' ? 'icon' : 'screen'
  if (next === curStyle()) return
  const b = win ? win.getBounds() : null
  config.style = next
  if (win && b) {
    const w = sizeOf()
    const h = totalHeightOf(w)
    config.x = Math.round(b.x + b.width / 2 - w / 2)
    config.y = Math.round(b.y + b.height / 2 - h / 2)
    win.setBounds({ x: config.x, y: config.y, width: w, height: h })
  }
  saveConfig()
  applyStyleToRenderer()
  refreshTrayMenu()
}

function hostOf(u) {
  try { return new URL(u).host } catch (e) { return u }
}

function createTray() {
  const iconPath = path.join(__dirname, 'assets', 'tray.png')
  let img = nativeImage.createFromPath(iconPath)
  if (img.isEmpty()) img = nativeImage.createEmpty()
  tray = new Tray(img)
  tray.setToolTip('Hermes 信使灯')
  refreshTrayMenu()
  tray.on('double-click', () => toggleVisible())
}

function refreshTrayMenu() {
  if (!tray) return
  const isIcon = curStyle() === 'icon'
  const presets = isIcon
    ? [['小巧（32）', 32], ['默认（48）', 48], ['中（64）', 64], ['大（96）', 96], ['特大（160）', 160], ['超大（256）', 256]]
    : [['极小（80）', 80], ['默认（120）', 120], ['中（220）', 220], ['大（300）', 300], ['特大（420）', 420]]
  const resetLabel = isIcon ? '重置为 48' : '重置为 120'
  const resetVal = isIcon ? ICON_DEFAULT : DEFAULT_SIZE

  const menu = Menu.buildFromTemplate([
    { label: '显示 / 隐藏', click: () => toggleVisible() },
    { type: 'separator' },
    { label: '外观', submenu: [
        { label: '黑屏小屏（大字）', type: 'radio', checked: !isIcon, click: () => setStyle('screen') },
        { label: '仿桌面图标', type: 'radio', checked: isIcon, click: () => setStyle('icon') }
      ] },
    { label: '大小', submenu: [
        ...presets.map(([label, v]) => ({ label, click: () => setSize(v) })),
        { type: 'separator' },
        { label: resetLabel, click: () => setSize(resetVal) }
      ] },
    { label: '总是置顶', type: 'checkbox', checked: !!config.alwaysOnTop, click: (mi) => {
        config.alwaysOnTop = mi.checked; saveConfig()
        if (win) win.setAlwaysOnTop(config.alwaysOnTop, 'screen-saver')
      } },
    { label: '开机自启', type: 'checkbox', checked: !!config.launchAtLogin, click: (mi) => {
        config.launchAtLogin = mi.checked; saveConfig(); applyLoginItem()
      } },
    { type: 'separator' },
    { label: '暂停刷新', type: 'checkbox', checked: paused, click: (mi) => { paused = mi.checked } },
    { label: '立即刷新一次', click: () => { failures = 0; poll() } },
    { label: '设置连接地址…', click: () => openSettings() },
    { type: 'separator' },
    { label: '退出', click: () => { app.isQuitting = true; app.quit() } }
  ])
  tray.setContextMenu(menu)
}

function applyLoginItem() {
  try {
    app.setLoginItemSettings({ openAtLogin: !!config.launchAtLogin, path: process.execPath })
  } catch (e) {}
}

function toggleVisible() {
  if (!win) return createWindow()
  if (win.isVisible()) win.hide(); else { win.show(); win.setAlwaysOnTop(!!config.alwaysOnTop, 'screen-saver') }
}

function openSettings() {
  if (settingsWin) { settingsWin.focus(); return }
  settingsWin = new BrowserWindow({
    width: 460,
    height: 600,
    resizable: false,
    title: 'Hermes 信使灯 · 设置',
    autoHideMenuBar: true,
    webPreferences: { nodeIntegration: true, contextIsolation: false }
  })
  hardenWebContents(settingsWin.webContents)
  settingsWin.loadFile(path.join(__dirname, 'settings.html'))
  // 内容加载后按实际高度撑开窗口，永远不出现滚动条
  settingsWin.webContents.once('did-finish-load', async () => {
    try {
      const h = await settingsWin.webContents.executeJavaScript(
        'Math.ceil(document.body.getBoundingClientRect().height)'
      )
      if (h && h > 200) settingsWin.setContentSize(460, h)
    } catch (e) {}
  })
  settingsWin.on('closed', () => { settingsWin = null })
}

ipcMain.handle('get-config', () => config)
// 只接受已知字段，避免渲染进程往配置里写任意键
const CONFIG_KEYS = ['url', 'token', 'interval', 'style', 'size', 'iconSize', 'x', 'y', 'alwaysOnTop', 'launchAtLogin']
ipcMain.handle('save-config', (e, patch) => {
  const src = patch && typeof patch === 'object' ? patch : {}
  const patchObj = {}
  for (const k of CONFIG_KEYS) {
    if (Object.prototype.hasOwnProperty.call(src, k)) patchObj[k] = src[k]
  }
  const wantSize = patchObj.size
  delete patchObj.size
  config = { ...config, ...patchObj }
  if (wantSize) { setSize(Number(wantSize)) } else { saveConfig() }
  applyLoginItem()
  if (win) {
    win.setAlwaysOnTop(!!config.alwaysOnTop, 'screen-saver')
  }
  refreshTrayMenu()
  failures = 0
  schedulePoll()
  if (settingsWin) settingsWin.close()
  return true
})
ipcMain.handle('test-config', async (e, patch) => {
  const saved = { ...config }
  config = { ...config, ...(patch || {}) }
  try {
    const data = await requestState()
    config = saved
    return { ok: true, data }
  } catch (err) {
    config = saved
    return { ok: false, error: String(err && err.message || err) }
  }
})
// 拖动：drag-start 时把窗口的完整 bounds 记下来，移动时只改 x/y，宽高全程钉死。
// 旧写法 setPosition(getPosition()+delta) 是增量法，在 Windows 高 DPI 下每次
// setPosition 都可能把尺寸重新量化，几十帧累积后方块肉眼可见地变大。
let dragBounds = null
ipcMain.on('drag-start', () => {
  if (!win) return
  const b = win.getBounds()
  dragBounds = { x: b.x, y: b.y, width: b.width, height: b.height }
})
ipcMain.on('drag-move', (e, dx, dy) => {
  if (!win || !dragBounds) return
  win.setBounds({
    x: dragBounds.x + Math.round(dx),
    y: dragBounds.y + Math.round(dy),
    width: dragBounds.width,
    height: dragBounds.height
  })
})
ipcMain.on('drag-end', () => { dragBounds = null })
ipcMain.on('zoom-window', (e, dir) => {
  const s = sizeOf()
  let step
  if (curStyle() === 'icon') {
    step = s < 64 ? 4 : (s < 128 ? 8 : 16)   // 图标模式默认 48，步长要更细
  } else {
    step = s < 120 ? 5 : (s < 200 ? 10 : 16) // 黑屏模式尺寸小时步长也小
  }
  setSize(s + (dir > 0 ? step : -step))
})
ipcMain.handle('get-style', () => curStyle())
ipcMain.handle('set-style', (e, style) => { setStyle(style); return curStyle() })
ipcMain.on('open-settings', () => openSettings())
ipcMain.on('quit-app', () => { app.isQuitting = true; app.quit() })

app.whenReady().then(() => {
  loadConfig()
  createWindow()
  applyLoginItem()
  win.webContents.once('did-finish-load', () => {
    win.webContents.send('pet-config', config)
    schedulePoll()
    // 首次运行没填地址：自动弹出设置窗口
    if (!config.url) setTimeout(() => openSettings(), 600)
  })
  createTray()
})

app.on('window-all-closed', (e) => { /* 托盘常驻，不退出 */ })
app.on('before-quit', () => { if (timer) clearInterval(timer) })
