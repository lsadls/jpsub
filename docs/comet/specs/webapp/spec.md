# 本地网页工具（webapp）：一份路由表 + 一个服务骨架

## Overview

`jpsub` 的三个本地网页工具——主页（`home`）、打码选取器（`mask` 的 `_Picker`）、译文调整器（`edit` 的 `_Editor`）——共用同一套 HTTP 骨架：`jpsub.webapp` 提供 `App`（路由表 + 服务 + 生命周期）、`Route`、`Request`（query/body/响应方法）与 `serve()`。

三个工具只描述「自己有哪些端点、每个端点做什么」，不再各自实现挑端口、开浏览器、`serve_forever`、空闲退出、query 解析与响应封装。

本 capability 不改变任何用户可见行为：页面 HTML、端点路径、状态码、JSON 字段、端口范围、空闲退出阈值、命令行子命令与输出文案全部保持原样。

## Requirement: 服务骨架

`webapp.App` 拥有一个本地 HTTP 服务：绑定 127.0.0.1、在给定端口范围内挑第一个可用端口、持有路由表、可选接入空闲退出。

- `App(owner, routes, *, ports, idle=False)`：`owner` 是工具的状态对象（路由处理函数通过 `Request.app` 访问它），`routes` 是 `Route` 序列。
- `App.srv`：已绑定的 `HTTPServer`；`App.serve()`：打印地址、延迟打开浏览器、`serve_forever()`，`KeyboardInterrupt` 时安静退出。
- `idle=True` 时每个请求都刷新空闲计时，无请求超过阈值即 `shutdown()`（阈值与现状一致）。
- `webapp.serve(app, banner, *, on_exit=None)`：三个工具共用的启动入口，负责打印 banner、调用 `App.serve()`，退出时执行 `on_exit`。

### Scenario: 三个工具共用同一份骨架

- WHEN 检索 `home.py` / `mask.py` / `edit.py` 的源码
- THEN 三个文件中都不出现 `pick_server`、`open_browser`、`serve_forever`、`IdleQuit`
- AND 三者都通过 `webapp.App` / `webapp.serve` 获得服务与生命周期
Acceptance: A2

## Requirement: 路由表

`Route` 描述一个端点：方法（GET/POST）、匹配方式（精确路径或前缀）、处理函数。`App` 在分发时按注册顺序取第一个匹配项，未命中返回 404。

- 精确匹配：`Route("GET", "/ping", handler)` 匹配路径 `/ping`（忽略 query）。
- 前缀匹配：`Route("POST", "/upload-video", handler)` 匹配 `/upload-video?name=…` 等一切以该前缀开头的路径（与现状 `startswith` 语义一致，含 query 部分）。
- 处理函数签名 `handler(req: Request) -> None`，负责自己写响应。
- `Request` 暴露：`path`（不含 query）、`query`（`dict[str, list[str]]`）、`q(name, default="")`（单值取值）、`body`（bytes）、`json()`（解析 body 为 dict，空 body 返回 `{}`）、`app`（所属工具的状态对象）。
- `Request` 同时提供响应方法：`page(html)`、`json(obj)`、`bytes(data, ctype)`、`video(path)`、`error(code)`，语义与现状 `utils.http_*` 一致。
- 每个请求在分发前刷新空闲计时。

### Scenario: 端点从 if/elif 链迁到路由表

- WHEN 检索 `home.py` / `mask.py` / `edit.py` 的源码
- THEN 三个文件中都不出现 `self.path ==` 与 `self.path.startswith(`
- AND 也不出现函数内的 `import urllib.parse`
Acceptance: A1

## Requirement: 行为等价

三个工具的 HTTP 行为与改动前逐项一致。

- 页面端点返回的 HTML 与改动前逐字节相同（页面模板仍留在各自模块，骨架不介入模板内容）。
- JSON 端点的状态码、`Content-Type` 与响应体字段不变。
- 未知路径仍返回 404，状态码与响应体不变。
- 端口范围、绑定地址、空闲退出阈值不变。

### Scenario: HTTP 响应与改动前一致

- WHEN 用同一夹具分别启动三个工具，依次请求各自的关键端点（`GET /`、`GET /ping`、`GET /list`、`POST /page-close`、未知路径）
- THEN 每个端点的状态码与响应体都与改动前捕获的 golden 逐字节相同
Acceptance: A3

## Requirement: 空闲退出

打码选取器与译文调整器的空闲退出语义不变：页面关闭 beacon（`/quit`）后开始计窗口期，任何请求（含页面轮询）都续期；窗口期内无新请求才关闭服务。

- 空闲计时由骨架统一刷新，工具不再逐个端点调用 `touch`。
- 主页不使用空闲退出（现状如此），仅 Ctrl+C 或页面「退出程序」按钮结束。

### Scenario: 无请求后自行退出

- WHEN 启动译文调整器、发送 `/quit` 后停止发请求，等待超过阈值
- THEN 服务关闭，进程退出
- AND 期间每次请求都会推迟退出（持续轮询则服务不关）
Acceptance: A4

## Requirement: 页面渲染

选取器与调整器的页面仍由各自模块的模板 + 占位替换生成，替换规则不变；页面关键标记（标题、`video` 元素、脚本入口）保持不变。

- 模板替换辅助由 `webapp.render_page(page, mapping)` 提供（从 `utils` 迁入，语义不变）。
- 主页页面同样保持逐字节不变。

### Scenario: 页面仍渲染出原有关键标记

- WHEN 请求 `GET /`（选取器、调整器、主页）
- THEN 返回 200 且 HTML 含各页面原有的标题、`video` 元素与脚本入口
Acceptance: A4

## Requirement: 主页任务管理

主页的任务编排（内联串行队列、`spawn` 子进程、`launch` 不联动、退出时清理子进程）语义不变，只是改为通过路由表暴露端点。

- `/submit`、`/jobs`、`/log`、`/kill`、`/quit` 等端点的入参与返回字段不变。
- 任务状态板 JSON 的字段名与状态取值不变。

### Scenario: 任务三条路径行为不变

- WHEN 通过 HTTP 提交内联任务、`spawn` 子进程与 `launch` 子进程
- THEN 内联任务按队列串行执行、`spawn` 任务出现在任务状态板、`launch` 任务退出不联动主页
Acceptance: A5

## Requirement: 依赖方向

骨架不反向依赖具体工具：`jpsub.webapp` 只依赖标准库与 `jpsub.utils`（以及需要的 `jpsub.settings`），不 import `cli` / `home` / `mask` / `edit`。

### Scenario: 导入骨架不引入工具模块

- WHEN 在干净进程里 `import jpsub.webapp`
- THEN `sys.modules` 中不出现 `jpsub.home`、`jpsub.mask`、`jpsub.edit`、`jpsub.cli`
Acceptance: A1

## Requirement: 回归

既有验收脚本与本 change 新增脚本全部通过，且全部模块可编译。

### Scenario: 全量回归

- WHEN 依次运行 `tests/verify_webapp.py`、`tests/verify_pipeline.py`、`tests/verify_port_tools.py`、`tests/verify_home_timeline.py`、`tests/verify_upload_local.py` 与 `python -m py_compile jpsub/*.py`
- THEN 全部退出码为 0
Acceptance: A6
