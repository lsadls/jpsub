# 目标

把「自动去人（deman）」从 `jpsub/mask.py` 里拆成独立模块 `jpsub.deman`。今天 `mask.py` 1322 行里混着两件互不相干的事：

- **手工打码工具链**：`MaskEntry`/`parse_masks`/`save_masks`、`build_filter`/`apply_masks`（ffmpeg 掩膜应用）、`_Picker`（浏览器框选器，约 300 行 HTML/JS + 14 条路由）、`picker()`。
- **自动去人检测**：`jpsub/mask.py:997-1306`（`auto_masks_path`、15 个 `_SKIN_*` 阈值常量、`_require_numpy`、`_skin_mask`、`_skin_regions`、`_rect_overlap`/`_rect_iou`/`_union_rect`、`_sample_frames`、`detect_masks`、`_merge_tracks`），约 310 行。

两者唯一的联系是 `detect_masks()` 的返回值类型 `list[MaskEntry]`（写进 `masks.auto.json` 后由 `maskapply` 应用）。但自动去人是唯一需要 numpy 的部分，也是唯一因缺可选依赖而必须跳过的部分；它和「浏览器框选器」在同一个文件里，导致：

- 想读/改检测算法的人要先穿过 1000 行 UI 代码；
- `numpy` 是可选依赖，但 `_require_numpy` 的安装提示与 `import numpy` 的时机混在 UI 模块里；
- 阈值常量与算法没有独立的文档落点，`docs/mask.md` 的「自动去人」小节与代码相距 1200 行；
- 检测是纯数值/图像逻辑，本可被单测直接覆盖（给定 RGB 数组断言掩膜与区域），但现在 import `jpsub.mask` 会连带拉起 `webapp` 骨架。

用户可见行为必须完全不变：`jpsub mask --auto` 的参数、输出文件位置（`.jpsub/masks.auto.json`）、条目结构与数值、进度条文案、缺 numpy 时的报错文案、`maskapply` 的行为、手工选取器的端口/页面/端点全部保持原样。

# 范围

## 目录结构

### 新建

- `jpsub/deman.py`：自动去人的全部实现。
  - `auto_masks_path(video)`：`<work>/.jpsub/masks.auto.json`（与 `masks.json`/`masks.sensitive.json` 同目录、不同名）。
  - `detect_masks(video, fps=1.0, show_progress=True) -> list[MaskEntry]`：对外唯一入口。
  - 私有：15 个 `_SKIN_*` 阈值常量、`_require_numpy()`、`_skin_mask()`、`_skin_regions()`、`_rect_overlap()`、`_rect_iou()`、`_union_rect()`、`_sample_frames()`、`_merge_tracks()`。
- `jpsub/masks.py`：`masks.json` 的数据层 —— `MaskEntry`、`parse_masks`/`_parse_items`/`save_masks`、`default_masks_path`。只有它知道清单格式与默认位置，且不依赖 ffmpeg/PIL/网页骨架。没有它 `deman` 就得为了一个 dataclass 去 import 打码 UI 模块（连带 `webapp`），A2 的导入隔离无从成立。
- `tests/verify_deman_split.py`：本 change 的验收脚本（模块边界、导入隔离、数值等价、CLI 行为不变）。
- `docs/comet/changes/deman/specs/deman/spec.md`：本 change 的完整目标规格。

### 修改

- `jpsub/mask.py`：删除自动去人代码（约 310 行）与 `masks.json` 数据层，保留 `build_filter`/`apply_masks`/`_Picker`/`picker`/`frame_jpeg`/`_upload_dir`，并从 `masks` 导入数据层类型与读写。
- `jpsub/frames.py`：接收 `video_size(video)` 与 `video_duration(video)`（ffprobe 属 ffmpeg 层）。`deman` 只需要这两个 ffprobe 帮助函数，不该为此 import 整个打码 UI 模块。
- `jpsub/cli.py`：`mask --auto` 分支改为 `from .deman import auto_masks_path, detect_masks`；`save_masks`/`default_masks_path` 改从 `masks` 导入。
- `jpsub/sensitive.py`：`MaskEntry`/`save_masks` 改从 `masks` 导入。
- `jpsub/mask.py`、`jpsub/edit.py`、`jpsub/home.py`、`jpsub/sensitive.py`、`tests/verify_deman.py`：`video_size`/`video_duration` 改为从 `frames` 导入。
- `docs/index.md`、`docs/mask.md`（自动去人小节补实现位置指引）、`CHANGELOG.md`：记录模块拆分。

### 删除

- `jpsub/mask.py` 里的自动去人实现（迁入 `deman.py`）与 `auto_masks_path`。
- `mask.py` 里 `video_size`/`video_duration` 的定义（迁入 `frames.py`）。

### 明确不建

- 不改任何检测算法、阈值、输出格式、文件位置、CLI 参数或文案（纯搬运 + 依赖方向整理）。
- 不把 numpy 变成必装依赖；`deman` 仍只在 `detect_masks` 入口处 `_require_numpy()`。
- 不拆 `_Picker`：浏览器选取器与掩膜应用仍留在 `mask.py`；`masks.py` 只放 `masks.json` 的格式与读写。
- 不动 `sensitive.py` 的敏感词打码（另一条链路）。

## 依赖方向

- `deman` → `masks`（`MaskEntry`）、`frames`（ffprobe/抽帧）、`workdir`（`masks.auto.json` 落点）、`PIL`/`numpy`（numpy 延迟导入）。
- `mask`（UI + 掩膜应用）→ `masks`、`frames`；`masks` → `workdir`（无 ffmpeg/PIL/webapp）。
- `mask` 不得 import `deman`；`masks` 不得 import `mask`/`deman`。
- `cli` → `deman`（`--auto` 分支）。

# 非目标

- 不提升检测召回/精度（那是 `2026-10-07-improve-auto-deman` 的事，已完成）。
- 不重命名 `masks.auto.json`、不改 `maskapply` 的输入契约。
- 不把 `_Picker` 拆到第三个模块（webapp 化已在 `webapp` change 完成）。

# 验收示例

- A1：模块边界：`jpsub/deman.py` 存在并公开 `detect_masks` 与 `auto_masks_path`；`mask.py` 里不再有 `_SKIN_*`、`_skin_mask`、`_skin_regions`、`_merge_tracks`、`_sample_frames`、`detect_masks`、`auto_masks_path`；`mask.py` 不 import `deman`；`masks.json` 数据层在 `masks.py`，`video_size`/`video_duration` 在 `frames.py`。
- A2：导入隔离：干净进程 `import jpsub.deman` 不触发 `import numpy`；`sys.modules` 不含 `jpsub.webapp`。
- A3：数值等价：改动前捕获的 golden（同一批合成 RGB 帧、同一组采样秒）在 `_skin_mask`/`_skin_regions`/`_merge_tracks` 上与改动后逐项相同；`auto_masks_path` 与 `default_masks_path` 的相对位置不变。
- A4：命令行行为不变：`jpsub mask --auto` 缺 numpy 时的 `SystemExit` 文案逐字不变；带 `--masks`/`--output` 时落盘位置不变；`maskapply` 行为不变。
- A5：文档与 CHANGELOG 记录本次拆分。
- A6：全量回归：`verify_pipeline`/`verify_port_tools`/`verify_webapp`/`verify_home_timeline`/`verify_upload_local`/`verify_workdir`/`py_compile` 全部通过，`ruff check jpsub/` 无新增告警。
