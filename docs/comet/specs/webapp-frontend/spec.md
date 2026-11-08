# 本地网页工具前端与端点协议

## Overview

本 capability 规定三个本地网页工具——主页（`home`）、译文调整器（`edit` 的 `_Editor`）、打码选取器（`mask` 的 `_Picker`）——的**前端资源组织方式**与**页面↔服务端协议**：

- 前端资源（HTML/CSS/JS）是磁盘上的真实文件，位于 `jpsub/web/`，由静态路由提供，不再以 Python 字符串常量内联在模块里。
- 页面与服务端之间只有显式端点：每个动作一个端点、请求体只带具名字段；不再有「把 `sub` + `flags[]` 还原成 CLI argv」的通用入口。
- 端点响应统一为 `{"ok": true, ...}` / `{"ok": false, "err": "<中文短原因>"}`，页面直接显示 `err`。
- 状态变化通过 SSE（`text/event-stream`）推送，取代定时轮询。

页面外观、按钮文案、端口范围、启动与退出语义、任务队列行为、翻译与打码结果全部保持重构前的现状。

## Requirement: 前端资源位于磁盘

三页的 HTML、CSS 与 JS 必须是 `jpsub/web/` 下的真实文件，由静态路由提供；模块源码中不再保留页面正文。

- 静态路由形如 `GET /web/<file>`，只允许解析到 `jpsub/web/` 目录内的文件（含子目录时同样受限），未知文件返回 404。
- 响应带正确的 `Content-Type`（`.js` 为 JavaScript 类型、`.css` 为 `text/css`、`.html` 为 `text/html`）；不允许把 `.js` 当 `text/html` 发回导致浏览器拒绝执行。
- 资源必须随包安装：`pyproject.toml` 声明 `jpsub/web/*` 为 package-data，`webassets` 以模块相对路径定位，源码运行与安装后运行都能读到。
- 仍必须由服务端注入的少量文本（页面标题、视频名等）继续经 `render_page` 单遍替换与 `html_escape`，替换只做一遍，未知占位符原样保留。

### Scenario: 页面资源从磁盘读取并可被浏览器加载

- WHEN 启动任一工具并请求页面与它引用的脚本
- THEN 页面 200 返回，且其中引用的 `/web/*.js` 与 `/web/*.css` 也 200 返回并带正确 `Content-Type`
- AND 三个模块的源码中不再包含整段页面 HTML
Acceptance: A2

## Requirement: 显式端点

每个用户动作对应一个显式端点，请求体只包含该动作的具名字段。

- 通用入口 `POST /cmd`（`{sub, flags[], label, debug, url, path, name}`）删除，请求返回 404。
- 端点把具名字段翻译成一个任务描述（JobSpec：子命令、参数列表、任务名、输出目标），交给现有队列/执行器；不复制 CLI 的参数解析与校验规则，也不把请求体拼成命令行字符串再解析。
- 任务名与主页按钮文案的一致关系保持现状：显式端点显式接受任务名（或从固定动作映射得到），列表显示与用户点过的按钮一致。
- 前端不再出现 `sub:`/`flags:` 字段与 argv 拼接代码。

### Scenario: 前端只使用具名字段的显式端点

- WHEN 检查前端资源中的请求体与服务的路由表
- THEN 前端没有任何请求携带 `sub` 或 `flags` 字段
- AND `POST /cmd` 返回 404，而每个按钮对应的显式端点存在且按其具名字段工作
Acceptance: A3

### Scenario: 重构后既有页面功能保持可用

- WHEN 运行三页的 HTTP 与页面基线验收
- THEN 三页 `GET /` 均 200、页面无未替换占位符、内联/外部脚本通过语法检查
- AND 现有的任务、打码、译文调整、上传、投稿等端点的成功路径与基线一致
Acceptance: A1

## Requirement: 统一错误契约

所有显式端点在失败时返回 `{"ok": false, "err": "<中文短原因>"}`，成功时返回 `{"ok": true, ...}`。

- 业务失败（参数非法、前置条件不满足、外部命令失败）一律 `ok: false` + 中文短原因，HTTP 状态码保持 200，便于前端用同一段逻辑处理。
- 错误文案面向用户，不含 traceback、内部路径堆栈；长错误按现有 `short_err` 收敛并指向日志文件。
- 前端只有一处 `post()`/`request()` 负责判定 `ok` 并把 `err` 显示到页面对应位置，不再逐端点手写解析。

### Scenario: 非法请求得到统一的中文错误

- WHEN 向任一显式端点提交缺字段或非法字段（如空任务名、倒序时间、越界坐标）
- THEN 响应为 `{"ok": false, "err": "<中文>"}`，`err` 不含 traceback
- AND 页面把该文案显示给用户
Acceptance: A4

## Requirement: SSE 状态推送

四处状态轮询改为 SSE 推送，旧轮询端点删除。

- 新端点形如 `GET /events`（可按通道区分：应用打码、自动检测、翻译、任务列表），响应 `Content-Type: text/event-stream`，连接建立后立即推送一帧当前快照。
- 服务端在状态变化时推送新帧；前端收到后更新页面，不再有 `setInterval` 轮询。
- 旧端点 `/apply-status`、`/detect-status`、`/trstatus`、`/jobs` 删除并返回 404。
- 连接必须在页面关闭（`pagehide`）、程序退出、客户端断开时清理；空闲退出机制不被 SSE 长连接永久喂活；反复刷新不累积泄漏的订阅者与线程。
- 断线后前端可重连（`EventSource` 自带重连），重连首帧必须恢复当前真实状态而不是残留旧值。

### Scenario: 状态变化经 SSE 在一秒内到达页面

- WHEN 建立 SSE 连接并触发一次状态变化（如开始应用打码、任务状态推进）
- THEN 连接在 1 秒内收到包含新状态的事件帧
- AND 旧的四个轮询端点请求返回 404
Acceptance: A5

### Scenario: 关闭页面与退出时连接被清理

- WHEN 页面关闭或程序退出
- THEN SSE 订阅者被移除，空闲退出按现有语义生效，不发生线程/连接累积
Acceptance: A8

## Requirement: 安全不变量保持

重构不得削弱既有防护。

- 同源校验：`Host` 与 `Origin` 必须完全同源（协议+主机+端口），跨站 `Origin`、`Origin: null`、`Sec-Fetch-Site: cross-site` 一律 403。
- 静态路由不接受 `..`、绝对路径、反斜杠与编码绕过；`/conv` 的文件名限制、备份名限制、`.env` 单行化与转义规则保持现状。
- `js_json` 对 `<`、`>`、`&`、U+2028/2029 的 `\uXXXX` 转义保留；`render_page` 单遍替换保留。

### Scenario: 跨站请求与路径穿越仍被拒绝

- WHEN 发送跨站 `Origin` 的 POST，或请求 `/web/../jpsub/home.py`
- THEN 前者 403，后者 404/403，且不返回目录内容
- AND `verify_gui_hardening.py` 的同源、转义、路径限制检查全部通过
Acceptance: A6

## Requirement: 打包与安装可用

前端资源随包分发，安装后（非源码树）也能正常提供页面。

- `pyproject.toml` 的 `package-data` 包含 `jpsub/web/*`。
- `webassets` 通过 `importlib.resources`/模块相对路径定位资源，不依赖当前工作目录。
- 资源缺失时给出明确错误（指出期望路径），不回退到内联副本。

### Scenario: 安装后静态资源仍可解析

- WHEN 在非源码树路径下导入 `jpsub` 并请求静态资源路径
- THEN 资源路径解析成功且文件存在
- AND `pyproject.toml` 中存在 `jpsub/web/*` 的 package-data 声明
Acceptance: A7
