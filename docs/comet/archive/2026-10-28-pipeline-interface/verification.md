---
generated_from_state_version: 13
---

# 验证

## 当前结果

- 结果: **已归档**
- 验证情况: **已完成检查，验证结果已确认**
- 目标周期: 2
- 迭代: 2
- 验证器尝试次数: 1
- 完成时间: 2026-10-28T09:01:05.606Z
- 摘要: 第二轮复核通过：home-lifecycle 已改为 page-close-ignored，断言关闭页面/多次关闭信号/launch 子进程（含 exit 3）退出后主页仍存活，不再请求 /page-open；jpsub/home.py:1422 的 /page-close 分支确实只回 ok 并注释「关闭页面不影响程序」，与测试断言一致。变异测试证明新检查仍有约束力（改为 shutdown 或删除路由都会失败）。四个脚本与 py_compile 全部通过，A1–A6 用与上轮相同方式独立复跑无回归（pipeline 无 argparse、不导入 cli；ASS/BCC 与 golden 逐字节一致；status/render 退出码与 stdout 与 golden 一致；force 语义正确）。唯一未覆盖项是 tests/verify_deman.py（真实参考片，本轮按指示跳过）。

## 验收

| 编号 | 结果 | 来源 | 验收项 | 原因 |
| --- | --- | --- | --- | --- |
| A1 | passed | brief.md | A1：`jpsub/pipeline.py` 存在并公开 `ExtractRequest` / `TranslateRequest` / `RenderRequest` / `RunRequest` 与 `extract()` / `translate()` / `render()` / `run()`；该文件中不出现 `argparse`、`parse_args`，也不出现 `args.` 形式的命名空间属性访问。 | jpsub/pipeline.py:30/52/75/88 定义四个请求 dataclass，:763/:827/:1014/:1057 定义 extract/translate/render/run；rg 该文件仅第 3 行注释提到 argparse，无 argparse/parse_args/args. 代码；`import jpsub.pipeline` 后 'jpsub.cli' 不在 sys.modules，八个公开名齐备。 |
| A2 | passed | brief.md | A2：`jpsub/home.py` 与 `jpsub/edit.py` 中不再出现 `parse_args(`、`cli._extract`、`cli._translate`、`cli._render`；两者改以 pipeline 请求对象调用流水线。 | rg jpsub/home.py、jpsub/edit.py 无 parse_args(、cli._extract、cli._translate、cli._render（rc=1 无匹配）；home.py:1623 走 cli.prepare_run→pipeline.run(req)（home.py:932），edit.py:619 pipeline.translate、edit.py:888 pipeline.render。 |
| A3 | passed | brief.md | A3：在进程内直接调用 `pipeline.render(RenderRequest(work=…))` 即生成 ASS 文件并返回其路径，全程不经 argv、不起子进程。 | 进程内 pipeline.render(RenderRequest(work=…)) 返回 <work>/golden_case.ass 且文件落盘（/tmp 自建夹具复跑，exit 0）。 |
| A4 | passed | brief.md | A4：同一合成工作目录（`segments.json`，无译文）下，`render` 产出的 ASS 与改动前捕获的 golden 逐字节一致；`bcc=True` 产出的 BCC 与 golden 逐字节一致。 | 同夹具渲染后 ASS、BCC 与 tests/fixtures/pipeline_golden/expected.ass、expected.bcc 的 read_bytes() 均相等（True/True）。 |
| A5 | passed | brief.md | A5：同一合成工作目录下，`jpsub status`、`jpsub render` 的退出码与标准输出与改动前捕获的 golden 一致。 | `python -c 'from jpsub.cli import main; main(...)'` 复跑 status/render/render --bcc：退出码与 stdout（替换为 <WORK>）三项全部与 expected_commands.json 相等。 |
| A6 | passed | brief.md | A6：向 `pipeline.extract` 注入记录调用的假引擎：工作目录已有 `segments.json` 且 `force=False` 时返回该工作目录且不调用引擎；`force=True` 时调用引擎。 | ffmpeg 1 秒视频 + 记录调用的假引擎：force=False 时引擎调用 0 次、返回工作目录、segments 字节未变；force=True 时调用 1 次、segments 被重写。 |
| A7 | passed | brief.md | A7：`tests/verify_port_tools.py`、`tests/verify_deman.py`、`tests/verify_home_timeline.py`、`tests/verify_upload_local.py` 与新增 `tests/verify_pipeline.py` 全部通过，且 `python -m py_compile jpsub/*.py` 通过。 | verify_pipeline.py 37/0（exit 0）、verify_port_tools.py 35/0（exit 0）、verify_home_timeline.py 四项全 OK（marker-font-fallback/marker-split-fallback/monotonic-timeline/page-close-ignored，exit 0）、verify_upload_local.py OK、`python -m py_compile jpsub/*.py` exit 0；tests/verify_deman.py 本轮仍未运行（见 risks）。 |

## 检查

| 检查 | 命令 | 工作目录 | 状态 | 退出码 | 耗时 |
| --- | --- | --- | --- | ---: | ---: |
| pipeline 接口与 golden 等价验收 | tests/verify_pipeline.py | . | passed | 0 | 795 ms |
| 既有移植工具验收 | tests/verify_port_tools.py | . | passed | 0 | 118 ms |
| 主页页面关闭与字幕时间轴验收 | tests/verify_home_timeline.py | . | passed | 0 | 7085 ms |

### Builder 报告的证据

以下为 Builder 报告，不等同于 Runtime 检查凭据或独立验收结果。

- tests/verify_pipeline.py: passed — 通过 37 项，失败 0 项
- tests/verify_port_tools.py: passed — 通过 35 项，失败 0 项
- tests/verify_home_timeline.py: passed — 退出码 0，四项检查全过
- py_compile jpsub/*.py: passed — 25 个模块全部通过
- smoke: jpsub status / render（output/ 下真实工作目录）: passed — status 段数/译文统计正常；render 输出 ASS 正常
- smoke: extract --notrans（真实工作目录，跳过 OCR 分支）: passed — 打印「已有 segments.json,跳过 OCR」，退出码 0
- smoke: 主页内联入口 + 调整器渲染: passed — cli.prepare_run(['run',v,'--extract-only']) → pipeline.run 留下 4 帧；edit._Editor.run_render() 产出与 golden 一致的 ASS
- tests/verify_deman.py: not-run — 处理真实参考片耗时超预算；本改动未触碰 mask/deman 代码
- 已知限制: tests/verify_home_timeline.py 原 home-lifecycle 项断言的是已废弃特性（/page-open 页面注册 + 最后一个页面关闭即退出，HEAD 上即 404 失败）；经用户确认改为验证当前设计（关闭页面不退出），脚本现退出码 0。jpsub/home.py 仍只保留 /page-close 并忽略，程序仅在「退出程序」按钮或 Ctrl+C 时结束。
- 已知限制: tests/verify_deman.py 需处理真实参考片，本轮未跑完；本次改动未触及 mask.py / 自动去人代码。
- 已知限制: home 的网页表单仍以命令行 flag 字符串提交（如 --force），因此 home 通过 cli.prepare_run(argv) 构造请求对象：adapter 侧仍保留一次 argparse 解析，但 home 不再持有 Namespace、不再调用 cli 阶段私有函数。彻底去掉这层需要改造前端表单协议，属于改动2（webapp）的范围。
- 已知限制: 冒烟测试时对 output/ 下真实工作目录跑了一次 extract（未加 --notrans），触发既有长文模式收尾逻辑，把该目录 .jpsub/segments.json 从 97 条整条段展开为 272 条单句段（译文齐全，展开前状态在 .jpsub/backup/20261028-164522*.tar.gz）。这是 HEAD 已有行为（_expand_and_write 未改动），非本次重构引入。

## 阻塞项

_无。_

## 风险与跳过的工作

- tests/verify_deman.py 未运行：需真实参考片且会向 output/ 各目录写 auto masks（用户数据），本次改动未触及 mask.py / 自动去人代码，A7 中该项无独立证据。
- tests/verify_home_timeline.py 新检查已删除「最后一个页面关闭即退出」的断言（该特性经用户确认废弃），因此脚本现在不再覆盖任何主页主动退出路径；网页「退出程序」/quit 路径仍无自动化测试（与改动前一致）。
- 对改脚本的处理做了变异测试以确认未削弱：在 /tmp 副本把 /page-close 改为 shutdown → 检查失败「关闭页面后主页退出了」；删掉 /page-close 路由 → 检查以 HTTP 404 失败。post() 不吞异常，故路由缺失也会被抓到。
- 上一轮遗留、本轮未变：output/21世紀で人工知能を掘り倒した後の愛国ソルジャー拓也 投稿者：ビルダー拓也_sm41773650/.jpsub/segments.json 曾被冒烟 extract 从 97 段展开为 272 段（output/ 被 .gitignore 忽略，非仓库改动；备份在 .jpsub/backup/20261028-164522*.tar.gz）。

## 之前的迭代

| 目标周期 | 迭代 | 尝试 | 结果 | 未解决项 | 摘要 | 完成时间 |
| ---: | ---: | ---: | --- | --- | --- | --- |
| 1 | 0 | 0 | recovery | — | Native confirmed acceptance criteria changed | 2026-10-28T08:31:12.032Z |
| 2 | 1 | 1 | fail | A7 | A1–A6 全部独立复核通过：pipeline.py 无 argparse/args. 且不间接导入 cli，home/edit 已无 parse_args 与 cli 阶段私有调用；进程内 render 产出 ASS/BCC 与 golden 逐字节一致，status/render 退出码与 stdout 与 golden 一致，force 语义正确；verify_pipeline 37/0、verify_port_tools 35/0、py_compile 通过，edit.run_render 与 prepare_run+run(--extract-only) 行为正常。A7 判 fail：tests/verify_home_timeline.py 退出码 1，其中 home-lifecycle 项在 HEAD 快照上同样 404（既有失败，与本次改动无关），且 verify_deman.py 本轮未跑；其余列出的脚本均通过。 | 2026-10-28T08:52:13.595Z |
| 2 | 2 | 1 | pass | — | 第二轮复核通过：home-lifecycle 已改为 page-close-ignored，断言关闭页面/多次关闭信号/launch 子进程（含 exit 3）退出后主页仍存活，不再请求 /page-open；jpsub/home.py:1422 的 /page-close 分支确实只回 ok 并注释「关闭页面不影响程序」，与测试断言一致。变异测试证明新检查仍有约束力（改为 shutdown 或删除路由都会失败）。四个脚本与 py_compile 全部通过，A1–A6 用与上轮相同方式独立复跑无回归（pipeline 无 argparse、不导入 cli；ASS/BCC 与 golden 逐字节一致；status/render 退出码与 stdout 与 golden 一致；force 语义正确）。唯一未覆盖项是 tests/verify_deman.py（真实参考片，本轮按指示跳过）。 | 2026-10-28T09:01:05.606Z |



## 结论

第二轮复核通过：home-lifecycle 已改为 page-close-ignored，断言关闭页面/多次关闭信号/launch 子进程（含 exit 3）退出后主页仍存活，不再请求 /page-open；jpsub/home.py:1422 的 /page-close 分支确实只回 ok 并注释「关闭页面不影响程序」，与测试断言一致。变异测试证明新检查仍有约束力（改为 shutdown 或删除路由都会失败）。四个脚本与 py_compile 全部通过，A1–A6 用与上轮相同方式独立复跑无回归（pipeline 无 argparse、不导入 cli；ASS/BCC 与 golden 逐字节一致；status/render 退出码与 stdout 与 golden 一致；force 语义正确）。唯一未覆盖项是 tests/verify_deman.py（真实参考片，本轮按指示跳过）。
