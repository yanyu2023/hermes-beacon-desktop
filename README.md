# Hermes 信使灯 · Hermes Beacon

<p align="center">
  <img src="assets/app-256.png" width="128" alt="Hermes 信使灯">
</p>

<p align="center">一个展示 Hermes 工作状态的桌面小屏幕</p>

<p align="center">
  <img src="assets/forms.png" width="100%" alt="系统托盘 / 常规模式 / 桌面快捷方式">
</p>

- **常规模式** —— 桌面上的小窗口，上英文下中文，大字，滚轮可缩放
- **桌面快捷方式** —— 跟桌面图标一样大，也可以滚轮缩放。
- **系统托盘** —— 右下角托盘里的图标，一直显示。状态变了颜色跟着变

本地、局域网和反代到公网都可用

## 三种形态各自怎么显示

四种状态在三个地方长得不一样，分开看。

### 常规模式

| 状态 | 颜色 | 屏幕上写什么 | 什么时候出现 |
|---|---|---|---|
| 工作 | 黄 | 上 WORKING，下 工作中 | 有任务在跑，包括刚收到消息在思考 |
| 空闲 | 绿 | 上 IDLE，下 空闲 | 没任务在跑 |
| 出错 | 红 | 上 ERROR，下 出错了 | 工具报错或模型调用失败 |
| 失联 | 灰 | 上 OFFLINE，下 失联 | 连不上服务器 |

### 桌面快捷方式

| 状态 | 颜色 | 屏里两个字 |
|---|---|---|
| 工作 | 黄 | 工作 |
| 空闲 | 绿 | 空闲 |
| 出错 | 红 | 出错 |
| 失联 | 灰 | 失联 |

### 系统托盘

| 状态 | 颜色 | 图标样子 |
|---|---|---|
| 工作 | 黄 | 两个黄圆点，右下两道黄斜杠 |
| 空闲 | 绿 | 两个绿圆点，右下两道绿斜杠 |
| 出错 | 红 | 两个红圆点，右下两道红斜杠 |
| 失联 | 灰 | 两个灰圆点，右下两道灰斜杠 |

「球在你这边」（回合答完、等你回答）时：常规模式文字仍是空闲，靠**绿色慢呼吸**区分；托盘图标两个圆点和两道斜杠一起闪，1.2 秒一轮，直到你回话。

## 客户端怎么用

下载 Release 里的 zip，解压到固定目录，双击 `HermesBeacon.exe`，不用安装。

第一次运行会弹设置，只有三样：

| 项 | 填什么 |
|---|---|
| 协议 | `https`（外网/域名）或 `http`（局域网） |
| 地址 | 主机 + 端口，如 `192.168.1.10:8099` 或 `pet.example.com:57483`，后面那段 `/state` 程序自动拼 |
| 密钥 | 一般留空，只有服务端开了强制校验才需要 |

同一局域网直接填内网 IP 就能用，不需要域名、不需要公网 IP、不需要端口映射。

操作：左键拖动挪位置，滚轮缩放，右键点屏幕什么都不做（设置从托盘菜单进）。

## 服务端怎么装

需要一台跑着 Hermes 的机器（Linux/macOS），装了 Python 3。

**一步：放状态服务**

把 `server/beacon_http.py` 放到任意目录（推荐 `~/.hermes/scripts/`），然后：

```bash
mkdir -p ~/.hermes/secrets
head -c 24 /dev/urandom | base64 | tr -d '/+=' | head -c 32 > ~/.hermes/secrets/beacon_token
chmod 600 ~/.hermes/secrets/beacon_token
python3 beacon_http.py          # 默认监听 0.0.0.0:8099
```

检查：`curl http://127.0.0.1:8099/ping` 应返回 `{"ok": true}`

**二步：让 Hermes 往里推事件**

把 `server/hermes-beacon-plugin/` 整个目录放到 `~/.hermes/plugins/`，在 `~/.hermes/config.yaml` 的 `plugins.enabled` 里加一行 `- hermes-beacon`，重启网关。

插件只往内存队列里塞一条消息，由后台线程 POST 到 `127.0.0.1:8099`，超时 1.2 秒、异常全吞，不会拖慢 Hermes 的回合。

**三步（可选）：开 systemd 常驻**

```ini
[Unit]
Description=Hermes Beacon 状态服务
After=network.target

[Service]
Type=simple
User=root
Environment=HERMES_HOME=/root/.hermes
Environment=BEACON_PORT=8099
ExecStart=/usr/bin/python3 /root/.hermes/scripts/beacon_http.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

```bash
systemctl daemon-reload && systemctl enable --now hermes-beacon
```

**四步（可选）：反代到公网**

内网 `http://<服务端IP>:8099` → 公网 `https://你的域名`。反代只填域名 + 后端 `http://<内网IP>:8099`：

- 不需要 WebSocket
- 不需要改 Host 头
- 不要加 `/state` 路径前缀

对外走 443 时客户端地址填 `你的域名`，非 443（如 57483）要显式带端口。

## 接口

| 方法 | 路径 | 鉴权 |
|---|---|---|
| GET | `/state` | 默认免（`BEACON_REQUIRE_TOKEN=1` 时需 `?k=`） |
| GET | `/ping`、`/health` | 永远免 |
| GET | `/raw` | 必须带密钥 |
| POST | `/event` | 本机免，跨机必须带密钥 |

`POST /event` 的 body：

```json
{"state":"working","event":"PreToolUse","tool":"terminal","session_id":"...","platform":"feishu"}
```

合法 state：`idle` `thinking` `working` `juggling` `error` `attention` `notification` `sleeping` `offline`

时间衰减：60 秒没事件 → 空闲，30 分钟 → 睡眠，24 小时 → 失联。

## 自己构建

需要 Node.js 18+。

```bash
npm install
npm start                                   # 本机跑起来看看
npx electron-packager . HermesBeacon \
  --platform=win32 --arch=x64 --out=build-win --overwrite \
  --icon=assets/icon.ico --asar --prune=true \
  --ignore="node_modules" --ignore="build-win"
```

图标是 `gen-icons.py` 用 PIL 画的（渐变圆角方块 + 白色 H，不依赖字体），要改配色先跑它。

## 许可

MIT
