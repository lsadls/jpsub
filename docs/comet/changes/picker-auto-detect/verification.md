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
- 完成时间: 2026-10-31T04:40:45.882Z
- 摘要: 五处修复逐条实测到位：CHANGELOG 单一 Unreleased 块；docs 措辞与敏感词分支实际写盘行为一致；非法 JSON 回 200 + 明确错误不再断连；_DETECT_MSG 让预置文案落在 spec 允许的两种之内；A3 改为真合并断言，测试 65→73 项。A1/A3/A4/A5/A6 复跑全绿，ruff 无新增。判 pass。

## 验收

| 编号 | 结果 | 来源 | 验收项 | 原因 |
| --- | --- | --- | --- | --- |
| A1 | passed | brief.md | A1：页面含「自动检测」分组与「自动去人」「敏感词打码」两个按钮；分组位于「效果」与「保存与应用」之间。 | 页面分组位置与文案未变，GET / 200，顺序 效果 < 自动检测 < 保存与应用 |
| A2 | passed | brief.md | A2：`POST /detect {"mode":"auto"}` 立即返回 `{"ok":true}`，随后 `GET /detect-status` 依次给出「检测中…」与 `done:true` + `items`；`items` 的字段与 `masks.json` 条目同构（`start/end/x/y/w/h/effect/vol`）。 | POST /detect 立即返回；首轮文案「自动去人检测中...」，结束 done+items；items 与直接调用逐条相同；未生成 masks.auto.json；非法 JSON 实测 HTTP 200 + 明确错误；预置文案按 mode |
| A3 | passed | brief.md | A3：检测结果**增量并入**——先保存 1 条已有条目再检测，`/detect-status` 的 `items` 只含本次检出项，页面合并后 `masks` 长度 = 1 + 检出数（用页面 JS 的等价逻辑断言：`items` 不含已有条目）。 | items 只含本次检出，masks.json 字节未变；测试改为真合并断言（长度 2、已有在前） |
| A4 | passed | brief.md | A4：检测失败（`detect_masks` 抛异常、`sensitive.detect` 抛 `SystemExit`）时 `/detect-status` 的 `msg` 含「失败」，`done` 为 `true`，服务不退出。 | RuntimeError 与 SystemExit 都只改状态，服务仍 200；不吞 KeyboardInterrupt |
| A5 | passed | brief.md | A5：互斥——检测进行中再次 `POST /detect` 不启动第二个线程（`busy` 为 `true`，返回 `ok:false` 或忽略），页面提示「已有检测进行中」。 | 并发第二次 POST 返回 ok:false「已有检测进行中」，busy 保持 true，只跑一份 |
| A6 | passed | brief.md | A6：既有端点与页面其余部分不变（`verify_webapp` 71 项、`verify_port_tools` 35 项仍全绿），`jpsub mask --auto` / `--sensitive` 命令行行为不变。 | verify_picker_detect 73/0 与其余 8 个脚本全绿，py_compile 0，ruff 47 无新增，golden 仅 GET / 一条差异 |
| A7 | passed | brief.md | A7：`docs/mask.md` 与 `CHANGELOG.md` 记录新分组；`ruff check jpsub/` 无新增告警。 | CHANGELOG 只剩一个 Unreleased 块（Added/Changed 同块）；docs/mask.md 与 CHANGELOG 措辞改为「不写 masks.json…敏感词打码会留下 masks.sensitive.json」；ui-button-groups 规格列出自动检测分组 |

## 检查

_没有记录 Runtime 检查。_

### Builder 报告的证据

以下为 Builder 报告，不等同于 Runtime 检查凭据或独立验收结果。

- tests/verify_picker_detect.py: passed — 73 项,失败 0 项
- tests/verify_webapp.py: passed — 71 项
- tests/verify_port_tools.py: passed — 35 项
- tests/verify_workdir.py: passed — 121 项
- tests/verify_pipeline.py: passed — 37 项
- tests/verify_deman_split.py: passed — 52 项
- tests/verify_sensitive_words.py: passed — 32 项
- py_compile jpsub/*.py: passed — exit 0
- ruff check jpsub/: passed — 47 条,与改动前一致,无新增
- 已知限制: 真实检测（肤色逐帧运算、百度 OCR 定位）未在测试中跑：检测函数在测试里被替身，只验证选取器的调用、状态传递与页面合并逻辑；真实链路已由 verify_deman_split 与命令行 --auto/--sensitive 覆盖
- 已知限制: 页面合并逻辑由 JS 完成，测试断言 items 与页面标记（masks.push(it)），未在真实浏览器里点击按钮
- 已知限制: 检测无进度百分比，只有「检测中…」/「检出 N 条」/「失败:…」三种文案（按 brief 的明确不建）
- 已知限制: 页面在检测进行中被刷新时，新页面会丢掉本次检测的并入游标（再点按钮只会得到「已有检测进行中」），需等本次结束再检测一次；已知限制，未在本 change 处理

## 阻塞项

_无。_

## 风险与跳过的工作

- 检测进行中刷新页面会丢并入游标（已记 known_limit，spec 未要求；若修建议 /detect-status 加 detect_id 并全量幂等合并）
- _h_detect 用 json.loads 而非 webapp 的 req.json() 助手，异常已捕获，属风格一致性

## 之前的迭代

| 目标周期 | 迭代 | 尝试 | 结果 | 未解决项 | 摘要 | 完成时间 |
| ---: | ---: | ---: | --- | --- | --- | --- |
| 1 | 1 | 1 | fail | A7 | 功能面 A1-A6 全部实测通过，但两处文档缺陷判 fail：CHANGELOG 重复 Unreleased 标题；docs/mask.md 把「不写 masks.json」写成了「检测不写盘」，与敏感词分支写 masks.sensitive.json 冲突。 | 2026-10-31T04:38:50.091Z |
| 1 | 2 | 1 | pass | — | 五处修复逐条实测到位：CHANGELOG 单一 Unreleased 块；docs 措辞与敏感词分支实际写盘行为一致；非法 JSON 回 200 + 明确错误不再断连；_DETECT_MSG 让预置文案落在 spec 允许的两种之内；A3 改为真合并断言，测试 65→73 项。A1/A3/A4/A5/A6 复跑全绿，ruff 无新增。判 pass。 | 2026-10-31T04:40:45.882Z |



## 结论

五处修复逐条实测到位：CHANGELOG 单一 Unreleased 块；docs 措辞与敏感词分支实际写盘行为一致；非法 JSON 回 200 + 明确错误不再断连；_DETECT_MSG 让预置文案落在 spec 允许的两种之内；A3 改为真合并断言，测试 65→73 项。A1/A3/A4/A5/A6 复跑全绿，ruff 无新增。判 pass。
