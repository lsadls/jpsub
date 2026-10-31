# 目标

把「工作目录」（`output/<条目>/`，内部文件在 `.jpsub/` 下）变成一个真正的 module：`jpsub.workdir.WorkDir`。今天关于工作目录的知识散在四个模块的 30 个函数里，「什么算工作目录」被实现了两遍，条目名与备份位置靠 `parent.parent` 与目录名反推。

动机（当前实现的事实）：

- **判定重复且口径不同**：`utils.work_of`（`jpsub/utils.py:50`）用 `.jpsub/` 或 `info.txt` 或 `segments.json` 判断「视频已在工作目录内」；`home._scan_output`（`jpsub/home.py:758`）用另一套（`.jpsub/` 或 `segments.json` 或 `info.txt`/`cover.jpg` 或目录内有视频）判断「这个目录是条目」。两套口径都要保留（一个问「视频的归属」，一个问「这目录算不算条目」），但知识分散在两处，改一处必漏另一处。
- **布局散落**：`.jpsub/` 下 11 个路径由 `handoff` 的 11 个 `xxx_path(work)` 各自拼（`hidden_dir`/`seg_path`/`orig_path`/`cache_path`/`comment_path`/`masks_path`/`ocr_cache_path`/`crop_path`/`style_path`/`backup_dir`/`item_stem`，`jpsub/handoff.py:86-134`）；工作目录根下的产物路径又在 `pipeline.ass_path`/`product_out`（`jpsub/pipeline.py:101-112`）；`mask.default_masks_path`（`jpsub/mask.py:1005`）再拼一次。
- **纯转发层**：`cli` 有 9 个函数只是转给 `utils`/`pipeline`（`_output_root`/`_default_work`/`_work_of`/`_video_arg`/`_ass_path`/`_find_ass`/`_find_video`/`_product_out`/`_read_crop`，`jpsub/cli.py:628-690`），仅在 `cli.py` 内部被调 29 次，等于把能力又包一层。
- **反推**：`mask._Picker.__init__` 用 `masks_path.parent.parent` 反推工作目录（`jpsub/mask.py:708`）；`handoff.item_stem` 用目录名去尾部 `_sm<id>` 反推条目名（`jpsub/handoff.py:130`）。布局或命名一改，这些反推静默失效。
- **引用面**：这些函数在仓库内共 76 处带模块前缀的调用点（`seg_path` 21、`cache_path` 9、`work_of` 4、`find_video` 4、`backup` 4、`hidden_dir` 4、`masks_path` 3、`backup_dir` 3、`item_stem` 3 …），跨 `cli`/`pipeline`/`edit`/`home`/`mask`/`batch`/`sensitive`/`subtitle`/`download`/`ass`/`upload` 11 个模块。

用户可见行为必须不变：目录布局、文件格式、备份命名、条目名（含去 `_sm<id>` 规则）、`--masks` 指定自定义路径时的落盘位置、CLI 参数与输出文案全部保持原样。

# 范围

## 目录结构

### 新建

- `jpsub/workdir.py`：`WorkDir` —— 工作目录的深接口。值对象持有 `root: Path`，对外提供
  - 构造/判定：`WorkDir(root)`、`WorkDir.at(path)`、`WorkDir.of(video)`（视频已在工作目录内则用它，否则 `output/<stem>`）、`WorkDir.default(video)`、`WorkDir.named(name)`、`WorkDir.output_root()`、`WorkDir.is_work(path)`、`WorkDir.of_masks(masks_path)`（按 masks.json 路径反推，供 `--masks` 用）；
  - 身份：`name`（条目名，保留去尾部 `_sm<id>` 的既有规则）、`exists()`、`ensure()`；
  - 布局（属性）：`hidden`、`segments`、`segments_orig`、`cache`、`comment`、`masks`、`ocr_cache`、`crop_file`、`style`、`backups`、`info`、`cover`、`ass`、`product(suffix)`；
  - 内容便利方法：`video()`、`tags()`、`read_segments()`、`write_segments(...)`、`save_orig(segs)`、`restore_from_orig()`、`backup(*files, name="")`、`backup_names(fname)`、`backup_src(name, fname)`、`read_crop()`、`resolve_crop(crop)`。
- `tests/verify_workdir.py`：本 change 的验收脚本（判定表、布局表、条目名、备份/还原、crop 解析、跨模块一致性）。
- `docs/comet/changes/workdir/specs/workdir/spec.md`：本 change 的完整目标规格。

### 修改

- `jpsub/handoff.py`：删去 11 个 `*_path(work)` 与 `item_stem`（布局知识迁入 `workdir`），保留段落/缓存内容的读写与翻译质量判定。
- `jpsub/utils.py`：删去 `output_root` / `default_work` / `work_of` / `work_of_name` / `find_video` / `backup` / `backup_names` / `backup_src`（迁入 `workdir`）。
- `jpsub/pipeline.py`：`ass_path` / `product_out` / `read_work_crop` / `resolve_crop` 迁入 `workdir`；四个阶段入口第一行把 `work: Path` 包成 `WorkDir`（**请求对象的 `work` 字段类型保持 `Path`**，`pipeline-interface` 的接口契约不动）。
- `jpsub/cli.py`：删去 9 个纯转发，调用点改为 `workdir.WorkDir...`。
- `jpsub/home.py`：`_scan_output` 的目录判定改用 `WorkDir.is_work`；`_work_of_name` / `_named_video` 改为 `WorkDir.named` 语义。
- `jpsub/mask.py`：`_Picker` 增加显式 `work: WorkDir` 参数，删掉 `masks_path.parent.parent` 反推；`default_masks_path` 改为 `WorkDir.of(video).masks`。
- `jpsub/edit.py`、`jpsub/batch.py`、`jpsub/sensitive.py`、`jpsub/subtitle.py`、`jpsub/download.py`、`jpsub/ass.py`、`jpsub/upload.py`：调用点迁移到 `WorkDir`。
- `tests/verify_webapp.py`：`_Picker` 构造处补 `work` 实参（断言口径不变）。
- `docs/index.md` 模块清单、`CHANGELOG.md`：记录本次内部重构（无用户可见变化）。

### 删除

- `utils` / `handoff` / `pipeline` / `cli` 中被 `WorkDir` 取代的 30 个函数。
- `mask._Picker` 的 `masks_path.parent.parent` 反推。

### 明确不建

- 不改目录布局（`.jpsub/` 下文件名、备份命名规则、`output/<条目>/` 结构）与任何文件格式。
- 不改 `pipeline` 四个请求对象的字段与类型（`work` 仍是 `Path`）。
- 不给 `WorkDir` 做继承/子类/注册表；就是一个值对象。
- 不动自动去人（候选 4）。

# 非目标

- 不改变任何子命令的参数、默认值、输出文案与退出码。
- 不改变条目名规则：目录名去尾部 `_sm<id>` 的行为必须逐字保持（含无 id、大小写、尾部多余分隔符等边界）。
- 不改变 `--masks` 指定自定义路径时的落盘位置与备份位置：`_Picker` 的 `work` 仍按旧规则由调用方给出（自定义 masks 路径时为其父目录的父目录，否则为视频所属工作目录），只是这段规则从 `_Picker` 内部搬到 `picker()` 入口。
- 不改 `webapp` 骨架、页面、端点。
- 不做目录迁移，不为旧布局（散视频）增加额外分支。

# 验收示例

- A1：`jpsub/workdir.py` 存在并公开 `WorkDir`；两种工作目录判定（`WorkDir.of` 问「视频的归属」、`WorkDir.is_work` 问「这目录算不算条目」）都只存在于 `workdir.py`，`utils` 与 `home` 里不再有各自的内联判定。
- A2：`utils` / `handoff` / `pipeline` / `cli` 中不再有工作目录相关的转发或重复实现：`output_root`、`default_work`、`work_of`、`work_of_name`、`find_video`、`backup`、`backup_names`、`backup_src`、`hidden_dir`、`seg_path`、`orig_path`、`cache_path`、`comment_path`、`masks_path`、`ocr_cache_path`、`crop_path`、`style_path`、`backup_dir`、`item_stem`、`save_orig`、`restore_from_orig`、`ass_path`、`product_out`、`read_work_crop`、`resolve_crop`、`utils.named_video` 与 `cli` 的 9 个 `_xxx` 转发（含 `_backup`/`_backup_names`/`_backup_src`/`_load_tags`）都不再存在；`mask` 里不再出现 `parent.parent` 反推。
- A3：行为不变——新增 `tests/verify_workdir.py` 覆盖判定表、布局表、条目名（含 `_sm<id>` 去尾与边界）、备份/还原、crop 解析；`tests/verify_pipeline.py`、`verify_port_tools.py`、`verify_webapp.py`、`verify_home_timeline.py`、`verify_upload_local.py` 全部通过。
- A4：真实目录冒烟（临时目录 + 现有夹具，进程内、不开浏览器）：`mask` 从视频定位到 `masks.json` 与备份目录，`edit` 读写 `segments.json`/`style.json`，`home` 把该目录列为一个条目。
- A5：新增 `docs/workdir.md`（布局表、判定规则、备份与依赖方向）并在 `docs/index.md` 列出，`CHANGELOG.md` 记录本次重构。
- A6：`python -m py_compile jpsub/*.py` 通过，`ruff check jpsub/` 相对改动前无新增告警。

# 约束与不变量

- 依赖方向：`workdir` 只依赖标准库与 `jpsub.handoff` 的段落类型/读写，**不得** import `jpsub.cli` / `jpsub.home` / `jpsub.mask` / `jpsub.edit` / `jpsub.webapp` / `jpsub.pipeline`。
- 布局事实只有一处：`.jpsub/` 下的文件名与 `output/` 结构只在 `workdir.py` 里出现（页面 HTML 与说明性文档文字不算）。
- 条目名规则先钉测试再迁移，不得「顺手改成更合理的规则」。
- 现有验收脚本不得为配合重构而修改断言口径（只允许补构造实参）。

# 验证方式

- 布局等价：迁移前先用当前实现生成一份「目录 → 布局」快照（判定结果、11 个内部路径、条目名、备份名、crop 解析结果），迁移后逐字节比对。
- 源码检查：A1/A2 用可重复的文本检索判断，不靠人工目视。
- 回归：六个验收脚本 + `py_compile` + `ruff`。
