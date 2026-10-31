# 工作目录（workdir）：一个值对象承载布局、判定与备份

## Overview

`jpsub` 的「工作目录」是 `output/<条目>/`：视频、ASS、`info.txt`、`cover.jpg` 在目录内，段落、缓存、打码、样式、备份在 `.jpsub/` 下。今天这套知识散在 `utils`、`handoff`、`pipeline`、`mask`、`home` 五个模块的 30 个函数里，且「什么算工作目录」被实现两遍、条目名与备份位置靠反推。

本 capability 提供 `jpsub.workdir.WorkDir`：一个值对象，持有 `root: Path`，对外是「布局 + 身份 + 备份 + 视频定位」的单一接口。所有既有路径函数迁移为它的属性/方法后删除。

本 capability 不改变任何用户可见行为：目录布局、文件格式、备份命名、条目名规则、`--masks` 的落盘位置、命令行参数与输出文案全部保持原样。

## Requirement: 值对象与判定

`WorkDir` 是工作目录的唯一表示。

- `WorkDir(root)` / `WorkDir.at(path)`：以给定目录为工作目录（不做存在性检查，`exists()` 才查）。
- `WorkDir.output_root()`：产物根目录（`output/`，与运行时 cwd 无关，规则同现状）。
- `WorkDir.default(video)`：`output/<video.stem>`。
- `WorkDir.of(video)`：视频所在目录已是工作目录则用它，否则 `WorkDir.default(video)`。
- `WorkDir.is_work(path)`：目录是否算一个条目（主页列表用）：含 `.jpsub/` 目录，或含 `segments.json`，或含 `info.txt`，或含 `cover.jpg`，或含至少一个视频文件。
- 两种判定（`of` 问「视频归属」、`is_work` 问「算不算条目」）的口径各自保持现状，但实现都只存在于 `workdir.py`；`utils.work_of` 与 `home._scan_output` 的内联判定都改为调用它。
- `WorkDir.of_masks(masks_path)`：按 `masks.json` 路径反推工作目录（默认在 `<work>/.jpsub/` 下），供 `--masks` 保留「备份跟着自定义路径」的现状。
- `WorkDir.named(name)`：`output/<name>`（主页按列表名取工作目录）。

### Scenario: 判定只有一处

- WHEN 检索 `jpsub/utils.py` 与 `jpsub/home.py`
- THEN 两处都不再内联判断 `.jpsub/`、`segments.json`、`info.txt`
- AND 都改为调用 `workdir.WorkDir.is_work` / `WorkDir.of`
Acceptance: A1

## Requirement: 行为不变的边界

- `pipeline.save_work` 的 `orig_file` 改动前指向 `<work>/segments.orig.json`（从未被写），而 `handoff.save_orig` 写 `.jpsub/segments.orig.json`，导致每次重跑抽取都覆盖「还原改动」的原始备份。收敛后统一按 `.jpsub/segments.orig.json` 判断，只在 `fresh` 或备份缺失时写。这是本次唯一允许的用户可见行为变化，必须由测试钉住并在 CHANGELOG 记录。

## Requirement: 布局

布局事实只在 `workdir.py` 出现。属性返回 `Path`，不创建、不检查存在性（`ensure()` 才建目录）。

- `hidden` = `<root>/.jpsub`
- `segments` = `hidden/segments.json`，`segments_orig` = `hidden/segments.orig.json`
- `cache` = `hidden/cache.json`，`comment` = `hidden/comment.txt`
- `masks` = `hidden/masks.json`，`ocr_cache` = `hidden/ocr-cache.json`
- `crop_file` = `hidden/crop.json`，`style` = `hidden/style.json`
- `backups` = `hidden/backup`
- `info` = `<root>/info.txt`，`cover` = `<root>/cover.jpg`
- `ass` = `<root>/<stem>.ass`，`product(video, suffix)` = `<root>/<视频名><suffix>`（打码/烧录产物）
- `video()`：目录内视频（优先与条目名同名，否则第一个视频文件）。

### Scenario: 布局逐字节不变

- WHEN 对同一批目录分别用改动前实现与 `WorkDir` 计算上述路径
- THEN 11 个内部路径、`ass`、`product(suffix)`、`info`、`cover` 全部逐字节相同
Acceptance: A3

## Requirement: 身份与备份

- `name`：条目名（目录名）；`stem`：去掉尾部 `_sm<id>`（`_[a-z]{2}\d+$`）的条目名，ASS 与产物用它。边界情形由测试钉住。
- `backup(*files, name="")`：把文件复制进 `backups/`，命名规则同现状；`backup_names(fname)`：列出某文件的历史备份；`backup_src(name, fname)`：按备份名定位备份文件。
- `tags()`：读 `info.txt` 的「标签:」行。
- `read_crop()` / `resolve_crop(crop)`：读/解析 `crop.json`（含标签预设回退，规则同现状）。
- `read_segments()` / `write_segments(...)` / `save_orig(segs)` / `restore_from_orig()`：委托 `jpsub.handoff` 的段落读写，路径由 `WorkDir` 提供。

### Scenario: 备份与还原路径不变

- WHEN 在临时工作目录里写入 `segments.json`，调用两次 `backup()` 并列出 `backup_names`
- THEN 备份文件名、顺序与内容与改动前实现一致
Acceptance: A3

## Requirement: 调用方迁移

`utils` / `handoff` / `pipeline` / `cli` 中被取代的 30 个函数全部删除，调用方改用 `WorkDir`。

- `pipeline` 四个阶段入口把请求对象的 `work: Path` 包成 `WorkDir`（请求对象字段类型不变）。
- `mask._Picker` 增加显式 `work: WorkDir` 参数，不再用 `masks_path.parent.parent` 反推；`picker()` 里按旧规则算出 `work` 后传入（自定义 `--masks` 时为其父目录的父目录，否则为 `WorkDir.of(video)`）。
- `cli` 的 9 个纯转发删除。

### Scenario: 转发层消失

- WHEN 检索 `jpsub/utils.py`、`jpsub/handoff.py`、`jpsub/pipeline.py`、`jpsub/cli.py`
- THEN 不再定义 `output_root`、`default_work`、`work_of`、`work_of_name`、`find_video`、`named_video`、`load_tags`、`backup`、`backup_names`、`backup_src`、`hidden_dir`、`seg_path`、`orig_path`、`cache_path`、`comment_path`、`masks_path`、`ocr_cache_path`、`crop_path`、`style_path`、`backup_dir`、`item_stem`、`save_orig`、`restore_from_orig`、`ass_path`、`product_out`、`read_work_crop`、`resolve_crop` 与 9 个 `cli._xxx` 转发（含 `_backup`/`_backup_names`/`_backup_src`/`_load_tags`）
- AND `jpsub/mask.py` 中不再出现 `parent.parent`
Acceptance: A2

## Requirement: 依赖方向

`workdir` 只依赖标准库与 `jpsub.handoff`（段落类型/读写），不 import `cli` / `home` / `mask` / `edit` / `webapp` / `pipeline`。

### Scenario: 导入不引入上层模块

- WHEN 在干净进程里 `import jpsub.workdir`
- THEN `sys.modules` 中不出现 `jpsub.cli`、`jpsub.home`、`jpsub.mask`、`jpsub.edit`、`jpsub.webapp`、`jpsub.pipeline`
Acceptance: A1

## Requirement: 行为等价

三个网页工具与流水线在真实目录上的行为不变。

- `mask`：从视频定位 `masks.json` 与备份目录，备份落在 `<work>/.jpsub/backup`。
- `edit`：读写 `segments.json`、`style.json`，备份与还原路径不变。
- `home`：把工作目录列为条目，名称与视频/产物字段不变。

### Scenario: 临时目录上的真实冒烟

- WHEN 用现有夹具构造一个工作目录，分别在进程内启动三个工具并请求关键端点
- THEN 定位到的文件路径与改动前一致
Acceptance: A4

## Requirement: 回归与文档

既有验收脚本与本 change 新增脚本全部通过，模块可编译，`ruff` 无新增告警，文档记录新模块。

### Scenario: 全量回归

- WHEN 依次运行 `tests/verify_workdir.py`、`verify_pipeline.py`、`verify_port_tools.py`、`verify_webapp.py`、`verify_home_timeline.py`、`verify_upload_local.py` 与 `python -m py_compile jpsub/*.py`
- THEN 全部退出码为 0
- AND `docs/workdir.md` 存在且被 `docs/index.md` 列出
Acceptance: A6
