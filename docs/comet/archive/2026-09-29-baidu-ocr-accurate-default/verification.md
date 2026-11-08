---
generated_from_state_version: 15
---

# 验证

## 当前结果

- 结果: **已归档**
- 验证情况: **已完成检查，验证结果已确认**
- 目标周期: 1
- 迭代: 3
- 验证器尝试次数: 1
- 完成时间: 2026-09-29T14:13:27.550Z
- 摘要: 第 3 轮独立只读复核：8/8 项通过。Runtime 4 项检查（docstring-interface-count、import-check、endpoint-order-and-webimage、docs-quota-grep）均为 passed 且 operationId/candidateId 与当前候选一致，无需补充检查。逐帧/批量兜底链顺序与 webimage 移除、ocr.py 模块与类 docstring 的 4 接口/3500 次/月口径、普通文档 3500 与无 webimage 表述全部符合验收；上一轮唯一未通过的 A3 残留『5 个接口』已修复。

## 验收

| 编号 | 结果 | 来源 | 验收项 | 原因 |
| --- | --- | --- | --- | --- |
| A1 | passed | brief.md | A1: 逐帧识别（`BaiduOcrEngine._run_b64`）按 `accurate_basic` → `accurate_general` → `general_basic` → `general` 的顺序尝试接口，`webimage` 不在列表中。 | jpsub/ocr.py:95-100 _ENDPOINTS = (accurate_basic, accurate_general, general_basic, general)，_run_b64(227行) 按此顺序遍历；Runtime 检查 endpoint-order-and-webimage 输出首行即该顺序，无 webimage。 |
| A2 | passed | brief.md | A2: 批量拼接识别（`BaiduOcrEngine` 的批量兜底链）按 `accurate_general` → `accurate_basic` → `general` → `general_basic` 的顺序尝试接口，`webimage` 不在列表中。 | jpsub/ocr.py:114-119 _BATCH_ENDPOINTS = (accurate_general, accurate_basic, general, general_basic)，_run_stitched(331行) 按此顺序遍历；Runtime 检查第二行输出 [accurate_general, accurate_basic, general, general_basic]。 |
| A3 | passed | brief.md | A3: `jpsub/ocr.py` 全文不再出现 `webimage`（含代码、注释与 docstring），接口额度说明与剩余 4 个接口一致（合计 3500 次/月）。 | jpsub/ocr.py 全文 webimage 匹配数 0（Runtime 检查输出 'webimage: 0'；全仓库 grep 亦仅在 docs/comet/changes/** 出现）。模块 docstring(12行)『4 个免费额度接口轮换』，类 docstring(83-88行) 列 accurate_basic/accurate_general/general_basic/general 4 个接口、共 3500 次/月；Runtime 检查 docstring-interface-count 输出 'has-4: True has-5: False'。上一轮残留的『5 个』已消除。 |
| A4 | passed | brief.md | A4: 项目文档中关于百度 OCR 接口/额度的描述与实现一致（不再宣传 4500 次/月，不再提及 webimage）。 | 全仓库 grep 'webimage\|4500'（忽略大小写）在普通文档 changelog.md/README.md/AGENTS.md/docs/*.md/jpsub/*.py 中零命中；命中的仅 uv.lock 哈希随机串与 docs/comet/changes/** 本 change 产物，均按规则不计入。 |
| A5 | passed | specs/baidu-ocr/spec.md | 逐帧高精度优先 - WHEN 逐帧识别发起百度 OCR 请求且所有接口均有剩余额度 - THEN 首个尝试的接口为 `accurate_basic` - AND 兜底顺序依次为 `accurate_general`、`general_basic`、`general` - AND `webimage` 不在任何尝试路径中 | spec.md 逐帧场景要求首个 accurate_basic、兜底 accurate_general/general_basic/general 且无 webimage，与 _ENDPOINTS 实现完全一致。 |
| A6 | passed | specs/baidu-ocr/spec.md | 批量高精度优先 - WHEN 批量拼接识别发起百度 OCR 请求且所有接口均有剩余额度 - THEN 首个尝试的接口为 `accurate_general` - AND 兜底顺序依次为 `accurate_basic`、`general`、`general_basic` - AND `webimage` 不在任何尝试路径中 | spec.md 批量场景要求首个 accurate_general、兜底 accurate_basic/general/general_basic 且无 webimage，与 _BATCH_ENDPOINTS 实现完全一致。 |
| A7 | passed | specs/baidu-ocr/spec.md | 代码与说明一致 - WHEN 在 `jpsub/ocr.py` 中搜索 `webimage` - THEN 匹配数为 0 - AND docstring 中的额度说明与上表一致 | 在 jpsub/ocr.py 搜索 webimage 匹配数 0（Runtime 检查 'webimage: 0'）；docstring 额度说明与 spec 表一致（4 接口、合计 3500 次/月，ocr.py:88）。 |
| A8 | passed | specs/baidu-ocr/spec.md | 文档与实现一致 - WHEN 在项目文档中搜索百度 OCR 额度描述 - THEN 无"4500 次/月"与 webimage 表述 - AND 额度总数描述为 3500 次/月 | changelog.md:7,64、docs/perf.md:31、docs/faq.md:3 与 jpsub/cli.py:507,517 均为 3500 次/月口径；全仓库无『4500 次/月』及 webimage 普通文档表述。 |

## 检查

| 检查 | 命令 | 工作目录 | 状态 | 退出码 | 耗时 |
| --- | --- | --- | --- | ---: | ---: |
| docstring-interface-count | run python -c import pathlib; t=pathlib.Path('jpsub/ocr.py').read_text(); print('has-4:', '4 个免费额度接口轮换' in t, 'has-5:', '5 个免费额度接口' in t) | . | passed | 0 | 50 ms |
| import-check | run python -c import jpsub.ocr, jpsub.cli; print('import-ok') | . | passed | 0 | 303 ms |
| endpoint-order-and-webimage | run python -c import pathlib, jpsub.ocr as o; print(o.BaiduOcrEngine._ENDPOINTS); print([e for e, _ in o.BaiduOcrEngine._BATCH_ENDPOINTS]); print('webimage:', pathlib.Path('jpsub/ocr.py').read_text().count('webimage')) | . | passed | 0 | 157 ms |
| docs-quota-grep | run python -c import pathlib, re; paths=[pathlib.Path(p) for p in ('changelog.md','docs/faq.md','docs/perf.md','README.md','AGENTS.md')]; print([(str(p), i+1, l.strip()) for p in paths if p.exists() for i, l in enumerate(p.read_text().splitlines()) if re.search('webimage\|4500', l, re.I)]) | . | passed | 0 | 52 ms |

### Builder 报告的证据

以下为 Builder 报告，不等同于 Runtime 检查凭据或独立验收结果。

- docstring-interface-count: passed — jpsub/ocr.py 中『4 个免费额度接口轮换』存在、『5 个免费额度接口』已不存在，模块 docstring 与类 docstring 的接口数量口径一致（A3）
- import-check: passed — uv run python -c "import jpsub.ocr, jpsub.cli; print('import-ok')" 输出 import-ok
- webimage-residue: passed — jpsub/ocr.py 全文 'webimage' 出现次数为 0（A3/A7）
- docs-quota-consistency: passed — changelog.md、docs/faq.md、docs/perf.md、jpsub/cli.py 两处提示均描述 3500 次/月，无『4500 次/月』与 webimage 表述（A4/A8）
- 已知限制: IDE 用户规则 .trae/rules/jpsub.md 中仍有『4500次/月』描述，该文件不存在于仓库磁盘，无法在本 change 内修改

## 阻塞项

_无。_

## 风险与跳过的工作

- IDE 用户规则 .trae/rules/jpsub.md 仍存『4500次/月』描述，但该文件不在仓库磁盘（.trae/rules 未纳入仓库），本 change 无法修改，不影响仓库内 A4/A8 判定。

## 之前的迭代

| 目标周期 | 迭代 | 尝试 | 结果 | 未解决项 | 摘要 | 完成时间 |
| ---: | ---: | ---: | --- | --- | --- | --- |
| 1 | 1 | 1 | pass | — | 独立复核通过：逐帧/批量兜底链顺序与 webimage 移除、docstring 与文档 3500 次/月 文案全部与验收一致，模块可导入（import-ok） | 2026-09-29T12:55:46.746Z |
| 1 | 1 | 1 | recovery | — | 实现有大量改动，需要更新文档 | 2026-09-29T13:24:49.601Z |
| 1 | 2 | 1 | fail | A3 | 独立复核：A1/A2/A5/A6 接口顺序与 webimage 移除、A4/A8 文档 3500 次/月口径、A7 类 docstring 与 webimage 零匹配均通过；唯 A3 失败——jpsub/ocr.py 模块级 docstring 第 12 行仍写『5 个免费额度接口轮换』，与剩余 4 个接口不一致，属移除接口后未同步的残留说明。共 7/8 通过，判定 fail。 | 2026-09-29T14:12:07.860Z |
| 1 | 3 | 1 | pass | — | 第 3 轮独立只读复核：8/8 项通过。Runtime 4 项检查（docstring-interface-count、import-check、endpoint-order-and-webimage、docs-quota-grep）均为 passed 且 operationId/candidateId 与当前候选一致，无需补充检查。逐帧/批量兜底链顺序与 webimage 移除、ocr.py 模块与类 docstring 的 4 接口/3500 次/月口径、普通文档 3500 与无 webimage 表述全部符合验收；上一轮唯一未通过的 A3 残留『5 个接口』已修复。 | 2026-09-29T14:13:27.550Z |



## 结论

第 3 轮独立只读复核：8/8 项通过。Runtime 4 项检查（docstring-interface-count、import-check、endpoint-order-and-webimage、docs-quota-grep）均为 passed 且 operationId/candidateId 与当前候选一致，无需补充检查。逐帧/批量兜底链顺序与 webimage 移除、ocr.py 模块与类 docstring 的 4 接口/3500 次/月口径、普通文档 3500 与无 webimage 表述全部符合验收；上一轮唯一未通过的 A3 残留『5 个接口』已修复。
