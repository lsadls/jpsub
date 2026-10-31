# 目标

打码选取器加「自动检测」分组：两个按钮把已有的两条自动打码链路搬到页面上，检测在后台线程跑，结果**增量并入**右侧打码列表供人工复核（可再编辑或删除后保存），不覆盖已有条目、不自动落盘。

- **自动去人**：等价 `jpsub mask <视频> --auto`（`jpsub.deman.detect_masks`）。
- **敏感词打码**：等价 `jpsub mask <视频> --sensitive`（`jpsub.sensitive.detect`，复用工作目录已有 OCR 原文）。

动机：这两条链路目前只能走命令行，结果写到 `.jpsub/masks.auto.json` / `masks.sensitive.json`，用户要先用 `maskapply` 或手工把条目搬进 `masks.json` 才能在选取器里复核。选取器本来就有打码列表和保存/应用链路，检测结果直接并进列表最省事；检测耗时（逐帧肤色运算、OCR 定位）必须放到后台，不能卡住页面。

用户可见行为变化只有新增的两个按钮与两个端点，其余（既有端点、页面其余部分、端口、空闲退出、命令行）不变。

# 范围

## 目录结构

### 新建

- `tests/verify_picker_detect.py`：本 change 的验收脚本（端点、增量并入、错误路径、页面标记、命令行等价）。
- `docs/comet/changes/picker-auto-detect/specs/picker-detect/spec.md`：本 change 的目标规格。

### 修改

- `jpsub/mask.py`：
  - `_PAGE` 在「效果」与「保存与应用」之间插入「自动检测」分组（两个按钮 + 一行提示）。
  - `_Picker` 增加检测状态：`detect_msg`（文案）、`detect_done`（是否结束）、`detect_items`（本次检出的条目 dict 列表）、`detect_busy`（互斥）。
  - `_Picker._detect(mode)`：后台线程体。`auto` → `deman.detect_masks(video, show_progress=False)`；`sensitive` → `sensitive.detect(video, work.root, quiet=True)` 后读回产出文件。异常与 `SystemExit` 都转成 `detect_msg` 里的失败文案，不让线程静默死掉。
  - 新增两个路由：`POST /detect`（`{"mode":"auto"|"sensitive"}`，立即返回 `{"ok":true}` 并起线程）、`GET /detect-status`（返回 `{"msg","done","items","busy"}`）。
  - 页面 JS：`runDetect(mode)` 每秒轮询 `/detect-status`，把 `items` 中尚未并入的条目 `push` 进 `masks`，再 `syncList()/draw()/markDirty()`。
- `docs/mask.md`：选取器操作说明补「自动检测」分组；`CHANGELOG.md` 记录新按钮。
- `docs/comet/specs/ui-button-groups/spec.md`：mask 页分组清单加入「自动检测」。

### 删除

- 无。

### 明确不建

- 不改 `deman.detect_masks` 与 `sensitive.detect` 的算法、参数与产出文件；选取器只是调用方。
- 检测结果**不自动写盘**：仍由用户点「保存」落到 `masks.json`。
- 不做进度百分比：只有「检测中…」/「检出 N 条」/「失败:…」三种文案。
- 不在检测完成时自动退出选取器（只有「应用打码」会）。
- 不给敏感词表加 GUI 编辑（词表仍是文件，见 `sensitive-words-file`）。

## 依赖方向

- `mask`（选取器）→ `deman`（自动去人）：`deman` 不依赖 `mask`，无环，故允许模块级 import。
- `mask` → `sensitive`：**函数内** import。`sensitive` 已经 `from .mask import frame_jpeg`，模块级互相 import 会成环；这与 `cli` 里 `from . import sensitive` 的既有写法一致。
- 检测仍走 `deman` / `sensitive` 各自的词表与 OCR 复用逻辑，选取器不重复实现。

# 非目标

- 不改命令行 `--auto` / `--sensitive` 的行为与产出文件位置。
- 不把检测结果与 `.jpsub/masks.auto.json` / `masks.sensitive.json` 同步（这两份仍是命令行产物）。
- 不做批量（多条目）检测。

# 验收示例

- A1：页面含「自动检测」分组与「自动去人」「敏感词打码」两个按钮；分组位于「效果」与「保存与应用」之间。
- A2：`POST /detect {"mode":"auto"}` 立即返回 `{"ok":true}`，随后 `GET /detect-status` 依次给出「检测中…」与 `done:true` + `items`；`items` 的字段与 `masks.json` 条目同构（`start/end/x/y/w/h/effect/vol`）。
- A3：检测结果**增量并入**——先保存 1 条已有条目再检测，`/detect-status` 的 `items` 只含本次检出项，页面合并后 `masks` 长度 = 1 + 检出数（用页面 JS 的等价逻辑断言：`items` 不含已有条目）。
- A4：检测失败（`detect_masks` 抛异常、`sensitive.detect` 抛 `SystemExit`）时 `/detect-status` 的 `msg` 含「失败」，`done` 为 `true`，服务不退出。
- A5：互斥——检测进行中再次 `POST /detect` 不启动第二个线程（`busy` 为 `true`，返回 `ok:false` 或忽略），页面提示「已有检测进行中」。
- A6：既有端点与页面其余部分不变（`verify_webapp` 71 项、`verify_port_tools` 35 项仍全绿），`jpsub mask --auto` / `--sensitive` 命令行行为不变。
- A7：`docs/mask.md` 与 `CHANGELOG.md` 记录新分组；`ruff check jpsub/` 无新增告警。
