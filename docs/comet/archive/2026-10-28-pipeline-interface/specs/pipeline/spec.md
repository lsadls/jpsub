# 流水线（pipeline）：进程内阶段入口

## Overview

`jpsub` 的四个流水线阶段——抽帧识别（extract）、AI 翻译（translate）、字幕渲染（render）与整条链路（run）——以进程内 module 的形式提供：调用方构造显式请求对象，拿到工作目录或产物路径，不经过命令行、不构造 argv、不依赖 argparse 命名空间。

命令行与两个本地网页入口（主页 `home`、译文调整器 `edit`）只是 adapter：它们把命令行参数或 HTTP 请求转换成请求对象。阶段内部使用的外部能力（帧提取、OCR 引擎、AI 客户端、ASS/BCC 写出、工作目录布局）仍由既有 module 提供，本 capability 不重新定义它们。

本 capability 不改变任何用户可见行为：命令行参数、默认值、输出文案、退出码、文件格式与 `.jpsub/` 布局全部保持原样。

## Requirement: 阶段入口与请求对象

module 公开四个阶段入口，每个接受一个显式请求对象并返回路径：

- `extract(ExtractRequest) -> Path`：返回工作目录。
- `translate(TranslateRequest) -> Path`：返回 `segments.json` 路径。
- `render(RenderRequest) -> Path`：返回写出的字幕文件路径。
- `run(RunRequest) -> Path`：串联前三个阶段，返回工作目录或产物路径。

请求对象只携带该阶段真正需要的字段；缺省值沿用现有命令行的默认值。module 不 import `jpsub.cli`，也不读取环境中的 `argparse.Namespace`。

### Scenario: 进程内直接渲染

- WHEN 在 Python 进程中构造 `RenderRequest(work=<合成工作目录>)` 并调用 `pipeline.render`
- THEN 返回工作目录内的 ASS 路径且文件已写出
- AND 全程未解析命令行、未启动子进程
Acceptance: A3

## Requirement: extract 语义

`extract` 在工作目录内完成抽帧、关键帧筛选与 OCR，产出 `segments.json`；工作目录默认由视频路径推导，也可显式指定。

- 预览模式（仅抽帧 / 仅关键帧）把帧留在工作目录，不做 OCR。
- 工作目录已有 `segments.json` 且未要求强制重跑时，跳过抽帧与 OCR，直接沿用既有结果。
- 强制重跑时忽略既有 `segments.json` 与 OCR 缓存，全部重新识别。
- OCR 引擎由请求显式注入或按请求中的 OCR 配置构造；`extract` 不得自行读取命令行。

### Scenario: 已有识别结果时跳过 OCR

- WHEN 对已含 `segments.json` 的工作目录调用 `extract`，`force=False` 且注入一个记录调用次数的假引擎
- THEN 返回该工作目录，假引擎调用次数为 0
- AND 以 `force=True` 再次调用时假引擎被调用
Acceptance: A6

## Requirement: translate 语义

`translate` 读取工作目录的 `segments.json`，把待翻句子交给 AI，译文写回段并落盘；缓存中已有译文的缺失段直接回填，不计入待翻。

- 没有待翻句子时不发请求，按既有提示返回。
- 翻译前备份既有 `segments.json`；中断时保留已完成部分的译文与占位标记。
- 长文模式的拆句展开、名词对照表、视频标签、语言方向与自定义提示词都来自请求对象。
- 译文与缓存的写入格式、占位标记与备份位置不变。

### Scenario: 翻译写入格式不变

- WHEN 以 mock 的 AI 客户端对合成工作目录调用 `translate`
- THEN 写回的 `segments.json` 与缓存内容同改动前一致（段序、译文、元信息字段相同）
Acceptance: A1

## Requirement: render 语义

`render` 从 `segments.json` 与缓存解析译文，按工作目录样式写出 ASS 或 BCC。

- 完全没有译文时用日文原文生成字幕。
- 输出路径默认取工作目录内以条目名命名的 ASS；`bcc=True` 时同名的 BCC。
- 工作目录样式（`edit` 页设置的样式文件）在命令行与网页两条路径下一致生效。

### Scenario: 渲染产物逐字节一致

- WHEN 对合成工作目录分别以默认参数与 `bcc=True` 调用 `render`
- THEN ASS 与 BCC 文件与改动前捕获的 golden 逐字节相同
Acceptance: A4

## Requirement: run 语义

`run` 串联 extract、translate、render，并保留既有短路与分支：已有 ASS 且要求烧录时直接烧录；`--notrans` 与预览模式停在抽帧/清单；批量模式翻译后直接渲染；单视频模式翻译后打开译文调整器。

### Scenario: 命令行行为不变

- WHEN 在同一合成工作目录上运行 `jpsub status` 与 `jpsub render`
- THEN 两者的退出码与标准输出与改动前捕获的 golden 一致
Acceptance: A5

## Requirement: adapter 边界

`jpsub.cli` 保留全部 argparse 定义与分派逻辑，只额外承担「命名空间 → 请求对象」的转换。`home` 与 `edit` 直接构造请求对象，不再拼接命令行字符串，也不再调用 cli 的私有阶段函数。

### Scenario: 网页入口不经命令行

- WHEN 检查 `jpsub/home.py` 与 `jpsub/edit.py` 的源码
- THEN 其中不存在 `parse_args(`、`cli._extract`、`cli._translate`、`cli._render`
- AND 两者通过 pipeline 请求对象触发流水线
Acceptance: A2

## Requirement: 依赖方向

依赖方向固定为 `cli / home / edit → pipeline → frames / ocr / ai / ass / handoff`。pipeline 不反向 import 三个 adapter，也不 import `argparse`。

### Scenario: 请求对象不依赖 argparse

- WHEN 检查 `jpsub/pipeline.py` 的源码
- THEN 其中不出现 `argparse`、`parse_args` 与 `args.` 形式的命名空间属性访问
- AND 四个请求对象与四个阶段入口均为公开名称
Acceptance: A1

## Requirement: 回归

重构不改变既有验收脚本的断言口径，全部既有脚本与新增验收脚本通过，模块可编译。

### Scenario: 全部验收脚本通过

- WHEN 运行 `tests/verify_port_tools.py`、`tests/verify_deman.py`、`tests/verify_home_timeline.py`、`tests/verify_upload_local.py`、`tests/verify_pipeline.py`
- THEN 每个脚本退出码为 0
- AND `python -m py_compile jpsub/*.py` 退出码为 0
Acceptance: A7
