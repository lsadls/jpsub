---
generated_from_state_version: 46
---

# 验证

## 当前结果

- 结果: **已归档**
- 验证情况: **已完成检查，验证结果已确认**
- 目标周期: 1
- 迭代: 11
- 验证器尝试次数: 1
- 完成时间: 2026-11-08T13:30:55.045Z
- 摘要: 本轮唯一改动 tests/verify_webapi.py:271-279 的 check_query_policy 第 3 项：要求 /upload-video?name=a.txt 回显 a.txt 且不含「缺少文件名」，反向断言缺 name 才报「缺少文件名」。我独立跑 verify_webapi.py 全量 83/0；两次变异分别打掉两条断言、还原后 md5sum -c 全 OK、git diff/status 哈希与开工时逐字节相同（无产品代码改动）；前几轮结论（/quit 契约、/eventsX 404、四旧端点 404、错误脱敏、wheel 逐名相等、全角空格目录、重翻不吃缓存、六条文档修订）逐一复核仍在。

## 验收

| 编号 | 结果 | 来源 | 验收项 | 原因 |
| --- | --- | --- | --- | --- |
| A1 | passed | brief.md | A1 重构后三个页面的既有功能与基线一致：更新 golden 基线后 `tests/verify_webapp.py` 全项通过，三页 `GET /` 返回 200 且页面无未替换占位符、无 JS 语法错误。 | 绑定 Runtime 通过证据 verify_webapp.py 205 项全过（golden 基线已更新为拆分后产物），verify_page_js.py 79 项覆盖三页 JS 语法/占位符；本轮未改产品代码与 golden。 |
| A2 | passed | brief.md | A2 前端资源位于磁盘：`jpsub/web/` 下存在三页的 HTML/CSS/JS；`GET /web/home.js` 返回 200 且 `Content-Type` 为 JS 类型；三个 Python 模块的源码中不再存在页面 HTML 字符串常量。 | jpsub/web/ 下 HTML/CSS/JS 在位；verify_webapi.py 静态资源检查（GET /web/home.js 200 与 JS Content-Type、模板不对外、穿越被拒）全过，三个模块源码无页面 HTML 字符串常量。 |
| A3 | passed | brief.md | A3 端点显式化：前端代码中不再出现 `sub:`/`flags:` 字段；`POST /cmd` 返回 404；每个按钮动作都有对应的显式端点，且请求体只用具名字段。 | 本轮加强的 check_query_policy 我独立变异两次均 FAIL、还原后 4/4 通过（见 risks/summary）；/cmd 404、前端无 sub:/flags: 由同一脚本断言通过。 |
| A4 | passed | brief.md | A4 错误契约统一：任一显式端点在参数非法时返回 `{"ok": false, "err": "<中文短原因>"}`；页面把该文案显示给用户且不含 traceback/文件绝对路径堆栈。 | check_error_text/check_error_fallback 全过：中文短原因、路径与 traceback 被抹掉、过长截断、兜底异常回 ok:false。 |
| A5 | passed | brief.md | A5 SSE 生效：`GET /events` 返回 `text/event-stream`，状态变化在 1 秒内到达页面；四个旧轮询端点（`/apply-status`、`/detect-status`、`/trstatus`、`/jobs`）已删除并返回 404。 | check_sse 全过：/events 为 text/event-stream 且状态 1 秒内到达；/apply-status、/detect-status、/trstatus、/jobs 均 404。 |
| A6 | passed | brief.md | A6 安全不回归：同源校验、跨站 403、`js_json` 转义、`render_page` 单遍替换、`/conv` 与备份名路径限制、`.env` 单行化继续通过 `tests/verify_gui_hardening.py`。 | 绑定 Runtime 通过证据 verify_gui_hardening.py 55 项全过（同源校验、跨站 403、js_json 转义、render_page 单遍替换、/conv 与备份名限制、.env 单行化）。 |
| A7 | passed | brief.md | A7 打包可用：`pyproject.toml` 声明 `jpsub/web/*` 为 package-data；从安装目录（非源码树）导入 `jpsub` 时静态资源路径可解析，测试以路径断言而非手工拷贝。 | check_packaging 全过：pyproject 声明 web/*.js\|html，wheel 内 /web/ 文件名集合与磁盘 jpsub/web 全文件逐名相等（names == want），从解包目录换 cwd 导入 jpsub.webassets 可读资源，缺资源报明确错误。 |
| A8 | passed | brief.md | A8 退出与连接清理：编辑/打码页关闭页面后程序按现有语义退出；SSE 连接不会让空闲退出失效，也不会在多次刷新后累积泄漏线程（以连接数断言）。 | check_stream_lifecycle/check_quit_semantics 全过（刷新时多连接不退出、连接数不累积），verify_home_timeline.py 4 项过（关页不联动退出）。 |

## 检查

| 检查 | 命令 | 工作目录 | 状态 | 退出码 | 耗时 |
| --- | --- | --- | --- | ---: | ---: |
| 主验收(含 A7 子验收) | run --no-sync python tests/verify_pipeline.py | . | passed | 0 | 87587 ms |
| 网页 golden 基线 | run --no-sync python tests/verify_webapp.py | . | passed | 0 | 16445 ms |
| 端点/SSE/退出契约/query 策略 | run --no-sync python tests/verify_webapi.py | . | passed | 0 | 81190 ms |
| 前端资源与不变量 | run --no-sync python tests/verify_page_js.py | . | passed | 0 | 8043 ms |
| GUI 安全与体验不变量 | run --no-sync python tests/verify_gui_hardening.py | . | passed | 0 | 4300 ms |
| 主页生命周期(关页不退出) | run --no-sync python tests/verify_home_timeline.py | . | passed | 0 | 7226 ms |

### Builder 报告的证据

以下为 Builder 报告，不等同于 Runtime 检查凭据或独立验收结果。

- verify_pipeline.py: passed — 205 项
- verify_webapp.py: passed — 116 项
- verify_page_js.py: passed — 79 项
- verify_webapi.py: passed — 83 项（query 策略第 3 项加强为回显断言 + 反向断言）
- verify_gui_hardening.py: passed — 55 项
- verify_home_timeline.py: passed — 4 项
- verify_workdir.py: passed — 122 项
- verify_port_tools.py: passed — 48 项
- verify_picker_detect.py: failed — 73 项中仅 A6 失败：需可选 extra numpy，改动前即失败
- 变异测试:home.py 不读 query: passed — 改后第一条 FAIL，还原后通过

## 阻塞项

_无。_

## 风险与跳过的工作

- check_query_policy 第 3 项现已双向有约束力：变异 req.q("name","") → 常量 "" 时 'A3 /upload-video 从 query 取文件名' FAIL（err=缺少文件名）；变异为常量 "a.txt" 时反向 'A3 /upload-video 缺 name 时才报缺少文件名' FAIL；两处均已还原，md5sum -c 证明 jpsub/home.py(63adc6328794e6edc4a9f6953255fcc8) 与 tests/verify_webapi.py 与基线一致，git diff --stat jpsub/ 与 git status --porcelain（65 项）哈希与开工时相同。
- 断言仍依赖服务端错误文案格式「不是视频文件:<name>」；若将来改文案，此检查需同步（非缺陷，属耦合）。
- verify_pipeline.py 内 205 项、verify_webapi.py 83 项为 Runtime 与本轮实测（83/0），其余脚本按指令绑定 Runtime 证据未重跑。

## 之前的迭代

| 目标周期 | 迭代 | 尝试 | 结果 | 未解决项 | 摘要 | 完成时间 |
| ---: | ---: | ---: | --- | --- | --- | --- |
| 1 | 1 | 1 | fail | A1, A4, A5 | A2/A3/A6/A7/A8 通过；A1、A4、A5 失败。核心缺陷是前后端 SSE 路径不一致（页面 /events vs 服务端 /api/events，实测前者 404），使打码页自动检测与状态、编辑页翻译进度、主页任务列表在真实浏览器全部冻结，而测试因直连 /api/events 全部通过；其次 /detect 用 error 键替代 err、mask.js 手工解析，/api/boot 坏文件时 err 为英文异常原文。服务端 SSE、显式端点、静态资源、安全不变量、连接清理机制本身均经实测成立。 | 2026-11-08T10:54:27.817Z |
| 1 | 2 | 1 | pass | — | 第 2 轮复验通过：上轮 3 项失败均已真实修复并被我独立验证——/events 前后端路径一致（含 EventSource 路径变异必 FAIL 的断言）、/detect 与 /api/boot 全部改中文 err/err 文案且页面显示、页面功能不再冻结。A1–A8 全部 passed，复跑 tests/verify_webapi.py 53/53、tests/verify_page_js.py 71/71，另用真实 wheel 与非源码树导入补强 A7、用长连接 + /quit 实测补强 A8。遗留为低风险项（/events 前缀过度匹配、_report 兜底英文原文、data_error 不洗 Windows 路径、A7 测试未真装包），不影响验收原文。 | 2026-11-08T11:11:55.743Z |
| 1 | 2 | 1 | recovery | — | 用户选择继续修改实现:处理 Verifier 列出的 6 条非阻断风险(SSE 前缀误开流、兜底错误文案、Windows 路径清洗、A7 真构建 wheel、模板读取语义与文档一致、JobSpec 拆到 jpsub/jobspec.py 对齐 brief),随后重新验收 | 2026-11-08T11:20:22.166Z |
| 1 | 3 | 1 | pass | — | A1–A8 全部通过：绑定用例（verify_webapp 199、verify_gui_hardening 55）+ 本轮实跑 verify_webapi 63/0 + 定向探针。第 3 轮 6 条风险中 1/3/4/5/6 属实修好（/eventsX 404 已生效、clean_text 洗 POSIX/盘符/UNC、wheel 断言为严格集合相等且不产 dist、_PAGE 已删且每次读盘、jobspec.py 抽取无功能漂移：burn 遇 masks.json 先打码、run/extract 走 inline 且 label 只含 op 文本）；第 2 条只修了一半（_report 用 clean_text，home._on_error 未改），另新增 build/ 未忽略污染与两处陈旧端点注释，均为非阻断风险。 | 2026-11-08T11:28:46.746Z |
| 1 | 3 | 1 | recovery | — | 按用户'全部修完再收尾'的指示,处理第 3 轮 Verifier 复核出的 1 条主张不实 + 3 条风险:home._on_error 仍回 str(exc)、端点级 short_err 不脱敏(约 20 处)、verify_webapi 的 uv build 会留 build/、mask/edit 里两处注释仍指向已删的 /detect-status 与 /trstatus。修完重新验收。 | 2026-11-08T11:33:40.926Z |
| 1 | 4 | 1 | pass | — | 第 4 轮复验：A1–A8 全部通过，四条声称中 1/2/3 经代码与实跑（check_error_fallback 3 项、check_stream_lifecycle 4 项）确证，第 4 条注释清理只完成一半（mask.py:426 与 verify_webapp:126 仍指向已删端点，无行为影响）。另发现仓库根未跟踪 build/ 遗留产物未清理。verdict=pass。 | 2026-11-08T11:37:48.864Z |
| 1 | 4 | 1 | recovery | — | 紧接着上一轮通过结果做最后两处清理(用户要求全部修完):jpsub/mask.py 与 tests/verify_webapp.py 里两处仍提到已删轮询端点/已删 /cmd 的说明文字改为现状描述;.gitignore 增加 build/ 与 dist/ 并清掉仓库根遗留的构建目录(可重建),避免 uv build 的产物污染工作树。 | 2026-11-08T11:40:01.846Z |
| 1 | 5 | 1 | pass | — | 第 5 轮：两处注释残留（jpsub/mask.py:426、tests/verify_webapp.py:126）已按声明改描述，旧文案全仓无残留；.gitignore:18-20 在 Comet 托管块之前新增 build/、dist/，git check-ignore 对两者均生效，仓库根 build/ 已删除。聚焦跑 tests/verify_webapi.py 66 项全通过，跑后无新增未跟踪产物。A1–A8 绑定 Runtime 证据并用代码 corroborate，结论不回归。 | 2026-11-08T11:43:08.402Z |
| 1 | 5 | 1 | recovery | — | 用户报的实际 bug:目录名含全角空格(U+3000)的条目点「编辑」被误报「请先选中一个有工作目录的条目」。根因是本轮重构新增的 jobspec.field() 把字段内部空白压成半角空格,而 U+3000 属于 Python 的 \s,压平后路径对不上。修:field() 默认不折叠(只去首尾空白+截断),折叠只给纯文案 label 用;新增带全角空格工作目录的正/反向回归用例(变异测试确认能抓住)。重新验收。 | 2026-11-08T12:11:38.183Z |
| 1 | 6 | 1 | pass | — | 第 6 轮回归修复复核通过：field 默认不折叠（只 strip+截断），折叠仅用于 op_label 文案；home.py 各端点对 name/path 只做 strip，全角空格 U+3000 目录可被识别并真实 spawn，名字改写为半角空格时仍按不存在处理（反向断言有效，强制折叠变异后用例会 FAIL）。verify_webapi 本地复跑 69/69 通过，前几轮 A1-A8 结论维持。 | 2026-11-08T12:15:01.020Z |
| 1 | 6 | 1 | recovery | — | 修复用户报的两个 bug:重翻不读单句缓存、页内重载误触退出 | 2026-11-08T12:28:37.514Z |
| 1 | 7 | 1 | pass | — | 第 7 轮两个用户 bug 独立复核通过:bug1 长文模式 long_translate(use_cache=not req.force) 已接通(jpsub/pipeline.py:631、1040),非长文分支本就不读缓存(pipeline.py:913-931),force 仍写入回缓存(_on_batch/_on_item),verify_pipeline.py 205 项通过;bug2 页内重载走 reloadPage() 不发 beacon(common.js:53-57,location.reload 仅此一处),关页 beacon 带 ?from=pagehide 且服务端 IdleQuit.on_quit(page_gone)+reloaded_since 用 Hub.last_subscribe 取消退出(webapp.py:166-198、sse.py:58/74/112、webapp.py:431),实机复现重载存活/真关闭退出/退出按钮即时生效三种情形均符合预期。A1-A8 全部通过;仅遗留 /quit 前缀匹配把 /quitxxx 当退出的低危风险。 | 2026-11-08T12:34:34.266Z |
| 1 | 7 | 1 | recovery | — | 按用户要求统一协议:动作在路径、数据一律 JSON body | 2026-11-08T13:00:19.882Z |
| 1 | 8 | 1 | pass | — | 第 8 轮协议统一化独立复核通过:POST /quit 只收 JSON body,/quit 精确匹配(/quitxxx、/quit?from=pagehide 均 404),非法来源回中文 ok:false;home 按钮退出、关页不退,edit/mask 关页语义与重连宽限均实测生效;POST /page-close 已删除且前端无引用;home golden 13 项与 TOOLS["home"] 端点表逐项对齐且独立重放全部命中(非手改数字);四旧端点与 /eventsX 仍 404,同源/跨站防护不回归。遗留问题仅为文档与注释层残留(规格与 CHANGELOG 的 /page-close/?from= 措辞、『只剩一个 query』的过度表述)以及 verify_home_timeline 未断言 /quit 状态码的弱约束。 | 2026-11-08T13:06:22.579Z |
| 1 | 8 | 1 | recovery | — | 按复验提出的 6 条文档/弱约束问题收尾 | 2026-11-08T13:15:08.380Z |
| 1 | 9 | 1 | recovery | — | 补交构建交接:上一轮漏填 verification_checks,Runtime 无可执行检查项 | 2026-11-08T13:15:24.379Z |
| 1 | 10 | 1 | pass | — | 第 9 轮仅要求的 6 条文档/弱约束修正全部落实并独立核实：(1) docs/comet/specs/webapp/spec.md:56 关键端点已改为 POST /quit；(2) tests/verify_home_timeline.py:1-10 docstring 已改为「关页信号统一为 POST /quit {"from":"pagehide"} 且主页忽略」；(3) 同文件两处 post("/quit", {"from":"pagehide"}) 均带 == 200（脚本 4/4 OK）；(4) CHANGELOG.md:47 已统一为 {"from":"pagehide"}，全仓不再有 ?from=pagehide 旧写法；(5) CHANGELOG.md:50-54 与 docs/webapp.md:56-63 均改为「POST 数据在 JSON body、GET 筛选参数放 query」并列出两处真例外 GET /events?ch= 与 POST /upload-video?name=，不再宣称「只剩一个 query」；(6) 新增 tests/verify_webapi.py:228-274 check_query_policy 三问并已挂进 main（:677），自带两次变异均 FAIL、还原后 md5sum -c 全部 OK、git status/diff 无残留。另 /page-close 在本树 jpsub/、jpsub/web/、docs/（除 changes/archive 历史）、tests/ 中仅剩「已删除」说明与 404 反向断言；前几轮结论（/quit 契约、/eventsX 404、四旧端点 404、错误脱敏、wheel 逐名相等、全角空格目录、重翻不吃缓存）仍成立。自跑 verify_webapi.py 82/0、verify_home_timeline.py 4/0。唯一遗留是 check_query_policy 第 3 项偏弱（见 risks，非阻塞）。 | 2026-11-08T13:21:18.630Z |
| 1 | 10 | 1 | recovery | — | 加强复验指出的弱断言:upload-video 的 query 取值检查 | 2026-11-08T13:25:08.806Z |
| 1 | 11 | 1 | pass | — | 本轮唯一改动 tests/verify_webapi.py:271-279 的 check_query_policy 第 3 项：要求 /upload-video?name=a.txt 回显 a.txt 且不含「缺少文件名」，反向断言缺 name 才报「缺少文件名」。我独立跑 verify_webapi.py 全量 83/0；两次变异分别打掉两条断言、还原后 md5sum -c 全 OK、git diff/status 哈希与开工时逐字节相同（无产品代码改动）；前几轮结论（/quit 契约、/eventsX 404、四旧端点 404、错误脱敏、wheel 逐名相等、全角空格目录、重翻不吃缓存、六条文档修订）逐一复核仍在。 | 2026-11-08T13:30:55.045Z |



## 结论

本轮唯一改动 tests/verify_webapi.py:271-279 的 check_query_policy 第 3 项：要求 /upload-video?name=a.txt 回显 a.txt 且不含「缺少文件名」，反向断言缺 name 才报「缺少文件名」。我独立跑 verify_webapi.py 全量 83/0；两次变异分别打掉两条断言、还原后 md5sum -c 全 OK、git diff/status 哈希与开工时逐字节相同（无产品代码改动）；前几轮结论（/quit 契约、/eventsX 404、四旧端点 404、错误脱敏、wheel 逐名相等、全角空格目录、重翻不吃缓存、六条文档修订）逐一复核仍在。
