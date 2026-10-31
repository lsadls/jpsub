# 选取器自动检测（picker-detect）

## Overview

打码选取器（`jpsub mask` 打开的本地页面）新增「自动检测」分组，把已有的两条自动打码链路——自动去人（`jpsub.deman.detect_masks`）与敏感词打码（`jpsub.sensitive.detect`）——搬到页面上：检测在后台线程运行，页面轮询状态，检出的条目**增量并入**右侧打码列表供复核，不覆盖已有条目，也不自动落盘。

本能力只做调用与状态传递，不改两条链路的算法、参数与产出文件。

## Requirement: 页面分组与按钮

选取器左侧操作区在「效果」与「保存与应用」之间新增「自动检测」分组，含两个按钮：

- **自动去人**：`title` 说明「肤色+像素分布检测真人肤色区域，结果并入列表供复核」。
- **敏感词打码**：`title` 说明「按敏感词表扫描画面原文，自动框敏感词，结果并入列表供复核」。

分组内有一行提示「结果并入列表，可再编辑或删除」。

### Scenario: 按钮存在且位置正确

- WHEN `GET /` 取选取器页面
- THEN HTML 含「自动检测」「自动去人」「敏感词打码」三处文案
- AND 「自动检测」分组出现在「保存与应用」分组之前、「效果」分组之后
Acceptance: A1

## Requirement: 检测端点

- `POST /detect`，body `{"mode": "auto"|"sensitive"}`：立即返回 `{"ok": true}` 并启动后台线程；`mode` 非法时返回 `{"ok": false, "error": "..."}`，不启动线程。
- `GET /detect-status`：返回 `{"msg": str, "done": bool, "items": list, "busy": bool}`。

`items` 的每条与 `masks.json` 条目同构：`start`/`end`/`x`/`y`/`w`/`h`/`effect`/`vol`。

检测过程中 `done` 为 `false`、`busy` 为 `true`、`msg` 为「自动去人检测中…」或「敏感词打码检测中…」；结束后 `done` 为 `true`、`busy` 为 `false`、`msg` 为「检出 N 条，已并入列表」。

### Scenario: 自动去人端到端

- WHEN `POST /detect {"mode":"auto"}` 后轮询 `/detect-status`
- THEN 首轮返回 `busy: true, done: false`
- AND 线程结束后返回 `done: true`、`busy: false`、`items` 为检出条目（字段与 `masks.json` 同构）
- AND `items` 内容与直接调用 `deman.detect_masks(video, show_progress=False)` 的结果一致
Acceptance: A2

## Requirement: 增量并入，不覆盖已有条目

- `items` 只含**本次**检测检出的条目；已有条目（页面打开时从 `masks.json` 载入的、用户手工加的）不在 `items` 里。
- 页面把这些条目追加到 `masks` 数组末尾，随后 `syncList()`/`draw()`/`markDirty()`，与手工新增条目的路径一致。
- 检测不写盘：`masks.json` 只有用户点「保存」才变。

### Scenario: 已有条目保持不动

- WHEN `masks.json` 已有 1 条条目，打开选取器后执行自动检测并检出 N 条
- THEN `/detect-status` 的 `items` 不含那 1 条已有条目
- AND 合并后页面 `masks` 长度为 `1 + N`
- AND `masks.json` 在用户点「保存」前内容不变
Acceptance: A3

## Requirement: 失败与互斥

- 检测抛异常或 `SystemExit` 时，线程不静默死亡：`msg` 变为「失败:<原因>」，`done` 为 `true`，`busy` 为 `false`，HTTP 服务继续可用。
- 检测进行中再次 `POST /detect` 不启动第二个线程：返回 `{"ok": false, "error": "已有检测进行中"}`，页面把该提示写进 `msg`。

### Scenario: 失败不拖垮服务

- WHEN 让 `deman.detect_masks` 抛异常后 `POST /detect`，再 `GET /detect-status` 与 `GET /`
- THEN `/detect-status` 的 `msg` 含「失败」且 `done: true`
- AND 之后 `GET /` 仍返回 200
Acceptance: A4

### Scenario: 互斥

- WHEN 检测进行中再次 `POST /detect`
- THEN 返回 `ok: false` 且 `error` 含「已有检测进行中」
- AND `busy` 仍为 `true`，不会出现两个线程
Acceptance: A5

## Requirement: 既有行为不变

- 既有 14 个端点、端口范围（8765-8775）、空闲退出、页面其余部分与命令行 `--auto`/`--sensitive` 行为全部不变。
- `mask` → `deman` 为模块级 import（`deman` 不依赖 `mask`，无环）；`mask` → `sensitive` 为函数内 import（`sensitive` 已 import `mask.frame_jpeg`，模块级会成环）。
- 文档与 CHANGELOG 记录新分组。

### Scenario: 文档记录

- WHEN 查看 `docs/mask.md` 的选取器操作说明与 `CHANGELOG.md`
- THEN 都能看到「自动检测」分组与两个按钮的说明
Acceptance: A7

### Scenario: 回归

- WHEN 运行 `tests/verify_picker_detect.py`、`tests/verify_webapp.py`、`tests/verify_port_tools.py`、`tests/verify_deman_split.py` 与 `py_compile`
- THEN 全部退出码 0
- AND `ruff check jpsub/` 无新增告警
Acceptance: A6
