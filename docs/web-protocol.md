# 网页协议（开发者）

改网页路由或前端请求时读这里。三页共用的服务骨架、端点约定与 SSE 通道只在此说明一处；概念（SSE、任务通道）先见 [Learn 的网页协议概念](learn/20-网页协议.md#web-protocol)（home）。


三个本地网页工具（主页 `home`、译文调整 `edit`、打码 `mask`）共用一套骨架
`jpsub/webapp.py`，页面与脚本都是磁盘上的文件，状态靠 SSE 推送。

## 目录

| 路径 | 作用 |
| --- | --- |
| `jpsub/webapp.py` | 服务骨架：路由表 `Route`、`Request`、`App`（端口挑选/空闲退出/静态资源/SSE）、`serve()` |
| `jpsub/webassets.py` | 前端资源读取与类型：`page()` 读模板，`read_bytes()` 供静态路由，`serveable()` 白名单 |
| `jpsub/sse.py` | SSE 通道：`Channel`（订阅/推送/补发最后一帧）、`Hub`（按通道分组、定时快照 ticker） |
| `jpsub/jobspec.py` | 显式端点到任务的请求描述（`JobSpec`）与字段取值（`field`/`flag`/`debug_flag`/`op_label`） |
| `jpsub/web/*.html` | 页面模板（含少量 `@@TITLE@@` 之类占位符） |
| `jpsub/web/common.css` | 三页共用的样式层：`:root` token（配色/圆角/字体）、基础控件、`.pane/.sec/.grp/.st/.hint/.badge`、弹层 `.overlay/.dialog`、`#toast` |
| `jpsub/web/*.css` `jpsub/web/*.js` | 每页的布局与脚本；页面 CSS 只写自己的布局，控件与组件样式来自 `common.css` |
| `jpsub/web/common.js` | 三页共用的运行时：`$`/`esc`/`post`/`getJSON`/`boot`/`toast`/`subscribe`/`beacon`/`reloadPage` |
| `jpsub/web/autosave.js` | 三页共用的自动保存（`mkAutosave`，关页那次带 `keepalive`） |
| `jpsub/home.py` `jpsub/edit.py` `jpsub/mask.py` | 各自的端点与业务状态 |

资源随包安装：`pyproject.toml` 的 `[tool.setuptools.package-data]` 声明 `jpsub/web/*`。
缺文件时 `webassets` 明确报出期望路径，不回退内联副本（回退会让「改了没生效」变成静默问题）。

## 端点约定

- 所有端点失败返回 `{"ok": false, "err": "<中文短原因>"}`（键名只有 `err`）；文案经
  `webapp.clean_text` / `webapp.short_err` 处理：压成一行、抹掉 POSIX/Windows/UNC 绝对路径、
  超长截断，堆栈只进 `logs/home-<日期>.log`。兜底异常（`App._report`、各工具的 `on_error`）同样走这条路。，成功 `{"ok": true, ...}`；
  HTTP 状态码保持 200，前端只判 `ok`（`common.js` 的 `post()` 是唯一请求入口）。
  失败文案由 `common.js` 的 `toast()` 显示（`aria-live="polite"`，不打断操作）；只有不可逆操作的确认仍用
  `confirm`，多行文本（如「翻译用量」）仍用 `alert`。
- 路由不存在返回 404；`GET /` 渲染页面；数据文件坏掉时渲染 `<webapp.broken_page>` 的恢复指引页。
- 写操作只走 POST，来源校验在 `App._guard`：`Host` 必须是本机、`Origin` 必须与本服务完全同源
  （协议+主机+端口），`Sec-Fetch-Site: cross-site` 直接 403。

### 静态资源

`GET /web/<file>`：只提供 `jpsub/web/` 下的 `.js`/`.css`/`.json`/`.png`/`.svg`，
`..`、绝对路径与 `.html`（模板）一律 404。静态资源与页面模板都在每次请求时读盘，
改前端（含 `.html`）后刷新即生效，不需要重启进程。

### 初始数据

`GET /api/boot`：页面初始数据（尺寸、时长、条目/行、样式、播放速度等）一次取回。
页面模板里只剩服务端必须注入的文本占位符（标题、视频名），走 `render_page` 单遍替换 +
`html_escape`；不再把大段数据内联进 `<script>`。

### 任务端点（主页）

`POST /job/<action>`，请求体只有具名字段：

| action | 字段 | 说明 |
| --- | --- | --- |
| `download` | `url`, `only`(空/`download-only`/`notrans`/`burn`) | 下载（可链式翻译/烧录） |
| `run` `extract` | `path`/`name`, `force`, `notrans`, `burn` | 进程内串行任务（OCR 模型复用） |
| `translate` `render` `edit` `proofread` | `name`, `force` | 对工作目录操作 |
| `mask` `maskapply` `burn` | `name`/`path` | 对视频操作；`burn` 遇到 `masks.json` 会自动先打码 |

公共字段：`label`（任务名，取按钮文案）、`debug`（追加 `--debug`）、`extra`（自定义参数）、
`workflow`（① 的「识别」下拉：`vision`/`ocr`/`auto` → `--vision`/`--no-vision`/不传）、
`long`（① 的「长文」下拉：`1`/`0`/`auto` → `--long`/`--no-long`/不传，只作用于会翻译的
`download`、`run`、`translate`；未知取值一律报中文原因，不静默忽略）。

条目管理端点（主页，同样 body 里只有 `name`）：`POST /del`（删工作目录）、`POST /delvid`（删视频）、
`POST /archive`（归档：删视频、保留其余工作文件、移到 `output/archive/`）、`POST /unarchive`
（反归档移回 `output/`）。`name` 只接受 `output/` 的直接子目录名，归档条目用 `archive/<条目>`
这一种两级名字（`archive` 本身不是条目，更深层与 `..` 一律拒绝）。列表 `GET /list` 的每个条目带
`id`（列表名，归档条目为 `archive/<条目>`），归档条目另带 `archived: true`，主页把它们放进 ② 下面单独的「已归档」列表（自己的表头，默认收起）。
归档条目只接受删除与反归档：`POST /job/*` 的 `name` 指到归档条目时一律报「该条目已归档,先「反归档」再操作」。
`POST /archive` 在该条目还有任务在跑（`/job/*` 或内联任务的参数指向这个工作目录）时报
「该条目还有任务在跑,先终止」——归档会把目录移走，运行中的任务写的还是旧路径。

**规则**：动作/资源在路径；**POST 的数据一律在 JSON body**；GET 的筛选参数按 HTTP 常规放
query（`?name=`、`?scope=`）。上一版 `/cmd` 把动作名也塞进 body（`{sub, flags[]}`），路径对动作
无感知，日志与校验都得解析 body 才知道要干什么，已删除。

两处 query 例外，都是协议限制而非选择：

- `GET /events?ch=<通道>`：`EventSource` 构造函数不允许带请求体；
- `POST /upload-video?name=<文件名>`：body 是文件字节本身，元数据只能放 query。
`name`/`path`/`url` 只去首尾空白、**不折叠内部空白**：日文目录名里的全角空格（U+3000）也在
Python 的 `\s` 里，压平后路径就对不上了（只有 `label` 这种纯文案才压平）。
服务端把具名字段翻译成 argv（`JobSpec`），不再由前端拼 `sub` + `flags[]` 再解析回来。

## 状态推送（SSE）

`GET /events?ch=<通道>` 返回 `text/event-stream`（路由按前缀注册以容纳 `?ch=`，
但**只有** `/events` 本身开流，`/eventsX` 之类拼错的路径返回 404，免得前端写错地址时
表现为「连接正常但永远没数据」）：

| 通道 | 内容 | 推送时机 |
| --- | --- | --- |
| `apply` | `{seq, msg, busy}` | `set_apply()` 与结束时的 busy 翻转 |
| `detect` | `{seq, msg, busy, done, items}` | `set_detect()` 与结束帧 |
| `tr` | `{busy, log}` | 翻译线程每行日志、开始与结束 |
| `jobs` | `{n, jobs}` | 有人订阅时每 0.4s 算快照，内容变化才推 |

- 新连接先收到一帧当前状态（`Channel.subscribe` 补发最后一帧），刷新即可恢复。
- `seq` 是状态序号：页面靠它判断「这是新状态」，而不是比较文本（同段视频导出两次的
  完成文案完全相同）；因此本地提示（保存失败、上传百分比）不会被重复帧冲掉。
- 关页 beacon 也是 JSON：`POST /quit {"from":"pagehide"}`（`common.js` 的 `beacon()` 用 Blob 发
  JSON，卸载时带 body 也能发），服务端据此区分「关页」和「刷新/页内重载」——
  退出请求之后若又有页面连上 SSE，视为重载并取消退出；真的关掉页面才退。页内重载
  （翻译完成、保存后）走 `common.js` 的 `reloadPage()`，根本不发 beacon。
  「退出」按钮的请求不带该参数，页面开着也能退。
- 连接断开（关页/刷新）由处理循环发现并退订；服务停止时 `App.shutdown()` /
  `serve_forever()` 会 `hub.close()`，不留挂起线程。
- 旧的轮询端点 `/jobs`、`/trstatus`、`/apply-status`、`/detect-status` 已删除；
  无调用者的 `POST /page-close` 也一并删掉（关页信号统一走 `POST /quit {"from":"pagehide"}`）。

## 验收

| 脚本 | 覆盖 |
| --- | --- |
| `tests/verify_webapi.py` | 静态资源与类型、模板不对外、`/web/../` 穿越、`/api/boot` 结构（含坏数据时的中文原因）、`/job/*` 错误契约、`/cmd` 已删除、SSE 首帧与推送、**前端脚本里的请求路径都在服务端路由表里**、旧端点 404、连接生命周期、package-data |
| `tests/verify_webapp.py` | 三页 golden 基线（端点状态/类型/正文摘要）、上传链路、任务名与按钮文案、请求语义 |
| `tests/verify_webapp.py` 的 golden | `tests/fixtures/webapp_golden/<页>/responses.json` 记端点契约：`status`/`ctype` + JSON 结构（`json`，文本位写 `"<文本>"` 表示任意非空文本）、二进制响应（`file`）、标准库 404 页（`html_error`）。**只钉结构与数值，不钉中文文案**：改文案不用动 golden，改键名/状态码才要同步 |
| `tests/verify_page_js.py` | `jpsub/web/*.js` 无控制字符/未闭合引号、页面引用的资源 200 且类型正确、`node --check` |
| `tests/verify_gui_hardening.py` | 同源校验、`js_json`/`html_escape`、`.env` 写入、路径限制、打码条目校验、状态序号、损坏页 |
