> **本页为历史细节归档。** 规范文档见 [概览](../docs/readme.md)：概念在 Learn、任务在 Guides、导出在 Reference，入口见仓库根 AGENTS.md 的 Docs Index。

# 工作目录（workdir）

`output/<条目>/` 是 jpsub 的产物单位。关于「什么算工作目录」「哪个文件放哪里」的知识
只在 `jpsub/workdir.py` 的 `WorkDir` 里出现，其它模块通过它取值，不再各自拼路径。

## 布局

| 属性 | 路径 | 说明 |
| --- | --- | --- |
| `root` | `output/<条目>/` | 工作目录本身 |
| `hidden` | `<root>/.jpsub/` | 内部文件目录 |
| `segments` | `<root>/.jpsub/segments.json` | 原文 + 译文（权威数据）；元信息 `comment` / `long` |
| `segments_orig` | `<root>/.jpsub/segments.orig.json` | OCR 原始备份（「还原改动」数据源；长句模式下自动敏感词打码也用它取整屏时间，见 [mask.md](mask.md)） |
| `cache` | `<root>/.jpsub/cache.json` | 翻译缓存 |
| `comment` | `<root>/.jpsub/comment.txt` | 视频描述（`download --comment`） |
| `masks` | `<root>/.jpsub/masks.json` | 手工打码清单 |
| `ocr_cache` | `<root>/.jpsub/ocr-cache.json` | 帧 OCR 缓存 |
| `crop_file` | `<root>/.jpsub/crop.json` | 字幕区参数 |
| `style` | `<root>/.jpsub/style.json` | 字幕样式（渲染与烧录共用） |
| `backups` | `<root>/.jpsub/backup/` | 覆盖前备份（`<时间戳|自定义名>.tar.gz`，同名追加 `-n`） |
| `info` / `cover` | `<root>/info.txt`、`<root>/cover.jpg` | 元信息与封面 |
| `ass` | `<root>/<条目名去视频 id>.ass` | 字幕 |
| `product(video, suffix)` | `<root>/<视频名><suffix>` | 打码/烧录产物 |
| `video()` | `<root>/<原视频>` | 目录里的原视频；`.masked`/`.burned`/`.cut` 产物一律跳过（预览/打码/烧录都拿原视频） |

## 判定

- `WorkDir.of(video)`：视频所在目录含 `.jpsub/`、`info.txt` 或 `segments.json` 时就用它，
  否则 `output/<视频名>`。
- `WorkDir.is_work(path)`：目录是否算一个条目（主页列表用）。比上面更宽：另外认
  `cover.jpg` 与「目录里直接放着视频」的旧布局。
- `WorkDir.of_masks(masks_path)`：按 `masks.json` 路径反推（默认在 `<work>/.jpsub/` 下，
  自定义 `--masks` 时备份跟着自定义路径走）。
- `WorkDir.named(name)`：`output/<name>`。

## 命名

- `name`：目录名。
- `stem`：去掉尾部视频 id（`_sm29889006` 这类 `_[a-z]{2}\d+$`）的条目名，ASS 与产物用它。

## 备份

`backup(*files, name="")` 把存在的文件打成 `backups/<名>.tar.gz`；`backup_names(fname)`
按 mtime 新→旧列出含该文件的备份；`backup_src(name, fname)` 取回可读路径（tar.gz 解到临时文件）。

## 依赖方向

`workdir` 只依赖标准库与 `handoff`（段落读写）、`utils`（视频扩展名）、`settings`（crop 预设）；
不得 import `cli` / `pipeline` / `home` / `mask` / `edit` / `webapp`。
