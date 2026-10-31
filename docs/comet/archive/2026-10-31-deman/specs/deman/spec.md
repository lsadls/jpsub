# 自动去人（deman）：从打码 UI 模块里独立出来

## Overview

`jpsub` 的打码有两条链路：手工选取器（`jpsub/mask.py` 的 `_Picker` + `apply_masks`）与自动去人（肤色 + 像素分布检测）。后者今天也住在 `jpsub/mask.py` 里（`jpsub/mask.py:997-1306`，约 310 行），与 1000 行 UI 代码混在一起。

本 capability 把自动去人拆成 `jpsub.deman`：检测算法（肤色掩膜、区域筛选、跟踪合并）与它唯一对外入口 `detect_masks` 独立成模块，`mask.py` 只留手工工具链。ffprobe 的两个帮助函数 `video_size`/`video_duration` 移到 `jpsub/frames.py`（ffmpeg 层），使 `deman` 不必为了量尺寸而 import 打码 UI 模块。

本 capability 不改变任何检测行为：算法、阈值、输出文件、条目结构、进度条与报错文案全部逐字保持原样。

## Requirement: 模块边界

自动去人的实现只存在于 `jpsub/deman.py`。

- `jpsub/deman.py` 公开：`detect_masks(video, fps=1.0, show_progress=True) -> list[MaskEntry]`、`auto_masks_path(video) -> Path`。
- `jpsub/deman.py` 私有：`_SKIN_*` 阈值常量、`_require_numpy`、`_skin_mask`、`_skin_regions`、`_rect_overlap`、`_rect_iou`、`_union_rect`、`_sample_frames`、`_merge_tracks`。
- `jpsub/mask.py` 保留：`build_filter`、`apply_masks`、`_Picker`、`picker`、`frame_jpeg`、`_upload_dir`。
- `mask.py` 不得 import `deman`。

## Requirement: masks.json 数据层独立

`masks.json` 的格式与默认位置只有一处：`jpsub/masks.py`。

- `jpsub/masks.py` 公开：`MaskEntry`、`parse_masks`、`save_masks`、`default_masks_path`。
- 它不依赖 ffmpeg、PIL、`webapp`，也不 import `mask`/`deman`。
- `mask.py`、`sensitive.py`、`cli.py`、`tests/verify_deman.py` 改为从 `masks` 导入；`mask.py` 不再重新导出这些名字。

理由：`deman` 只需要 `MaskEntry`，若它仍从 `mask.py` 取，就会连带 import `webapp`，「检测逻辑可脱离浏览器单测」不成立。

### Scenario: deman 不拉起网页骨架

- WHEN 在干净进程执行 `python -c "import jpsub.deman, sys; print('jpsub.webapp' in sys.modules, 'jpsub.mask' in sys.modules)"`
- THEN 输出 `False False`
Acceptance: A2

### Scenario: 算法代码只在 deman

- WHEN 检索 `jpsub/mask.py`
- THEN 不再出现 `_SKIN_`、`_skin_mask`、`_skin_regions`、`_merge_tracks`、`_sample_frames`、`detect_masks`、`auto_masks_path` 的定义
- AND `jpsub/mask.py` 里没有 `import deman`
Acceptance: A1

## Requirement: ffprobe 帮助函数下沉到 frames

`video_size(video)` 与 `video_duration(video)` 从 `jpsub/mask.py` 移到 `jpsub/frames.py`，实现逐字不变。

- `mask.py`、`edit.py`、`home.py`、`sensitive.py`、`tests/verify_deman.py` 改为从 `jpsub.frames` 导入。
- `deman.py` 从 `jpsub.frames` 导入这两个函数（不再依赖 `mask` 的 UI 部分）。

### Scenario: 导入 deman 不拉起网页骨架

- WHEN 在干净进程执行 `python -c "import jpsub.deman, sys; print('jpsub.webapp' in sys.modules, 'numpy' in sys.modules)"`
- THEN 输出 `False False`
- AND `numpy` 只在 `detect_masks` 调用时通过 `_require_numpy()` 延迟导入
Acceptance: A2

## Requirement: 检测行为逐字不变

算法、阈值、输出与文案完全保持改动前的实现。

- `detect_masks` 的抽样粒度（`fps` 默认 1.0）、进度条（`tqdm`，`desc="自动去人检测"`，`unit="帧"`）、条目生成规则与排序键 `(start, x, y)` 不变。
- `auto_masks_path(video)` 仍是 `<work>/.jpsub/masks.auto.json`（与 `masks.json`、`masks.sensitive.json` 同目录、不同名）。
- 缺 numpy 时的 `SystemExit` 文案逐字不变：`自动去人需要 numpy(可选依赖)。安装:\`pip install "jpsub[auto]"\` 或 \`pip install numpy\``。

### Scenario: 数值等价

- WHEN 用同一批合成 RGB 帧与同一组采样秒，分别跑改动前（`git show HEAD:jpsub/mask.py` 的私有函数）与改动后的 `jpsub.deman`
- THEN `_skin_mask` 输出的布尔掩膜逐元素相同
- AND `_skin_regions` 的矩形列表相同
- AND `_merge_tracks` 的条目（时间区间 + 矩形 + effect）相同
- AND `auto_masks_path` 与 `default_masks_path` 的相对位置相同
Acceptance: A3

## Requirement: 命令行行为不变

- `jpsub mask --auto` 的参数解析、执行路径与输出位置不变；`--masks`/`--output` 覆盖仍生效。
- `jpsub maskapply` 的行为与文案不变。
- 手工选取器（端口 8765-8775、页面、14 条路由、空闲退出）不变。

### Scenario: 缺 numpy 的报错不变

- WHEN 在没有 numpy 的环境执行 `jpsub mask <video> --auto`
- THEN 报上述安装提示并以非零退出码结束
Acceptance: A4

## Requirement: 文档与回归

- `docs/mask.md` 的「自动去人」小节补充实现位置（`jpsub/deman.py`）；`CHANGELOG.md` 记录拆分。
- 既有验收脚本全部通过，`ruff check jpsub/` 无新增告警。

### Scenario: 文档记录

- WHEN 查看 `docs/mask.md` 的「自动去人」小节与 `CHANGELOG.md`
- THEN 都能看到自动去人的实现位置（`jpsub/deman.py`）与本次拆分记录
Acceptance: A5

### Scenario: 全量回归

- WHEN 依次运行 `tests/verify_pipeline.py`、`tests/verify_port_tools.py`、`tests/verify_webapp.py`、`tests/verify_home_timeline.py`、`tests/verify_upload_local.py`、`tests/verify_workdir.py`、`tests/verify_deman_split.py`、`python -m py_compile jpsub/*.py`
- THEN 全部退出码为 0
- AND `ruff check jpsub/` 的告警数不高于改动前
Acceptance: A6
