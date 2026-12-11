# Hermes 信使灯 · Hermes Beacon

<p align="center">
  <img src="assets/app-256.png" width="128" alt="Hermes 信使灯">
</p>

<p align="center">一个展示 Hermes 工作状态的桌面小屏幕</p>

三处都能看到：

<p align="center">
  <img src="assets/forms.png" width="100%" alt="系统托盘 / 常规模式 / 桌面快捷方式">
</p>

· **系统托盘** —— 右下角托盘里的图标，一直显示。状态变了颜色跟着变，等你查看时两个圆点和右下角斜杠一起闪
· **常规模式** —— 桌面上的小窗口，上英文下中文，大字。默认 120px，滚轮可缩放
· **桌面快捷方式** —— 跟别的桌面图标一样大。白细框、黑底，中间一块深蓝灰屏，屏里两个字：工作 / 空闲 / 出错 / 失联，底下固定写 Hermes

后两种是窗口外观，托盘菜单里随时切。

跟 Hermes 装在哪台机器无关：同一台、局域网里另一台、或者反代到公网，三种都行。

数据怎么走：Hermes 的插件在每次思考、调工具、回合结束时往本机 `8099` 端口推一条状态；
客户端每秒拉一次，按状态换颜色和文字。外网要看，就把它反代成 https 域名（可选）。

## 四种状态

| 状态 | 颜色 | 含义 |
|---|---|---|
| 工作 | 黄 | 有任务在跑，包括刚收到消息在思考 |
| 空闲 | 绿 | 没任务在跑 |
| 出错 | 红 | 工具报错或模型调用失败 |
| 失联 | 灰 | 连不上服务器 |

「球在你这边」（回合答完、等你回答）时文字仍是空闲，靠**绿色慢呼吸**区分。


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

· 不需要 WebSocket
· 不需要改 Host 头
· 不要加 `/state` 路径前缀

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
