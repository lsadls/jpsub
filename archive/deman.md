> **本页为历史细节归档。** 规范文档见 [概览](../docs/readme.md)：概念在 Learn、任务在 Guides、导出在 Reference，入口见仓库根 AGENTS.md 的 Docs Index。

# 自动去人检测（deman）

`jpsub/deman.py` 用肤色 + 像素分布判据在画面里找真人肤色区域，产出与 `masks.json` 同构的覆盖条目，交给 `jpsub maskapply` 应用。命令行用法见 [mask.md](mask.md)，本文讲实现与阈值。

## 入口

| 名称 | 作用 |
| --- | --- |
| `detect_masks(video, fps=1.0, show_progress=True)` | 抽样检测，返回 `list[MaskEntry]`；`fps` 是每秒抽样帧数 |
| `auto_masks_path(video)` | 结果落点 `<work>/.jpsub/masks.auto.json`，与手工 `masks.json`、`masks.sensitive.json` 同目录不同名 |

`jpsub mask <视频> --auto` 是唯一调用方（`jpsub/cli.py`）；`--masks` 覆盖输出路径，`--output` 同 `maskapply`。

## 流程

1. `frames.video_size`/`video_duration`（ffprobe）取尺寸与时长，按 `fps` 用 ffmpeg 输出 `rgb24` 裸帧；
2. 每帧算肤色掩膜 → 按块级连通与像素分布筛出候选区域；
3. 相邻采样秒的矩形按 IoU ≥ `_SKIN_TRACK_IOU` 连成一条时间区间，多条候选并集外扩成条目；
4. 条目按 `(start, x, y)` 排序，效果固定 `color:000000`（纯黑遮挡）。

## 阈值（`jpsub/deman.py` 顶部常量）

| 常量 | 值 | 含义 |
| --- | --- | --- |
| `_SKIN_BLOCK` | 8 | 连通性判定网格块边长（像素） |
| `_SKIN_BLOCK_FRAC` | 0.35 | 网格块判为肤色所需的最低肤色像素占比 |
| `_SKIN_MIN_AREA_FRAC` | 0.003 | 连通组最低肤色像素占比 |
| `_SKIN_MAX_BOX_FRAC` | 0.58 | 连通组外接矩形占整帧面积上限 |
| `_SKIN_MAX_ENTRY_FRAC` | 0.58 | 合并后条目占整帧面积上限（保留「不整屏」底线） |
| `_SKIN_MIN_FILL` | 0.18 | 外接矩形内肤色填充率下限 |
| `_SKIN_MIN_GRAD` / `_SKIN_MAX_GRAD` | 3.0 / 30.0 | 区域平均灰度梯度区间（排除纯色渲染面与斑驳纹理） |
| `_SKIN_MAX_LUM` / `_SKIN_MAX_LUM_STD` | 210 / 60 | 区域亮度与亮度标准差上限 |
| `_SKIN_MAX_SAT` | 0.62 | HSV 饱和度上限 |
| `_SKIN_CB_MIN` | 77 | YCbCr 的 Cb 下限 |
| `_SKIN_MARGIN` / `_SKIN_MIN_MARGIN` | 0.2 / 12 | 外接矩形外扩比例与像素下限 |
| `_SKIN_TRACK_IOU` | 0.3 | 相邻采样秒归入同一区间的矩形 IoU 下限 |

肤色掩膜由 RGB 规则与 YCbCr 规则**取并集**得到（任一命中即算肤色），两条规则都要求像素偏暖（R 不低于 G、B），因此能覆盖深色/阴影皮肤而排除中性灰与冷色。

## 依赖与隔离

- numpy 是可选依赖（`jpsub[auto]`），只在 `detect_masks` 入口经 `_require_numpy()` 校验；缺失时报安装提示并以非零退出。
- `deman` 只依赖 `masks`（`MaskEntry`）、`frames`（ffprobe/抽帧）、`workdir`（落点）。**不**依赖 `mask.py`（打码 UI）与 `webapp`，因此 `import jpsub.deman` 不加载 numpy，也不拉起网页骨架——检测逻辑可以脱离浏览器单独跑。
- 验收：`tests/verify_deman_split.py`（模块边界、导入隔离、数值 golden、命令行行为）；端到端准确率对照需要真实参考片，见 `tests/verify_deman.py`（未纳入常规回归）。
