# AGENTS.md — jpsub 工作须知

niconico 日语视频 → 中文字幕工具（在线 OCR + AI 翻译 + ASS/必剪 BCC + 打码/烧录/批量/B 站投稿）。Python ≥ 3.14，入口 `jpsub = jpsub.cli:main`。

## 模块

- jpsub/
  - bili.py — B 站投稿接口(自 biliup 裁剪的 vendored 子集)。
  - cli.py — 命令行入口与子命令。
  - deman.py — 自动去人检测。
  - handoff.py — screens.json 中心数据层:屏与子项读写、归并。
  - masks.py — masks.json 数据层:条目类型、读写与默认位置。
  - pipeline.py — 流水线阶段:extract/translate/render/run。
  - sensitive.py — 画面敏感文字自动打码。
  - settings.py — 全局设置(默认值 + .env)。
  - vision.py — 视觉整读工作流。
  - webapp.py — 本地网页工具的骨架:路由表与服务。
  - workdir.py — 工作目录:`output/<条目>/` 的判定、布局、命名与备份。
- tools/
  - precommit.py — 提交前闸门：ruff 定点修复 + 相关验收脚本。
  - sync_biliup.py — 拉取上游 biliup 与 vendored `jpsub/bili.py` 比对。

## 硬约束
红线 ID 稳定禁重排；改判据同步 `docs/` 与 `CHANGELOG.md`；其余按 Docs Index 路由。
- 路径只从 `WorkDir` 取，模块不各自拼 `output/`、`<条目>/`、`.jpsub/`。（[workdir](docs/learn/01-工作目录与权威数据.md#workdir)）
- 覆盖或写回前先备份；还原基线靠屏 `text` 重建，没有独立原始备份文件。（[backup](docs/learn/12-备份与还原.md#backup)）
- `.env` 唯一配置/登录源，只改目标键；`data/cookies.json` 禁提交。（[config](docs/learn/02-配置与优先级.md#config)）
- 程序根资源缺失报错，不回退内置副本。（[resources](docs/learn/04-程序根资源.md#resources)）
- 改抽帧参数后旧 OCR 缓存作废。（[extract](docs/learn/05-抽帧与裁剪.md#extract)）
- 长文三态由 `--long`/`--no-long`/`TAG_LONG` 决定，不硬编码；拆没拆句看屏结构（`handoff.is_split`），不存开关键。（[long-sentences](docs/learn/11-长句三态.md#long-sentences)）
- 术语表与 `info.txt` 只按既定覆盖序改。（[glossary](docs/learn/09-术语表.md#glossary)）
- 打码宁多盖一帧，不猜测纠偏。（[mask](docs/learn/16-打码.md#mask)）
- 生成字幕/烧录/重 OCR 翻译/删除前先确认；页内 OCR/翻译串行。（[safety](docs/learn/23-危险操作与调试.md#safety)）
- UI、错误短原因、`docs/`、`CHANGELOG.md`、注释用中文。（[wording](docs/learn/22-中文文案.md#wording)）

## 验收命令
- 用 `.venv/bin/python`；`numpy` 可选，缺它时 `tests/verify_deman_split.py` 报错、`tests/verify_deman.py` 自己 skip，都不算回归（`precommit` 与 `run_all` 按 `OPTIONAL_DEPS` 跳过）。
- 全量整跑 `.venv/bin/python tests/run_all.py`（逐脚本耗时；脚本之间不再互相嵌套跑）；按主题 `tests/verify_*.py`；投稿改动加跑 `verify_bili_vendor`、`verify_bili_parity`、`verify_upload_local`、`smoke_upload_cli`。
- 改完就 `git commit`；钩子 `tools/precommit.py` 自动跑 ruff 与映射验收，不绕过，到 `[pre-commit] ok`。
- 已跑 `tests/run_all.py` 再提交：`JPSUB_SKIP_TESTS=1 git commit`（跳过重复验收，ruff 照跑）；`--no-verify` 全跳，仅应急。

## Docs Index

- CHANGELOG.md — 查某次改动为何这样改：按日期分节的变更记录
- archive/ — 旧文档正文，仅作历史；事实以 learn / reference 为准，`docs/` 根不放归档桩，旧扁平页去向见 `docs/urls.redirects.txt`
  - batch.md — 批量模式（-s 脚本）
  - bili.md — B 站投稿实现(jpsub/bili.py)
  - cli.md — 命令行参考
  - deman.md — 自动去人检测（deman）
  - edit.md — 译文调整（浏览器可视化）
  - faq.md — 常见问题
  - home.md — 主页使用说明
  - install.md — 安装准备（源码运行）
  - mask.md — 打码（马赛克/遮挡敏感画面）
  - nsfw.py.covered — 分类模型(可按需换成其他 transformers 图像分类模型,需输出 nsfw/normal 标签)
  - ocr_paddle.py — Paddle 每次启动都会打印的已知无害信息/警告,过滤掉(其余输出正常透出)
  - perf.md — 性能优化:翻译 token 与耗时
  - settings.md — 配置详解（.env）
  - update.md — 更新方式
  - upload.md — 投稿(upload)
  - vision.md — 视觉整读工作流（`--vision`）
  - webapp.md — 网页工具的前端与服务端协议
  - workdir.md — 工作目录（workdir）
- docs/
  - GLOSSARY.md — 拿不准术语拼写：全站术语表
  - agents/ — 跑工程技能前查约定：issue tracker 路径、triage 标签、领域文档读法
    - domain.md — Domain docs
    - issue-tracker.md — Issue tracker：本地 Markdown
    - triage-labels.md — Triage 标签
  - bili-maintenance.md — 对齐 bili 上游版本：vendored 移植与 sha 同步
  - docs-checks.md — 改文档后跑检查：五项 CI 检查与 URL 清单
  - guides/ — 照着做一件事：下载并翻译 · 本地视频出字幕 · 只出原文 · 导入整理字幕 · 改译文重渲染 · AI 校对 · 修复坏句 · 续翻 · 视觉整读 · 打码 · 烧录 · 投稿 · 批量 · 查用量 · 配置接口 · 源码准备 · 排查常见问题 · debug 复盘
    - AI校对译文.md — 用 AI 校对已有译文
    - debug复盘.md — <a id="debug"></a>用 debug 复盘一次运行
    - 下载并翻译视频.md — 下载并翻译一个视频
    - 修复翻坏句子.md — 修复翻坏或被拒译的句子
    - 只生成原文与时间轴.md — <a id="notrans"></a>只生成日文原文和时间轴
    - 导入与整理字幕.md — 导入已有字幕并整理
    - 批量跑视频.md — <a id="batch"></a>批量跑一批视频
    - 投稿到B站.md — <a id="upload"></a>投稿到 B 站
    - 排查常见问题.md — 排查常见问题
    - 改译文并生成字幕.md — <a id="edit"></a>改译文并重新生成字幕
    - 本地视频生成字幕.md — 给本地视频生成中文字幕
    - 查用量与成本.md — <a id="usage"></a>查用量与调成本
    - 源码准备.md — <a id="setup"></a>新机器源码准备
    - 烧录字幕.md — 把字幕烧进视频
    - 给视频打码.md — <a id="mask"></a>给视频打码
    - 续翻中断任务.md — 续翻中断的任务
    - 视觉整读.md — <a id="vision-guide"></a>走视觉整读直接出原文+译文
    - 配置接口.md — 配置 AI 与 OCR 接口
  - learn/ — 查某个判据为什么这样定：24 篇概念页，每页四段（问题／概念／它如何工作／它解锁）+ 稳定锚点
    - 00-问题与目标.md — 0. jpsub 解决什么问题
    - 01-工作目录与权威数据.md — 1. 工作目录与权威数据
    - 02-配置与优先级.md — 2. `.env` 唯一真源与配置优先级
    - 03-运行环境与代理.md — 3. 运行环境、代理与外部工具
    - 04-程序根资源.md — 4. 程序根资源与缺失报错
    - 05-抽帧与裁剪.md — 5. 抽帧、裁剪与缓存失效
    - 06-识别链路.md — 6. 识别链路：文字 OCR 与视觉整读
    - 07-视觉整读.md — 7. 视觉整读的缓存与块对齐
    - 08-额度与降级.md — 8. OCR 额度、接口降级与回退
    - 09-术语表.md — 9. 术语表与覆盖顺序
    - 10-翻译与缓存.md — 10. 翻译、续翻与缓存
    - 11-长句三态.md — 11. 长句三态与拆句
    - 12-备份与还原.md — 12. 备份与还原
    - 13-渲染与样式.md — 13. 渲染、样式与时间轴归一化
    - 14-译文编辑.md — 14. 译文编辑、自动保存与还原
    - 15-外链字幕.md — 15. 外链字幕显示
    - 16-打码.md — 16. 打码：清单、效果与敏感词定位
    - 17-烧录.md — 17. 烧录与产物边界
    - 18-投稿.md — 18. 投稿、登录态与稿件组装
    - 19-投稿上游同步.md — 19. bili vendored 与上游锚定
    - 20-网页协议.md — 20. Web 协议、同源校验与 SSE
    - 21-批量脚本.md — 21. 批量脚本与任务调度
    - 22-中文文案.md — 22. 中文文案与错误契约
    - 23-危险操作与调试.md — 23. 危险操作确认、任务串行与调试日志
  - quick-start/ — 第一次跑某个 mode：网页 / 命令行两段可运行代码
    - cli.md — 命令行一条命令出字幕
    - web.md — 网页从安装到字幕
  - reference/ — 查某个导出做什么：子命令（流水线 / 打码 / 术语与字幕整理 / 投稿与用量 / 译文与编辑 / 约定与入口）、共享参数、工作目录、`.env` 键
    - 共享参数.md — 共享参数
    - 工作目录.md — 工作目录
    - 打码.md — 打码
    - 投稿与用量.md — 投稿与用量
    - 术语与字幕整理.md — 术语、字幕整理
    - 流水线子命令.md — 流水线子命令
    - 环境配置.md — `.env` 配置键
    - 约定与入口.md — 约定
    - 译文与编辑.md — 译文与编辑
  - web-protocol.md — 改网页路由或前端请求：前后端协议
