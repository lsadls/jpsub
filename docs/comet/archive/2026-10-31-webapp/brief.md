# 目标

把三个本地网页工具（主页 `home`、打码选取器 `mask` 的 `_Picker`、译文调整器 `edit` 的 `_Editor`）收敛到同一个 `jpsub.webapp` module：一个本地 HTTP 工具 = 一份路由表 + 一个服务骨架。三个工具只提供自己的路由与业务方法，不再各自复制「挑端口、开浏览器、`serve_forever`、空闲退出、解析 query、拼 JSON 响应」这套骨架。

动机（当前实现的重复与耦合）：

- 三个 `BaseHTTPRequestHandler` 子类里共 70 处 `self.path` 比较（home 38 / mask 16 / edit 16），全部是 4–6 层缩进的 `if/elif` 链，新增一个端点要在同一条链里找位置。
- 三份重复的启动骨架：`utils.pick_server` + `utils.open_browser` + `serve_forever` + `try/except KeyboardInterrupt`（mask/edit 还要额外接 `utils.IdleQuit`）。
- 11 处函数内 `import urllib.parse`（home 8 / mask 2 / edit 1）各自解析 query。
- 113 处 `utils.http_json` / `http_page` / `http_bytes` / `http_video` / `render_page` 调用点把响应细节散落在三个工具里。

用户可见行为必须不变：页面 HTML、端点路径、状态码、JSON 字段、端口范围、空闲退出阈值、命令行子命令与输出文案全部保持原样。

# 范围

## 目录结构

### 新建

- `jpsub/webapp.py`：本地网页工具的骨架——`App`（路由表 + 服务 + 生命周期）、`Route`、`Request`（query/body/响应方法）、`serve()`，以及从 `utils` 迁入的响应与生命周期辅助。
- `tests/verify_webapp.py`：本 change 的验收脚本（路由骨架、HTTP golden 等价、空闲退出、回归）。
- `tests/fixtures/webapp_golden/`：改动前用当前实现捕获的三工具 HTTP 响应快照。
- `docs/comet/changes/webapp/specs/webapp/spec.md`：本 change 的完整目标规格。

### 修改

- `jpsub/home.py`：`H` 类的 `do_GET`/`do_POST` 两条 `if/elif` 链改为路由表；`_Home` 持有 `webapp.App`；`home_page()` 走 `webapp.serve()`。
- `jpsub/mask.py`：`_Picker` 同上，`picker()` 走 `webapp.serve()`，空闲退出由骨架统一 `touch`。
- `jpsub/edit.py`：`_Editor` 同上，`editor()` 走 `webapp.serve()`。
- `jpsub/utils.py`：删去迁走的 HTTP 服务辅助（`pick_server` / `open_browser` / `IdleQuit` / `http_page` / `http_json` / `http_bytes` / `http_video` / `render_page`）。
- `CHANGELOG.md`：记录本次内部重构（无用户可见变化）。

### 删除

- 三个工具里的 `self.path ==` / `self.path.startswith(` 比较链。
- 三个工具里函数内的 `import urllib.parse` 与手写 query 解析。
- `utils.py` 中被 `webapp` 取代的 8 个辅助函数/类。

### 明确不建

- 不引入 Web 框架（Flask/FastAPI 等）或新依赖，仍用标准库 `http.server`。
- 不改页面 HTML/JS/CSS，不改端点路径与 JSON 字段，不改端口范围与空闲退出阈值。
- 不动流水线阶段（已由 `pipeline-interface` 完成）、工作目录约定（候选 3）、打码与自动去人（候选 4）。

# 非目标

- 不改变任何子命令的参数、默认值、输出文案与退出码。
- 不改变 `.jpsub/` 布局、文件格式、页面外观与交互。
- 不改变主页的任务队列/子进程管理语义（inline 串行、launch 不联动、退出时清理子进程）。
- 不新增端点、不新增页面、不改绑定地址（仍为 127.0.0.1）。

# 验收示例

- A1：`jpsub/webapp.py` 存在并公开 `App` / `Route` / `Request` / `serve`；`home.py` / `mask.py` / `edit.py` 中不再出现 `self.path ==` 或 `self.path.startswith(`，也不再出现函数内的 `import urllib.parse`。
- A2：三个工具的 HTTP 服务由同一份实现创建——`pick_server`、`open_browser`、`serve_forever`、`IdleQuit` 的调用只出现在 `webapp.py` 中，三个工具模块里不再出现这些符号。
- A3：同一夹具下，三工具的 HTTP 响应与改动前捕获的 golden 一致：`GET /`（页面 HTML 逐字节）、`GET /ping`、`GET /list`、`POST /page-close`、未知路径（状态码与响应体）。
- A4：打码选取器与译文调整器页面仍渲染出原有关键标记（标题、`video` 元素、脚本入口）；空闲退出语义不变——页面关闭 beacon（`/quit`）后若再无请求，服务在既有阈值内关闭；期间有请求则继续服务。
- A5：主页 `spawn`（子进程）/`launch`（子进程不联动）/内联任务三条路径行为不变，任务状态板 JSON 字段与状态取值不变。
- A6：`tests/verify_port_tools.py`、`tests/verify_home_timeline.py`、`tests/verify_pipeline.py`、`tests/verify_upload_local.py` 与新增 `tests/verify_webapp.py` 全部通过，且 `python -m py_compile jpsub/*.py` 通过。

# 约束与不变量

- `jpsub.webapp` 不得 import `jpsub.cli` / `jpsub.home` / `jpsub.mask` / `jpsub.edit`（骨架不反向依赖具体工具）；依赖方向为 `home / mask / edit → webapp → utils`。
- 路由匹配语义与现状一致：精确匹配用完整路径，前缀匹配（现有 `startswith("/frame?")` 等）保留「带 query 的前缀」含义。
- 每个请求仍要触发空闲退出的 `touch`（现状 mask/edit 在 `do_GET`/`do_POST` 首行调用）。
- 现有验收脚本不得为了配合重构而修改断言口径。

# 验证方式

- golden 等价：Build 第一步用改动前实现捕获 `tests/fixtures/webapp_golden/`（三工具各自的关键端点状态码 + 响应体），之后每次验收都用当前实现重跑并逐字节比对；HTML 含随机/时间成分的端点只比对状态码与稳定片段。
- 源码检查：A1/A2 用可重复的文本检索判断，不依赖人工目视。
- 回归：五个验收脚本 + `py_compile`。
