# Hermes 信使灯 · Hermes Beacon

<p align="center">
  <img src="assets/app-256.png" width="128" alt="Hermes 信使灯">
</p>

<p align="center">一个展示 Hermes 工作状态的桌面小屏幕</p>

<p align="center">
  <img src="assets/forms.png" width="100%" alt="系统托盘 / 常规模式 / 桌面快捷方式">
</p>

- **常规模式** —— 桌面上的小窗口，上英文下中文，大字，滚轮可缩放
- **仿桌面图标** —— 跟桌面图标一样大，也可以滚轮缩放。
- **系统托盘** —— 右下角托盘里的图标，一直显示。状态变了颜色跟着变

本地、局域网和反代到公网都可用

## 形态对照

### 常规模式

| 状态 | 颜色 | 屏幕上写什么 | 什么时候出现 |
|---|---|---|---|
| 工作 | 黄 | 上 WORKING，下 工作中 | 思考、执行任务 |
| 空闲 | 绿 | 上 IDLE，下 空闲 | 闲着 |
| 出错 | 红 | 上 ERROR，下 出错了 | 工具报错或模型调用失败 |
| 失联 | 灰 | 上 OFFLINE，下 失联 | 连不上服务器 |

### 仿桌面图标

| 状态 | 颜色 | 屏里两个字 |
|---|---|---|
| 工作 | 黄 | 工作 |
| 空闲 | 绿 | 空闲 |
| 出错 | 红 | 出错 |
| 失联 | 灰 | 失联 |

### 系统托盘

| 状态 | 颜色 | 图标样子 |
|---|---|---|
| 工作 | 黄 | 两个黄点 |
| 空闲 | 绿 | 两个绿点 |
| 出错 | 红 | 两个红点 |
| 失联 | 灰 | 两个灰点 |

「球在你这边」（回合答完、等你回答）时：
1. 常规模式：**绿色慢呼吸**；
2. 托盘图标：**圆点闪烁**。

## 如何使用

两步：先在跑 Hermes 的机器上装服务端，再在 Windows 上跑这个客户端。

### 一、服务端（让 Hermes 自己装）

把下面这段整个发给你的 Hermes，它会自己装好，最后给你一个地址：

```text
帮我把「Hermes 信使灯」的服务端装上，让我能在 Windows 桌面看到你的工作状态。

1. 从下面这个地址下载 beacon_http.py，存到 ~/.hermes/scripts/beacon_http.py
   https://raw.githubusercontent.com/yanyu2023/hermes-beacon-desktop/master/server/beacon_http.py
2. 把仓库里 server/hermes-beacon-plugin/ 整个目录放到 ~/.hermes/plugins/hermes-beacon/
3. 在 ~/.hermes/config.yaml 的 plugins.enabled 里加上 hermes-beacon
4. 建一个 systemd 服务跑 beacon_http.py，监听 8099，开机自启
5. 重启网关让插件生效 —— 重启前先问我一句，别自己动手
6. 装完给我一个能访问的地址（内网 IP:8099，或者帮我反代好的域名）
```

装完自检：浏览器打开 `http://你的IP:8099/health`，能返回一段 JSON 就说明服务端是好的。

### 二、客户端（Windows）

1. 到 [Releases](https://github.com/yanyu2023/hermes-beacon-desktop/releases/latest) 下载 zip，解压到一个固定的文件夹（别放下载目录，容易被清理）
2. 双击 `HermesBeacon.exe`，不用安装
3. 第一次打开会弹设置：选协议、填地址、密钥留空
4. 保存，它就出现在屏幕右下角了

第一次运行可能弹「Windows 已保护你的电脑」，因为程序没有代码签名证书。点「更多信息」，再点「仍要运行」。

### 三、地址怎么填

看你自己的网络情况选一种：

| 你的情况 | 地址填什么 | 密钥 |
|---|---|---|
| 只在同一个局域网看 | `192.168.1.10:8099` | 不用 |
| 装了 Tailscale | `100.x.x.x:8099` | 不用 |
| 有公网 IP，用 Lucky / Nginx 反代 | `你的域名:57483` | 建议开 |
| 没公网、也不想组网 | Cloudflare Tunnel 给的地址 | 建议开 |

Tailscale 这条路最省事：服务器和看状态的电脑各装一个、登录同一个账号，两端就有固定的 100.x 地址，跟在家连内网一样，不用动路由器，也不用买域名。

一条公网 IP 都没有、又不想装 Tailscale，就在服务器上装 `cloudflared`，把它挂到你的域名下面，它给你一个 https 地址，同样不用开端口。

### 四、容易卡住的地方

**装服务端会重启一次网关**，因为要加载插件。你正在跑的对话会中断一下，挑不忙的时候装。

**外网暴露建议开密钥**。默认不校验，是方便自己人用；一旦反代到公网，谁都能看到你在不在干活。开法：服务端环境变量加 `BEACON_REQUIRE_TOKEN=1`，客户端设置里把密钥填上。

**端口 8099 被占用**。装的时候换个端口（`BEACON_PORT=8100`），客户端地址跟着改。

**显示失联**。先用浏览器打开 `http://你的IP:8099/health`：能打开就是客户端地址填错了，打不开就是服务端或网络的问题。

**一直空闲但 Hermes 明明在干活**。检查插件加载了没有（`hermes plugins list` 里应该有 hermes-beacon），以及网关装完之后是不是没重启。
