# 目标

把三个本地网页工具（主页 `home`、译文调整 `edit`、打码 `mask`）的 GUI，从「Python 字符串常量里的内联页面 + 通用 `/cmd`（`sub`+`flags[]` 镜像 CLI argv）+ 定时轮询」重构为「磁盘上的静态前端资源 + 显式 JSON 端点 + 统一 `ok`/`err` 契约 + SSE 推送」。

重构的判据是**用户看得见的行为一条都不变**：页面外观与按钮文案、端口、启动/退出方式、任务队列语义、打码与翻译结果全部保持现状；变的是代码组织方式与页面↔服务端的通信协议。

# 范围

## 通信协议

- 主页 `POST /cmd` 的 `{sub, flags[], label, debug, url, path, name}` 通用入口取消，改为每个动作一个显式端点（如 `POST /job/download`、`POST /job/translate`），请求体只携带该动作的具名字段；不再把 `flags[]` 拼成 CLI argv 再解析。
- 任务仍由同一套 `cli` 命令执行；显式端点负责把具名字段翻译成一个任务描述对象（JobSpec：命令、参数、任务名、输出目标），再交给现有 worker/队列，不复制 CLI 的参数校验逻辑。
- 三页的所有端点失败统一返回 `{"ok": false, "err": "<中文短原因>"}`，与现有成功形态 `{"ok": true, ...}` 对称；HTTP 状态码保持 200（页面用 JSON 判定），仅「路由不存在」「数据文件损坏页」沿用 404/页面。

## 前端资源

- 三页的 HTML/CSS/JS 从 Python 常量迁到 `jpsub/web/`（如 `home.html`、`home.js`、`common.css`、`common.js`），经静态路由 `GET /web/<file>` 提供，路径白名单限定在该目录内。
- 页面初始数据由 `GET /api/boot` 一次性返回（页面标题、视频名、尺寸、时长、条目、掩码、备份名等启动即可用的状态），前端不再依赖 HTML 内联的大段 `@@TOKEN@@` 数据块；仍必须服务端注入的少量文本继续走 `render_page` 单遍替换与 `html_escape`。
- 现有安全不变量保留：`render_page` 单遍替换、`js_json` 的 `<`/`>`/`&`/U+2028/2029 转义、`html_escape`、同源校验。

## 状态推送

- 用 SSE 取代四个定时轮询端点：打码页的 `/apply-status`、`/detect-status`，编辑页的 `/trstatus`，主页的 `/jobs`。新端点 `GET /events?ch=<通道>`（或等价路径）返回 `text/event-stream`，服务端在状态变化时推送快照。
- 断线重连、页面关闭（`pagehide`）、程序退出（`/quit`）时的连接清理必须干净：不得让空闲退出机制被 SSE 长连接永久喂活，也不得让已关闭页面的连接堆积。

## 目录结构

### 新建

- `jpsub/web/`：`common.css`、`common.js`、`home.html`、`home.js`、`edit.html`、`edit.js`、`mask.html`、`mask.js`（具体文件划分由实现决定，但必须是磁盘上的真实文件）。
- `jpsub/webassets.py`：静态资源读取、`Content-Type`、路径白名单与打包定位。
- `jpsub/sse.py`：SSE 通道（订阅者注册、快照推送、断线清理、keep-alive）。
- `jpsub/jobspec.py`：显式端点到任务的请求描述（JobSpec）与字段校验。
- `tests/verify_webapi.py`：端点契约与 SSE 的验收脚本。

### 修改

- `jpsub/webapp.py`：静态路由、SSE 响应、统一错误响应辅助、`/api/boot` 支持。
- `jpsub/home.py`、`jpsub/edit.py`、`jpsub/mask.py`：页面常量迁出、端点显式化、SSE 接入、轮询端点删除。
- `tests/verify_webapp.py`、`tests/verify_page_js.py`、`tests/verify_gui_hardening.py`、`tests/verify_pipeline.py`：按新协议调整（golden 基线重算，攻击面/契约检查保留并扩展）。
- `pyproject.toml`：`package-data` 包含 `jpsub/web/*`。
- `docs/home.md`、`docs/edit.md`、`docs/mask.md`、`docs/dev.md`（如有相关章节）、`CHANGELOG.md`：协议与文件位置变更。

### 删除

- 三页 `_PAGE` 常量里的 HTML/CSS/JS 正文。
- `/cmd` 的 `sub`/`flags` 解析分支与「把 flags 拼成 argv」的辅助代码。
- 四个轮询端点及其前端 `setInterval` 轮询循环。

### 明确不建

- 不引入前端框架、打包器或 npm 工具链（仍是纯 stdlib + 原生 JS）。
- 不引入 RPC 框架（JSON-RPC、gRPC、WebSocket）。
- 不改端口范围、启动横幅、浏览器自动打开、空闲退出阈值、单一 worker 的队列语义。
- 不改页面视觉、按钮文案、确认框措辞（已确认的现状必须逐字保留）。

# 非目标

- 不重构 OCR / 翻译 / 打码 / 烧录的业务算法与参数校验规则。
- 不改 CLI 子命令、参数与输出文案（`jpsub run/translate/mask/...` 保持原样）。
- 不改打包产物的结构与构建流程（除新增 `jpsub/web/` 资源的打包声明）。
- 不引入用户账号、鉴权、远程访问能力；服务仍只监听 `127.0.0.1`。
- 不做多用户并发编辑、协同、撤销栈等新功能。

# 约束与不变量

- 运行环境：Python 3.14，仅标准库（`http.server` 的 `ThreadingHTTPServer`、`text/event-stream` 手写）。
- 服务只绑定 `127.0.0.1`，端口范围保持现状（home 8790–8799、edit 8775–8784、mask 8765–8774）。
- 同源校验（`Host` 与 `Origin` 完全同源、`Sec-Fetch-Site: cross-site` 拒绝）与路径穿越防护必须继续生效。
- 写盘仍走 `utils.atomic_write_text`；`.env` 写入仍保持单行与转义规则；备份名与 `/conv` 路径仍受白名单限制。
- 空闲退出（`IdleQuit`）语义不变：编辑/打码页关闭页面后退出，SSE 长连接不得阻止或误触发退出。

# 关键决定

- **SSE 覆盖全部四处轮询**（用户选择）：页面状态更实时，代价是需要处理断线重连、线程推送与退出清理。
- **不引入前端框架/构建链**：三个页面的规模不足以承担工具链成本，且打包版要求零外部依赖。
- **删除旧协议而不是保留兼容层**：`/cmd` 只有本仓前端调用，保留两套会让后续维护重新分裂（干净切换）。
- **前端资源从磁盘读取**：源码运行与打包运行都从 `jpsub/web/` 读，`package-data` 声明保证安装后可用；找不到资源时明确报错而不是回退到内联副本。

# 验收示例

- A1 重构后三个页面的既有功能与基线一致：更新 golden 基线后 `tests/verify_webapp.py` 全项通过，三页 `GET /` 返回 200 且页面无未替换占位符、无 JS 语法错误。
- A2 前端资源位于磁盘：`jpsub/web/` 下存在三页的 HTML/CSS/JS；`GET /web/home.js` 返回 200 且 `Content-Type` 为 JS 类型；三个 Python 模块的源码中不再存在页面 HTML 字符串常量。
- A3 端点显式化：前端代码中不再出现 `sub:`/`flags:` 字段；`POST /cmd` 返回 404；每个按钮动作都有对应的显式端点，且请求体只用具名字段。
- A4 错误契约统一：任一显式端点在参数非法时返回 `{"ok": false, "err": "<中文短原因>"}`；页面把该文案显示给用户且不含 traceback/文件绝对路径堆栈。
- A5 SSE 生效：`GET /events` 返回 `text/event-stream`，状态变化在 1 秒内到达页面；四个旧轮询端点（`/apply-status`、`/detect-status`、`/trstatus`、`/jobs`）已删除并返回 404。
- A6 安全不回归：同源校验、跨站 403、`js_json` 转义、`render_page` 单遍替换、`/conv` 与备份名路径限制、`.env` 单行化继续通过 `tests/verify_gui_hardening.py`。
- A7 打包可用：`pyproject.toml` 声明 `jpsub/web/*` 为 package-data；从安装目录（非源码树）导入 `jpsub` 时静态资源路径可解析，测试以路径断言而非手工拷贝。
- A8 退出与连接清理：编辑/打码页关闭页面后程序按现有语义退出；SSE 连接不会让空闲退出失效，也不会在多次刷新后累积泄漏线程（以连接数断言）。

# 验证要求

- `tests/verify_webapp.py`、`tests/verify_page_js.py`、`tests/verify_workdir.py`、`tests/verify_port_tools.py`、`tests/verify_gui_hardening.py`、`tests/verify_pipeline.py` 全部通过（基线按新协议重算，检查项不得删减）。
- 新增 `tests/verify_webapi.py` 覆盖：显式端点的成功/失败契约、`/web/*` 静态资源与 `Content-Type`、`/api/boot` 结构、SSE 首帧与状态推送、已删除端点返回 404、`/web/../` 路径穿越被拒。
- 不得以「跑真实 OCR/翻译 API」作为验收手段；需要外部能力时用假实现或 monkeypatch。
