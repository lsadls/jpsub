# AGENTS.md — jpsub 工作须知

niconico 日语视频 → 中文字幕工具（在线 OCR + AI 翻译 + ASS/必剪 BCC + 打码/烧录/批量/B 站投稿）。Python ≥ 3.14，入口 `jpsub = jpsub.cli:main`。

## 架构地图

**入口**：无参数运行即打开主页；`home` / `edit` / `mask` 三套本地网页共用 `jpsub/webapp.py` 骨架，`GET /api/boot` 取初始数据、SSE `/events?ch=` 推状态。

**主数据流**：`download` → `frames` 抽帧 → `ocr` → `.jpsub/segments.json`（原文+译文，权威数据）→ `ai` 翻译 → `ass` / `subtitle` 渲染 → `mask` / `burn` 产物 → `upload` 投稿。长句拆句在 `handoff`，工作目录判定在 `workdir`，字幕数据读写在 `handoff` / `segment`。

**依赖方向**：
- `pipeline` 不依赖 `argparse` / `cli`（用请求对象 `ExtractRequest` / `TranslateRequest` / `RenderRequest`）
- `home` / `mask` / `edit` → `webapp` → `utils`；`webapp` 不 import 任何具体工具
- `workdir` 只依赖标准库与 `handoff` / `utils` / `settings`
- `deman` 只依赖 `masks` / `frames` / `workdir`；import 不加载 numpy，不拉起网页骨架

**外部边界**：`.env` 唯一配置源；`prompts/` / `glossary.txt` / `sensitive.txt` / `jpsub/web/` 是程序根资源，缺失报错、不回退内置副本；ffmpeg / ffprobe / yt-dlp 在 `bin/` 或 PATH。

## 场景 → 落点

| 想改什么 | 落点 |
| --- | --- |
| 字幕样式 | `.jpsub/style.json`（单条目）/ `.env` 的 ASS 项（全局默认）。（[docs/learn/13-渲染与样式.md](docs/learn/13-渲染与样式.md#render)） |
| 翻译提示词 | `prompts/bb.txt`、`prompts/voiceroid.txt` / `PROMPT_FILE` / `--prompt`。（[docs/reference/环境配置.md](docs/reference/环境配置.md#PROMPT_FILE)） |
| 网页页面 | `jpsub/web/*.html` / `*.css` / `*.js`，改后刷新即生效；JS 请求路径必须同步服务端路由表。（[docs/learn/20-网页协议.md](docs/learn/20-网页协议.md#web-protocol)） |
| Web 协议 | `jpsub/webapp.py` 路由表 + `jpsub/web/*.js` + [docs/web-protocol.md](docs/web-protocol.md) |
| API 配置 | `.env` 3 组 + `AI_PROFILE`；模板 `.env.example`。（[docs/learn/02-配置与优先级.md](docs/learn/02-配置与优先级.md#config)） |
| 配置键 | `jpsub/settings.py` + `.env.example` + [docs/reference/环境配置.md](docs/reference/环境配置.md) |
| 敏感词 | `sensitive.txt`（工作目录优先）。（[docs/learn/16-打码.md](docs/learn/16-打码.md#mask)） |
| 工作目录布局 | `jpsub/workdir.py` 的 `WorkDir`。（[docs/reference/工作目录.md](docs/reference/工作目录.md#WorkDir)） |
| 投稿实现 | `jpsub/bili.py` + `tools/sync_biliup.py` + [docs/bili-maintenance.md](docs/bili-maintenance.md)（三处版本/sha 同步） |

## 硬约束（违反会出错；原因与边界见各条主链接）

落点
- **R1 工作目录路径只从 `WorkDir` 取**：`output/<条目>/` 是产物单位，内部文件在 `.jpsub/`；其它模块不各自拼路径。（[docs/learn/01-工作目录与权威数据.md](docs/learn/01-工作目录与权威数据.md#workdir)）
- **R2 覆盖前留备份、还原认原始备份**：OCR 覆盖与翻译写回前备份到 `.jpsub/backup/`；「还原改动」只从 `segments.orig.json` 恢复；`.masked`/`.burned`/`.cut` 不是原视频。（[docs/learn/12-备份与还原.md](docs/learn/12-备份与还原.md#backup)）
- **R3 `.env` 是配置与登录唯一真源**：3 组 API、`PROXY`、`BILI_COOKIE` 都在这里，写回只动目标键；`data/cookies.json` 是派生文件且含登录态，禁提交。（[docs/learn/02-配置与优先级.md](docs/learn/02-配置与优先级.md#config)）

资源与工具
- **R4 资源缺失直接报错，不静默回退**：提示词、`sensitive.txt`、`jpsub/web/` 无内置副本；打包部署需自带这些资源，`package-data` 不能漏。（[docs/learn/04-程序根资源.md](docs/learn/04-程序根资源.md#resources)）
- **R5 先备好网络与外部工具**：下载/百度 OCR/翻译需全局代理或 `.env` 的 `PROXY`；Python ≥ 3.14，`ffmpeg`/`ffprobe`/最新 `yt-dlp` 在 `bin/` 或 PATH。（[docs/learn/03-运行环境与代理.md](docs/learn/03-运行环境与代理.md#runtime)）
- **R6 改抽帧参数必须作废旧 OCR 缓存**：缓存键是抽帧序号，不含裁剪信息；改 `--crop`/`--fps`/`--start`/`--end` 后必须重识别。（[docs/learn/05-抽帧与裁剪.md](docs/learn/05-抽帧与裁剪.md#extract)）

翻译与打码
- **R7 长文是三态**：`--long` / `--no-long` / 不写（按 `TAG_LONG`）；关长文用 `segments.orig.json` 的 OCR 原始分段替换（先备份），续翻只补未译与 `[[原句]]`。（[docs/learn/11-长句三态.md](docs/learn/11-长句三态.md#long-sentences)）
- **R8 术语表按序覆盖、info 只改两段**：程序根 → 工作目录 → `GLOSSARY_FILE` → `--glossary`（后者覆盖前者）；`info.txt` 只替换原简介与标签行。（[docs/learn/09-术语表.md](docs/learn/09-术语表.md#glossary)）
- **R9 打码宁多盖一帧，不猜测纠偏**：命中区外扩不少于一抽帧间隔，长文取原始整屏段；命中行须与 OCR 原文一致，定位只用 Pillow。（[docs/learn/16-打码.md](docs/learn/16-打码.md#mask)）
- **R10 覆盖/花钱/删除先确认**：生成字幕、烧录、重新 OCR 翻译先确认；删除工作目录/视频不可恢复；页内 OCR/翻译串行。（[docs/learn/23-危险操作与调试.md](docs/learn/23-危险操作与调试.md#safety)）

协议与上游
- **R11 Web 协议：动作在路径、数据在 JSON body**：写只走 POST（例外：`GET /events?ch=`、`POST /upload-video?name=`），错误统一 `{"ok": false, "err": "<中文短原因>"}`；`name`/`path`/`url` 不折叠内部空白，跨站 403。（[docs/learn/20-网页协议.md](docs/learn/20-网页协议.md#web-protocol)）
- **R12 bili vendored 以 PyPI 为准**：`jpsub/bili.py` 基线 1.2.9 wheel，GitHub tag 已重写不可用；只移植保留方法，fixture 禁改。（[docs/learn/19-投稿上游同步.md](docs/learn/19-投稿上游同步.md#bili)）
- **R13 文案与自有文档保持中文**：UI、错误短原因、`docs/`、`CHANGELOG.md`、代码注释用中文；页面不接英文异常原文。（[docs/learn/22-中文文案.md](docs/learn/22-中文文案.md#wording)）

## 验收命令
- **一律用 `.venv/bin/python` 跑，不用系统 `python`**：核心依赖（Pillow / pysubs2 / requests / aiohttp）装在仓库 `.venv`（Python 3.14+），系统 `python` 没有 `pysubs2`，import `jpsub.ass` 就 ImportError。`numpy` 是可选依赖（`jpsub[auto]`，只自动去人需要），没装时 `verify_deman_split.py` 会失败，不算回归（[docs/learn/03-运行环境与代理.md](docs/learn/03-运行环境与代理.md#runtime)）。
- 汇总入口：`.venv/bin/python tests/verify_pipeline.py`（A1–A6、A8–A18 加 A7 套件：全包 `py_compile` + 5 个验收脚本；其余 `verify_*.py` 按主题单独跑）
- 按主题：`.venv/bin/python tests/verify_workdir.py`、`verify_webapi.py`、`verify_sensitive_words.py`、`verify_upload_local.py` 等（`tests/` 下为端到端验收脚本）
- 投稿改动必跑：`verify_bili_vendor`、`verify_bili_parity`、`verify_upload_local`、`smoke_upload_cli`（[docs/bili-maintenance.md](docs/bili-maintenance.md)）
- 提交前闸门：`git config core.hooksPath .githooks` 已启用（仓库本地配置），逻辑在 `tools/precommit.py`——先对暂存 Python 文件跑 `ruff format` + `ruff check --fix`（修不掉的拦住，已修内容自动 `git add`），再按改动文件映射只跑相关 `tests/verify_*.py`（映射表 `MODULE_TESTS`；未映射的 `jpsub/*.py` 回退 `verify_pipeline.py`）。`jpsub/bili.py` 因 vendored 语义排除在 lint 外（R12），`tests/smoke_upload_cli.py` 不进门禁（有 cookie 会真上传）。跳过：`git commit --no-verify` 或 `JPSUB_SKIP_TESTS=1`。
- **每轮改动做完就 `git commit`**：ruff 与相关验收由钩子自动跑，不手写一遍再提交，也不加 `--no-verify` / `JPSUB_SKIP_TESTS=1` 绕过。钩子报错说明 ruff 或验收没过：修完重新 `git add` 再 commit，直到钩子 `[pre-commit] ok`。

## Docs Index
- CHANGELOG.md — 查某次改动为何这样改：按日期分节的变更记录
- docs/agents/ — 跑工程技能前查约定：issue tracker 路径、triage 标签、领域文档读法
- docs/bili-maintenance.md — 对齐 bili 上游版本：vendored 移植与 sha 同步
- docs/docs-checks.md — 改文档后跑检查：五项 CI 检查与 URL 清单
- docs/GLOSSARY.md — 拿不准术语拼写：全站术语表
- docs/learn/ — 查某个判据为什么这样定：24 篇概念页，每页四段（问题／概念／它如何工作／它解锁）+ 稳定锚点
  - 00 问题与目标 · 01 工作目录 · 02 配置优先级 · 03 运行环境与代理 · 04 程序根资源 · 05 抽帧与裁剪 · 06 识别链路 · 07 视觉整读 · 08 额度与降级 · 09 术语表 · 10 翻译与缓存 · 11 长句三态 · 12 备份与还原 · 13 渲染与样式 · 14 译文编辑 · 15 外链字幕 · 16 打码 · 17 烧录 · 18 投稿 · 19 投稿上游同步 · 20 网页协议 · 21 批量脚本 · 22 中文文案 · 23 危险操作与调试
- docs/guides/ — 照着做一件事：下载并翻译 · 本地视频出字幕 · 只出原文 · 导入整理字幕 · 改译文重渲染 · AI 校对 · 修复坏句 · 续翻 · 视觉整读 · 打码 · 烧录 · 投稿 · 批量 · 查用量 · 配置接口 · 源码准备 · 排查常见问题 · debug 复盘
- docs/reference/ — 查某个导出做什么：子命令（流水线 / 打码 / 术语与字幕整理 / 投稿与用量 / 译文与编辑 / 约定与入口）、共享参数、工作目录、`.env` 键
- docs/quick-start/ — 第一次跑某个 mode：网页 / 命令行两段可运行代码
  - cli.md — 命令行一条命令出字幕
  - web.md — 网页从安装到字幕
- docs/web-protocol.md — 改网页路由或前端请求：前后端协议
- archive/ — 旧文档正文，仅作历史；事实以 learn / reference 为准，`docs/` 根的 1 行桩只是跳转页

## 其余
红线外的场景按上面的 Docs Index 路由；红线优先于索引。

改本文件：红线 ID 稳定禁重排；改判据须同步对应 `docs/` 页与 `CHANGELOG.md`（否则会在两处各说一套）。

## Agent skills

### Issue tracker

Issues 用本地 markdown tracker，放在 `.scratch/<feature>/`（`.gitignore` 内，不进版本库）。详见 [docs/agents/issue-tracker.md](docs/agents/issue-tracker.md)。

### Triage labels

五个 triage 角色用默认标签字符串：`needs-triage`、`needs-info`、`ready-for-agent`、`ready-for-human`、`wontfix`。详见 [docs/agents/triage-labels.md](docs/agents/triage-labels.md)。

### Domain docs

单上下文布局：术语表 `docs/GLOSSARY.md`，决策 `docs/adr/`（尚未建立）。详见 [docs/agents/domain.md](docs/agents/domain.md)。
