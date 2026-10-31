# Changelog

格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。
本项目按构建号（程序内「更新」计数）发布，未发布变更归入 Unreleased。

## [Unreleased]

### Added

- **打码选取器新增「自动检测」分组**：**自动去人**（等价 `jpsub mask --auto`）与 **敏感词打码**（等价 `jpsub mask --sensitive`）两个按钮。检测在后台线程运行，页面每秒轮询 `/detect-status`，检出条目增量并入右侧列表末尾供复核，不覆盖已有条目、不写 `masks.json`（仍由「保存」落盘）；敏感词打码与命令行 `--sensitive` 一致会留下 `.jpsub/masks.sensitive.json`，自动去人只在内存里返回结果。新增 `POST /detect` 与 `GET /detect-status` 两个端点；检测进行中再点按钮提示「已有检测进行中」。检测失败（含缺敏感词表这类 `SystemExit`）只在页面提示「失败:…」，服务不退出（jpsub/mask.py）
- 新增 `tests/verify_picker_detect.py`：页面分组、`/detect` 端点、增量并入、失败与互斥、回归（tests/）

### Fixed

- **主页整段脚本语法错误导致条目列表空白**：`jpsub/home.py` 里「术语表候选」那段 JS 把 `'\n'`/`'\t'` 写成了 Python 单反斜杠转义，渲染出的页面里是真实换行/制表符，`new Set(have.split('` 处字符串未闭合 → 整段 `<script>` 解析失败，主页上所有按钮与 ② 条目列表静默失效（output 里有 21 个条目也显示为空）。改成双反斜杠转义；新增 `tests/verify_page_js.py`（24 项）把这类问题固化成验收：源级检查 `_PAGE` 的 `<script>` 区域不含 Python 的 `\n`/`\t` 转义、单引号行未闭合、占位符都有替换值，渲染级检查三个页面真起服务取 `GET /` 后内联 JS 能被 `node --check` 解析且无未替换占位符（jpsub/home.py、tests/verify_page_js.py）

### Changed

- **敏感词表改为只有文件一个来源**：删除 `jpsub/sensitive.py` 里的内置 `DEFAULT_WORDS`（24 个词），词表一律来自 `--sensitive-words` > `<工作目录>/sensitive.txt` > `<程序目录>/sensitive.txt`；三处都没有时命令报错并提示放词表或用参数指定（此前会静默回退到内置表）。这样「现在按哪份词表打码」只有一个答案，删掉某个词也不会被内置表重新命中。`sensitive.txt` 随仓库入库（jpsub/sensitive.py、jpsub/cli.py、sensitive.txt、docs/mask.md）
- 新增 `tests/verify_sensitive_words.py`：词表来源、缺表报错、注释与空行跳过、工作目录优先、`sensitive.txt` 入库（tests/）
- **自动去人拆成独立模块 `jpsub/deman.py`**：肤色掩膜、区域筛选与跟踪合并（约 310 行、15 个阈值常量）从 `jpsub/mask.py` 移出，`mask.py` 只留打码 UI（选取器）与 ffmpeg 掩膜应用；`masks.json` 的数据层（`MaskEntry`/`parse_masks`/`save_masks`/`default_masks_path`）独立到 `jpsub/masks.py`，ffprobe 的 `video_size`/`video_duration` 下沉到 `jpsub/frames.py`。依赖方向变为 `deman → masks / frames / workdir`，`import jpsub.deman` 不加载 numpy 也不加载网页骨架；检测算法、阈值、输出文件、进度条与缺 numpy 的报错文案逐字不变（jpsub/deman.py、jpsub/masks.py、jpsub/mask.py、jpsub/frames.py、jpsub/cli.py、jpsub/edit.py、jpsub/home.py、jpsub/sensitive.py）
- 新增 `tests/verify_deman_split.py`（52 项：模块边界、导入隔离、数值 golden、真跑 `mask --auto` 与缺 numpy 的 CLI 路径、文档）与 `tests/fixtures/deman_golden/numeric.json`（改动前捕获的掩膜/区域/合并结果，9 张合成帧含 47×33/8×8/16×9 非整倍数尺寸）、`docs/deman.md`（检测流程与阈值说明）（tests/、docs/）
- `deman._skin_mask` 的 `np.ndarray` 注解改为 `TYPE_CHECKING` 分支导入，去掉一条既有的 `F821`（jpsub/deman.py）
- **流水线阶段抽成 `jpsub/pipeline.py`**：抽帧识别（`extract`）、AI 翻译（`translate`）、字幕渲染（`render`）与整条链路（`run`）不再读 `argparse` 命名空间，改为四个请求对象（`ExtractRequest` / `TranslateRequest` / `RenderRequest` / `RunRequest`）+ 四个阶段入口。命令行（`jpsub/cli.py`）、网页主页（`jpsub/home.py`）、译文调整器（`jpsub/edit.py`）与批量脚本（`jpsub/batch.py`）都退化为 adapter：把参数或 HTTP 请求转成请求对象，不再经 `parse_args` 往返调用阶段函数。依赖方向固定为 `cli / home / edit / batch → pipeline → frames / ocr / ai / ass / handoff`，`pipeline` 不 import `cli`（jpsub/pipeline.py、jpsub/cli.py、jpsub/home.py、jpsub/edit.py、jpsub/batch.py、jpsub/ai.py）
- `ai.resolve_config` 除 `args` 外也接受 `api_base` / `api_key` / `model` / `preset` 关键字，供请求对象直接调用（jpsub/ai.py）
- **「工作目录」收敛到 `jpsub/workdir.py` 的 `WorkDir`**：判定（`of`/`is_work`/`of_masks`/`named`）、布局（`.jpsub/` 下 11 个路径 + ASS/产物）、命名（去尾部视频 id）、备份（打包/列举/取回）与字幕区解析集中到一个值对象；`utils`/`handoff`/`pipeline`/`cli` 里 30 个路径函数与 9 个纯转发删除，`mask._Picker` 不再用 `masks_path.parent.parent` 反推工作目录。目录布局、文件格式、备份命名、条目名规则、`--masks` 落盘位置与命令行行为均不变（jpsub/workdir.py、jpsub/utils.py、jpsub/handoff.py、jpsub/pipeline.py、jpsub/cli.py、jpsub/mask.py、jpsub/edit.py、jpsub/home.py 等）
- 修复 `pipeline.save_work` 的 OCR 原始备份位置判断：改动前 `orig_file` 指向 `<work>/segments.orig.json`（该文件从未被写，`handoff.save_orig` 实际写的是 `.jpsub/segments.orig.json`），导致每次重跑抽取都覆盖「还原改动」的原始备份；现统一按 `.jpsub/segments.orig.json` 判断，只在 `fresh` 或备份缺失时写（jpsub/pipeline.py）
- 新增 `tests/verify_workdir.py`（121 项）与 `tests/fixtures/workdir_golden/layout.json`（改动前捕获的布局快照）、`docs/workdir.md`（布局与判定说明）（tests/、docs/）
- **三个本地网页工具收敛到 `jpsub/webapp.py`**：主页、打码选取器、译文调整器共用一个服务骨架——`App`（路由表 + 服务 + 生命周期）、`Route`、`Request`（query/body 解析 + `page`/`send_json`/`bytes`/`video`/`error` 响应方法）与 `serve()`。三个工具里 70 处 `self.path` 的 `if/elif` 链改为路由表（共 58 条 `Route`），`utils` 里重复的 HTTP 辅助（`pick_server`/`open_browser`/`IdleQuit`/`http_*`/`render_page`）迁入并删除；页面 HTML、端点路径、JSON 字段、端口范围、空闲退出阈值与命令行文案全部不变（jpsub/webapp.py、jpsub/home.py、jpsub/mask.py、jpsub/edit.py、jpsub/utils.py）
- 新增 `tests/verify_webapp.py`：67 项断言，覆盖骨架接口、三个工具不再有 `self.path` 比较链与函数内 `import urllib.parse`、关键端点响应与改动前 golden 逐字节一致、页面关键标记、`/quit` 后的空闲退出、主页任务状态板（tests/verify_webapp.py、tests/fixtures/webapp_golden/）
- `tests/verify_home_timeline.py` 的页面生命周期检查改为验证当前设计（关闭页面/多次关闭信号/launch 子进程退出都不联动主页退出）。原 `/page-open` 注册 + 「最后一个页面关闭即退出」的特性已废弃，`jpsub/home.py` 只保留 `/page-close` 并明确忽略，脚本不再断言不存在的路由（tests/verify_home_timeline.py）
- 新增 `tests/verify_pipeline.py`：37 项断言，覆盖请求对象接口、`pipeline` 不依赖 `cli`/`argparse`、`home`/`edit` 不再解析命令行、进程内渲染、ASS/BCC 与重构前 golden 逐字节一致、`status`/`render` 的退出码与 stdout 与 golden 一致、`--force` 跳过/重跑 OCR 语义（tests/verify_pipeline.py、tests/fixtures/pipeline_golden/）

- 核心依赖精简为 `pysubs2` + `Pillow`，相似度合并改用标准库 `difflib.SequenceMatcher`，移除 `rapidfuzz`（pyproject.toml）
- 新增可选组 `jpsub[auto]`（`numpy`、`tqdm`）供自动去人肤色检测；`tqdm` 仅提供进度条，缺失时静默降级（pyproject.toml、jpsub/mask.py）
- B 站投稿改为**内置**：上传接口是自 `biliup` 裁剪的 vendored 实现（`jpsub/bili.py`）；原可选组 `jpsub[bili]`（引入 `biliup`）随之移除，其重传递依赖（streamlink / yt-dlp / trio / rsa / lxml / pycountry 等约 20 个包）不再进入依赖闭包，`requests`、`aiohttp` 转为必装依赖（pyproject.toml、jpsub/bili.py、jpsub/upload.py）
- 未装 `auto` 时 `jpsub mask --auto` 给出可执行的安装提示，其余打码功能不受影响（jpsub/mask.py）
- `frames.strip_static` 与 `trigger.py` 的像素统计改用标准库实现（`bytes.translate` 大整数累加、`ImageChops`/`histogram`），移除主流程对 `numpy` 的硬依赖，结果与旧实现逐像素一致（jpsub/frames.py、jpsub/trigger.py）
- `tests/verify_deman.py`（自动去人验收）需在装了 `jpsub[auto]` 的环境运行（tests/verify_deman.py）

### Added

- **投稿实现 vendored 进仓库**（`jpsub/bili.py`，约 470 行）：以 PyPI `biliup 1.2.9` 为基线裁剪，保留 cookies 登录 / upos 分片并发上传 / 提交 / 封面，移除密码与短信登录（`rsa` 依赖的来源）、cos/kodo 线路、合集管理与命令行封装。上游 B 站接口变更后的移植流程见 [docs/bili.md](docs/bili.md)。
- **上游同步工具**（`tools/sync_biliup.py`）：从 PyPI 拉取指定版本 `biliup`，按「保留 / 移除 / 有意改写」三类裁剪清单做 AST 比对，输出结构化差异报告，指导接口变更后的移植。
- **一致性验收**：`tests/verify_bili_vendor.py`（与上游 AST 逐节点比对：保留项零漂移、裁剪项确已移除）、`tests/verify_bili_parity.py`（HTTP 层对拍：桩掉 requests/aiohttp，逐项比对登录/上传/提交的请求序列与分片边界）、`tests/verify_upload_local.py`（阻断 `biliup` 模块后导入 `jpsub.upload`，确保运行时不再依赖该包）、`tests/smoke_upload_cli.py`（投稿 CLI 入口 smoke）；基线上游文件固化于 `tests/fixtures/bili_webup_1.2.9.py`。

## [14] - 2026-10-09

### Added

- **字幕文件导入与整理**（移植自「烤肉汉化排版」的浏览器工具）：新增 `import` / `submerge` / `layout` / `convert` 四个子命令与 `jpsub/subtitle.py`。`import` 把现成 SRT/ASS/TXT 字幕读入工作目录 `.jpsub/segments.json`，之后直接走既有 `render`/`edit`/`translate`/烧录链路；`submerge` 合并碎片与打字中途重复条目后另存（不建工作目录）；`layout` 把空格/换行转 `\N`（时间轴不变）；`convert` 做 SRT/ASS/TXT 互转。编码自动识别 UTF-8/BOM/UTF-16/GB18030/Shift-JIS/EUC-KR/Big5，可用 `--enc` 指定。合并判据与烤肉一致：包含 / 前缀相似 / 模糊子序列去重，单行短名字行（≤12 字）并入后立即封组防串句；ASS 保留完整结构、Format 列与样式，可只合并同样式。主页 ① 新增「字幕文件」区（填路径选操作即可执行）。
- **AI 校对**：新增 `proofread` 子命令与主页「AI 校对」按钮。对工作目录已有译文再送一次 AI，按编号行协议逐条校对（保持原意、人物语气与字幕长度），失败批次保留原译文不动；`--instruct` 自定义校对要求，`--dry-run` 只看条数。
- **术语表自动识别与网页编辑**：新增 `glossary` 子命令，从工作目录原文自动识别候选角色名（单独成行、长度 ≤12、无标点/空格、出现 ≥2 次），`--append` 追加「词=空」待填。主页新增「术语表」按钮：弹窗可选全局 `~/.jpsub/glossary.txt` 或当前工作目录 `glossary.txt`，列出并编辑「原文=译文」，一键从原文追加候选，保存写回对应文件。
- **API 配置预设与用量统计**：新增 `preset`（list/add/use/del，存 `~/.jpsub/api-presets.json`）与 `usage`（查看 / `--json` / `--clear`，存 `~/.jpsub/usage.json`，跨进程累计）子命令；翻译/校对/续翻按「命令行/环境变量 > 预设 > `.env`」选配置。主页新增「AI 接口/预设」弹窗（供应商下拉、保存并设为当前、删除，密钥不回显明文）与「翻译用量」按钮。接口报错转可读提示（额度不足 / 被 Cloudflare 拦截 / 网关后端故障等），不再把整页 HTML 抛给用户。
- **翻译回显拦截与降级重试**：某批返回内容与原文字面重复（回显占比 >0.6）时判该批无效；多行请求自动逐句重试取真译文，避免把原文当译文写入。
- 新增端到端验收脚本 `tests/verify_port_tools.py`（35 项断言，覆盖导入解析、合并封组、排版转换、AI 回显拦截、用量与预设、可读错误等）。
- `docs/cli.md` 新增第 18–20 节（字幕文件导入与整理 / AI 校对 / API 预设与用量），`docs/settings.md`、`.env.example` 补 token 单价项，`docs/home.md` 同步主页新按钮与字幕文件区。

### Changed

- **AI token 单价可配**：单价由硬编码改为 `.env` 的 `PRICE_HIT` / `PRICE_IN` / `PRICE_OUT`（元/百万 token，默认 0.02 / 1.0 / 2.0），翻译结束与主页「翻译用量」的费用估算按实际端点价格计算。

## [13] - 2026-10-08

### Added

- 新增端到端验收脚本 `tests/verify_deman.py`，覆盖肤色命中、召回门槛、不整屏上限、无肤色不覆盖、区间合并、掩膜落盘与 `maskapply` 应用等 18 项验收。

### Fixed

- **自动去人召回不足**（`jpsub mask --auto`）：肤色判据过窄导致画面里大面积真人不被覆盖。肤色掩膜改由 RGB 规则与 YCbCr 规则**取并集**（任一命中即为肤色）并下调两条规则阈值，纳入深色/阴影/暖色调皮肤，仍要求像素偏暖（R ≥ G、B）以排除中性灰与冷色；像素分布筛选相应放宽（外接矩形上限与合并上限 0.42/0.5 → 0.58，仍 <整帧 60% 保留「不整屏」底线），区域外扩改为按该上限收缩、连续命中区间改为按时间序贪心分段合并（并集超限时切分新条目，而非整段丢弃或退化为单帧框）。对照集（9 部、252 个基线秒）相对人工基线的相交召回由 16% 提升至 47%，覆盖基线框内 ≥50% 的命中由 5% 提升至 37%；参考片关键时刻（16s/56s/1172s）全部命中且与人工基线框相交，无肤色内容的 1200s/600s 不产生覆盖，`maskapply` 后基线框内 ≥94% 像素为纯黑，输出时长与帧率同原片一致。

## [12] - 2026-10-06

### Added

- **全流程调试日志 `--debug`**：所有子命令均支持 `--debug`，把本次运行的抽帧参数与帧数、关键帧筛选 spans、逐帧 OCR 文本、拼接批次归属计算、合并后字幕、渲染信息等按行 JSON 写入项目根 `logs/debug.log`；OCR 多帧拼接图另存 `logs/debug/ocr_batch_*.png`（含分隔带帧编号，便于核对切分）。关闭时零开销、不落盘。主页 ①「自定义命令」上方新增 **Debug 复选框**，勾选后所有按钮发起的任务自动追加 `--debug`（`-s` 批量脚本不受影响）。
- 主页 ① 新增 **Debug 复选框**（见上）；edit / mask 面板分组微调（mask「还原」并入无标题块）。

### Changed

- 百度 OCR 含位置版接口名 `accurate_general` → `accurate`（代码、文档与注释同步）。
- **关闭主页页面不再退出程序**（取代 (11) 的多页面感知方案）：主页不再注册/维护存活页面集合，关闭或刷新标签页都不影响后台运行，只有右上角「退出程序」按钮才终止程序（含全部任务与编辑/打码窗口）。
- **键盘快捷键不再抢键**：edit / mask 页在输入框、下拉框内不触发快捷键，且放行 Ctrl/Cmd 组合键（`Ctrl+C` 复制等）不再被拦截。

### Fixed

- **ffmpeg 抽帧失败静默**：抽帧改为流式读取 ffmpeg stderr（非静默时进度实时刷新），失败时把返回码、完整命令行、stderr 尾部连同 `ffmpeg_error` 事件写入 `logs/debug.log`；`run()` 兜底捕获未处理异常（含 ffmpeg 报错）记 `fatal` 事件（类型 + traceback）。
- **ffmpeg 被工具链精简版抢占**：`settings.binary()` 在非 Windows 平台优先解析系统标准目录（`/usr/local/bin`、`/usr/bin`、`/bin` 等）里的可执行文件，避免编辑器/工具链注入的残缺 ffmpeg（缺 image2 muxer，报 `Unable to choose an output format`）导致抽帧失败。
- **打码备份找不到**：打码选取器的历史备份此前落在 `masks.json` 同级目录，而 masks 默认在 `<work>/.jpsub/masks.json`，导致备份列表/还原定位失败；现统一以工作目录为根（`<work>/.jpsub/backup/`，与译文调整器一致）。
- **`maskapply --burn` 无字幕直接跳过**：改为工作目录已有 `segments.json` 时先自动生成字幕再烧录，只有既无字幕又无 segments 时才提示跳过。

## [11] - 2026-10-06

### Changed

- **配置改为 `.env`**：用户配置不再用 Python 模块 `settings.py`（此前靠 `exec` 读取程序目录 `settings.py`，打包版 `__file__` 缺失会直接崩溃），改为读取程序目录 `.env`（打包版内置默认值，该文件覆盖）。解析器按行 `KEY = VALUE`，值支持 Python 字面量（数字/布尔/元组/字典/引号字符串，含三引号跨行与行尾注释）。模板 `settings.py.example` 改为 `.env.example`，`.gitignore` 由 `/settings.py` 改为 `/.env`。（破坏性）

### Fixed

- **关闭编辑/打码窗口连带退出主页**：译文调整器、打码选取器是主页启动的独立窗口，其退出不再联动主页退出，只更新该任务状态并记日志。
- **主页多开与刷新误退**：主页每个页面加载时注册唯一 `pageId`，心跳请求携带该 id 保持存活，页面 `pagehide` 时注销；服务据此维护存活页面集合，仅当**最后一个**页面注销且 2 秒宽限期内没有新页面注册时才退出。多开时关闭任一页面、或刷新页面都不再退出程序；「退出程序」按钮语义不变（终止全部任务与编辑/打码窗口后退出）。
- **Windows 生成字幕时间轴错乱**：多帧拼接批量 OCR 时，帧编号绘制字体改为跨平台候选（覆盖 Windows/Linux/macOS 常见系统字体）并回退 Pillow 内置字体，修复 Windows 上因找不到 Linux 字体路径导致编号未绘制、整批文本并入首帧、时间轴被压缩成数秒密集区加数百秒空洞的问题；无位置版接口在批内有多帧却未识别到任何帧编号时，不再把整批文本并入首帧，而是判该接口失败并降级到下一个接口。
- **高精度含位置版端点名错误**：百度高精度含位置版端点应为 `accurate`，代码误写为 `accurate_general`（百度返回 error_code 3「Unsupported openapi method」），导致 `_ENDPOINTS`/`_BATCH_ENDPOINTS`/`_POS_ENDPOINTS` 中该接口从未成功、敏感词定位的含位置版请求始终降级为算法定位。已全部改为 `accurate`。

## [10] - 2026-09-29

### Added

- **敏感汉字自动打码**：`jpsub mask <视频> --sensitive` 按敏感词表扫描工作目录已有的 OCR 原文（`.jpsub/segments.json`），自动把画面原文命中敏感词的字幕段框成遮挡条目，写入独立文件 `.jpsub/masks.sensitive.json`（不触碰手工 `masks.json`），由既有 `jpsub maskapply` 应用。定位优先用百度 OCR 含位置版接口（`accurate_general`/`general`，每个命中段只发一次请求），含位置版额度/可用性用尽时自动降级为算法定位（复用主流程文字掩膜做水平投影检测文字行，按行宽容量对应原文各行、再按字符序号比例切框）；新增 `--sensitive-words`（词表文件）、`--sensitive-pad`（时间外扩，默认 0.5s）、`--sensitive-locate auto|ocr|algo`（定位方式）。词表默认内置（`jpsub/sensitive.py` 的 `DEFAULT_WORDS`，含参考片画面实际出现的变体写法：`雄堕ち`/`雄膣`/`淫獣`/`ケツマンコ`/`デカマラ`/`性処理`/`性欲`/`露出`/`股間`/`媚薬` 等），也可用工作目录 `sensitive.txt` 替换。

## [9] - 2026-09-29

### Changed

- **百度 OCR 高精度优先**：逐帧兜底与拼接批量接口均改为高精度优先（`accurate_basic`/`accurate_general` 先于 `general_basic`/`general`），提高小字/复杂画面识别质量；移除不支持 `language_type` 的备用接口，免费额度合计 3500 次/月，提示文案同步更新。

## [8] - 2026-09-28

### Added

- **字幕折行**：生成 ASS 时超宽译文自动折行（每行宽度上限 `settings.MAX_CHARS`=20，全角 1/半角 0.5 计宽）；断行点按句末标点 > 逗号顿号 > 空格优先，括号嵌套内不打断，避头尾（标点/闭括号不落行首、开括号不挂行尾），两行时长行尾部补全角空格使上下行均衡。
- **必剪 .bcc 直接生成**：`render` 新增 `--bcc` 输出必剪 JSON 字幕（字段对齐 B 站 CC 导出格式，不做 ASS 式自动折行、译文最多保留一个换行）；译文调整器「生成字幕」旁新增格式单选，默认 bcc、可切回 ass。
- **字幕文件名**：生成的 `.ass` 去掉工作目录名尾部的视频 id（如 `決闘王と化したUDK.ass`）。
- **B 站投稿**：新增 `upload` 子命令（`jpsub upload <工作目录>`），用 biliup 上传工作目录成品（打码视频>原视频）并提交稿件：标题默认原标题（可 `--title` 覆盖，支持保存标题前缀）、简介由 info.txt 原标题/原作者+多行原简介组装（网盘行下载时已剔除）、标签直接取 info 标签行、转载 URL 自动填、封面 `cover.jpg` 自动上传；BV 号写回工作目录 `upload.json`，重复投稿先查此文件拦截。一次性登录用 `biliup-rs login`（cookies.json 放 `~/.jpsub/`，`jpsub upload <目录> --login` 可代跑）。settings 新增 `BILIUP_COOKIE` / `UPLOAD_TID`（默认鬼畜调教 22）/ `UPLOAD_TAGS`（兜底标签）/ `UPLOAD_DELAY`（定时发布秒数）；依赖新增 `biliup`。
- **主页投稿**：选中条目新增「投稿」按钮，弹窗预填标题(默认原标题,可改)/简介/标签(直接取 info 标签行)/分区(中文下拉,默认鬼畜调教)/定时发布(秒)，标题前缀文本框可保存长期有效；批量脚本支持 `upload <条目名>`。

### Changed

- **voice 滞回双阈值**：语音确立后需跌到(阈值-10dB)以下才算静音开始（`--hyst` 可调），修复朗读音量起伏低于全局阈值导致一句话被切碎的问题（实测 29 分钟视频从 335 段降到 88 段，语音误切从 213s 降到 107s，剩余均为真实的句间停顿）；`segment.py` 相似度换 `rapidfuzz`。
- **voice 时间轴修正**：`_rms_stream` 弃用 `-ss/-t` 裁剪（`-ss` 会重置 pts 且行为不确定），改为全片解码后按区间在 Python 侧过滤，`--start/--end` 时间轴不再错位。
- **条目传参放宽**：`mask` / `maskapply` 的视频参数支持直接传工作目录或裸条目名，自动定位其中的视频（ffmpeg 传目录会报错）；`upload` 裸条目名自动按 output/ 下的条目查找。
- 版本号 0.3.0 → 2.0（pyproject，描述同步为「外部 OCR」）。

### Fixed

- **相对路径产物文件名退化**：在 `.jpsub` 工作目录内以相对路径传视频时父目录解析为 `.`，条目名变空串、产物文件名退化成 `.ass` 这类无扩展名路径；工作目录定位统一转绝对路径修复。

## [7] - 2026-09-28

### Added

- **多语言支持**：settings 新增 `SOURCE_LANG`（源语言，用百度 OCR 简写，OCR 与翻译提示词共用一份配置）/ `TARGET_LANG`（目的语言，写自然语言名），命令行 `--src-lang` / `--to-lang` 优先级更高；`OCR_LANGUAGE` 留空自动跟随 SOURCE_LANG；仅目的语含「中」时才做中文全角标点规范化，其他目标语（如英文）不受影响。
- **翻译提示词可替换**：`PROMPT_FILE` / `--prompt` 指定提示词文件（支持 `{src}/{tgt}/{punct}` 占位符），内置默认 `prompts/bb.txt`；从任意目录启动都能找到（相对路径解析失败回退程序根目录）。
- **术语预替换**：名词对照表不再随提示词发送，改为发送前把原文里的词条直接替换成译文（长词优先，⟦⟧标记提醒 AI 保留不回译），大幅降低含敏感词素材的 API 拒译率（实测 50% vs 裸发 12.5% 成功率）；`GLOSSARY_FILE` 可配置默认对照表；下载时简介/标签也按项目根 `glossary.txt` 替换（供 TAG 联动匹配）。
- **翻译并发动态计算**：按待译总字数线性插值（3792 字→16、5230 字→24，钳 8~32），每请求 20 句，无需再手动调。
- **标签自动化**：`TAG_CROP`（info 标签命中键时自动采用对应裁剪）、`TAG_LONG`（命中任一关键词自动启用长文拆句翻译）。
- **主页新增**：「选择原视频字幕区域」页内框选生成 `crop.json`（`--crop` 未显式指定时抽帧自动优先使用）、「复制info / 复制tag」「自定义命令」直跑、「删除工作目录 / 删除视频」、右上角「退出程序」（连同运行中任务一并终止）。
- **译文调整器**：新增整体前移/后移所有字幕时间轴（默认 1 秒、支持小数）；settings 可配 `EDIT_PLAYBACK_RATE` 默认播放速度；保存时译文双引号成对换「」、单引号换『』。

### Changed

- **long 模式拒译降级**：缺行/拒译句不再补问轮（省 token），直接以 `[[原句]]` 占位续翻时重翻；失败原句追加写工作目录 `translate-fails.txt`，方便提取关键词补术语表。
- **同页重复 OCR 修复**：关键帧筛选新增交叠率判据（两帧文字掩膜交集占大的一方 ≥50% 判同页合并）与防噪声条件（前帧笔画量 ≥800px、残字交叠 <35%），同句打字过程帧不再被误判换段重复识别。
- **下载提速**：分片并发提到 32；检测到 aria2c 自动改用它多连接下载（-x 32 -s 32）吃满带宽。下载同时保存封面 `cover.jpg`；视频+info.txt+封面齐全时整体跳过下载。
- OCR 缓存带引擎/语言元数据，变化时旧缓存自动作废，防止语言切换后误用。
- 运行环境升级 Python 3.14（`requires-python>=3.14`）。
- **关闭模型思考**：`REASONING_EFFORT="none"` 输出 token 降 80%（建议 `none` 或 `low`；端点不认该参数时留空）。
- **对话历史裁剪**：`HISTORY_KEEP=3` 只留 system + 最近 3 轮，prompt 不随批数滚雪球。
- **动态并发**：按原文总字数线性插值（3792 字→G16、5230 字→G24，钳 8~32），谷底实测标定。
- **每请求句数 20**：大批摊薄 system 前缀，gb≥8 后实付 token 降 60%+。
- **术语预替换降拒译**：词条不进 system，发送前本地替换（成功率 50% vs 裸发 12.5%）；拒译请求不计费，二分降级几乎零成本。
- 单视频翻译成本 ≈¥0.011（旧版思考+单对话 ≈¥0.04），优化后实付 prompt 与耗时详见 [docs/perf.md](docs/perf.md) 实测表。

## [6] - 2026-09-25

### Added

- **`voice` 子命令**：朗读视频时间轴——按音量变化（逐帧 RMS，Otsu 自适应阈值）区分语音与底噪/BGM，静音 ≥ min_silence 切段、两侧留 pad，产出与 OCR 流水线一致的 segments.json（text 留空，在调整器里手填原文）；支持 `--start/--end`。程序零网络。
- **`--crop` 快捷预设**：settings 里配置 `CROP_PRESETS`（如 `{"1": "0.03:0.03:0.02:0.02"}`）后 `--crop 1` 即使用对应值。**裁剪范围越小越好：只框住文字区域，降低文字外变化的像素量，可显著提升换段判定与识别准确率。**
- **下载自动写视频元信息 `info.txt`**（URL/原标题/原作者/投稿时间/原简介），供翻译参考；简介行内命中网盘/文件分享域名（mega、百度盘、catbox 等 30+ 域名）整行剔除，避免 B 站审核应激。
- **打码支持音频**：masks.json 新增 `mute` 效果与 `vol` 音量倍率字段（0=静音，重叠段倍率相乘），与视频打码同一清单同一时间轴。
- **译文调整器备份名**：保存时可填自定义备份名（留空用时间戳）；「还原改动」改为从备份列表任选一份恢复。
- **译文调整器改用原生 `<video>` 播放器**：时间轴变为色块条——每句字幕一个色块（按起止定位/定宽），未译/疑似拒译标色，鼠标悬停显示文本、点击跳转；无视频文件时自动隐藏时间轴。

### Changed

- **移除本地 PaddleOCR**：不再内置 paddleocr/paddlepaddle 模型（依赖已从 pyproject 删除，`models/` 目录不再需要），OCR 改为调用在线 API——`OCR_PROVIDER = "baidu"`（默认，百度智能云通用文字识别，`BAIDU_OCR_API_KEY/SECRET_KEY`，`OCR_LANGUAGE="JAP"` 日文）或 `"openai"`（OpenAI 兼容视觉 API，`OCR_MODEL` 必填如 qwen-vl-plus，KEY/BASE 留空回退翻译用的配置）。识别精度显著提升，但需联网与账号。（破坏性）
- **百度 OCR 免费额度管理**：接口共 3500 次/月，默认高精度接口优先，已用次数记录在 `~/.jpsub/baidu_ocr_state.json`（月初自动重置）；某接口额度用尽自动切换下一个可用接口。（破坏性）
- **识别质量优化**：小图 2 倍放大后再送识别（`OCR_UPSCALE`，百度对小字<20px 易把假名误判成汉字，`--crop 1` 全帧时字幕只占一小块尤其明显）；多帧拼接长图统一缩放（宽度上限 2560px）。（破坏性）
- **OCR 去重碰撞复核**：低对比暗字会被亮度门槛剔除，导致不同画面（如片头说明卡与片尾卡）掩膜字节相同而误复用文本——新增 `text_residual_fp` 局部对比灰度指纹（未二值化）对碰撞组二次区分。
- **并发翻译 `translate_texts_parallel`**：分组并发请求，整体翻译提速；`--hard` 拆句也并发。
- **`--hard` 失败句占位**：拼回结果中失败单句留 `[[原句]]` 形式，计入坏译文（is_bad_tr），续翻自动重翻。
- **折行进一步优化**：括号嵌套深度感知（不在深层嵌套内断开）、引语段落合并防碎行。
- ffmpeg 抽帧线程数与掩膜进程数经 settings 自适应（`ffmpeg_threads`/`cpu_workers`）。
- OCR 缓存加哨兵值区分「空文本」与「未识别」，支持独立缓存文件与 force。

## [5] - 2026-09-25

### Added

- **`--hard` 硬核拆句翻译**：`translate` / `text` 加此参数后，每条原文按「。」拆成单句逐句翻译再按原序拼回——单句被审查/翻坏只回退那一句，不连累整条；单句译文也进缓存，下次续翻只重翻失败的单句；请求次数明显增多，适合对付经常翻坏长段的素材。
- **`text` 子命令**：`jpsub text 文件.txt` 逐行发给 AI 翻译，输出 `文件.zh.txt`（`-o` 指定输出），支持 `--comment` / `--glossary` / `--hard`。
- **译文调整器内直接翻译**：新增「续翻 / 重翻 / 硬核」按钮，翻译在后台线程执行、进度实时显示（经共享 LineCapture 收集），完成后自动刷新页面。
- **标为未译（↺）**：某句翻得烂时点时间栏行末 **↺**，该句标回 `[[未译]]` 并删除缓存里的旧译文，之后「续翻」只重翻这句。
- **拒绝语检测（is_junk_tr）**：混入 AI 拒绝语的译文显示原文但标橙，续翻时自动重翻。
- **`glossary/` 项目名词表目录**：按素材存放名词对照表（如 takuya.txt、inm.txt），配合 `--glossary` 使用。

### Changed

- **ASS 折行算法重写**：只数文字不算标点（符号直接挂行尾）；整句优先折行，超长句按句中停顿（，、；：）与引语开口切短；引语前可断行；配对符号开口侧不挂行尾；多行时短行尾部补全角空格补齐等宽。
- **共享进度捕获 `progress.py`**：`LineCapture` 统一接管后台任务的 print/tqdm 输出（去 ANSI 码、进度条压缩成「名称 百分比 (数字)」），主页/编辑器展示行为一致。
- **默认参数调整**：`BATCH_SIZE` 30→10、`MAX_CHARS` 30→20（settings 同步）。
- **缓存**：新增 `remove(src)` 删除条目（配合 ↺ 重翻指定句）。

## [4] - 2026-09-24

### Added

- **必剪字幕互转**：译文调整器新增「转换」按钮，`.bcc`(必剪 JSON) ↔ `.ass` 按扩展名自动互相转换（pysubs2，样式与 jpsub 默认样式一致），文件在工作目录/output/ 查找。
- **工作目录新布局**：视频与 ASS 移入 `<视频名>.jpsub/` 工作目录内；旧布局（工作目录旁）自动兼容识别，查找时新布局优先。

### Changed

- **segments.json 成为唯一数据源**：原文/译文统一存每段的 `text`/`tr`，翻译流程（`ai.translate_file` → `ai.translate_texts`）不再读写 translate-in/out.txt，译文直接写回 segments 并进缓存；`--notrans` 停在 segments.json；删除 `--no-index`。（破坏性）
- **OCR 原始备份 `segments.orig.json`**：每次 OCR 完成后写入（仅原文），旧目录缺失时 `_save_work` 自动补建。（破坏性）
- **译文调整器「还原改动」按钮**：从 `segments.orig.json` 一键撤销所有编辑（译文/增删/时间轴恢复到 OCR 原始状态），确认后刷新页面。编辑器改为直接读写 segments.json（保存时覆盖前仍自动备份），旧目录的 translate-out.txt 打开时自动一次性导入（只补缺不覆盖）。（破坏性）
- **masks.txt → masks.json**：打码清单改为 JSON 数组（{start,end,x,y,w,h,effect}）；旧 masks.txt 仍兼容读取（`mask`/`maskapply` 默认路径自动回退），保存一律写 JSON。（破坏性）
- **续翻/审查降级语义保留**：待翻句=段上无有效 tr 且缓存未命中；`[[未译]]` 占位存进 tr（调整器橙色显示、不进缓存、可重翻）；内容审查拦截自动降级 batch_size=1 重跑；额度不足/中断时已完成部分经 `on_batch` 回调落盘不丢。（破坏性）
- **主页**：「未译」徽章改按 segments 统计；「烧录」按钮检测 masks.json（或旧 masks.txt）；文案同步。（破坏性）
- 旧工作目录无需迁移：translate-out.txt 译文会在 translate/render/edit 时自动导入 segments，旧 in/out 文件保留不删但不再使用。（破坏性）
- **译文调整器增强**：原文列也可直接编辑；文本框按内容自适应高度；服务端退出后页面全屏遮罩提示「程序已退出」（/ping 轮询）。
- **`ai.translate_texts` 重写**：签名改为 `(items, ...) -> dict{键:译文}`，新增 `on_batch` 每批回传部分结果（中断时已完成部分不丢），写回 segments 由调用方负责。
- `maskapply` 支持 progress 回调。

## [3] - 2026-09-24

### Added

- **浏览器主页**：新增 `home` 子命令，且裸 `jpsub`（无参数）直接打开。页面分四部分（2×2 网格）：① 操作（sm 号下载 / 本地翻译 / 对选中项的编辑·打码·烧录，按钮永不置灰，无效操作弹提示）② output/ 列表（视频与 `<视频>.jpsub` 工作目录合并展示，每 3 秒部分刷新，点击行选中，超 50vh 自动滚动，显示「已生成字幕 / N 条未译」徽章）③ 批量脚本（大型 -s 脚本框（每行一条、# 注释）+「运行脚本」按钮 + 输出显示区（带边框滚动盒、最近 200 行、自动滚到底、tqdm 同样清洗），写临时脚本 output/.home-batch.txt 后台跑 `jpsub -s`）。④ 任务（滚动列表、点击行选中、按钮终止选中任务）。① 面板全按钮化：所有子命令与常用参数组合（下载并翻译/不翻译/引导语降审查/下载烧录、翻译/翻译烧录/仅抽帧OCR/仅关键帧/extract、对选中项的编辑/打码/打码应用/烧录/生成字幕/续翻/进度），经 `/cmd` 通用端点构造命令；「自定义参数」框在 ③ 内、对所有操作生效；说明文字移到页面最下。任务以后台子进程执行（download/render/translate/mask 等仍为独立子进程并行），每条带视频名标识；**run/extract 改为主页进程内队列执行：OCR 模型只在首个用到时加载、任务间复用、队列空闲自动卸载**（进度经 stdout 重定向捕获，终止按钮在下一个 OCR 阶段生效）。端口 8790~8799 自动后移。

### Changed

- **`--force` 参数**：extract/translate 支持，强制重新抽帧 OCR / 忽略已译与缓存全部重翻（默认读缓存跳过）。
- **覆盖前自动备份**：`_backup` 把即将被覆盖的 translate-in/out、segments.json 备份到 `work/backup/<时间戳>/`（extract 还原、render 回写、重翻前触发），防误操作。
- **extract 还原模式（restore_all）**：旧 out 里缺失的键也按缓存/segments 快照回填，把译文完整还原到 out。
- **`maskapply --burn`**：打码后接着把 `<视频>.ass` 烧进结果，一步得到打码+字幕成品。
- **关闭页面即退出**：`edit` 与 `mask` 选取器监听 `pagehide` 发 `/quit`，页面关闭 2s 内无新请求自动结束服务（排除刷新误触），无需 Ctrl+C。
- **移除 `--guide-comment`**：引导语参数从各子命令移除（降审查改由主页按钮组处理）。
- **README 重构**：以「主页」为中心重写使用方法（含 doc/home.png 截图），新增「译文调整」「打码」「批量模式」独立章节与「命令行参考」；settings.py 注释化说明各参数（画质/OCR 模型选择建议等）。

## [2] - 2026-09-24

### Added

- **译文调整系统**：新增 `edit` 子命令，浏览器里编辑字幕——每行一条（时间轴+日文原文+中文译文），支持改译文/删除/新增条目，改动实时预览、即写回 translate-out.txt；「生成字幕」按钮等价 `jpsub render`。交互模仿打码选取器（左侧视频预览跳帧，右侧列表，序号点击跳转）。
- **名词对照表（glossary）**：翻译时自动加载 `~/.jpsub/glossary.txt` 与工作目录 `glossary.txt`（`--glossary` 指定文件优先级最高，后加载覆盖同名词条），随系统提示词一次性发送，强制专有名词按对照表翻译。
- **动态批大小**：新配置 `BATCH_CHAR_TARGET`（默认 1500 字符），按待译句平均长度自动收缩批大小（长句博客体自动减句数），避免单批过长导致漏行/截断。
- **下载进度回调**：`download` 支持 quiet 模式并解析 yt-dlp 逐行输出，回调「视频 43% / 音频 88%」双流进度。

### Changed

- **批量模式状态板重写**：每任务固定一行、终端下整块原地重绘（ANSI），任务标签优先取 sm 号/文件名；阶段A子进程通过 Manager 队列回传下载百分比；非终端模式只在阶段变化时打印，避免刷屏；失败打印完整 traceback。
- **批量模式全程静默化**：`download`/抽帧/掩膜/OCR 在批量模式下传 `quiet=True`，散行输出改由状态板统一展示。
- **打码选取器 UI 重排**：左右分栏（左画布+控制，右侧滚动列表，表头吸顶），画布缩小为 `min(46vw,80vh)`，操作提示常驻；上传图片改存临时目录不污染视频目录。
- **模糊效果优化**：`boxblur` 改为只模糊亮度通道（`2:0:0`），强度上限随区域尺寸钳制（约 min(w,h)/5，最大 58），避免大区域模糊发花。
- 翻译支持 `quiet` 模式（批量下不打印 tqdm/警告，由状态板展示）。

### Fixed

- `read_meta` 在 segments.json 缺失时返回空 dict 而非报错。
- 掩膜并行的进度条在 quiet 模式下不再输出。

## [1] - 2026-09-24

### Added

- **打码功能**：新增 `mask` / `maskapply` 子命令。`mask` 在浏览器打开打码选取器，鼠标框选区域、拖动/键盘调时间轴，支持模糊/纯色/图片三种效果，保存为 `masks.txt`；`maskapply` 把 masks.txt 应用到视频输出 `*.masked.mp4`。
- **批量模式**：`jpsub -s <脚本>`，每行一条 jpsub 调用（裸 URL / sm 号自动视为下载）。三阶段流水线调度：下载+抽帧走进程池并行、OCR 单实例按完成顺序排队、翻译渲染线程池并发；支持 `--dl-workers` / `--tr-workers`，任务失败隔离，结束汇总 `批量完成:N/M 成功`。
- **`--guide-comment`**：extract/run/translate/download 及批量脚本每行均支持，追加翻译引导语（委婉措辞），降低敏感内容被 API 审查拦截的概率。
- **内容审查降级**：批量翻译触发审查时自动改用 batch_size=1 逐句重跑，已译句子自动续翻不重发。
- **`[[未译]]` 占位标记**：AI 未返回译文（审查拦截/单批失败/缺行）时在 translate-out.txt 写 `[[未译]]`，一眼看出待人工处理行；标记行不进缓存、不参与渲染、重跑自动重翻。
- **`--start` / `--end`**：跳过视频段，仅截取指定时间区间作为字幕源。
- **日文字幕渲染**：无任何译文时 `render` 自动用日文原文填充生成日文字幕。

### Changed

- **时间轴改为军方时间**（`MMSS` / `HHMMSS`，0.1s 精度）：translate-in/out 的键由纯秒数改为军方时间（`58s` → `0058`），更符合人工编辑直觉；解析兼容带冒号 `11:20` 写法与旧纯秒数键（≥100 按军方时间解读），旧产物自动迁移。
- **下载文件名用视频标题**：下载的视频改用标题（清理非法字符、截断 100 字符、失败回退视频 id）命名，工作目录同步为 `<标题>.jpsub`。
- **掩膜生成多进程并行**：帧掩膜计算走进程池吃满 CPU，附单行刷新进度显示；抽帧 ffmpeg 增加 `-stats`。
- **代码复用重构**：抽出 `_select_keyframes`（抽帧+筛选）、`_export_handoff`（导出+segments 同步）供单视频与批量模式共用；删除已无用的 `NoTextFilter` 链路（`--selected-only` 直接保留全部关键帧）。
- **README**：补充时间轴军方时间写法、打码、批量模式（含为什么用）、cookies 排错等章节。

### Fixed

- 旧 out 文件跨运行累积导致编号与原文错位、译文张冠李戴：重排机制改为「编号+原文一致性」校验回填。
- 重复键污染（同一键既有 `[[未译]]` 行又有旧译文）：续翻前先把待重翻键的旧行从 out 剔除，避免重翻键与新行重复。
- 静态水印稀释消失比例导致吞段：掩膜均值剔除静态水印像素。
- 动态噪声背景干扰换段判定：二值化链路改为逐帧自适应亮度门槛。
- OCR 与预览（`--selected-only`）路径掩膜判定不一致导致误杀关键帧：统一筛选逻辑。
