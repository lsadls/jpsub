---
generated_from_state_version: 19
---

# 验证

## 当前结果

- 结果: **验收通过，可归档**
- 验证情况: **已完成检查，验证结果已确认**
- 目标周期: 3
- 迭代: 2
- 验证器尝试次数: 1
- 完成时间: 2026-10-31T04:06:36.288Z
- 摘要: 本轮修复到位：video() 首选分支回到 self.name，与旧 utils.find_video 逐字一致，11 组对抗用例全 same；删除死占位符 @@STEM@@ 后 edit 页渲染与 HEAD 逐字节相同（23510 字节 / sha 895ff824458e8937）；WorkDir 全部方法与旧实现逐项等价；edit 端点实测通过；判 pass。

## 验收

| 编号 | 结果 | 来源 | 验收项 | 原因 |
| --- | --- | --- | --- | --- |
| A1 | passed | brief.md | A1：`jpsub/workdir.py` 存在并公开 `WorkDir`；两种工作目录判定（`WorkDir.of` 问「视频的归属」、`WorkDir.is_work` 问「这目录算不算条目」）都只存在于 `workdir.py`，`utils` 与 `home` 里不再有各自的内联判定。 | WorkDir 公开 of/at/default/named/output_root/is_work/of_masks + 13 个布局属性 + 内容方法；判定只在 workdir 内（utils.py 无内联判定，home.py:772 用 WorkDir.is_work）；干净进程 import jpsub.workdir 无上层模块泄漏 |
| A2 | passed | brief.md | A2：`utils` / `handoff` / `pipeline` / `cli` 中不再有工作目录相关的转发或重复实现：`output_root`、`default_work`、`work_of`、`work_of_name`、`find_video`、`backup`、`backup_names`、`backup_src`、`hidden_dir`、`seg_path`、`orig_path`、`cache_path`、`comment_path`、`masks_path`、`ocr_cache_path`、`crop_path`、`style_path`、`backup_dir`、`item_stem`、`save_orig`、`restore_from_orig`、`ass_path`、`product_out`、`read_work_crop`、`resolve_crop`、`utils.named_video` 与 `cli` 的 9 个 `_xxx` 转发（含 `_backup`/`_backup_names`/`_backup_src`/`_load_tags`）都不再存在；`mask` 里不再出现 `parent.parent` 反推。 | 30 个旧函数 + 12 个 cli 转发在 jpsub/ 下 rg 0 命中；mask.py 无 parent.parent；全仓 .work 实参扫描无「WorkDir 当 Path」 |
| A3 | passed | brief.md | A3：行为不变——新增 `tests/verify_workdir.py` 覆盖判定表、布局表、条目名（含 `_sm<id>` 去尾与边界）、备份/还原、crop 解析；`tests/verify_pipeline.py`、`verify_port_tools.py`、`verify_webapp.py`、`verify_home_timeline.py`、`verify_upload_local.py` 全部通过。 | 旧实现 vs 新实现 44 个等价性键 0 漂移（布局 13 路径 × 7 种目录名、ass/stem 去尾、product、tags、read_crop 含损坏 JSON、resolve_crop、backup/backup_names/backup_src 含 -n 与缺备份抛错、save_orig/restore_from_orig、is_work 7 组、of 4 组、named/of_masks/output_root/default）；选片 11 组全 same，含上一轮 5 组 DRIFT（video() 首选已回到目录全名） |
| A4 | passed | brief.md | A4：真实目录冒烟（临时目录 + 现有夹具，进程内、不开浏览器）：`mask` 从视频定位到 `masks.json` 与备份目录，`edit` 读写 `segments.json`/`style.json`，`home` 把该目录列为一个条目。 | 真实目录冒烟（进程内未开浏览器）：POST /save → ok,n=3 并落盘+生成备份；/render、/conv(.bcc)、/translate（缓存回填完成）、/burn(file)、/style、GET / 全部正常 |
| A5 | passed | brief.md | A5：新增 `docs/workdir.md`（布局表、判定规则、备份与依赖方向）并在 `docs/index.md` 列出，`CHANGELOG.md` 记录本次重构。 | docs/workdir.md 存在且 docs/index.md 列出；CHANGELOG 记录 save_work 的 OCR 原始备份位置修复；spec 标注为本次唯一允许的用户可见行为变化 |
| A6 | passed | brief.md | A6：`python -m py_compile jpsub/*.py` 通过，`ruff check jpsub/` 相对改动前无新增告警。 | py_compile 0；6 个验收脚本全绿（workdir 121、pipeline 37、port_tools 35、webapp 71、home_timeline、upload_local）；ruff HEAD 52 → 工作区 48，无新增 |

## 检查

| 检查 | 命令 | 工作目录 | 状态 | 退出码 | 耗时 |
| --- | --- | --- | --- | ---: | ---: |
| 工作目录布局等价与迁移彻底性验收 | tests/verify_workdir.py | . | passed | 0 | 2197 ms |
| pipeline 接口与 golden 等价验收 | tests/verify_pipeline.py | . | passed | 0 | 877 ms |
| 既有移植工具验收 | tests/verify_port_tools.py | . | passed | 0 | 121 ms |
| 网页骨架与三工具 HTTP 等价验收 | tests/verify_webapp.py | . | passed | 0 | 11322 ms |
| 主页页面关闭与字幕时间轴验收 | tests/verify_home_timeline.py | . | passed | 0 | 7132 ms |

### Builder 报告的证据

以下为 Builder 报告，不等同于 Runtime 检查凭据或独立验收结果。

- tests/verify_workdir.py: passed — 通过 121 项，失败 0 项
- tests/verify_pipeline.py: passed — 通过 37 项，失败 0 项
- tests/verify_port_tools.py: passed — 通过 35 项，失败 0 项
- tests/verify_webapp.py: passed — 通过 71 项，失败 0 项
- tests/verify_home_timeline.py: passed — 退出码 0
- tests/verify_upload_local.py: passed — 退出码 0
- py_compile jpsub/*.py: passed — 全部模块通过
- ruff check jpsub/: passed — 52 → 48 条，均为改动前既有告警，无新增
- 命令行冒烟：render / status / edit 报错路径: passed — render 在 /tmp 工作目录产出 条目.ass；status 读到 3 段 3 译；edit 不存在目录时报「错误:工作目录不存在」
- edit 写路径 HTTP 冒烟（/save /translate /conv）: passed — 均在进程内、未开浏览器；/save 落盘、/translate 请求 work 为 Path、/conv .bcc→.ass 正常
- tests/verify_deman.py: not-run — 需要真实参考视频，未在本次范围
- 已知限制: verify_deman.py 未运行（需要真实参考视频）
- 已知限制: jpsub/ 仍有 48 条 ruff 告警，均为改动前既有（未在本次范围内清理）
- 已知限制: home 的条目 ass 判定仍用 name 而非 stem（改动前既有不一致，本次未引入也未修）

## 阻塞项

_无。_

## 风险与跳过的工作

- save_work 的 OCR 原始备份从「每次重跑都覆盖」变为「仅 fresh 或缺失时写」是本次唯一有意的用户可见行为变化，已在 spec/CHANGELOG 记录并被「二次 save_work 不覆盖」断言钉住
- 带 _sm<id> 的目录里同时存在原片与打码产物时选片结果仍是产物（改动前既有语义，本次刻意保持）
- home 列表的 ass 字段用 name 而 WorkDir.ass 用 stem（改动前既有不一致，本次未引入也未修）

## 之前的迭代

| 目标周期 | 迭代 | 尝试 | 结果 | 未解决项 | 摘要 | 完成时间 |
| ---: | ---: | ---: | --- | --- | --- | --- |
| 1 | 1 | 0 | recovery | — | Native confirmed acceptance criteria changed | 2026-10-31T03:52:57.304Z |
| 2 | 1 | 1 | fail | A3, A4 | 模块化本身干净:workdir.py 的布局/判定/备份与旧实现逐项等价,旧函数与转发层清理彻底,文档与 ruff/编译达标。但 edit.py 有 4 处把 WorkDir 当 Path 传入导致保存/续翻/转换/烧录全部失败,另有 video() 选片、mask --masks 产物目录、save_work 原始备份三处语义漂移,判 fail。 | 2026-10-31T03:59:59.395Z |
| 2 | 2 | 0 | recovery | — | Native Shape artifacts changed | 2026-10-31T04:00:41.070Z |
| 3 | 1 | 1 | fail | A3 | 上一轮 6 个问题中 5 个修好并经实测通过；但 video() 首选分支被改成去 id 的 stem，与旧实现不等价，5 组对抗漂移且可导致选中打码产物，判 fail。改回 self.name 即可通过。 | 2026-10-31T04:04:30.094Z |
| 3 | 2 | 1 | pass | — | 本轮修复到位：video() 首选分支回到 self.name，与旧 utils.find_video 逐字一致，11 组对抗用例全 same；删除死占位符 @@STEM@@ 后 edit 页渲染与 HEAD 逐字节相同（23510 字节 / sha 895ff824458e8937）；WorkDir 全部方法与旧实现逐项等价；edit 端点实测通过；判 pass。 | 2026-10-31T04:06:36.288Z |



## 结论

本轮修复到位：video() 首选分支回到 self.name，与旧 utils.find_video 逐字一致，11 组对抗用例全 same；删除死占位符 @@STEM@@ 后 edit 页渲染与 HEAD 逐字节相同（23510 字节 / sha 895ff824458e8937）；WorkDir 全部方法与旧实现逐项等价；edit 端点实测通过；判 pass。
