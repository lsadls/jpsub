---
generated_from_state_version: 10
---

# 验证

## 当前结果

- 结果: **验收通过，可归档**
- 验证情况: **已完成检查，验证结果已确认**
- 目标周期: 2
- 迭代: 1
- 验证器尝试次数: 1
- 完成时间: 2026-10-31T04:15:53.466Z
- 摘要: 纯搬运成立：33 个待迁符号中 32 个与 HEAD 逐字（AST）一致，唯一源码差异是 auto_masks_path 的等价内联；数值等价在 49 帧/300 矩形/200 合并用例上零差异；CLI 参数、进度条文案、落盘内容、缺 numpy 文案全部逐字不变；模块边界与依赖方向符合 brief/spec；全量回归与 ruff 无新增。判 pass。

## 验收

| 编号 | 结果 | 来源 | 验收项 | 原因 |
| --- | --- | --- | --- | --- |
| A1 | passed | brief.md | A1：模块边界：`jpsub/deman.py` 存在并公开 `detect_masks` 与 `auto_masks_path`；`mask.py` 里不再有 `_SKIN_*`、`_skin_mask`、`_skin_regions`、`_merge_tracks`、`_sample_frames`、`detect_masks`、`auto_masks_path`；`mask.py` 不 import `deman`；`masks.json` 数据层在 `masks.py`，`video_size`/`video_duration` 在 `frames.py`。 | deman.py:23,254 公开 auto_masks_path/detect_masks；mask.py 无 _SKIN_*/_skin_mask/_skin_regions/_merge_tracks/_sample_frames/detect_masks/auto_masks_path 定义；mask.py 从 .masks 取数据层、从 .frames 取 ffprobe、无 import deman；masks.py 提供 MaskEntry/parse_masks/_parse_items/save_masks/default_masks_path；frames.py 的 video_size/video_duration 与 HEAD 逐字相同 |
| A2 | passed | brief.md | A2：导入隔离：干净进程 `import jpsub.deman` 不触发 `import numpy`；`sys.modules` 不含 `jpsub.webapp`。 | 干净进程 import jpsub.deman → numpy False、webapp False、mask False；_require_numpy 只在 detect_masks/_sample_frames 路径调用；masks.py 只依赖 json/dataclass/Path/workdir；依赖图 deman→masks/frames/workdir、mask→masks/frames、masks→workdir 无环 |
| A3 | passed | brief.md | A3：数值等价：改动前捕获的 golden（同一批合成 RGB 帧、同一组采样秒）在 `_skin_mask`/`_skin_regions`/`_merge_tracks` 上与改动后逐项相同；`auto_masks_path` 与 `default_masks_path` 的相对位置不变。 | AST 对比：deman 25/27、masks 5/5、frames 2/2 与 HEAD 一致（唯一差异 auto_masks_path 的等价内联 + 新增 AUTO_NAME）；数值对比 49 帧 × _skin_mask/_skin_regions、300 组矩形工具、200 组 _merge_tracks 全 0 差异；golden 用 HEAD 函数独立重算一致；端到端 3 秒合成视频 detect_masks 旧=新；auto_masks_path 相对位置不变 |
| A4 | passed | brief.md | A4：命令行行为不变：`jpsub mask --auto` 缺 numpy 时的 `SystemExit` 文案逐字不变；带 `--masks`/`--output` 时落盘位置不变；`maskapply` 行为不变。 | 真跑 CLI：旧包与工作区 mask --auto 的输出文案、tqdm desc/unit/total、落盘 JSON 逐字节相同；缺 numpy 的 SystemExit 文案两侧逐字相同；maskapply 仍走 mask.apply_masks + masks.default_masks_path；picker 默认路径仍为 WorkDir.of(video).masks，verify_webapp 71 项通过 |
| A5 | passed | brief.md | A5：文档与 CHANGELOG 记录本次拆分。 | docs/deman.md 存在并列入 docs/index.md；docs/mask.md 指明实现位置 jpsub/deman.py；CHANGELOG 记录拆分与新增测试/golden |
| A6 | passed | brief.md | A6：全量回归：`verify_pipeline`/`verify_port_tools`/`verify_webapp`/`verify_home_timeline`/`verify_upload_local`/`verify_workdir`/`py_compile` 全部通过，`ruff check jpsub/` 无新增告警。 | 8 个验收脚本全绿（deman_split 45、workdir 121、pipeline 37、port_tools 35、webapp 71、home_timeline、upload_local）+ py_compile 0；ruff 48 条与 HEAD 一致，仅 F821 np 从 mask.py 位移到 deman.py |

## 检查

_没有记录 Runtime 检查。_

### Builder 报告的证据

以下为 Builder 报告，不等同于 Runtime 检查凭据或独立验收结果。

- verify_deman_split.py: passed — 45 项,失败 0 项
- verify_port_tools.py: passed — 35 项,失败 0 项
- verify_webapp.py: passed — 71 项,失败 0 项
- verify_workdir.py: passed — 121 项,失败 0 项
- verify_pipeline.py: passed — 37 项,失败 0 项
- verify_home_timeline.py: passed — exit 0
- verify_upload_local.py: passed — exit 0
- py_compile jpsub/*.py: passed — exit 0
- ruff check jpsub/: passed — 48 条,与改动前基线一致,无新增
- import jpsub.deman 隔离: passed — numpy/webapp/mask 均不在 sys.modules
- 已知限制: tests/verify_deman.py（端到端准确率对照）需要真实参考视频，本次未运行
- 已知限制: jpsub/ 仍有 48 条 ruff 告警，均为改动前既有；其中 deman.py 的 F821 np 是原 mask.py 里同样的注解写法（from __future__ import annotations 下不报错）
- 已知限制: home 列表的 ass 字段仍用 name 而非 stem（改动前既有不一致，未在本次范围）

## 阻塞项

_无。_

## 风险与跳过的工作

- deman.py 的 -> np.ndarray 注解靠 from __future__ import annotations 才不报错（HEAD mask.py 同一条 F821 位移），去掉 future 导入会 NameError
- verify_deman_split 的 A4 只做 argparse/源码文本断言，未真跑 mask --auto 与缺 numpy 的 CLI 路径
- deman_golden 只有 6 张 128×72 固定帧，覆盖不到 8 像素网格边界与非整倍数尺寸

## 之前的迭代

| 目标周期 | 迭代 | 尝试 | 结果 | 未解决项 | 摘要 | 完成时间 |
| ---: | ---: | ---: | --- | --- | --- | --- |
| 1 | 1 | 0 | recovery | — | Native confirmed acceptance criteria changed | 2026-10-31T04:12:49.532Z |
| 2 | 1 | 1 | pass | — | 纯搬运成立：33 个待迁符号中 32 个与 HEAD 逐字（AST）一致，唯一源码差异是 auto_masks_path 的等价内联；数值等价在 49 帧/300 矩形/200 合并用例上零差异；CLI 参数、进度条文案、落盘内容、缺 numpy 文案全部逐字不变；模块边界与依赖方向符合 brief/spec；全量回归与 ruff 无新增。判 pass。 | 2026-10-31T04:15:53.466Z |



## 结论

纯搬运成立：33 个待迁符号中 32 个与 HEAD 逐字（AST）一致，唯一源码差异是 auto_masks_path 的等价内联；数值等价在 49 帧/300 矩形/200 合并用例上零差异；CLI 参数、进度条文案、落盘内容、缺 numpy 文案全部逐字不变；模块边界与依赖方向符合 brief/spec；全量回归与 ruff 无新增。判 pass。
