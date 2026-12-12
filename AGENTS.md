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
| 字幕样式 | `.jpsub/style.json`（单条目）/ `.env` 的 ASS 项（全局默认） |
| 翻译提示词 | `prompts/bb.txt`、`prompts/voiceroid.txt` / `PROMPT_FILE` / `--prompt` |
| 网页页面 | `jpsub/web/*.html|css|js`，改后刷新即生效；JS 请求路径必须同步服务端路由表 |
| Web 协议 | `jpsub/webapp.py` 路由表 + `jpsub/web/*.js` + `docs/webapp.md` |
| API 配置 | `.env` 3 组 + `AI_PROFILE`；模板 `.env.example` |
| 配置键 | `jpsub/settings.py` + `.env.example` + `docs/settings.md` |
| 敏感词 | `sensitive.txt`（工作目录优先） |
| 工作目录布局 | `jpsub/workdir.py` 的 `WorkDir` |
| 投稿实现 | `jpsub/bili.py` + `tools/sync_biliup.py` + `docs/bili.md`（三处版本/sha 同步） |

## 硬约束（违反会出错；原因与边界见各条主链接）

落点
- **R1 工作目录路径只从 `WorkDir` 取**：`output/<条目>/` 是产物单位，内部文件在 `.jpsub/`；其它模块不各自拼路径。（[docs/workdir.md](docs/workdir.md)）
- **R2 覆盖前留备份、还原认原始备份**：OCR 覆盖与翻译写回前备份到 `.jpsub/backup/`；「还原改动」只从 `segments.orig.json` 恢复；`.masked`/`.burned`/`.cut` 不是原视频。（[docs/cli.md](docs/cli.md) §6）
- **R3 `.env` 是配置与登录唯一真源**：3 组 API、`PROXY`、`BILI_COOKIE` 都在这里，写回只动目标键；`data/cookies.json` 是派生文件且含登录态，禁提交。（[docs/settings.md](docs/settings.md)）

资源与工具
- **R4 资源缺失直接报错，不静默回退**：提示词、`sensitive.txt`、`jpsub/web/` 无内置副本；打包部署需自带这些资源，`package-data` 不能漏。（[docs/cli.md](docs/cli.md) §15）
- **R5 先备好网络与外部工具**：下载/百度 OCR/翻译需全局代理或 `.env` 的 `PROXY`；Python ≥ 3.14，`ffmpeg`/`ffprobe`/最新 `yt-dlp` 在 `bin/` 或 PATH。（[docs/install.md](docs/install.md)）
- **R6 改抽帧参数必须作废旧 OCR 缓存**：缓存键是抽帧序号，不含裁剪信息；改 `--crop`/`--fps`/`--start`/`--end` 后必须重识别。（[docs/cli.md](docs/cli.md) §7）

翻译与打码
- **R7 长文是三态**：`--long` / `--no-long` / 不写（按 `TAG_LONG`）；关长文用 `segments.orig.json` 的 OCR 原始分段替换（先备份），续翻只补未译与 `[[原句]]`。（[docs/cli.md](docs/cli.md) §12）
- **R8 术语表按序覆盖、info 只改两段**：程序根 → 工作目录 → `GLOSSARY_FILE` → `--glossary`（后者覆盖前者）；`info.txt` 只替换原简介与标签行。（[docs/cli.md](docs/cli.md) §13）
- **R9 打码宁多盖一帧，不猜测纠偏**：命中区外扩不少于一抽帧间隔，长文取原始整屏段；命中行须与 OCR 原文一致，定位只用 Pillow。（[docs/mask.md](docs/mask.md)）
- **R10 覆盖/花钱/删除先确认**：生成字幕、烧录、重新 OCR 翻译先确认；删除工作目录/视频不可恢复；页内 OCR/翻译串行。（[docs/home.md](docs/home.md)）

协议与上游
- **R11 Web 协议：动作在路径、数据在 JSON body**：写只走 POST（例外：`GET /events?ch=`、`POST /upload-video?name=`），错误统一 `{"ok": false, "err": "<中文短原因>"}`；`name`/`path`/`url` 不折叠内部空白，跨站 403。（[docs/webapp.md](docs/webapp.md)）
- **R12 bili vendored 以 PyPI 为准**：`jpsub/bili.py` 基线 1.2.9 wheel，GitHub tag 已重写不可用；只移植保留方法，fixture 禁改。（[docs/bili.md](docs/bili.md)）
- **R13 文案与自有文档保持中文**：UI、错误短原因、`docs/`、`CHANGELOG.md`、代码注释用中文；页面不接英文异常原文。（[docs/webapp.md](docs/webapp.md)）

## 验收命令
- **一律用 `.venv/bin/python` 跑，不用系统 `python`**：核心依赖（Pillow / pysubs2 / requests / aiohttp）装在仓库 `.venv`（Python 3.14+），系统 `python` 没有 `pysubs2`，import `jpsub.ass` 就 ImportError。`numpy` 是可选依赖（`jpsub[auto]`，只自动去人需要），没装时 `verify_deman_split.py` 会失败，不算回归（[docs/install.md](docs/install.md) §3）。
- 汇总入口：`.venv/bin/python tests/verify_pipeline.py`（A1–A6、A8–A18 加 A7 套件：全包 `py_compile` + 5 个验收脚本；其余 `verify_*.py` 按主题单独跑）
- 按主题：`.venv/bin/python tests/verify_workdir.py`、`verify_webapi.py`、`verify_sensitive_words.py`、`verify_upload_local.py` 等（`tests/` 下为端到端验收脚本）
- 投稿改动必跑：`verify_bili_vendor`、`verify_bili_parity`、`verify_upload_local`、`smoke_upload_cli`（[docs/bili.md](docs/bili.md)）

## Docs Index
- CHANGELOG.md — 查某次改动为何这样改：按日期分节的变更记录
- docs/
  - batch.md — 批量跑多个视频：-s 脚本与流水线
  - bili.md — 改投稿实现或对齐上游：jpsub/bili.py 与 biliup 移植
  - cli.md — 查子命令参数与硬约束出处：命令行参考
  - deman.md — 自动去人：检测与拆轨
  - edit.md — 改译文调整器：浏览器可视化编辑
  - faq.md — 遇到怪现象先翻这里：常见问题
  - home.md — 用主页跑任务或改按钮：主页说明
  - install.md — 新机器跑起来：源码安装准备
  - mask.md — 打码与静音：选区、命中与覆盖规则
  - perf.md — 翻译太慢或太贵：token 与耗时调优
  - settings.md — 改 .env：配置键详解
  - update.md — 更新程序与上游工具：更新方式
  - upload.md — 投稿失败或定时/标题不对：稿件组装与登录
  - vision.md — 走视觉整读：关键帧逐帧出原文与译文
  - webapp.md — 改网页路由或前端请求：前后端协议
  - workdir.md — 找产物路径或改目录布局：工作目录

## 其余
红线外的场景按上面的 Docs Index 路由；红线优先于索引。

改本文件：红线 ID 稳定禁重排；改判据须同步对应 `docs/` 页与 `CHANGELOG.md`（否则会在两处各说一套）。
