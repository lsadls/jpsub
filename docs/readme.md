# jpsub

niconico 日语视频 → 中文外挂 ASS 字幕（在线 OCR + AI 翻译 + 烧录/打码/批量）。

## 技术栈

- Python >= 3.14，setuptools 打包，入口 `jpsub = jpsub.cli:main`
- 标准库 `http.server`：主页 / 译文调整器 / 打码选取器
- Pillow：抽帧掩膜、关键帧判定、打码；pysubs2：ASS / 必剪 BCC 字幕读写
- `requests` + `aiohttp`：B 站投稿 `jpsub/bili.py`（自 [biliup](https://github.com/biliup/biliup) 裁剪，见 [archive/bili.md](../archive/bili.md)）
- 相似度合并用标准库 `difflib`（无第三方依赖）
- 可选 `jpsub[auto]`（numpy、tqdm）；外部工具 ffmpeg / yt-dlp（放 `bin/`）

## 结构

- jpsub/ 核心代码
- docs/ 文档（见根目录 AGENTS.md 的 Docs Index）
- tools/ 上游同步脚本
- prompts/ 翻译提示词(程序根目录,可直接编辑)
- tests/ 端到端验收脚本
- output/ 产物与工作目录

## 入口

- 启动：`jpsub`（无参数即打开主页）
- 测试：`.venv/bin/python tests/run_all.py`（全量整跑入口，逐脚本报耗时；单主题脚本在 tests/ 下）
