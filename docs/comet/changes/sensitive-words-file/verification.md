---
generated_from_state_version: 10
---

# 验证

## 当前结果

- 结果: **验收通过，可归档**
- 验证情况: **已完成检查，验证结果已确认**
- 目标周期: 1
- 迭代: 2
- 验证器尝试次数: 1
- 完成时间: 2026-10-31T04:29:08.657Z
- 摘要: 四项修复全部到位并实测：detect() 的 load_words 上移到 OCR 之前（四种缺词表场景报错前调用序列为空）；测试不再 rename 被跟踪文件；program_root() 统一且 _program_root 全仓 0 命中；docs/mask.md 补非源码部署说明。全量回归与 ruff 无新增。判 pass。

## 验收

| 编号 | 结果 | 来源 | 验收项 | 原因 |
| --- | --- | --- | --- | --- |
| A1 | passed | brief.md | A1：`jpsub/sensitive.py` 不再含 `DEFAULT_WORDS`；全仓无内置词条回退。 | sensitive.py 无 DEFAULT_WORDS（rg 全仓 jpsub/ 0 命中），load_words 只有文件候选列表无硬编码回退；sensitive.txt 已跟踪，20 词 |
| A2 | passed | brief.md | A2：`load_words` 在无任何词表时 `raise SystemExit`，文案含「找不到敏感词表」且提到 `--sensitive-words`；`--sensitive-words` 指向不存在的文件时同样报错（不回退）。 | load_words 在 work 解析后、seg_file 判断前（sensitive.py:280-282）；四种缺词表场景（无 segments.json / 有 segments.json / 显式路径只有注释 / 全无词表）报错前 OCR 调用序列全为 []，且早于任何 save_masks |
| A3 | passed | brief.md | A3：有词表时 `load_words` 返回文件内容（含跳过 `#` 注释与空行），工作目录优先于程序目录。 | 优先级 显式 > 工作目录 > 程序目录；注释/空行/缩进注释跳过、行首尾 strip；cwd 无关 |
| A4 | passed | brief.md | A4：`docs/mask.md`、`cli --sensitive-words` help、`CHANGELOG.md` 与实际行为一致。 | cli help、docs/mask.md（含非源码部署说明）、CHANGELOG、能力规格均已改为「只有文件来源」，无残留内置说法 |
| A5 | passed | brief.md | A5：`sensitive.txt` 入库，`jpsub mask --sensitive` 在真实工作目录上仍能命中（回归脚本覆盖）。 | 仓库根 load_words 返回 20 词；git ls-files 确认跟踪 |
| A6 | passed | brief.md | A6：全量回归（`verify_port_tools`/`verify_webapp`/`verify_workdir`/`verify_pipeline`/`verify_deman_split`/`py_compile`）通过，`ruff check jpsub/` 无新增。 | 8 个验收脚本 + py_compile 全绿；ruff HEAD 47 → 工作区 47，无新增 |

## 检查

_没有记录 Runtime 检查。_

### Builder 报告的证据

以下为 Builder 报告，不等同于 Runtime 检查凭据或独立验收结果。

- tests/verify_sensitive_words.py: passed — 32 项,失败 0 项
- tests/verify_port_tools.py: passed — 35 项,失败 0 项
- tests/verify_webapp.py: passed — 71 项,失败 0 项
- tests/verify_workdir.py: passed — 121 项,失败 0 项
- tests/verify_pipeline.py: passed — 37 项,失败 0 项
- tests/verify_deman_split.py: passed — 52 项,失败 0 项
- py_compile jpsub/*.py: passed — exit 0
- ruff check jpsub/: passed — 47 条,与改动前一致,无新增
- 已知限制: jpsub mask --sensitive 的端到端运行需要真实参考视频与 OCR 额度，未运行；本次只覆盖词表来源与既有回归
- 已知限制: 非源码部署（wheel/打包）不含 sensitive.txt，需在程序目录自备（与 .env/glossary.txt/prompts 一致），已在 docs/mask.md 说明
- 已知限制: tests/verify_deman.py 仍需要真实参考视频

## 阻塞项

_无。_

## 风险与跳过的工作

- docs/install.md 的发布包目录清单原先没有 sensitive.txt，打包版用户缺词表报错时无对照物
- 全仓仍有 5 处直接用 Path(__file__).parent.parent 定位程序级路径（download.py/workdir.py/utils.py/ai.py/home.py），与 settings.program_root() 在冻结场景不等价，属既有代码，未在本次范围

## 之前的迭代

| 目标周期 | 迭代 | 尝试 | 结果 | 未解决项 | 摘要 | 完成时间 |
| ---: | ---: | ---: | --- | --- | --- | --- |
| 1 | 1 | 1 | fail | A2 | 词表收敛目标达成，但 detect() 把词表校验放在全量 OCR 之后：缺词表这种纯配置错误要先烧掉一整轮 OCR 额度才发现，判 fail。把 load_words 上移到 work 解析之后即可。 | 2026-10-31T04:27:26.775Z |
| 1 | 2 | 1 | pass | — | 四项修复全部到位并实测：detect() 的 load_words 上移到 OCR 之前（四种缺词表场景报错前调用序列为空）；测试不再 rename 被跟踪文件；program_root() 统一且 _program_root 全仓 0 命中；docs/mask.md 补非源码部署说明。全量回归与 ruff 无新增。判 pass。 | 2026-10-31T04:29:08.657Z |



## 结论

四项修复全部到位并实测：detect() 的 load_words 上移到 OCR 之前（四种缺词表场景报错前调用序列为空）；测试不再 rename 被跟踪文件；program_root() 统一且 _program_root 全仓 0 命中；docs/mask.md 补非源码部署说明。全量回归与 ruff 无新增。判 pass。
