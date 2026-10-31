---
generated_from_state_version: 19
---

# 验证

## 当前结果

- 结果: **已归档**
- 验证情况: **已完成检查，验证结果已确认**
- 目标周期: 2
- 迭代: 3
- 验证器尝试次数: 1
- 完成时间: 2026-10-31T03:39:47.546Z
- 摘要: 第三轮独立复核通过。Request.json() 现对空体也抛 ValueError(等价 json.loads(body)),需要容忍空体的三处显式写 req.json() if req.body else {}(home _post_ctx、edit /translate、edit /render),与 HEAD 实现逐项对照:edit /style、/save、/unt、/conv 空体重新返回 {"ok": false, "err": "Expecting value: ..."},/render 与 /translate 空体仍 ok:true,/restore 空体/非法体仍视为未指定备份;home /cmd、/page-close、/kill 空体与 mask /save、/quit 空体均与旧实现一致(唯一差异是 home 非法体返回 JSON 错误而非断连,已列为有意改进)。golden 端点仍与 HEAD 逐字节一致,路由表不变,5 个验收脚本与 py_compile 全绿(71/37/35/0/0),ruff 无新增。未修改仓库文件,临时文件已清理。

## 验收

| 编号 | 结果 | 来源 | 验收项 | 原因 |
| --- | --- | --- | --- | --- |
| A1 | passed | brief.md | A1：`jpsub/webapp.py` 存在并公开 `App` / `Route` / `Request` / `serve`；`home.py` / `mask.py` / `edit.py` 中不再出现 `self.path ==` 或 `self.path.startswith(`，也不再出现函数内的 `import urllib.parse`。 | rg 复核:home/mask/edit 的 self.path 比较链 0 处、import urllib 0 处、pick_server/open_browser/serve_forever/IdleQuit 0 处;jpsub/webapp.py 仍公开 Route(:51)/Request(:61)/App(:158)/serve(:254);本轮只改 Request.json() 与三处容忍空体的调用点,未动骨架接口。 |
| A2 | passed | brief.md | A2：三个工具的 HTTP 服务由同一份实现创建——`pick_server`、`open_browser`、`serve_forever`、`IdleQuit` 的调用只出现在 `webapp.py` 中，三个工具模块里不再出现这些符号。 | 建服务仍统一 webapp.App(jpsub/home.py:1725、jpsub/mask.py:715、jpsub/edit.py:909),启动仍统一 webapp.serve(jpsub/home.py:1750、jpsub/mask.py:1331、jpsub/edit.py:991);端口 8790/8765/8775 与横幅文案未变。 |
| A3 | passed | brief.md | A3：同一夹具下，三工具的 HTTP 响应与改动前捕获的 golden 一致：`GET /`（页面 HTML 逐字节）、`GET /ping`、`GET /list`、`POST /page-close`、未知路径（状态码与响应体）。 | HEAD 导出包 vs 工作区:18+6+5 个 golden 端点两套都与 golden 逐字节一致;空体矩阵逐项对照旧实现 —— edit /style、/save、/unt、/conv 空体恢复 {"ok":false,"err":"Expecting value: ..."},/render 与 /translate 空体仍 ok:true,/restore 空体与非法体仍视为未指定备份,/quit 空体 ok:true;home /cmd 空体 → 未知子命令:、/page-close 空体 ok:true、/kill 空体一致;mask /save 空体、/quit 空体、/backups、/restore、/cutclip 全部与旧实现一致;AST 复核路由表 29/14/15 条集合与顺序不变。 |
| A4 | passed | brief.md | A4：打码选取器与译文调整器页面仍渲染出原有关键标记（标题、`video` 元素、脚本入口）；空闲退出语义不变——页面关闭 beacon（`/quit`）后若再无请求，服务在既有阈值内关闭；期间有请求则继续服务。 | 三页面 GET / 与 HEAD 逐字节一致(golden 比对通过),含 <title>/<video>/<script>;TCP 纯连接探活:mask 与 edit 在 /quit 后持续请求时存活、/quit 后静默超阈值即关闭(1.5s+2.0s 未变);前缀端点仍接受 query(home /ping?t=1 → 200),精确端点仍拒绝 query(/list?x=1、mask /exists?x=1 → 404)。 |
| A5 | passed | brief.md | A5：主页 `spawn`（子进程）/`launch`（子进程不联动）/内联任务三条路径行为不变，任务状态板 JSON 字段与状态取值不变。 | 独立探针 14/14:home POST /quit 空体仍被忽略且服务与 /ping 存活、launch 子进程退出后主页存活且 st=done、/jobs 含 idx/st/label/line/lines、_spawn_inline 可取到、/upload-video 3MB 分块写盘字节一致、POST 异常回 {ok:false,err}、GET 异常 500/断连。 |
| A6 | passed | brief.md | A6：`tests/verify_port_tools.py`、`tests/verify_home_timeline.py`、`tests/verify_pipeline.py`、`tests/verify_upload_local.py` 与新增 `tests/verify_webapp.py` 全部通过，且 `python -m py_compile jpsub/*.py` 通过。 | py_compile jpsub/*.py 0;verify_webapp.py 通过 71 项/失败 0(新增 /style 空体 ok:false、/quit 空体 ok:true、/translate 空体路径三条);verify_pipeline.py 37/0;verify_port_tools.py 35/0;verify_home_timeline.py 0;verify_upload_local.py 0;ruff 同配置 52 条、webapp.py 0 条(HEAD 63 条,无新增)。 |

## 检查

| 检查 | 命令 | 工作目录 | 状态 | 退出码 | 耗时 |
| --- | --- | --- | --- | ---: | ---: |
| 网页骨架与三工具 HTTP 等价验收 | tests/verify_webapp.py | . | passed | 0 | 11157 ms |
| pipeline 接口与 golden 等价验收 | tests/verify_pipeline.py | . | passed | 0 | 766 ms |
| 既有移植工具验收 | tests/verify_port_tools.py | . | passed | 0 | 104 ms |
| 主页页面关闭与字幕时间轴验收 | tests/verify_home_timeline.py | . | passed | 0 | 7059 ms |

### Builder 报告的证据

以下为 Builder 报告，不等同于 Runtime 检查凭据或独立验收结果。

- tests/verify_webapp.py: passed — 通过 71 项，失败 0 项
- tests/verify_pipeline.py: passed — 通过 37 项，失败 0 项
- tests/verify_port_tools.py: passed — 通过 35 项，失败 0 项
- tests/verify_home_timeline.py: passed — 退出码 0，四项全过
- tests/verify_upload_local.py: passed — OK
- py_compile jpsub/*.py: passed — 全部模块通过
- ruff check jpsub/: passed — 改动文件只剩改动前既有的 8 条告警（PLW1510/B023/S110/F821 np/SIM115/BLE001），无新增
- 启动冒烟：home / mask / edit: passed — 横幅与端口逐字不变：jpsub 主页:http://127.0.0.1:8790/(…Ctrl+C 退出)、打码选取器:…8765/…、译文调整器:…8775/…
- 端点冒烟：mask/edit 全部 POST 路由: passed — /save 落盘、/backups、/frame、/img 404、/upload 400、/cutclip、/restore、/quit；edit /style、/save、/render、/conv、/restore、/trstatus、/video 404、/frame 500
- tests/verify_deman.py: not-run — 处理真实参考片耗时超预算；本改动未触及打码/去人逻辑
- 异常输入语义对比（旧实现 vs 新实现）: passed — 非法 JSON：edit /style、/render 旧新都回 {ok:false,err:Expecting value...}；/restore 非法 JSON 旧新都走 restore_from_orig；带 query 的精确端点旧新都 404
- 已知限制: 空闲退出语义与改动前一致：只有页面关闭 beacon（/quit）后进入窗口期，窗口期内无新请求才 shutdown；没有 beacon 时不会自动退出（tests/verify_webapp.py 按此断言）。
- 已知限制: 视频流式接口（/video、/frame 的 JPEG 响应）仍在骨架里直接写 req.http.wfile / req.video()，以保留 Range 与分块写出语义；home /upload-video 仍分块读 req.http.rfile 写盘（3MB 实测字节一致），mask /upload 与改动前一样整体读入请求体。
- 已知限制: tests/verify_webapp.py 只覆盖关键端点（18/6/5 条），58 条路由中其余端点靠手工 smoke 验证（见 checks），不是自动化断言。
- 已知限制: utils 中被删除的 8 个 HTTP 辅助已全仓 grep 确认无其他调用者；若第三方脚本直接调用 utils.http_json 会失效（仓库内无此情况）。
- 已知限制: 端口区间、绑定地址（127.0.0.1）与空闲退出阈值（1.5s + 2s 窗口）全部未变；_Picker.work 的 masks_path.parent.parent 反推未动（属改动3 范围）。
- 已知限制: tests/verify_deman.py 未跑（真实参考片）；本改动未触及 mask 的去人逻辑。

## 阻塞项

_无。_

## 风险与跳过的工作

- home POST 非法 JSON 体现在返回 {"ok": false, "err": "Expecting property name..."}(旧实现因 body 解析在最外层而 500/断连),/page-close 非法体回 {ok:true};与上一轮记录一致,属有意改进(等价于旧实现的全局 except),更安全无副作用。
- tests/verify_deman.py 仍未跑(需真实参考片),本改动未触及打码/去人逻辑。
- tests/verify_webapp.py 的 golden 覆盖仍为 18/6/5 个端点,其余路由依赖手工 smoke;本轮补充了空体/非法体矩阵与 14 项进程内探针作为证据。

## 之前的迭代

| 目标周期 | 迭代 | 尝试 | 结果 | 未解决项 | 摘要 | 完成时间 |
| ---: | ---: | ---: | --- | --- | --- | --- |
| 1 | 1 | 0 | recovery | — | Native confirmed acceptance criteria changed | 2026-10-31T03:24:10.917Z |
| 2 | 1 | 1 | pass | — | 独立复核 A1-A6 全部通过:骨架 App/Route/Request/serve 到位,三工具 58 条 Route 与 HEAD 的 58 个 if/elif 分支逐一对应(方法、路径、prefix 标志、顺序经 AST 比对完全一致),关键端点与 HEAD 实现及 golden 均逐字节一致,页面/端口/横幅/空闲退出阈值未变,5 个验收脚本与 py_compile 全绿。发现 2 处非验收范围的行为漂移(非法 JSON 体下 edit /style、/render 语义;精确路由接受 query 串),均不影响页面实际请求,已记入 risks。未修改仓库文件,临时文件已清理。 | 2026-10-31T03:30:07.199Z |
| 2 | 1 | 1 | recovery | — | 按第一轮验收发现的两处异常输入路径漂移做修正：精确端点恢复为按原始 path 匹配（带 query 仍 404），Request.json() 改回严格解析（非法 JSON 由各处理函数 try/except 兜底，回 {ok:false}），并补两条回归断言。 | 2026-10-31T03:31:53.680Z |
| 2 | 2 | 1 | pass | — | 第二轮独立复核通过。两处上轮风险的修复经 HEAD 导出包对比确认:精确端点重新拒绝 query(/list?x=1、POST /del?x=1、/exists?x=1、/ping?x=1 均 404,前缀端点仍 200),非法 JSON 体在 edit /style、/render、/save、/conv、/unt、/restore 与 mask 端点恢复旧响应;正常路径(合法 JSON、空体 /quit、空体 /translate、home _post_ctx)未受影响;golden 18+6+5 端点与 HEAD 仍逐字节一致,路由表 29/14/15 集合与顺序不变,5 个验收脚本与 py_compile 全绿(69/37/35/0/0),ruff 无新增。仅剩一处同类残余:edit POST /style 空体仍回 ok:true(旧 ok:false),页面不产生该请求,已列入 risks。未修改仓库文件,临时文件已清理。 | 2026-10-31T03:35:53.590Z |
| 2 | 2 | 1 | recovery | — | 按第二轮验收发现的空请求体差异做最后对齐：Request.json() 改为严格解析（空体也抛），home /cmd 与 edit /translate、/render 显式容忍空体（req.json() if req.body else {}），edit /style、/restore 等保持旧语义；补 3 条空体断言。 | 2026-10-31T03:36:47.708Z |
| 2 | 3 | 1 | pass | — | 第三轮独立复核通过。Request.json() 现对空体也抛 ValueError(等价 json.loads(body)),需要容忍空体的三处显式写 req.json() if req.body else {}(home _post_ctx、edit /translate、edit /render),与 HEAD 实现逐项对照:edit /style、/save、/unt、/conv 空体重新返回 {"ok": false, "err": "Expecting value: ..."},/render 与 /translate 空体仍 ok:true,/restore 空体/非法体仍视为未指定备份;home /cmd、/page-close、/kill 空体与 mask /save、/quit 空体均与旧实现一致(唯一差异是 home 非法体返回 JSON 错误而非断连,已列为有意改进)。golden 端点仍与 HEAD 逐字节一致,路由表不变,5 个验收脚本与 py_compile 全绿(71/37/35/0/0),ruff 无新增。未修改仓库文件,临时文件已清理。 | 2026-10-31T03:39:47.546Z |



## 结论

第三轮独立复核通过。Request.json() 现对空体也抛 ValueError(等价 json.loads(body)),需要容忍空体的三处显式写 req.json() if req.body else {}(home _post_ctx、edit /translate、edit /render),与 HEAD 实现逐项对照:edit /style、/save、/unt、/conv 空体重新返回 {"ok": false, "err": "Expecting value: ..."},/render 与 /translate 空体仍 ok:true,/restore 空体/非法体仍视为未指定备份;home /cmd、/page-close、/kill 空体与 mask /save、/quit 空体均与旧实现一致(唯一差异是 home 非法体返回 JSON 错误而非断连,已列为有意改进)。golden 端点仍与 HEAD 逐字节一致,路由表不变,5 个验收脚本与 py_compile 全绿(71/37/35/0/0),ruff 无新增。未修改仓库文件,临时文件已清理。
