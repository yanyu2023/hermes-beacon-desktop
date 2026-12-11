const { ipcRenderer } = require('electron')

const $proto = document.getElementById('proto')
const $host = document.getElementById('host')
const $token = document.getElementById('token')
const $result = document.getElementById('result')

function setResult(text, cls) {
  $result.textContent = text
  $result.className = cls || ''
}

// 把已保存的完整地址拆成「协议 + 主机」，/state 由程序固定拼上
function splitUrl(u) {
  const raw = String(u || '').trim()
  if (!raw) return { proto: 'http', host: '' }
  const m = raw.match(/^([a-z]+):\/\/(.+)$/i)
  if (m) {
    const proto = m[1].toLowerCase() === 'https' ? 'https' : 'http'
    const host = m[2].replace(/\/.*$/, '')
    return { proto, host }
  }
  return { proto: 'http', host: raw.replace(/\/.*$/, '') }
}

// 主机字段清洗：去掉误贴进来的协议头、路径和结尾斜杠
function cleanHost(v) {
  return String(v || '')
    .trim()
    .replace(/^[a-z]+:\/\//i, '')
    .replace(/\/.*$/, '')
}

function buildUrl() {
  const proto = $proto.value
  const host = cleanHost($host.value)
  return host ? `${proto}://${host}/state` : ''
}

// 占位提示跟着协议走
const PLACEHOLDER = {
  https: '例如：xxx.example.com:57483（端口填自己的）',
  http: '例如：192.168.0.xxx:8099'
}

function updatePlaceholder() {
  $host.placeholder = PLACEHOLDER[$proto.value] || PLACEHOLDER.http
}

$proto.addEventListener('change', updatePlaceholder)
updatePlaceholder()

ipcRenderer.invoke('get-config').then((c) => {
  const p = splitUrl(c.url)
  $proto.value = p.proto
  $host.value = p.host
  $token.value = c.token || ''
  updatePlaceholder()
})

document.getElementById('test').addEventListener('click', async () => {
  const url = buildUrl()
  if (!url) { setResult('请先填地址', 'bad'); return }
  setResult('正在连接…', '')
  const res = await ipcRenderer.invoke('test-config', {
    url,
    token: $token.value.trim()
  })
  if (res.ok) {
    const d = res.data || {}
    setResult(`连接成功：当前状态 ${d.state}${d.tool ? ' · ' + d.tool : ''}（延迟正常）`, 'ok')
  } else {
    setResult(`连接失败：${res.error}`, 'bad')
  }
})

document.getElementById('save').addEventListener('click', async () => {
  const url = buildUrl()
  if (!url) { setResult('请先填地址', 'bad'); return }
  await ipcRenderer.invoke('save-config', {
    url,
    token: $token.value.trim(),
    interval: 1000
  })
  window.close()
})

document.addEventListener('keydown', (e) => {
  if (e.key === 'Enter') document.getElementById('save').click()
})
