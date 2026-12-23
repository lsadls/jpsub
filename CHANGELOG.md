# Changelog

格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。
本项目按构建号（程序内「更新」计数）发布，变更按日期分节记录，不写版本号。

## 2026-12-23

### Changed
- **程序版本号改为日期版**：`pyproject.toml` 的 `version` 由 `2.0` 改为 `2026.12.23`，与发布标签 `2026-12-23` 同日（构建号节名仍按日期）。

## 2026-12-22

### Fixed
- **语音对齐把收尾语段白丢、跨段吞长静音**：拿人工改过的整份 `screens.json`（27 屏，屏 12 有 BGM 不参与）当基线逐项比对后定位两处。① `solve` 收尾取 `min over j`，等于把剩余语段免费扔掉：最后一句只配前半段、后面整段真实语音没人认领，前面的分句被挤得整体错位一位（某条 21 屏六项连锁错位 0.2~4.2 秒，7#5、8#7、24#4 各少配 1.7~2.2 秒）。现收尾把剩余语段按 drop_u 的 1.0 算进总代价，只对 `< _ALIGN_BLIP`=0.1 秒的底噪碎音豁免（否则最后一句会把 23 毫秒碎音也吞进去，实测 10#6、11#7 各差 1.0 秒）。② 1:k 跨段的代价原来只看跨了几个语段，不看跨掉多长的停顿，于是 8#6 把 1.5 秒静音吞进一句、把 8#7 挤到只剩半段；现加 `_ALIGN_GAP_PEN`=0.12 × 跨掉的停顿秒数（实测 0.11~0.14 同一结果，0.10 以下 8#6 回退、0.15 以上 9#3/9#4 回退）。该条全 27 屏（不含 12）与人工基线的累计偏差 45.74→25.61 秒、差异 31→30 处，其中 7#5、8#6、8#7、21#5~21#10、24#4 共 10 项归零或降到 0.21 秒内；剩下 13/14/15/21 屏的部分项是人工按耳朵定的边界（模型代价明确偏好当前输出，如 14#8 手工把 26.2 mora 的台词配到 4.9 秒跨度里），不追平。涉及 `jpsub/voice.py`、`tests/verify_voice.py`（96→99 项，新增收尾不白丢、尾部碎音不吞、不吞长停顿三条）、`docs/learn/06-识别链路.md#voice-align`。
- **语音对齐把长台词错配到碎音、同段语音被硬劈给两句**：按人工修正的基准（某条 0–11 屏）逐项定位后改两处判据：`solve` 的匹配代价除跨度外还看真实语音时长（匹配到的语段时长之和），低于 `_ALIGN_SPEECH_FLOOR`=0.25 × 文本预期时长(c × mora) 直接取封顶代价——原先 10.4 mora 的台词跨到 4 个碎音（跨度 1.02 秒 ≈ 预期 1.33 秒、真实语音仅 0.09 秒）也判成接近，把下一句 36.8 mora 的长句挤进碎音、真语音反而分给短句；`_ALIGN_SPAN_PEN` 0.3→0.15，1:k 多跨一段的惩罚降低，避免 2:1 切不动时相邻分句被拆到同一语段两侧。另保留 2:1 每半需 >= `_ALIGN_DUR_RATIO` × 文本预期时长的下限守卫（不确定分句除外）。该条 0–11 屏与基准的累计偏差 10.99→5.05 秒、差异 8→5 处，剩余 7#5、8#1/8#2、8#7、9#4（0.26 秒边界）；11#0/11#1 偏差降到 0.05/0.014 秒，屏 1–6、10、16–26 零回归。涉及 `jpsub/voice.py`、`tests/verify_voice.py`（93→96 项，新增碎音与 2:1 下限回归）、`docs/learn/06-识别链路.md#voice-align`。

### Removed
- **翻译缓存 `cache.json` 全链路删除**：不再有独立翻译缓存，`screens.json` 子项的 `tr` 是唯一译文来源，续翻判据只看它（`handoff.pending_texts`/`resolve` 去掉 cache 参数）。删 `jpsub/cache.py`（`TranslationCache`）与 `WorkDir.cache`、`cli` 的 `--cache`、`pipeline` 的请求 `cache` 字段与 `long_translate(cache)`；`expand_long_segments` 改名 `expand_long_screens`（翻译前拆屏，屏结构即开关键）。译文编辑页 `/unt` 不再有服务端删缓存动作，长文 `sents` 单句译文恒空（要译文先翻进 `screens.json`）。
- **主页「③ 批量脚本」区**：删掉主页下方整行的脚本框（`textarea#stext`、`运行脚本` 按钮、`home.js` 的 `runScript()` 与 `home.css` 的 `.pane.script`），批量任务改用命令行 `jpsub -s jobs.txt`；`POST /script` 路由与 `home._h_script` 保留（接口仍在，页面不再调用）。原脚本区里的「自定义参数」`input#extra` 移到左列「自定义命令」下方单独一行（`job()`/`runSub()` 仍读它），任务输出框 `#sout` 移进「③ 任务」面板（原「④ 任务」顺延为 ③，`home.js`、`home.py` 的提示文案同步），`.outbox` 高度上限 45vh→22vh（右列空间有限）。涉及 `jpsub/web/home.{html,js,css}`、`jpsub/home.py`；文档 `docs/learn/21-批量脚本.md`、`docs/learn/20-网页协议.md`、`docs/guides/批量跑视频.md` 同步。

### Changed
- **语音对齐关闭前后 pad**：`voice._ALIGN_PAD` 0.2→0.0，`_pad_spans` 在 `pad <= 0` 时直接返回对齐结果（不前后扩、不夹屏窗、不做相邻重叠中点），子项时间即语音窗；恢复只需把常量改回 0.2。涉及 `jpsub/voice.py`、`tests/verify_voice.py`（`check_align_pad` 改为断言不扩、2:1 切分各取一半、仍无违规）；文档 `docs/learn/06-识别链路.md#voice-align` 同步。
- **主页删掉任务输出框 `#sout`**：删 `jpsub/web/home.html` 的 `<div class=outbox><pre id=sout>(输出显示在这里)</pre></div>`、`home.js` 里写 `#sout` 的选中任务输出逻辑、`home.css` 的 `.outbox` 规则；任务状态仍由「③ 任务」列表逐条显示（`/jobs` 的 `lines` 字段后端保留未删）。涉及 `jpsub/web/home.{html,js,css}`。
- **投稿弹窗标签/定时区重排**：标签框独占一行（宽 100%，6 个标签不再被截断）；标签组/分区/定时三行统一 `.uprow`（标签列 52px 右对齐、控件左边缘对齐）；标签组下拉去掉「— 标签组 —」占位，无组时整行隐藏；定时只露一个按钮（未选显示「立即」，已选高亮 `--accent`），点它 `showPicker()` 弹浏览器原生日期时间选择器，真值藏在不可见的 `input#updelay[type=datetime-local]`，`#upbox{color-scheme:dark}` 让原生 picker 走暗色（12/24 小时制由浏览器 locale 定，改不了）。`home.js` 加 `dtParts`/`dtLocal`/`setDelayUI`/`delayText`/`renderDelay`/`openDelayPicker`，`upDelaySecs` 读隐藏控件（空=0 立即，非法/已过/夏令时缺口返回 NaN）。涉及 `jpsub/web/home.{html,js,css}`、`tests/verify_page_js.py`（静态钉「按钮 + showPicker + 隐藏 datetime-local」与 `color-scheme:dark`，node 实跑三时区）；文档 `docs/learn/18-投稿.md`、`docs/reference/投稿与用量.md`、`docs/guides/投稿到B站.md` 同步。
- **投稿简介不再附标签行**：`upload.build_meta` 去掉简介末尾拼的「标签: ...」行，简介只含原标题/原作者/投稿时间/原视频 URL + 原简介（投稿 tag 仍由 `set_tag` 单独提交，来源规则不变）。涉及 `jpsub/upload.py`、`tests/verify_upload_local.py`（`BuildMetaTest` 改为断言简介不含标签行）；文档 `docs/learn/18-投稿.md`、`docs/reference/投稿与用量.md` 同步。
- **投稿标签改用标签组/手写，不再沿用 info 原标签**：`upload.pick_tags` 的来源改为 手写（`--tags`/弹窗标签框）> 标签组（`--tag-group` > `UPLOAD_TAG_GROUP`，组定义在 `UPLOAD_TAG_GROUPS`，值为逗号/顿号/空格分隔串或列表）> `UPLOAD_TAGS`，`UPLOAD_USE_INFO_TAGS`（默认 `False`）设为 `True` 才回到「info 标签行优先、空则 `UPLOAD_TAGS`」的旧行为；组名不存在报「标签组不存在」并列出已有组。`build_meta` 新增 `tag_groups`/`tag_group` 供弹窗渲染「标签组」下拉（选中即覆写标签框，仍可手改），`upload.upload()` 新增 `tag_group` 参数、CLI 新增 `--tag-group`；标签切分统一走 `upload.split_tags`（半角/全角逗号、顿号、空白）。涉及 `jpsub/settings.py`、`jpsub/upload.py`、`jpsub/cli.py`、`jpsub/web/home.{html,js}`、`.env.example`、`tests/verify_upload_local.py`（25→36 项：标签来源七项与 `Data.tag` 落值三项）；文档 `docs/reference/环境配置.md`、`docs/reference/投稿与用量.md`、`docs/learn/18-投稿.md`、`docs/guides/投稿到B站.md` 同步。
- **OCR/视觉缓存改内容寻址**：键从抽帧序号换成帧图字节的 sha256 前 16 位（`frames.frame_key`），换视频或改 `--crop`/`--fps`/`--start`/`--end` 后旧条目自然不命中，不必再把抽帧几何枚举进元数据。OCR 缓存元数据丢掉失真的几何字段、版本升 v4，加载时过滤非字符串值并用原子写；视觉缓存元数据升 v3，除模型/单图编码参数外还纳入读图上下文指纹（`vision.context_key`：提示词、术语表、背景、标签、长文模式），改这些也让旧结果整批作废。
- **抽帧 `fps` 迁入 `screens.json` 顶层**：识别时写入，写回译文/拆句不带则保留旧值；打码整屏余量 `sensitive.ocr_frame_dur` 改读它，不再寄生 OCR 缓存的 `geom.fps`（删缓存不改打码余量）。

### Added
- **语音对齐 CLI `jpsub align <work> [--dry-run]`**：对已有 `screens.json` 单独按音轨重做对齐（本地，不调模型），`work` 支持工作目录路径或 `output/` 下的条目名；`--dry-run` 只打印统计，实跑覆盖前备份到 `.jpsub/backup/align.tar.gz`，无视频/无音轨报中文短原因。`voice.align_screens_to_video` 在没有可写回结果时（整段音轨判为 BGM、屏内无语音、间隙不够）统一返回 `applied=False` 的统计并打印中文原因，不再只在「全程 BGM」时返回统计、其余静默返回 `None`。另修两处使 BGM 垫底素材也能对齐：数字静音判据加 BGM 覆盖条件（BGM 段占全片 >= 30% 时改走自适应阈值，实测某条 57% 时间被判 BGM、108/194 子项未对齐；改后 183 子项对齐、语音帧占比 0.54→0.70）；`_fill_gaps` 间隙不够时整屏放弃匹配（保持原时间，不让一屏触发 violations 挡住整次写回）。涉及 `jpsub/cli.py`、`jpsub/voice.py`、`tests/verify_voice.py`（81 项，新增 align CLI 六项、BGM 夹具与占比阈值同步）；文档 [docs/learn/06-识别链路.md](docs/learn/06-识别链路.md#voice-align)、[docs/reference/流水线子命令.md](docs/reference/流水线子命令.md#align) 与 `docs/urls.txt` 同步。
- **主页 ① 加「长文」下拉（长句三态入口）**：主页流程区「识别」下拉旁加 `select#long`（自动/拆句/不拆），`home.js` 的 `job()` 把 `long` 随请求发出去，`home.long_flag()` 翻成 `--long`/`--no-long`/不传（与 `workflow_flag` 同一套写法，未知取值报中文原因），作用于会翻译的 `download`、`run`、`translate`（`render`/`edit`/`proofread` 不带）；`run` 子命令补 `--long`/`--no-long`（原先只有 `translate`/`download`/`text` 有，主页对本地视频点「翻译」没法指定长文）。译文编辑页的「长文」勾选框保留，但改成**只有用户动过它才传 `long`**（`edit.js` 的 `longTouched`）：原先默认未勾也会显式传 `long=false`，把 `.env` 的 `TAG_LONG` 标签自动启用压掉。涉及 `jpsub/web/home.{html,js}`、`jpsub/home.py`、`jpsub/cli.py`、`jpsub/web/edit.js`、`tests/verify_webapp.py`（A6 长文下拉三态、下载带 `--no-long`、未知取值）、`tests/verify_workdir.py`（A4 不带 `long` 时交给 `TAG_LONG`）；文档 `docs/web-protocol.md`、`docs/learn/11-长句三态.md` 同步。
- **归档/反归档的 CLI 子命令**：`jpsub archive <work>` 归档（删顶层视频、保留其余工作文件、移到 `output/archive/<条目>/`，打印删掉的视频数与归档路径），`jpsub unarchive <work>` 反归档移回 `output/`；`work` 可给工作目录路径或 `output/` 下的条目名（反归档先按条目名在归档区里找）。两者直接复用 `WorkDir.archive()`/`unarchive()`，错误（找不到目录、已归档、同名冲突）以 `SystemExit` 退出并给中文短原因。不设确认门：删的只是视频，工作文件无损（主页「归档」按钮同步去掉 `confirm`，`docs/learn/23` 写明这条例外）。`archive`/`unarchive` 加进 `cli.run()` 的 `_SUBS`（否则 `archive` 会被当成路径/URL 走进 `run`/`download`）。涉及 `jpsub/cli.py`、`jpsub/web/home.js`、`tests/verify_workdir.py`（A7 增 6 项：按名归档/按名反归档/按路径归档/按路径反归档/已归档再归档报错/找不到目录报错，共 32 项）；文档 [docs/reference/工作目录.md](docs/reference/工作目录.md#archive)（新增 `archive`/`unarchive` 两个 entry）、[docs/learn/01-工作目录与权威数据.md](docs/learn/01-工作目录与权威数据.md#archive)、[docs/learn/23-危险操作与调试.md](docs/learn/23-危险操作与调试.md#safety)、`docs/urls.txt` 同步。
- **主页工作目录归档/反归档**：做完的条目可以归档——删掉目录**顶层**的视频文件（含 `.masked`/`.burned`/`.cut` 产物，不可恢复；不设确认门，删的只是视频、工作文件无损；不递归子目录，也不碰 `output/` 根下的散视频），其余工作文件原样保留，整个目录移到 `output/archive/<条目>/`；反归档把它移回 `output/`（归档时删掉的视频不会回来）。实现落在 `WorkDir`：新增常量 `ARCHIVE_DIR`、`archive_root()`、`archived()`、`is_archived()`、`archive()`（返回删掉的视频列表）、`unarchive()`（返回移回后的工作目录）；归档路径按条目自身所在目录推（不依赖项目根，验收用临时 output 根也能跑），已归档再归档、目录不存在、`output/` 或归档区已有同名目录都报错不覆盖。主页新增 `POST /archive`、`POST /unarchive` 与「归档(删视频)」「反归档」按钮；`/list` 每个条目新增 `id`（列表名，归档条目为 `archive/<条目>`），归档条目带 `archived: true`，前端把它们折叠进列表底部一个 `<details>`（摘要「已归档 N 项」），展开后点行照常选中。`_scan_output` 把 `output/archive/` 当归档区单独扫（不再当成一个条目，`archive` 为保留名），`_scan_output_cached` 的 mtime 签名覆盖归档区，`_work_of_name` 只额外放行 `archive/<条目>` 这一种两级名字（`archive` 本身、更深层、`..` 全拒），`/del` 清理根目录散视频只对活跃条目生效（删归档条目不再误删 `output/` 下的同名散视频）。涉及 `jpsub/workdir.py`、`jpsub/home.py`、`jpsub/web/home.{html,js,css}`、`tests/verify_workdir.py`（A7 共 32 项：删顶层视频含产物、子目录与根散视频保留、保留工作文件、移动/反归档、同名不覆盖、列表标记与列表名校验、`/archive` 与 `/unarchive` 端点往返、`GET /list` 字段、归档条目不能跑任务、删归档条目不动根散视频）；文档 [docs/reference/工作目录.md](docs/reference/工作目录.md#archive)、[docs/learn/01-工作目录与权威数据.md](docs/learn/01-工作目录与权威数据.md)、[docs/web-protocol.md](docs/web-protocol.md) 同步。
- **语音对齐接入现有工作流（不新增子命令）**：把 `tools/proto_voice_align.py` 的按屏窗局部语音对齐并入 `jpsub/voice.py`，由 `extract`/`translate`/`run`/批量共用路径自动调用，删除丢弃原型脚本。`voice.rms_frames` 修原正则单空格匹配不到 ffmpeg 元数据行的 bug（真实夹具 `withaudio.mp4` 现在能取到 44 帧）；`align_screens_to_video` 从视频音轨取 RMS，无视频/无音轨返回 `None` 跳过；`pipeline.save_work` 在 `fresh=True` 写回前对齐，保留旧译文时兼容对齐前/后的时间键；`translate` 的 `long=False` 塌回整条与长文展开写回前也对齐，`finish` 把 `extract.video` 补进翻译请求。对齐只改子项起止时间（毫秒取整），不动文本与屏窗；BGM 内子项保持原时间；写回前检查不越屏窗、时长、顺序不重叠，只拦本次新增违规；无视频/无音轨跳过。涉及 `jpsub/voice.py`、`jpsub/pipeline.py`、`jpsub/cli.py`、`tools/precommit.py`、删除 `tools/proto_voice_align.py`；验收新增 `tests/verify_voice.py`（53 项：RMS 解析、语段/BGM、mora/分句、DP 1:1/1:2/2:1/不确定句、对齐与违规、视频跳过/真实音频写回/违规不写回、`save_work` 两种建屏路径、`translate` 关长文与长文展开、`finish` 视频传递与映射），文档 [docs/learn/06-识别链路.md](docs/learn/06-识别链路.md#voice-align)、[docs/reference/工作目录.md](docs/reference/工作目录.md#screens.json)、[docs/reference/流水线子命令.md](docs/reference/流水线子命令.md#translate) 与 `docs/urls.txt` 同步。

### Fixed
- **语音对齐余量盖住后句语音开头**：余量把前句结束时间推到「语音结束 + 0.2」，后句说得很急（语音紧贴、间隔 < 0.4 秒）时前句字幕会压住后句开头（该条屏8#1 结束 `192.611`、后句语音起点 `192.410`，盖住 0.201 秒；那份文件是旧语音结果残留——`align-1/align-2` 备份里屏8#1 语音结束还是 `192.611`，当前 191 项数据重算为 `192.410`，重跑 `align` 即对齐到语音边界）。修：`_pad_spans` 里扩的方向上**遇到邻居的语音边界就停**（起点不早于前项语音结束、终点不晚于后项语音开始），并保底不缩到语音区间内；中点/退让规则不变。该条重跑后 9 处相邻边界全部 `+0.000`（前句结束 = 后句语音起点），无正覆盖；屏8#1 `188.694–192.410`、屏8#2 `192.410–194.690`。涉及 `jpsub/voice.py`、`tests/verify_voice.py`（93 项，新增「后句语音紧贴时前句余量不越过语音边界」）；文档 `docs/learn/06-识别链路.md#voice-align` 同步。
- **语音对齐结果前后各留 0.2 秒余量**：对齐后每个子项在语音时间前后各扩 `_ALIGN_PAD`=0.2 秒（字幕别卡着语音边起落）。只扩对齐过的子项（没有语音时间、保持原时间/BGM 内当锚点的不扩）；扩完夹在屏窗内；同屏相邻两项都扩了就在重叠处取中点（各让一半，例如语段 `1.0–2.0`、`2.3–3.3` → `0.8–2.15`、`2.15–3.5`），只有一方可动时让可动的那方退让（退让后短于 0.05 秒就不退）；余量每次对齐重算不累积（重复 `align` 幂等）。该条实测：屏2#0 `35.480–40.705` → `35.280–40.905`，屏2#1 `41.146–41.866` → `40.946–42.066`，新增违规 0。涉及 `jpsub/voice.py`（`_pad_spans`）、`tests/verify_voice.py`（92 项，新增余量/夹窗/中点/幂等 4 组，另按新契约更新 13 处语音边界期望）；文档 `docs/learn/06-识别链路.md#voice-align` 同步。
- **语音对齐把长句塞进一小段语气停顿**：某条「火星「お前ふざけてんのかコラァ!!拓也とかいうヤツ真面目に仕事しろ!!」」（38 mora，预期 4.8 秒）对齐后只剩 `35.0–35.48`（0.48 秒）——那段其实是「お前」后的语气停顿（34.55–35.41 是 -97.8 dB 静音，屏窗边界 35.0 落在停顿中间）。长句的语音被 0.31 秒的句中停顿切成 1.18 + 0.35 + 2.46 秒三段语段，而 DP 里丢弃一个分句只要 1.0、比塞进 1.18 秒的 1.40 和跨两段的 1.56 都便宜（`_ALIGN_CAP`=1.5 封顶），于是 `drop_c` 丢掉整句，`_fill_gaps` 只查 `>= 0.05` 秒就把它塞进了句前停顿。修：`solve` 的 `1:2` 特例换成通用 **1:k**（最多 `_ALIGN_SPAN_MAX`=4 个相邻语段，每多跨一个加 `_ALIGN_SPAN_PEN`=0.3，跨掉的停顿算进时长）；**丢弃分句代价 `_ALIGN_DROP`=2.0 提到 `cap` 之上**，长分句不再被丢；`_fill_gaps` 加 `c` 参数，分给未匹配子项的间隙短于 `_ALIGN_DUR_RATIO`=0.5 × c × mora(文本) 时该屏整屏放弃（不把长句硬塞进语气停顿）。`violations` 不加「时长 vs 文本预期」——实测加了会把该条 6 项、另一条 1 项（DP 在语段有限下的偏短匹配，0.4~0.5 倍）当新增违规，一票否决等于整条不写回。该条实测：aligned 183 + filled 7 → aligned 190 + filled 0、`same` 12 → 4、屏2#0 由 `35.0–35.48` 变 `35.480–40.705`（5.22 秒，预期 4.80 秒），新增违规 0；另一个有缓存的条目新增违规 0。涉及 `jpsub/voice.py`、`tests/verify_voice.py`（87 项，新增 1:k 跨三段、长分句不被丢、填缝时长下限、长句不落句前停顿回归 4 组）；文档 `docs/learn/06-识别链路.md#voice-align` 同步。
- **读图/OCR × long 四种产物的下游路径**：视觉整读屏（无 `text`）此前会被 `translate` 的长文收尾 `_expand_and_write` 本地拆句改写屏结构——只要缓存里恰有该子项各句的单句键（旧长文翻译/编辑保存过），或未译的多句子项经长文翻译写进单句键，实测 1 个子项被拆成 2 个；现只展开带整屏 `text` 的 OCR 屏，视觉整读屏保持 `screens.json` 子项、译文合并回原条目。译文编辑页 `edit._read_rows` 的 `sents`（长文展开逐句译文）同因：原先对视觉整读屏也查缓存单句键（视觉整读只写整条原文→整条译文），展开后每句都显示 `[[原句]]` 占位（火星条目 194 子项里 32 条多句原文、30 条占位）；现只给带 `text` 的 OCR 屏生成 `sents`，视觉整读屏直接用 `screens.json` 子项。`finish` 在已无待译句时不调用 `translate`，导致显式 `--no-long` 经 `run`/`download`/`extract` 不会把长文产物塌回整条（`translate --no-long` 会）；新增 `_needs_long_collapse` 在显式关长文且 OCR 屏仍是拆句形态时也调用 `translate`。涉及 `jpsub/edit.py`、`jpsub/pipeline.py`、`tests/verify_webapp.py`（编辑长文 sents 2 项）、`tests/verify_pipeline.py`（A19 长文路径 5 项，共 245 项）；文档 [docs/learn/07-视觉整读.md](docs/learn/07-视觉整读.md#vision)、[docs/learn/11-长句三态.md](docs/learn/11-长句三态.md#long-sentences) 同步。
- **语音对齐在有底噪素材上永不生效**：数字静音判据原为「有一帧 <= -85 dB 就算数字静音素材」，实测某条 40822 帧里 81 帧（0.2%）触发 → 整片锁死 -85 dB → `utterances` 并成整片 3 个语段且全落在 BGM 段内 → `speech` 为空 → 打印「音轨全程判为 BGM」不写回，字幕时间全是按字数分摊的（对齐前后子项内语音帧占比同为 0.50）。改成**占比判据**（`voice._digital_silence_ratio`：连续数字静音段 >= 0.10 秒的总时长占全片 >= 3%，实测该条 0.2% 不触发）；带底噪素材（自适应阈值）停顿判据放宽到 `_MIN_PAUSE_NOISY`=0.30 秒（语音内弱音也低于阈值，0.10 秒把一句切碎、语段总时长缩水、c 自估 0.056 → 放宽后 0.12）。另修 `align_screens` 的乱序：DP 丢下的分句保留原时间会与已匹配邻居重叠 → violations 一票否决整次写回，现按屏把间隙按原时长比例填给未匹配子项（`_fill_gaps`，BGM 内子项当锚点不填；间隙不够每项 0.05 秒则该屏不填充，匹配项原样交回 violations），`stats` 新增 `filled`/`dropped_screens`。该条实测：aligned 114 + filled 4、违规 0、语音帧占比 0.50→0.61。涉及 `jpsub/voice.py`、`tests/verify_voice.py`（73 项，新增占比判据/停顿/填缝/首项未匹配回归 4 组）；文档 `docs/learn/06-识别链路.md#voice-align` 同步。
- **归档 UI 改为独立列表 + 验收不再污染真实归档区**：② 里归档条目从「塞在条目表最后一格 `<details>`」改成**独立列表**（`home.html` 的 `details#archwrap` + 自己的 `table#archlist` 表头 名称/选择字幕区/状态，默认收起，展开状态因元素不重建而自然保留），`#list` 的样式规则（th 吸顶、行 hover/选中）扩展到 `#archlist`，`setSel()` 同时高亮两个表里的选中行；`refresh()` 只往两个表里追加行，不再每次重建 details。修 `tests/verify_workdir.py` 的 A7 曾在真实 `output/archive/` 留下 `条目_sm1`（第一版 `WorkDir.archive()` 的归档路径取项目根 `output_root()`，临时目录里的条目被移进了真实归档区；路径改为按条目所在目录推之后不再发生），并加护栏断言「验收不写真实 output/archive」（比对前后目录项），清掉残留的 `output/archive/条目_sm1`。涉及 `jpsub/web/home.{html,js,css}`、`tests/verify_workdir.py`、`docs/reference/工作目录.md`、`docs/web-protocol.md`。
- **归档功能审查修复**：`WorkDir.archive()` 先建归档区再删视频（原先删完再建目录，`mkdir` 失败会视频已删目录没移走）；归档/反归档的错误消息不再带绝对路径（改用中文短原因，`/archive`、`/unarchive` 走 `webapp.clean_text`）；`_need_work` 拒绝归档条目（`translate`/`render`/`edit`/`proofread` 原本会对 `archive/<条目>` 照跑并把产物写进归档区，现报「该条目已归档,先「反归档」再操作」）；`POST /archive` 在该条目还有任务在跑时拒绝（任务参数记进 job 的 `argv`，内联任务记它的工作目录/视频路径，`_busy_for` 比对；否则目录被移走而任务仍在写旧路径）；`/delvid` 改用条目自身名拼视频文件名（列表名是 `archive/<名>` 时原先拼成 `archive/<名>.mp4`，恒报「没找到视频文件」）；主页重建列表时保留归档折叠组的展开状态（原先每次 `/list` 变化都折回去）；`#archlist` 补 `width:100%`；无工作目录的散视频条目点「归档」改报「该条目还没有工作目录,先点「OCR」」。涉及 `jpsub/workdir.py`、`jpsub/home.py`、`jpsub/web/home.{js,css}`、`tests/verify_workdir.py`、`docs/reference/工作目录.md`、`docs/web-protocol.md`。
- **网页定时投稿由填秒数改为日期控件**：主页投稿弹窗的 `updelay` 从 `type=number`（秒）换成 `type=datetime-local`，选发布时刻；`doUpload` 用 `upDelaySecs()` 把控件值换算成从现在起的秒数再提交（非法/已过时刻在提交前 `toast` 拦住，不再静默变成立即发布），`openUpload` 用 `dtLocal()` 把 `/upload-meta` 给的默认秒数（`UPLOAD_DELAY`）向上取整到分钟预填成控件值（0 留空=立即）。`upDelaySecs` 按本地字段构造 `Date` 并回读校验，不依赖 `new Date(字符串)` 的引擎差异，02-30、夏令时缺口等不存在的时刻一律拒绝。CLI `--delay`、`.env` 的 `UPLOAD_DELAY`、`/upload` 的 `delay` 一律保持秒数不变。涉及 `jpsub/web/home.html`、`jpsub/web/home.js`、`tests/verify_page_js.py`（日期控件、换算、预填、非法/已过拦截四条静态断言 + `check_home_delay_js` 用 node 在 TZ=UTC / Asia/Shanghai / America/New_York 下实跑：本地时区构造、已过时刻拒、非法与 02-30 与夏令时缺口拒、`dtLocal` 往返）；文档 `docs/reference/投稿与用量.md`、`docs/learn/18-投稿.md`、`docs/guides/投稿到B站.md` 同步。
- **投稿弹窗里改的前缀不生效（只有点「保存前缀」才算数）**：弹窗提交只传标题，服务端 `upload()` 一律用 `.env` 的 `UPLOAD_PREFIX`，于是「改了前缀没保存」投出去仍是旧前缀，与弹窗里「最终视频标题」预览不一致。现 `upload(prefix=...)` 本次覆盖（`None` 才回落到 `.env`；空串即不要前缀），CLI 加 `--prefix`，`/upload` 把弹窗当前前缀转成 `--prefix`，页面提交带上 `$('upprefix').value`；保存行为不变（只有 `/upload-prefix` 才写 `.env`）。标题组装抽成 `upload.compose_title(title, orig_title, prefix)`（缺省用 info 原标题、前缀不 trim、截 80 字）便于直测。涉及 `jpsub/upload.py`、`jpsub/cli.py`、`jpsub/home.py`、`jpsub/web/home.js`、`tests/verify_upload_local.py`（ComposeTitleTest）、`tests/verify_webapp.py`（A7 前缀传递）、`tests/verify_page_js.py`；文档 `docs/reference/投稿与用量.md`（`--prefix`）、`docs/reference/环境配置.md`、`docs/learn/18-投稿.md`、`docs/guides/投稿到B站.md`、`docs/urls.txt` 同步。
- **已投稿条目重投改为弹窗确认（不再直接禁止）**：原先 `upload()` 见 `upload.json` 即 `SystemExit`、网页 `/upload-meta` 直接报「该条目已投稿过」，只能手动删文件。现 `upload(force=True)` 放行并把旧 `upload.json` 备份到 `.jpsub/backup/`（CLI 加 `--force`，默认仍拦截且提示带 `--force`）；网页 `/upload-meta` 改为返回 `uploaded`（`{bvid,aid,time}`）不再报错，投稿弹窗里提示已投稿，提交时 `confirm` 弹窗确认，确认后才带 `force`（`/upload` 转成 `--force`）。涉及 `jpsub/upload.py`、`jpsub/cli.py`、`jpsub/home.py`、`jpsub/web/home.js`、`tests/verify_upload_local.py`（ReuploadTest）、`tests/verify_webapp.py`（A7 force 传递）、`tests/verify_page_js.py`；文档 `docs/learn/18-投稿.md`、`docs/reference/投稿与用量.md`、`docs/guides/投稿到B站.md` 同步。
- **语音对齐审查修复**：`voice.rms_frames` 加 `-vn`（原先 ffmpeg 连全片视频流一起解码，1080p 长视频每次写回分钟级 CPU）并检查 ffmpeg 退出码；音轨 RMS 帧表缓存在 `.jpsub/voice-rms.json`（视频路径+mtime+size 作键，视频变了自动重取），`align_screens_to_video` 加 `cache_path`、只吞取不到音量的 `SystemExit`（ffmpeg 缺失照常报错）；静音分界按素材自适应——有数字静音帧（<= -85 dB）用 -85 dB 并启用 BGM 判据，没有数字静音帧（真人录音、全程底噪）改用 Otsu 自适应阈值且不启用 BGM 判据，音量分布过窄回退 -85 dB，修「连续朗读/带底噪素材整片判 BGM 而对齐永不写回」；`translate` 的 `_persist` 写回前也对齐；`finish` 不再突变调用方的 `TranslateRequest`（`replace` 出局部对象）；`stats["same"]` 不再重复计入 BGM 内保持项；`_frame_dt` 改相邻帧差中位数；`solve` 的 2:1 切分加零权重保护。涉及 `jpsub/{voice,pipeline,workdir}.py`、`tests/verify_voice.py`（62 项，新增自适应阈值、缓存命中/失效、`_persist` 对齐、`finish` 不突变）；文档 [docs/learn/06-识别链路.md](docs/learn/06-识别链路.md#voice-align)、[docs/reference/工作目录.md](docs/reference/工作目录.md#screens.json) 同步。
- **语音对齐三处边界修正**：`voice._frame_dt` 统一 `utterances`/`bgm_spans` 末帧时长，`bgm_spans` 不再固定 23.22ms；整段音轨判为 BGM 时 `align_screens_to_video` 返回 `applied=False` 的统计并提示「音轨全程判为 BGM，保持原时间未写回」，不再静默返回 `None`；`pipeline.save_work` 保留旧译文时先试对齐后键，原文不符再回退对齐前键，避免新键存在挡住旧键。涉及 `jpsub/voice.py`、`jpsub/pipeline.py`、`tests/verify_voice.py`；验收 `verify_voice` 56 项。

### Changed
- **④ 任务区自动跟随最新一条**：`renderJobs()` 原先重建前后只做「保存/恢复滚动位置」，现在——新任务出现（`j.n` 比上次大，或首次渲染）或用户本来就停在底部时滚到底显示最新一条；用户自己往上翻了就守住他的位置不抢（重建前记 `scrollTop`，重建后原样写回）。实测：首帧 10 条滚到底、用户滚到 0 后同数量重渲染保持 0、新增第 11 条自动回到底。涉及 `jpsub/web/home.js`。
- **视觉整读批大小按长文三态分档（非长文 20 张一批）**：非长文模式一屏只有一句、输出短，图片多，每批改 20 张（新增 `VISION_BATCH_IMAGES_SHORT`）；长文模式一屏多句、输出长，仍 `VISION_BATCH_IMAGES`=4。按批图数放大的输出上限新增封顶 `VISION_OUTPUT_TOKENS_MAX`（8192），20 张×1000 会超多数端点的 `max_tokens` 上限。长文判定抽成 `pipeline.long_mode`（显式 `--long/--no-long` 优先，未指定按 `TAG_LONG`），翻译与视觉整读共用；`ExtractRequest` 新增 `long`，`extract` 子命令加 `--long/--no-long`。涉及 `jpsub/vision.py`、`jpsub/pipeline.py`、`jpsub/settings.py`、`jpsub/cli.py`、`.env.example`、`docs/reference/环境配置.md`、`docs/reference/流水线子命令.md`、`docs/learn/07-视觉整读.md`、`tests/verify_vision.py`；验收 `verify_vision`（新增 `test_batch_size_by_long`）。
- **主页 ① 首行折行改按 flex-basis 判定**：折行判定在 flex 收缩之前，原先 `#url` 的 `min-width:90`、`#locline` 的 `min-width:100` 都是 basis 级下限，窗口稍窄就留着一大片空白把「识别/长文」整组挤到第二行。现 `#url`、`#locline` 改 `flex:1 1 0`（可缩到 48px/0），`#wf`/`#long` 改 `flex:0 1 72px`（可缩到 52px），首行 `.sec.tight` 间距收到 4px，`本地视频` 标签缩成 `视频`。实测视口 1400/1100/1000（面板 659/509/459px）都是单行不溢出，只有面板窄于 459px 才折行。涉及 `jpsub/web/home.{html,css}`。
- **主页去掉顶部状态条、② 表头改静态一行**：`#bar`（选中项 + 运行中任务）连同 `syncBar()` 与它的 CSS 一起删掉；② 两表的表头从「粘在滚动容器里的 sticky th」搬到滚动区外面（`#listhead` / `#archlisthead` 各一张表），因为 sticky 表头会盖在滚上来的行上。列宽用两边同源的 `<colgroup>`（44%/26%/剩余），`home.js` 的 `refresh()` 清空重建行时要连 `COLS` 一起补回，否则列宽退回等分；表头容器也 `scrollbar-gutter:stable`，与下面滚动区留同一条滚动条宽度才对齐；`td` 加 `overflow-wrap:anywhere`，字幕区值（`0.0944:0.0111:0.0109:0.0094`）整串无空格，固定列宽后会溢出到「状态」列叠字。展开归档时同时隐藏 `#listhead`（否则两处「名称」表头叠着）。涉及 `jpsub/web/home.{html,css,js}`。
- **主页布局压缩 + 右列与流程区同高**：① 流程删掉 4 条步骤描述 hint、缩短 Debug 与自定义命令 placeholder、脚本 textarea `rows` 10→6，收紧 `.step`/`.sec`/`.row` 间距；`#grid` 从 flex 改 CSS grid 两列，右列（② 工作目录 + ④ 任务）用绝对定位的 `.inner` 脱离文档流，行高只由左列流程决定、右列 stretch 到同高，于是「工作目录 + 任务」之和恒等于流程区高度，`#jobs` 限 `max-height:13vh`；归档区从 `details#archwrap` 换成 `div#archwrap` + `button#archbtn`（`aria-expanded`，`home.js` 的 `toggleArch()`），因为 `details` 的内容被 shadow slot 包一层不是 flex item，里面的列表吃不满高度会溢出压到 ④ 任务区；展开归档时 `toggleArch()` 隐藏 `#listbox`（两个列表抢同一块高度），折叠回来恢复。涉及 `jpsub/web/home.{html,css,js}`。
- **整跑隔离 `HOME` 时透传 `UV_CACHE_DIR`**：`tests/run_all.py` 隔离 `HOME` 后 uv 找不到构建后端缓存，`verify_webapi.py` 的 `uv build` 每次重下 setuptools（42~73s，整跑 190s）。现把 `UV_CACHE_DIR` 指回真实用户缓存（`os.environ["UV_CACHE_DIR"]` 或 `~/.cache/uv`），`verify_webapi` 10.0s、整跑 21 个脚本 33.7s。涉及 `tests/run_all.py`。
- **验收脚本去掉私有符号耦合、中文文案钉死、固定 sleep 与宿主依赖**（上一轮审查列出的中severity 项）：被测的行为单元从私有名转正为公开 API（`ass.wrap_line`、`mask.clamp_strength`/`mask.Picker`、`pipeline.load_ocr_cache`/`save_ocr_cache`/`filter_low_text_spans`/`is_full_frame_crop`/`LOW_TEXT_RATIO`、`sensitive.split_box`/`mask_of`/`vote_lines`/`anchor`/`margin`/`word_boxes`/`line_boxes`/`hit_window`/`char_width`/`pure_ratio`/`ocr_frame_dur`/`short_line_guard`/`segments_from_frames`、`trigger.overlap_ratio`/`MIN_TEXT_RATIO`、`frames.DIFF_SIZE`、`utils.MARKER_FONTS`、`ocr.BaiduOcrEngine.SEP`/`marker_font`/`stitch`、`home.Home`/`edit.Editor`），调用方与验收同步改名；`sensitive.py` 里同名局部变量改 `pad_sec` 免遮蔽。断言改为钉结构与数值：`tests/fixtures/webapp_golden/*/responses.json` 由「逐字节正文」改成「`status`/`ctype` + JSON 结构（文本位 `"<文本>"`）+ `file`/`html_error`」，`verify_webapp.same_shape()` 递归比对；系统提示词只钉 `⟦⟧` 标记、用量汇总只钉「缓内/缓外各自成数」、`deman` 缺 numpy 只钉「点出依赖 + 给装法」、`split` 打印只钉统计各项数值、`voice.violations` 只钉三条各自报出越界数值、`vision` 批量说明只钉帧号区间与图数、`upload.report_delay` 只钉余秒数、`verify_page_js` 的 JS 断言换成结构/正则（并在 `openUpload` 函数体内做，`js_function()` 按花括号截取）。定时断言换事件等待：`verify_webapp.wait_until()`、`verify_webapi` 的 `IDLE` 常量派生等待、`verify_home_timeline` 改断 `app.quitting`、`verify_gui_hardening` 心跳按 `idle.timeout` 派生。环境依赖去掉：`verify_sensitive_words` 的字体查找收成 `cjk_font()`（候选 + `fc-match` 兜底）且缺字体记 `[skip]` 不再算通过、`verify_workdir` 的全仓扫描改 Python 正则不再调宿主 `grep`、`verify_deman_split` 的子进程 env 保留 `HOME`、`verify_webapp` 的 `/api-test` 打桩 `ai.chat` 抛错不再连真 socket。断言补强：`verify_webapp` 术语表用自建程序根 `glossary.txt` 且期望值写死（不再用被测的 `glossary_sub` 算期望、不依赖真实 `glossary.txt`）、`verify_workdir` 比对 edit 行与 fixture 全量一致、`verify_webapi` 静态资源与磁盘逐字节一致、`verify_pipeline` 断 OCR 缓存几何与空屏产物、`verify_trigger` 的合成掩膜性质改 `assert` 前置条件。实现细节断言改结构：`verify_webapp` 用 AST 查 `self.path`/函数内 import、`verify_picker_detect` 只钉「按 `detectN` 增量追加 items」、`verify_upload_local` 删掉与 `verify_bili_vendor` 重复的 `hasattr` 清单。`tests/harness.py` 的 `_precommit()` 由 `exec_module` 整个执行 `tools/precommit.py` 改成 AST 取常量；`tests/smoke_upload_cli.py` docstring 改成实际覆盖范围；`tests/verify_docs.py` 删掉 `legacy_flags` 白名单（旧参数不再静默放过）并把模块级检查收进 `main()`。涉及 `jpsub/{ass,frames,home,edit,mask,ocr,pipeline,sensitive,trigger,utils,webapp}.py`、`tests/*.py`、`tests/fixtures/webapp_golden/*/responses.json`、`docs/web-protocol.md`；验收全量 `tests/run_all.py` 通过。

## 2026-12-21

### Fixed
- **验收脚本不再互相嵌套跑，整跑有唯一入口且逐脚本计时**：原先 `verify_pipeline.py` A7 跑 6 个脚本、`verify_workdir.py` A6 跑 `verify_pipeline.py`、`verify_sensitive_words.py`/`verify_picker_detect.py`/`verify_deman_split.py` 的 A6 又各跑别的脚本，同一脚本一层层重复跑（`verify_pipeline.py` 15.7s 里 15.1s 是它串出来的），整跑 21 个脚本要 72s，还看不出谁慢。现新增 `tests/run_all.py` 作为整跑唯一入口（逐脚本打印耗时、失败只贴最后 12 行、汇总总时长），`TMPDIR` 指到本次跑批的目录退出即清；新增 `tests/harness.py`（`scratch()` = 带 atexit 清理的 `mkdtemp`、`triggers()` = 查 precommit 映射、`optional_dep_missing()` = 按 `OPTIONAL_DEPS` 跳过缺可选依赖的脚本），15 个验收脚本的 `tempfile.mkdtemp` 换成 `harness.scratch`（`verify_gui_hardening.py` 原先 8 个临时目录一个不删），各脚本的交叉整跑改成静态断言「该脚本在 `tools/precommit.py` 映射里」（含删掉随之无用的 `_has_numpy`）；`verify_deman.py` 里与 A4/A15 完全重复的 A9 断言合并为一条；`verify_webapp.py` 的 `check_api_config` 收尾不再重读程序根 `.env`（只还原快照，用户真实配置缺失或损坏不该让验收报错）。静态断言顺带查出 `tests/verify_port_tools.py` 只在别的脚本里被嵌套调用、`tools/precommit.py` 的映射里根本没有它，于是补上 `jpsub/subtitle.py`、`jpsub/ai.py`、`jpsub/cache.py`（→ `verify_port_tools.py` + `verify_pipeline.py`）与 `jpsub/segment.py`（加 `verify_port_tools.py`）四条映射。全量整跑 21 个脚本 72s → 30.6s（`verify_workdir.py` 16.8→0.8s、`verify_pipeline.py` 15.7→2.2s、`verify_picker_detect.py` 10.8→0.8s）。`AGENTS.md`、`tools/precommit.py`、`docs/readme.md` 的整跑入口同步。涉及 `tests/run_all.py`、`tests/harness.py`、`tests/verify_*.py`、`AGENTS.md`、`CHANGELOG.md`、`tools/precommit.py`、`docs/readme.md`。
- **`tests/smoke_upload_cli.py` 会拿真实登录态向 B 站投稿**：登录态真源改成 `.env` 的 `BILI_COOKIE` 后，它原先只隔离了 `HOME`，子进程照样读项目根的 `.env` 拿到真实 cookie，把 2KB 假视频真的上传并拿到 BV 号，还让「未登录提示」「退出码非 0」两条断言反过来失败。现在子进程先 `settings.BILI_COOKIE = ''` 再走 `jpsub.cli.main`，并加「输出出现投稿成功即失败」护栏。同批修掉的还有：`tests/verify_workdir.py` 的恒真断言 `check("A4 服务已关闭", True)` 改端口探活；`tests/verify_gui_hardening.py` A6 缺 fixture 从 skip 改 FAIL；`tests/verify_picker_detect.py`、`tests/verify_sensitive_words.py` 用子进程 `python -c "import numpy"` 探依赖改进程内 `_has_numpy()`；`tests/verify_page_js.py`、`tests/verify_home_timeline.py` 的 `JPSUB_LOG_DIR` 改强制临时目录 + `atexit` 清理（原先 `setdefault` 会写进项目根 `logs/`、临时目录也永不删）；`tests/verify_vision.py` 的提示词路径/缺失报错原先落在恒真断言与不可达的 `except FileNotFoundError`（等于漏测），改成真断言 `_vision_prompt_path` 落程序根、并伪造 `VISION_PROMPT_FILE` 后断言 `_vision_prompt_text` 抛带「读图提示词/程序根」的 `FileNotFoundError`。涉及 `tests/smoke_upload_cli.py`、`tests/verify_workdir.py`、`tests/verify_gui_hardening.py`、`tests/verify_picker_detect.py`、`tests/verify_sensitive_words.py`、`tests/verify_page_js.py`、`tests/verify_home_timeline.py`、`tests/verify_vision.py`；全量 21 个脚本通过（约 68s）。
- **缺可选依赖 `numpy` 时两条 A6 回归断言不再算失败**：`verify_sensitive_words.py` 与 `verify_picker_detect.py` 的 A6 直接跑 `verify_deman_split.py`，没装 numpy 时它失败会跟着把这两条也判红，与 AGENTS「缺 numpy 使 `verify_deman_split.py` 失败不算回归」、`tools/precommit.py` 的 `OPTIONAL_DEPS` 跳过口径矛盾。现两处先试 `import numpy`，缺了就打印 skip 并跳过该脚本（其余脚本照跑）。涉及 `tests/verify_sensitive_words.py`、`tests/verify_picker_detect.py`；验收 `verify_sensitive_words`、`verify_picker_detect` 全过。
- **提交闸门的 ruff 不再碰 vendored `jpsub/bili.py`**：`pyproject.toml` 已把 `jpsub/bili.py` 排除在 lint/format 之外（vendored 上游裁剪，AST 要与 fixture 逐字一致），但 `tools/precommit.py` 把暂存路径显式传给 ruff，ruff 的 `exclude` 对显式路径不生效，于是改了 `bili.py` 的提交必被 `ASYNC251`/`TRY002` 两条上游写法拦下、还先被自动修复改了 AST。现 ruff format / check 都加 `--force-exclude`，按 `pyproject.toml` 的 `exclude` 走。涉及 `tools/precommit.py`；验收 `tools/precommit.py` 走一遍暂存 `jpsub/bili.py` 不再报错。

### Changed
- **验收脚本的空闲等待改轮询、服务 poll 间隔缩短**：`verify_webapi.py` 原先固定 `sleep(2.5~3.0)` 等空闲退出、`sleep(0.25)` 轮询退订，整套 81s；现 `Server` 把 `IdleQuit.timeout` 压到 0.4s、SSE `KEEPALIVE` 压到 0.2s，等退出改用纯 TCP 探活的 `_wait_stopped()`（不能打 HTTP `/ping`：请求会刷新空闲计时，越探越不退出）；`verify_webapp.py` 的 idle 断言同样缩阈值、launch 任务改轮询 `done`，`verify_home_timeline.py` 的 2.6s/1.2s 等待同步缩短；各测试的 `serve_forever` 加 `poll_interval=0.05`（`srv.shutdown()` 原先等默认 0.5s，每个 Server 都空耗）。全量 21 个脚本总耗时约 390s → 约 80s（`verify_webapi` 81→10s、`verify_pipeline` 88→15s、`verify_workdir` 89→16s、`verify_picker_detect` 23→11s）。涉及 `tests/verify_webapi.py`、`tests/verify_webapp.py`、`tests/verify_home_timeline.py`、`tests/verify_gui_hardening.py`、`tests/verify_page_js.py`、`tests/verify_picker_detect.py`、`tests/verify_pipeline.py`、`tests/verify_workdir.py`；验收全量脚本通过。
- **验收测试不再依赖本地 `output/` 内容、也不现场生成视频**：`tests/verify_deman.py` 原先扫 `output/*/.jpsub/masks.json` 取十几部全长视频当对照集（约 1.9G，`mask --auto` 逐帧分析 + 108MB 参考片 `maskapply` 整片重编码），结果随本机数据变、耗时以分钟计。现改固化的 `tests/fixtures/media/deman.mp4`（320x240 / 10fps / 8 秒，第 3–6 秒一块 80x80 肤色）自铺 `output/<条目>/` 工作目录与手工基线 `masks.json`，20 项判据（A1–A18：召回、≥50% 面积命中、单条面积上限、手工清单未改、命中/无肤色时段、区间合并、`maskapply` 纯黑覆盖、时长帧率）逐条保留，约 1.2 秒跑完；缺 `numpy` 打印 skip。`verify_deman_split.py`、`verify_gui_hardening.py`（A6 画面尺寸/旋转/音轨）、`verify_pipeline.py`（`_tiny_video`）不再用 `ffmpeg lavfi` 现场造片，改用 `tests/fixtures/media/{deman,plain,rot90,withaudio}.mp4` 与既有的 `tests/fixtures/webapp_golden/mask/clip.mp4`。涉及 `tests/verify_deman.py`、`tests/verify_deman_split.py`、`tests/verify_gui_hardening.py`、`tests/verify_pipeline.py`、`tests/fixtures/media/`；验收 `verify_deman` 20 项、`verify_deman_split` 52 项、`verify_gui_hardening` 55 项、`verify_pipeline`。
- **视觉整读改为一次 4 张一批（`VISION_BATCH_IMAGES`），批失败退回逐帧单发**：原先每帧一次请求，12 帧就要重发 12 轮历史。现 `_read_batch` 把最多 4 帧放进同一条 user 消息、一次请求，`max_tokens` 按图数放大（`MAX_OUTPUT_TOKENS × 图数`，`ai._chat_body` 新增覆盖参数）；校验改成块数必须等于图数（`_check_batch`，单图校验是 count=1 的特例）。整批不合格先按错误原因不带图重排一次，仍不合格就把这轮往返从历史删掉、这一批退回逐帧单发（`_read_frame` 各自重试），过完这批下一批照旧整批发。涉及 `jpsub/vision.py`、`jpsub/ai.py`、`jpsub/settings.py`、`.env.example`、`docs/reference/环境配置.md`、`docs/learn/07-视觉整读.md`、`tests/verify_vision.py`；验收 `verify_vision`（95 项，新增批失败回退用例）。
- **请求体加输出封顶 `max_tokens`**：`_chat` 原先不带输出上限，模型长篇解释会按输出价（`PRICE_OUT`）烧钱；整屏字幕远达不到 1000 token，故新增 `settings.MAX_OUTPUT_TOKENS = 1000`（`.env` 可改，`0` 不发送该参数），请求体构造抽成 `ai._chat_body` 便于校验。涉及 `jpsub/ai.py`、`jpsub/settings.py`、`.env.example`、`docs/reference/环境配置.md`、`tests/verify_port_tools.py`；验收 `verify_port_tools`、`verify_docs`。
- **token 统计与输出统一拆成缓内/缓外**：原先只有 `prompt_tokens` 总数，缓存命中只在翻译末尾与 `usage` 汇总里临时算出，逐请求打印、`--debug` 日志索引与 `data/usage.json` 都没有缓内/缓外之分。现 `aiassist.split_tokens(u)` 统一切分 `(缓内, 缓外, 输出)`：`_chat` 逐请求打印 `输入 缓内X/缓外Y 输出Z`、翻译末尾汇总同格式，`usage.json` 新增 `uncached_tokens`（旧记录由 `prompt_tokens - cached_tokens` 反推），`--debug` 的 `ai.reply` 行加 `cached_tokens`/`uncached_tokens`，`usage_summary` 文案改「缓内/缓外」。涉及 `jpsub/aiassist.py`、`jpsub/ai.py`、`jpsub/utils.py`、`jpsub/settings.py`、`.env.example`、`tests/verify_port_tools.py`、`tests/verify_logs.py`、`docs/reference/投稿与用量.md`、`docs/guides/查用量与成本.md`；验收 `verify_port_tools`、`verify_logs`。
- **统一 `screens.json`：`.jpsub/screens.json` 成为唯一字幕数据文件**：原先 `.jpsub/segments.json` 存原文+译文、`.jpsub/segments.orig.json` 存 OCR 原始分段、`screens.json` 只在视觉整读时出现，语义重叠又得三份一起对。现删掉 `segments.json` 与 `segments.orig.json` 以及 JSON 里的 `comment`/`long` 元信息键，全部改写成屏结构 `{"screens":[{"start","end","text"可选,"segments":[...]}]}`：屏带整屏可见区间（OCR 链路 = 拆句前整条，视觉整读 = 关键帧区间），子项是当前字幕条目（`start`/`end`/`text`/`tr`）。OCR 链路每段一屏且 `text` = 拆句前整屏原文；长文/视觉整读拆句后每屏多子项，视觉整读的屏不写 `text`（模型只给单句）。拆没拆句改由结构判定（`handoff.is_split`，任一屏子项多于一条）；`comment` 只认工作目录 `.jpsub/comment.txt`（请求显式 `comment` 优先）。还原基线不再读原始备份文件：`WorkDir.restore_baseline()` 对有屏 `text` 的屏换回整条原文一条、清译文，对无 `text` 的屏保留子项原文、只清译文。`--no-long`/关长文 = 把有 `text` 的屏子项换回整条原文（视觉整读屏不动）。敏感词打码的整屏区间直接取 `screens.json` 的屏（删 `_screen_spans` 的逐段落屏回退）。`jpsub/handoff.py`（`Screen`/`read_screens`/`write_screens`/`flatten`/`wrap_segments`/`regroup`/`is_split`，删 `read_meta`/`write_meta`/`save_orig`）、`jpsub/workdir.py`（`SCREENS_NAME`、`screens`、`read_screens`/`write_screens`/`restore_baseline`，删 `ORIG_NAME`/`segments`/`segments_orig`/`restore_from_orig`）及 `pipeline`/`edit`/`webapp`/`sensitive`/`subtitle`/`cli`/`home`/`split` 各调用方迁移；旧工作目录在 `read_screens` 里一次性迁移（旧 `long=true` 且有 `segments.orig.json` → 每屏取一条 orig 原文作 `text`、子项按重叠归属；旧 `comment` 落进 `comment.txt`；写完删旧文件）。文档 `docs/learn/`（00/01/06/07/10/11/12/14/16）、`docs/reference/`（工作目录补屏与子项结构、`WorkDir` 方法与 `SCREENS_NAME`，流水线子命令、术语与字幕整理、共享参数改路径）、`docs/guides/`（只生成原文与时间轴、导入与整理字幕、改译文并生成字幕）、`docs/quick-start/cli.md`、`docs/GLOSSARY.md`（屏/子项/备份/还原基线）、`docs/urls.txt`、`AGENTS.md`（R2 备份还原判据、长文三态判据、`handoff.py` 模块描述）同步；验收 `tests/verify_docs.py` 五项全过。
- **`AGENTS.md` 按 agents-md 技能收 `## 模块`**：脚本 `agents_index.py`（新版会对 curated 条目折叠目录）重新生成后只剩 13 个关键模块（`jpsub/` 11 个：bili/cli/deman/handoff/masks/pipeline/sensitive/settings/vision/webapp/workdir，`tools/` 2 个：precommit/sync_biliup），按脚本要求折叠成 `jpsub/`、`tools/` 两级缩进；`--only modules --check` 报 unchanged。`## Docs Index` 不改（逐文件全列按脚本首次输出，用户明令不简化）。行数 160 → 128：技能要求 never exceed 100 与「Docs Index 全列」在本仓库互斥（Docs Index 单节 88 行：docs 61 + 目录 4 + `archive/` 展开 18 + 根文件），按用户指令保索引；另说明脚本 `--only docs --check` 仍报 `archive/` 子项重复（脚本对「块内目录行 + 已展开子项」重复收集）。
- **`AGENTS.md` 删去 docs 已覆盖的红线与验收细节**：硬约束删 R5（网络/外部工具与 Python 版本，属 `docs/learn/03-运行环境与代理.md`）、R11（Web 协议细节，属 `docs/learn/20-网页协议.md`）、R12（bili 基线与移植，属 `docs/bili-maintenance.md`）及各条里的实现细节（备份目录、`--crop` 参数列表、错误 JSON 形状、`[[原句]]` 等），余 R1/R2/R3/R4/R6/R7/R8/R9/R10/R13 缩为一句判据，编号不重排（5/11/12 空缺）。验收删去环境解释（系统缺 `pysubs2`）、内部映射名 `MODULE_TESTS`、`jpsub/bili.py` 不 lint 与 `smoke_upload_cli.py` 不进门禁、指向 `docs/bili-maintenance.md` 的链接（Docs Index 已有），只留三行指令。涉及 `AGENTS.md`；验收 27 个相对链接的文件与锚点存在、`tests/verify_docs.py` 五项通过（`AGENTS.md` 160 行）。
- **`AGENTS.md` 重排：索引交给 `docs-sync/scripts/agents_index.py` 生成，硬约束与验收压到最短**：`## Docs Index` 改为脚本逐文件列出（`docs/agents/` 3 页、`learn/` 24 篇、`guides/` 18 篇、`reference/` 9 篇、`quick-start/` 2 篇、`GLOSSARY.md` / `docs-checks.md` / `bili-maintenance.md` / `web-protocol.md`，加块内既有路径 `archive/` 展开的 18 项），替代原手写折叠行。原「架构地图」（入口/数据流/依赖方向/外部边界/常见落点）与「场景 → 落点」表换成脚本生成的「## 模块」节（`jpsub/` 含 `web/` 前端文件、`tools/` 3 个、`archive/ocr_paddle.py`）。删去红线分类小标题（落点/资源与工具/翻译与打码/协议与上游）、「## 其余」（两条并入硬约束首行）与「## Agent skills」节（`.scratch/<feature>/` 与五个 triage 标签串只留在 `docs/agents/` 三页）。硬约束 R1–R13 一行一条最短判据（编号不变、链接标签为锚点名、目标路径不变），验收命令 6 条压到 3 条；`tests/verify_workdir.py` A5 断言随索引形态改查 `- 工作目录.md` 与 `- 01-工作目录与权威数据.md`。涉及 `AGENTS.md`、`tests/verify_workdir.py`；验收 `agents_index.py --only modules --check` 报 unchanged，`tests/verify_docs.py` 五项通过，`AGENTS.md` 相对链接的文件与锚点逐个存在；`--only docs --check` 不通过，原因是脚本对块内 `archive/` 目录行与其子项重复展开（技能脚本自身行为，未改）。
- **删除 `docs/` 根的 16 个归档跳转桩**：`install/settings/home/edit/mask/cli/vision/upload/batch/faq/perf/workdir/webapp/bili/deman/update.md` 只是一行「正文见 archive/」的跳转页，留着会让人顺着旧路径读到历史说法。现直接摘掉这 16 页，去向登记进 `docs/urls.redirects.txt`（页面级 16 条，原有锚点重定向保留），`docs/urls.txt` 作为已发布清单不动。`tests/verify_docs.py` 去掉 `LEGACY` 概念（links 只查 CANON + archive 正文，redirects 只判离开清单的页面有去向）。指向桩的链接改指当前页或 `archive/`：`docs/readme.md`、`docs/quick-start/cli.md`（安装准备）、`docs/learn/07-视觉整读.md`、`docs/guides/视觉整读.md`，仓库根 `README.md` 的文档目录表改列 quick-start / guides / reference / learn / AGENTS / archive；`AGENTS.md` 的 Docs Index 同步说明。读旧页正文做断言的验收改读 `archive/mask.md`（`verify_sensitive_words`、`verify_deman_split`、`verify_picker_detect`），`verify_workdir` 的 A5 改查 `docs/reference/工作目录.md` 与 Learn §1；代码与脚本注释里的 `docs/cli.md`/`vision.md`/`bili.md`/`upload.md` 指针改指 `archive/` 或对应的 `docs/learn/*`、`docs/bili-maintenance.md`。涉及 `README.md`、`AGENTS.md`、`docs/docs-checks.md`、`docs/readme.md`、`docs/quick-start/cli.md`、`docs/guides/视觉整读.md`、`docs/learn/07-视觉整读.md`、`docs/urls.redirects.txt`、`tests/verify_docs.py`、`tests/verify_workdir.py`、`tests/verify_sensitive_words.py`、`tests/verify_deman_split.py`、`tests/verify_picker_detect.py`、`jpsub/ai.py`、`jpsub/bili.py`、`jpsub/cli.py`、`jpsub/upload.py`、`jpsub/vision.py`、`tools/sync_biliup.py`；验收 `tests/verify_docs.py` 五项通过、`verify_workdir.py` 123 项、`verify_sensitive_words.py` 84 项、`verify_picker_detect.py` 73 项（唯一失败是 `verify_deman_split` 因缺 numpy，属可选依赖）。

### Fixed
- **视觉整读批重排成功后删掉错答与纠正提示**：`_read_batch` 首次整批不合格、无图重排成功后，原先错答 + 修正提示两条留在历史（后续每批都要重发、还示范错格式）；现与单帧路径一致只留「本批图 + 最终回答」，并补测 `test_batch_retry_success`（4→0→4 图、重排 `max_tokens` 同样乘图数、8 帧回填、历史里无错答/纠正）。涉及 `jpsub/vision.py`、`tests/verify_vision.py`；验收 `verify_vision` 99 项。
- **视觉整读的历史占位不再重复叠加（提示词缓存每轮全失效的根因）**：`_drop_old_images` 原先对已换成占位文本的 user 消息再追加一次「(这一批的图片已省略,顺序不变)」（该消息 content 仍是列表），第 n 轮时第 1 帧的占位句已重复 n-2 次，每轮历史前缀都在变，缓存只剩不变 system 段命中、缓外随帧数线性涨（12 帧日志缓外 361→3869）。现只替换仍含 `image_url` 的 content；`tests/verify_vision.py` 加断言（4 帧请求里占位句恰 2 处）。涉及 `jpsub/vision.py`、`tests/verify_vision.py`、`docs/learn/07-视觉整读.md`；验收 `verify_vision`。
- **视觉整读缺每张图的开始/结束时间：打码「按整屏算时间」拿不到整屏区间**：读图模型把一屏拆成单句后，单句段的时间只是按字数分摊的秒数，而画面上的文字在整屏（关键帧区间）期间一直可见。现 `pipeline.vision_segments` 在选完关键帧后就用 `select_keyframes` 的 `spans` 生成屏结构：一屏（一关键帧）一条，屏自己带开始与结束时间，读图模型给的单句字幕作为屏的子项（各带起止秒，不拼回整条原文），默认写进 `.jpsub/screens.json`（`handoff.Screen` / `write_screens` / `read_screens`，`WorkDir.screens` / `save_screens`）；`segments.json` 与 `segments.orig.json` 保持原样。顺带修 `vision_segments` 里 `t0` 被帧起点覆盖导致用时打印错。`sensitive._screen_spans` 先读 `screens.json` 的屏区间（不看 `long` 标记，非长句模式同样生效；每段须整段落在某屏内，同句跨相邻屏合并过的段退回段边界），长句模式仍读 `segments.orig.json`；OCR 链路重识别写完新 `segments.json` 时清掉旧 `screens.json`（不拿上一次的时间轴打码）。涉及 `jpsub/handoff.py`、`jpsub/workdir.py`、`jpsub/pipeline.py`、`jpsub/sensitive.py`、`tests/verify_vision.py`（屏结构两条、screens.json 落盘与换链路清理）、`tests/verify_sensitive_words.py`（A9 屏区间四条，其中一条即非长句视觉整读）、[docs/learn/07-视觉整读.md](docs/learn/07-视觉整读.md#vision)、[docs/learn/16-打码.md](docs/learn/16-打码.md#mask)、[docs/reference/工作目录.md](docs/reference/工作目录.md#screens.json)。

### Added
- **译文调整器长文模式按屏折叠显示**：勾「长文」且有屏信息时（视觉整读的 `screens.json`、长句模式的 `segments.orig.json`，`edit._read_screens` 读出来随 `/api/boot` 的 `screens` 字段给页面），字幕按屏显示：每屏一条表头（屏的可视区间 + 句数 + 首句摘要），默认折叠；点表头跳到屏开始，点 ▸ 展开屏内字幕，当前字幕在折叠屏里时高亮屏表头并把列表停在表头，新增行落进折叠屏自动展开那屏；折叠/展开用锚点保持滚动位置。`segments.json` 与保存链路仍是平铺单句段，不勾「长文」或没有屏信息时逐行平铺照旧。涉及 `jpsub/edit.py`、`jpsub/web/edit.js`、`jpsub/web/edit.css`、`jpsub/web/edit.html`、`tests/verify_webapi.py`（boot 屏字段三条）、[docs/learn/14-译文编辑.md](docs/learn/14-译文编辑.md#edit)。

### Added
- **译文调整器字幕列表可切换嵌套/平铺显示**：原先是否按屏折叠绑定「长文」勾选（拆过句时每屏折叠成表头，未拆时逐行），想平铺看全文得清掉长文勾选、连带改翻译拆句。现新增「列表:嵌套/平铺」单一按钮（`jpsub/web/edit.html` 顶部固定按钮组 `#topbtns` 里、退出按钮左侧的 `#vbtn`）：嵌套按屏折叠成表头（点 ▸ 展开），平铺全部字幕逐条显示；默认按 `screens.json` 屏结构定——任一屏子项多于一条（`/api/boot` 的 `long`）默认嵌套，每屏只有一条默认平铺；切换只改显示，不动 `rows`/数据/长文勾选，滚动按同一字幕或所属屏对齐（`jpsub/web/edit.js` 的 `nested`/`syncViewBtn`/`buildView`，`jpsub/web/edit.css` 的 `#topbtns`；新增行自动展开折叠屏只在嵌套时生效）。文档 [docs/learn/14-译文编辑.md](docs/learn/14-译文编辑.md#edit) 与页面提示同步。

### Changed
- **译文调整器嵌套视图随播放自动展开当前屏**：原先播放到折叠屏里的句子时只把该屏表头高亮并滚到表头，字幕行看不见，得手动点 ▸。现 `scrollList` 在当前行不在列表里且处于嵌套视图时，先展开该行所属的屏（`scrIdxFor` 取重叠最长的屏）再滚到该行，播放与 `setT` 跳转都生效（`jpsub/web/edit.js`）；文档 [docs/learn/14-译文编辑.md](docs/learn/14-译文编辑.md#edit) 与页面提示同步。

## 2026-12-20

### Fixed
- **视觉整读改为一图一请求、逐帧校验、失败不带图只给错误原因重排**：多图一批时模型少一块/并块就得整批重来，提示词加拆句规则还会让模型在块内插空行（10 图实测拆成 53 块），白花 token。`vision._Reader._read_frame` 现每次只送 1 张图，`_check_single` 立即校验（恰好 1 块、原文/译文逐句数量相等且非空、无字幕标记不与字幕行混用）；不合格不重发图，只把具体错误原因作为文本让模型重排上一稿，仍不合格删掉整段并跳过；重试成功只保留本帧图与最终回答。删除 `VISION_FRAMES_PER_REQUEST`（`jpsub/settings.py`、`.env.example`、[docs/reference/环境配置.md](docs/reference/环境配置.md#.env)），恢复精简原版 `prompts/vision.txt`；`parse_blocks` 块内原文行/译文行分别按出现顺序配对（兼容整块先列完原文再列译文，旧写法只留最后一句译文）。涉及 `jpsub/vision.py`、`prompts/vision.txt`、`tests/verify_vision.py`、[docs/learn/07-视觉整读.md](docs/learn/07-视觉整读.md#vision)、[docs/guides/视觉整读.md](docs/guides/视觉整读.md)。
- **视觉整读的「重新OCR翻译」把自带译文再让文本 AI 重翻一遍**：`run --force` 把 `translate.force` 传给 `finish`，而视觉整读识别时已一次给出原文+译文，于是 90 条自带译文的段又被长文模式拆成 140 个单句全量重翻（日志 `logs/home-20261220.log` 21:17 段：`待翻译 0 句` 后 `长文模式:89 条原文拆成 140 个单句…并发翻译`，命中4736 未命中13563 token），并覆盖读图模型的译文。现 `pipeline.finish` 在 `req.extract.vision` 时把 `translate.force` 置 False：force 只重跑识别，自带译文算已译；视觉模型漏译的句子仍由 `has_pending` 兜底走文本翻译；OCR 路线的 `run --force` 保持全量重翻，`jpsub translate --force` 仍可显式重翻视觉产物。涉及 `jpsub/pipeline.py`、`tests/verify_pipeline.py`（A14 新增视觉整读两条：全已译不重翻、缺译句只兜底不重翻）、[docs/learn/07-视觉整读.md](docs/learn/07-视觉整读.md#vision)、[docs/learn/10-翻译与缓存.md](docs/learn/10-翻译与缓存.md#translation)。
- **视觉整读块数对不上时重问不带图、错答留历史**：2026-12-20 日志（`logs/home-20261220.log`）里第 1–20 帧与第 11–20 帧连续「块数对不上，拆半重读」，失败回复 completion 2826–4893 token 且原样留在对话历史里，prompt 从 5722 涨到 23412。`vision._Reader._read_chunk` 现改为：失败往返整段从 `messages` 删掉后再重问（不错答示范、不涨 token），重问与首次一样带上同一批图（只发文字模型看不见画面只能复读）；`_drop_old_images` 从 `_ask` 挪到解析成功后，失败路径不再提前把上一批原图换成占位文本。涉及 `jpsub/vision.py`、`tests/verify_vision.py`（`test_split_retry` 改断言重问带 4 张图并新增两条历史清理检查）、[docs/learn/07-视觉整读.md](docs/learn/07-视觉整读.md#vision)。

### Changed
- **视觉整读块数对不上少浪费 token + `--debug` 落盘每次 AI 完整回答**：2026-12-20 22:54 日志里 20 帧批次两次尝试（prompt 6439+6438，completion 4272+5456）都对不上、拆成 10+10 后一次通过，整批重问纯属白花。默认 `VISION_FRAMES_PER_REQUEST` 由 20 降到 10（`jpsub/settings.py`、`.env.example`、本地 `.env`、[docs/reference/环境配置.md](docs/reference/环境配置.md#VISION_MAX_SIDE)）；`vision._Reader._read_chunk` 多帧块数不符时不再整批原地重问，直接对半拆读（temperature=0 下同一批图多半还是同样错），只有单帧保留一次带图重问；`vision.parse_blocks` 把单独的帧号/序号行（`第 3 帧`/`#3`/`3.`）与 `---` 分隔线当块边界，剥掉字段行编号前缀（`1. S:...`），且只有出现过 `S:/T:/0` 的块才算一帧——乱答文字不再被误当「无字幕帧」（原先 `乱答一气` 配 1 图会被解析成空块）。新增 `utils.debug_ai_reply`：`--debug` 时每次 AI 回答全文落 `logs/debug/ai-<日期>-<run>-<序号>.txt`，JSONL 记 `stage=ai evt=reply` 索引（文件路径、模型、token 用量、本批图片数、请求摘要），`ai._chat` 调用；关闭 debug 零开销。涉及 `jpsub/vision.py`、`jpsub/utils.py`、`jpsub/ai.py`、`tests/verify_vision.py`、`tests/verify_logs.py`、[docs/learn/07-视觉整读.md](docs/learn/07-视觉整读.md#vision)、[docs/guides/视觉整读.md](docs/guides/视觉整读.md)、[docs/learn/23-危险操作与调试.md](docs/learn/23-危险操作与调试.md#safety)、[docs/reference/共享参数.md](docs/reference/共享参数.md#--debug)、[docs/guides/debug复盘.md](docs/guides/debug复盘.md)。
- **AGENTS.md 写明「每轮改动后直接 commit」由钩子自动跑 ruff/验收**：提交前闸门早已就位（`core.hooksPath .githooks` → `tools/precommit.py`，ruff format/check 定点修复 + 按 `MODULE_TESTS` 映射跑相关 `tests/verify_*.py`），但 AGENTS.md 只描述了闸门本身、没写工作方式，于是每轮改完仍会手工先跑一遍验收再提交。现「验收命令」新增一条：改动做完就 `git commit`，ruff 与相关验收由钩子自动跑，不手写一遍、不加 `--no-verify` / `JPSUB_SKIP_TESTS=1` 绕过，报错就修完重新 `git add` 再 commit 直到 `[pre-commit] ok`；同节的闸门说明补「已启用（仓库本地配置）」。涉及 `AGENTS.md`。
- **视觉整读拆句交给读图模型，删本地 `split_translated` 后处理**：原先视觉整读产出后按本地拆句（`ExtractRequest.vision_split`、`--vision-split`/`--no-vision-split`）把整条译文切成单句段，模型看不到自己译文会被怎么切，长句还是拆不准。现 `prompts/vision.txt` 的输出契约改为「块内按句拆」：一屏多句就在同一块里输出多组原文/译文，拆句规则（按句末标点与引号边界拆、引号内不拆、去空白不足 4 字并入相邻句优先前句、合并超过 26 字仍分开）写进契约。`vision.parse_blocks` 返回每块句对列表 `[[(原文, 译文), ...], ...]`，`read_translate` 返回 `{帧下标: [(原文, 译文), ...]}`（无字帧是空列表）；`vision-cache.json` 改存逐帧句对列表，旧格式（整帧一条 `[原文, 译文]`）读时当成一句。`pipeline.vision_segments` 删除 `_attach_tr`/`bisect` 匹配与本地拆句：同帧多句用 `_distribute_dur` 按字数分该帧区间，相邻帧同句合并成段，并把自带译文写进翻译缓存；`run --vision` 后的体积统计与 `pending_texts` 兜底余下的漏译句不变。移除 `ExtractRequest.vision_split` 与 CLI 的 `--vision-split`/`--no-vision-split`（`jpsub/pipeline.py`、`jpsub/vision.py`、`jpsub/cli.py`）。涉及 `tests/verify_vision.py`（parse/read 返回结构、缓存新旧格式、多句帧 `test_multi_sentence_frame`、删 `test_attach_tr`）、[docs/learn/07-视觉整读.md](docs/learn/07-视觉整读.md#vision)、[docs/learn/11-长句三态.md](docs/learn/11-长句三态.md#long-sentences)、[docs/reference/术语与字幕整理.md](docs/reference/术语与字幕整理.md#split)。
- **视觉整读的输出标记改用单字母省 token**：每帧输出里除正文外的汉字（「原:」「译:」「空」）都是白花 token。契约改为 `S:` 原文、`T:` 译文、`0` 表示这一帧没有字幕，并要求除正文外只用这些标记与最少换行（不写多余空格、不用全角冒号）；解析的正则同时认新单字母与旧汉字写法（`原/原文/译/译文/空/无字幕/0`），旧缓存不受影响。`_batch_note` 与重问提示同步改短标记（`jpsub/vision.py`、`prompts/vision.txt`）。附带修一处 `pipeline._flush`（`jpsub/pipeline.py:488`）仍按单句对解包 on_batch 值、与新句对列表契约不符会写坏缓存的问题，并补 `tests/verify_vision.py` 的 `test_vision_segments_flush` 与 on_batch 回调断言；验收 `tests/verify_vision.py` 72 passed、`tests/verify_pipeline.py` 236 项、`tests/verify_docs.py`、`ruff` 全过。

## 2026-12-13

### Fixed
- **投稿被拒时只剩一个错误编号，定时余量看不见**：`bili._safe_response_status` 只回 `code`/`OK`，B 站 把拒稿原因放在 `message` 里，于是 2026-12-13 sm39570116 那次投稿只留下 `{'code': 21173}`，无从判断是定时、标签还是分区。现保留 `message`（压平空白、截断 200 字，接口文案不含 cookie），报错与日志直接给出原因。另在提交前新增 `upload.report_delay()`，打印「定时距提交剩多少秒」——`apply_delay` 的基准是开传时刻，线路探测 + 上传 + 封面会吃掉几秒到几十秒，那次填 7200 秒、提交时只剩 7194 秒。**只报数、不改用户选的定时**：`DELAY_MIN` 仍是 5 分钟、只用于越界提示。`21173` 随后由 2026-12-13 06:55 那次投稿的 `message` 证实为「发布时间离当前时间必须≥2小时且≤15天」——那条限制属于旧提交接口 `/x/vu/web/add`，见下一条 v3 迁移。涉及 `jpsub/bili.py`、`jpsub/upload.py`、`jpsub/web/home.html`、`docs/reference/投稿与用量.md`；验收 `tests/verify_upload_local.py` 新增 `report_delay` 两条（报 7194 秒且不改 `data.dtime`、0 不输出），`verify_upload_local` 21 项、`verify_bili_vendor`、`verify_docs` 全过。
- **占位形态收敛成唯一一种 `[[原句]]`，修「夹着占位块的译文被当成已翻译」**：原先 `[[未译]]`（整条没译）、`[[原句]]`（长文单句失败）、`[[原文]]`（整条一句没译成）三种占位并存，`handoff.is_bad_tr` 只按固定标记判，于是「译甲[[マジ?]]译乙」这种夹着本条原文的译文被判成已翻译，续翻不补、字幕里直接漏出日文。现在删掉 `handoff.UNTRANSLATED_MARK`，新增 `orig_mark(src)`/`is_placeholder`/`has_own_placeholder(text, src)`：占位块里放的就是该条原文，`is_untranslated` = 空或整段占位，`is_bad_tr(text, src=None)` 追加「夹着本条原文或其某一句的占位块」判据。`pending_texts`/`resolve`/`cache.get`/`pipeline`（`_persist`、`long_translate`、`expand_long_segments`、缓存种子、`_on_item`）/`home` 未译计数/`edit` 的读写（新增 `unt` 字段）全部改成 src 感知；`ai.py` 失败处一律写 `orig_mark(src)`，`_finish` 把模型按契约写的 `[[未译]]` 归一成 `[[原句]]`；前端 `jpsub/web/edit.js` 去掉写死的 `'[[未译]]'`，改用 `r.unt` + `MARK(src)`（`jpsub/handoff.py`、`jpsub/pipeline.py`、`jpsub/ai.py`、`jpsub/cache.py`、`jpsub/edit.py`、`jpsub/home.py`、`jpsub/web/edit.js`、`jpsub/web/edit.html`）。文档 [docs/learn/10-翻译与缓存.md](docs/learn/10-翻译与缓存.md#placeholders)「三种占位」改为「占位只有一种」，01/11/14 三页同步。
- **拆句拆出两三字闪现字幕**：`マジ?それってお誘い?` 会拆成「真的吗？」「那是邀请？」两条各 0.5 秒的字幕，读不了也翻译不好。新增 `handoff.merge_short_sents(parts)`：去空白后不足 `MERGE_MIN_CHARS=4` 字的句子并入相邻句（同长优先前句），合并后超过 `MERGE_MAX_CHARS=26` 字时宁可仍分开；只按日文侧合并——译文侧合并试过并撤回，会把「拓也！」这类独立感叹句并进下一句。在 `split.split_translated`、`pipeline.long_translate`、`expand_long_segments`、`edit._read_rows` 的 `split_sents` 之后统一调用，保证缓存键一致（`jpsub/handoff.py`、`jpsub/split.py`、`jpsub/pipeline.py`、`jpsub/edit.py`）。文档 [docs/learn/11-长句三态.md](docs/learn/11-长句三态.md#long-sentences) 与 [`split`](docs/reference/术语与字幕整理.md#split) 补阈值说明；`tests/verify_split.py` 样本改成长句并新增碎句合并用例（43 项）。

### Added
- **投稿提交改走 v3：定时下限回到创作中心页面的 5 分钟**：旧提交接口 `/x/vu/web/add` 对 `dtime` 一律要求「距提交 ≥2 小时」（`message` 原文「发布时间离当前时间必须≥2小时且≤15天」），而创作中心投稿页同一开关写的是「最早 ≥5 分钟」——页面走的是 `/x/vu/web/add/v3`。`bili.submit_web` 现改打 v3 并显式带毫秒 `t` 与 `csrf`，payload 与旧接口同构（upos 的 `filename` 在 `videos[]`，`upload_file` 已填）。实测 2026-12-13 用 `--delay 3600`提交成功（BV1CvyMz4E9B，`dtime` +3594 秒），证明 5 分钟下限由 v3 承载、`DELAY_MIN` 取 5 分钟与页面一致。涉及 `jpsub/bili.py`、`jpsub/upload.py`、`tests/verify_bili_parity.py`（提交请求 URL 不参与逐字段对拍，表单仍全比）、`docs/bili-maintenance.md`「有意改写」、`docs/learn/18-投稿.md`、`docs/reference/投稿与用量.md`；验收 `verify_bili_vendor`、`verify_bili_parity`、`verify_upload_local`、`verify_docs` 全过。
- **拆句与翻译分离：本地 `jpsub split <work>` + 视觉整读自动拆句**：新增 `handoff.split_tr`（中文句末切句，碎标点并入前句）与 `jpsub/split.py` 的 `split_translated(segs)`——复用 `pipeline._distribute_dur`，判据改为「引号原子 + 单调对齐」：原文等数是特例，原子不足则整条保留（`skipped`），原子富余用单调 DP 按累计字数比例归属（`aligned`），切点不进引号、不改动译文字符；原先的等数判据会漏掉译文比原文多句的整屏段。返回 `segments/expanded/skipped/sentences/aligned` 统计。`jpsub split <work> [--dry-run]` 读 `segments.json` 后拆句、有变化才写回并自动备份（R2），dry-run 只打印。`ExtractRequest.vision_split`（默认开，CLI 显式 `--no-vision-split` 关闭）让视觉整读产出后本地拆成单句段，整条与单句译文映射都进缓存。新增 `tests/verify_split.py`（38 项：切句/引号原子与单调对齐/拼接还原/时间/跳过/幂等/零时长边界/122 字整条样本/CLI 三类统计与 orig 不变），`verify_pipeline.py` 231 项全过；文档术语页 entry、概念页说明与 `urls.txt` 锚点同步。

## 2026-12-12

### Added
- **ruff 接入 + pre-commit 闸门**：`pyproject.toml` 加 `[tool.ruff]`（py314/88）与 `ignore = ["PLW1510"]`（子进程调用普遍自己判 returncode），`ruff==0.17.7` 进 dev 依赖，全仓 `ruff format` + `ruff check --fix` 后零告警；`jpsub/bili.py` 因 vendored AST 必须与 fixture 一致（R12）整文件排除在 lint 外。`tools/precommit.py` + `.githooks/pre-commit`（`git config core.hooksPath .githooks` 启用）在提交前对暂存 Python 文件跑 `ruff format` / `check --fix`（修不掉的拦住、已修内容自动 `git add`），再按 `MODULE_TESTS` 映射只跑相关 `tests/verify_*.py`（未映射的 `jpsub/*.py` 回退 `verify_pipeline.py`；不跑会真上传的 `smoke_upload_cli`；缺 numpy 时跳过 `verify_deman_split`）。绕过：`git commit --no-verify` 或 `JPSUB_SKIP_TESTS=1`。顺带修 `verify_bili_vendor.py`：`probe` / `upload_file` 的护栏改造早于清单更新，从 RETAINED 移入 MODIFIED（否则 38 项里 2 项恒红）。
- **工程技能接入：本地 issue tracker、triage 标签、领域文档约定**：`AGENTS.md` 末尾加 `## Agent skills` 块，Docs Index 加 `docs/agents/` 入口。新增三份约定：`docs/agents/issue-tracker.md`（`.scratch/<feature>/` 的 spec 与 ticket 布局、`Status:`/`Blocked by:` 行、wayfinder 的 claim/resolve 流程）、`docs/agents/triage-labels.md`（五个标签字符串与角色映射）、`docs/agents/domain.md`（探查前读 `docs/GLOSSARY.md` 与 `docs/learn/`，按 perfect-docs 的一 home 规则落笔，`docs/adr/` 缺失时静默跳过）。`docs/GLOSSARY.md` 补 10 条字幕与翻译术语（原视频、段、原文、译文、屏、打码条目、长文模式、单句段、续翻、重翻），并注明 `output/<条目>/` 的 `<条目>` 只是路径占位符。`.gitignore` 忽略 `.scratch/`。`docs/agents/` 同时纳入文档检查：`tests/verify_docs.py` 的 CANON 子目录加 `agents`，`docs/urls.txt` 登记 3 页与 4 个锚点。涉及 `AGENTS.md`、`docs/GLOSSARY.md`、`docs/agents/`、`docs/urls.txt`、`tests/verify_docs.py`、`.gitignore`；验收 `tests/verify_docs.py` 五项全过。
- **文档站按 perfect-docs 目标重构为四节子目录**：新增 `docs/index.md`（导航，Quick start 在前）、`docs/quick-start/`（网页/命令行两 mode）、`docs/learn/`（24 个概念按学习图排序、每概念一个稳定锚点、problem-first 弧）、`docs/guides/`（18 个按开发者搜索词命名的任务页）、`docs/reference/`（20 子命令 + `.env` 键 + 共享参数 + WorkDir 逐项 entry，锚点即导出名），另加 `docs/GLOSSARY.md`、`docs/docs-checks.md`。旧 17 篇文档保留为历史细节归档，页顶跳转规范页。
- **文档自动检查 `tests/verify_docs.py`**：对齐 skill 的 5 项 CI 检查（links / cross-links / coverage / examples / redirects）。examples 从 bash 块提取 `jpsub` 子命令与 `--参数` 对 `jpsub/cli.py` 校验，代码改名即失败；cross-links 含「每个 Reference entry 链回 Learn」；`docs/urls.txt` 列全部页面与稳定锚点，`docs/urls.redirects.txt` 登记删去的扁平页去向。运行：`.venv/bin/python tests/verify_docs.py`。

### Changed
- **日志瘦身：按天分文件、一行一条、大字段摘要（`logs/home.log` 871 KB → 约 80 KB）**：实测 6104 行
  871 KB 里只有约 300 行是有效信息——逐帧进度占 22%（`生成掩膜 999/3399` 一个任务就是 3399 行，
  原先只特判了 OCR 帧进度）、`内联任务开始` 占 16%（`home.py:1135` 直接打整个 `RunRequest` repr，
  平均 917 字节/行、含 `progress=<function … at 0x…>` 内存地址）、`操作 …` 占 8%（`home.py:236` 打整个
  body dict，`desc` 含换行时把一条事件劈成 8 行，实测 18 行没有时间戳前缀）、验收脚本噪音占 2%。
  现改为：`utils.home_log()` 统一输出 `时间(毫秒) 级别 [任务] 事件 k=v`；任务生命周期就是 `start` /
  `done` / `fail` 三行（带 `dur=` 耗时，失败带 `err=`/`at=`/最后 5 行输出）；`progress.is_progress()`
  判定逐帧进度（掩膜/OCR 帧/翻译并发/`ffmpeg -stats`）只刷任务状态行、不落盘；`_fmt_req()` 只记非默认
  字段（一行 103 字符）、`_fmt_body()` 压请求体、`_fmt_argv()` 去掉解释器与长参数；biliup 的
  `probe_version=` / `MB/s =>` / `使用…上传` 只在 `--debug` 落盘；窗口进程 `code=0` 退出降级到 debug。
  `--debug` 侧改纯 JSONL（毫秒 `ts` + `run` 标识 + 首条 `meta`），超过 200 字的字符串压成
  `{"len","head","sha"}`、列表超 200 条截断、`traceback`/`stderr` 保留头尾 4000 字，`ocr stitch` 不再
  重复 `run_nopos` 的帧名列表。日志改按天命名 `logs/home-YYYYMMDD.log` / `logs/debug-YYYYMMDD.log`，
  超 5 MB 留一份 `.1`、7 天前清理；新增 `JPSUB_LOG_DIR` 可改目录（验收脚本指到临时目录）。
  落点 `jpsub/utils.py`、`jpsub/progress.py`、`jpsub/home.py`、`jpsub/pipeline.py`（抽帧/识别/翻译/渲染
  结论行补用时）、`jpsub/cli.py`（`set_run_id`）、`jpsub/ocr.py`、`jpsub/mask.py`、`jpsub/web/home.html`；
  文档 [docs/cli.md](docs/cli.md) §17、[docs/home.md](docs/home.md)、[docs/faq.md](docs/faq.md)、
  [docs/webapp.md](docs/webapp.md)；验收 `tests/verify_logs.py`（32 项：按天命名、目录注入、一条事件
  一行、长文本摘要、traceback 头尾、进度/噪音判定、轮转与过期清理）
- **投稿登录态不再派生 `data/cookies.json`：`.env` 的 `BILI_COOKIE` 直接进 `bili.py`**：原先每次投稿都要把 `.env` 那一行解析成 `data/cookies.json`（`upload.sync_cookie_file` + `bili_login.save_cookies`），`bili.BiliBili.login` 只认文件路径。现 `bili_login.cookie_doc()` 在内存里组装同样的文档，`BiliBili.login` 额外接受 dict（传字符串路径时仍是上游行为，外部脚本不受影响），`upload.cookie_doc()` 直接传；`save_login` 只写 `.env`。涉及 `jpsub/bili.py`、`jpsub/bili_login.py`、`jpsub/upload.py`、`jpsub/settings.py`、`.env.example`、`jpsub/web/home.html`；文档 [docs/upload.md](docs/upload.md)、[docs/settings.md](docs/settings.md)、[docs/cli.md](docs/cli.md) §16、[docs/home.md](docs/home.md)、[docs/bili.md](docs/bili.md)；验收 `tests/verify_webapp.py` 的 A5 登录组
- **A3 端点快照不再钉整页字节/二进制哈希**：`tests/verify_webapp.py` 原先对 `GET /` 存 `[len, sha256]`、对 `GET /video` 也存哈希，改一行文案就要手改 fixture，红了也看不出改了什么。现 `GET /` 退出 golden，改由 A4 断言渲染骨架（`<!doctype html>`、`<title>`、`/web/<页>.css|.js`）与 `Content-Type`；二进制响应按 `file` 字段与 fixture 逐字节比对；`hashlib` 与 `sha_len` 分支从该脚本移除。涉及 `tests/verify_webapp.py`、`tests/fixtures/webapp_golden/*/responses.json`
- **文档站收敛：删除 `docs/index.md`，旧文档正文移到仓库根 `archive/`**：导航迁入仓库根 `AGENTS.md` 的 Docs Index（不再维护第二份索引）；16 篇旧文档正文 git mv 到仓库根 `archive/`，`docs/` 根留一行跳转桩，保住 AGENTS 红线里的 `docs/cli.md` 等链接；`docs/readme.md` 去归档横幅恢复为概览页。同步 `tests/verify_docs.py`（CANON 去 index、readme 归规范页）与 `docs/urls.redirects.txt`（21 条离开清单的页面/锚点登记到 AGENTS 或 archive）。
- **前端共用样式层：token + 基础控件 + 同构弹层收进 `jpsub/web/common.css`**：三页原先各自重写
  `button,input,select`、`.sec/.grp/.st/.hint`、`th{position:sticky;background:#1e1e1e}`（`home.css`/`mask.css`/
  `edit.css` 各一份，改一个边框色要改三处）。现三页都先挂 `common.css`，页面 CSS 只留自己的布局；
  颜色/圆角/字体走 `:root` 的 token（`--bg/--surface/--line/--ink/--accent/--warn/--danger`，配色取自字幕白
  与时间轴青绿），主页 7 个弹层的遮罩与卡片改用 `.overlay`/`.dialog`，内联 `style=` 大幅减少。
  `common.js` 同时收拢 `$`/`esc`/`toast`，三页不再各写一份（同名 `const` 在经典脚本里重复声明会直接
  让整页脚本失效）。
- **错误不再用 alert 打断**：`common.js` 新增 `toast()`（`aria-live="polite"`，失败 6 秒、成功 2.6 秒自动消失），
  主页所有「失败:…」「请先…」改走它；不可逆操作仍用 `confirm`，多行文本（翻译用量）仍用 `alert`。
- **主页按真实流水线重排 + 顶部状态条**：① 操作原先把 22 个按钮平铺（`下载并翻译`/`仅下载`/`翻译`/`OCR`/
  `重新OCR` 只差参数，看不出先后），现按 1 下载 → 2 识别 → 3 翻译 → 4 编辑与产出 → 5 分享分组，
  删除区保留红框；顶部新增 sticky 状态条（选中条目 / 运行中任务），滚到 ① 按按钮时也看得见。
  1500 字的帮助正文收进 `<details>`「完整说明」，默认收起。`#grid` 加 880px 断点，窄窗口改单列。
- **编辑页时间轴与选中态改用 token**：`#tl .blk` 四态（普通/hover/当前/未译）改用 `--tl-block/--tl-block-hover/--accent/--tl-unt`，
  播放头用 `--sub`，`.act` 行底色与 `.vrow.unt` 用 `--ok/--warn`；编辑页行表三列宽度改用 `clamp(140px,14vw,200px)`，表头与行体共用同一变量。
  未译行与时间轴未译色块除颜色外另有标记（行左侧 2px 竖线、色块 45° 斜纹），不单靠颜色区分。
- **状态区对读屏可见**：`#jobs`（主页任务）与 `#msg`（编辑/打码页状态行）加 `role="status" aria-live="polite"`，
  与新增的 `#toast`、顶部状态条一致。

### Fixed
- **`AGENTS.md` 指针改指当前 docs 页**：R1–R13、场景→落点表、验收命令里 14 处链接原先指向 `docs/` 根的一行跳转桩（`cli.md`/`mask.md`/`workdir.md`/`settings.md`/`webapp.md`/`home.md`/`bili.md`/`install.md`），部分桩又指向 `archive/` 历史正文，agent 顺着红线走会读到旧说法。现统一改指 `docs/learn/*` 概念页（带稳定锚点）与 `docs/reference/*`、`docs/web-protocol.md`、`docs/bili-maintenance.md`。Docs Index 补分支触发词：learn 逐条列 00–23、guides 逐条列 18 个任务、reference 列子命令分组，并注明 `archive/` 仅历史。顺带修表格里 `*.html|css|js` 的裸竖线（会截断 Markdown 表格）。验收：`tests/verify_docs.py` 五项全过；`AGENTS.md` 27 个相对链接的文件与锚点逐个校验存在。
- **`--debug` 下打码失败会崩在日志调用上，真实原因被顶掉**：`mask.py` 的失败分支写的是
  `utils.dbg(f"打码 ffmpeg 失败…")`（传字符串），而 `dbg` 按 `evt.items()` 处理 dict，`--debug` 一开
  就抛 `AttributeError`，ffmpeg 的返回码与 stderr 尾部全丢。现 `dbg` 兼容字符串（包成 `{"msg": …}`）、
  该调用点改传结构化事件。验收 `tests/verify_logs.py` 的「dbg 接受字符串」
- **一条事件被多行字段劈成多行日志**：`操作 /upload:{…'desc': '第一行\n第二行'…}` 原样落盘后，从第二行起
  没有时间戳前缀（实测 18 行），按行过滤会丢数据。现所有值经 `utils._short()` 压成一行（换行转 `⏎`、
  超长记字数）。验收 `tests/verify_logs.py` 的「多行值转 ⏎ 不劈行」「日志行宽受控」
- **验收脚本把测试噪音写进真实日志**：`home.py` 的日志路径写死项目根，跑一次 `verify_webapp.py` 就
  往 `logs/home.log` 里塞 `[ok  ] A6 …`、`验收子进程`、`/tmp/pagejs-home-*`（实测约 150 行）。现
  日志目录走 `JPSUB_LOG_DIR`，`tests/verify_webapp.py` 与 `tests/verify_home_timeline.py` 指到临时目录
- **主页投稿弹窗:填好的标题被异步预填覆盖，提交上去的是 info.txt 日文原标题**：`openUpload()` 先显示空表单、再 `await fetch('/upload-meta')`，回来后无条件 `t.value=j.title` —— 用户在等待期间输入的标题/简介/标签会被整块覆盖。实测 2026-12-12 那次投稿：弹窗里填的是中文标题，`/upload` 收到的 `title` 却是 `AIで拓也さんに爆弾魔の尋問を任せた`（`logs/home.log`），B 站 上成了「前缀+日文原文」，只能事后手动改。现改为加载期间禁用弹窗表单（`upLoading`，提交前也拦一次）、填值走 `fill()` 只填空框，并在标题下新增「最终视频标题」实时预览（前缀+标题，截 80 字，与服务端拼接一致），提交时状态行同样带出最终标题。文档 [docs/upload.md](docs/upload.md)；验收 `tests/verify_page_js.py` 新增 `check_home_upload_prefill`（并更新 home 页面 golden 哈希）
- **投稿「定时发布」填了没用：短延迟被静默丢弃，稿件按立即发布处理**：`upload()` 把 `--delay` 交给 `bili.Data.delay_time`，而它只在 `dtime - now > 7200` 秒时生效、否则什么都不做也不报错（vendored 上游原样逻辑），于是 `--delay 3600`（文档示例就是这个值）等于 0，直接立即发布 —— 实测 2026-12-12 那次投稿 `delay=3600`，B 站 稿件按立即发布处理。
现 `upload.apply_delay()` 直接写 `data.dtime`（不经 `Data.delay_time`）：`delay` 为 0 表示立即发布，其余按「现在 + delay」落 `dtime`；B 站 创作中心可选范围是 5 分钟 ~ 15 天，超出只打提示、不拦。投稿后 `remote_dtime()` 回读稿件 `dtime`，`check_delay()` 没排上时按「超出范围」与「范围内仍被忽略」两种原因打警告，不再静默。涉及 `jpsub/upload.py`；验收 `tests/verify_upload_local.py` 的 `DelayTest`（3600 秒写进 `data.dtime`、0 表示立即）。
- 修正旧文档与代码的三处不一致并写入 Reference：`--max-chars` 实为 `MAX_CHARS` 配置项、`--merge-cap` 实为 `--cap`、`glossary`/`proofread` 的 `-o/--work` 必填。`docs/mask.md` 图片路径 `mask.png` → `comet/mask.png`。

- **关页时的自动保存可能被浏览器取消**：`mkAutosave` 的 `pagehide` 那次 `flush()` 走普通 `fetch`，导航一开始
  请求就被丢弃（页面上却已经清掉 dirty）。现 `saveFn(auto, {keepalive})` 透传到 `fetch` 的 `keepalive`
  （编辑页、打码页的 `/save` 都已接上），与「成功才清 dirty」一起才算真的不丢。
- **任务列表每次推送都弹回顶部**：`renderJobs` 全量重建 `#jobs` 会丢滚动位置，重建前后自己保存/恢复。
- **后台标签页仍在轮询 `/list`**：`refresh()` 在 `document.hidden` 时直接返回，任务状态本来就由 SSE 推。
- **编辑页样式表两处死代码**：`edit.css` 里 `#right{...}` 重复写了两遍（第 17、43 行）、`td:nth-child(1){width:200px}`
  在行表改成 grid 后已无对象，一并删掉。

### Removed
- **`.env` 的 `BILIUP_COOKIE` 键**：登录态只剩 `BILI_COOKIE` 一处，不再需要「派生文件路径」。旧 `.env` 里残留该键无副作用（不读、不报错）；涉及 `jpsub/settings.py`、`.env.example`
- **`docs/index.md`**：导航职责并入 AGENTS.md 的 Docs Index，页面与 5 个稳定锚点已在 `docs/urls.redirects.txt` 登记永久去向

## 2026-12-06

### Added
- **投稿可自选视频，主页弹窗加下拉框**：原先投稿对象写死在工作目录里找 `*masked.{mp4,mkv,webm}`，命中即投、否则回退原视频，用户无法干预 —— 烧录版 `<名>.burned.mp4`、打码+烧录 `<名>.masked.burned.mp4`、切片 `<名>.cut.mp4` 因 glob 要求以 `masked.mp4` 结尾而永远选不到；同目录多个打码产物时取 `sorted` 第一个也不能改。现 `jpsub/upload.py` 新增 `list_videos()`（工作目录本层全部视频 + 中文标签 + 大小，排序 打码版 → 原视频 → 烧录/切片版），`_find_upload_video(work, name)` 支持指定名并只接受候选名单里的文件名（拒绝路径与目录外文件）；命令行加 `upload --video <文件名>`；`GET /upload-meta` 返回 `videos`/`video`，`POST /upload` 收 `video` 转 `--video`；主页投稿弹窗新增「投稿视频」下拉（标签｜文件名｜大小）。**默认选中项与旧行为逐项等价**：纯打码版（`<名>.masked.mp4`）> 原视频（沿用 `WorkDir.video()` 的同名优先），烧录/打码+烧录/切片版一律不参与默认、只在显式选中时才投；只剩这类产物时下拉显示空选项强制选。产物后缀判定复用 `workdir.PRODUCT_SUFFIXES`（`a.masked.cut.mp4` 不再被当成打码版）。文档 [docs/upload.md](docs/upload.md)、[docs/cli.md](docs/cli.md) §16；验收 `tests/verify_upload_local.py` 的 `PickVideoTest`

### Fixed
- **长文拆句：OCR 引号错乱不再切出极短句/大段**：`handoff.split_sents` 原先遇到多余闭引号（OCR 漏开引号，如「馬鹿」死ね」死刑」）也当分句点，把 `死ね`/`死刑` 切成 2~3 字极短句；外层漏闭、内层占用唯一闭引号的嵌套引号又让内层整段不拆，实测 sm46329856 拆出 118 字大段。现改为类型感知的单次栈配对（`「`↔`」`、`『`↔`』`），同源产出两套判据：多余闭引号不计深度也不切句；配不到闭引号的开引号不计深度、其句末符号按引号外就地拆。合法嵌套（全配对）整段保留，别处漏闭不误伤合法嵌套，拆句后闭引号不二次切出伪短句。原有「漏闭引号」「引号内多句保留」等行为逐项不回归。文档 [docs/cli.md](docs/cli.md) §12；验收 `tests/verify_pipeline.py` A10 新增 7 项
- **自动敏感词打码：含位置版路径漏掉一屏里下方各行的敏感词**：`_anchor` 拿到整屏全部 OCR 行后只返回坐标最靠上的一行（按 `(y, x)` 取最小），同一屏第 2 行之后的命中行整行丢弃；算法路径 `_vote_lines` 本来就逐行保留，两条路径行为不一致。实测「AIで拓也さんに爆弾魔の尋問を任せた」（sm46329856）84~123.5s 那一屏第 2 行的「雄膣/穴/精液」出了框，第 4 行的「肛門」没有框。现 `_anchor` 收齐所有满足 `_in_text` 核对的命中行，`detect` 全部交给 `_word_boxes` 逐行切框（同一批 rows，不额外消耗 OCR 额度）。文档 [docs/mask.md](docs/mask.md)；验收 `tests/verify_sensitive_words.py` 的 `check_anchor_keeps_all_lines`

## [15] - 2026-12-02

### Added
- **识别工作流可配置，拓也(crop 1)默认走视觉整读**：新增 `settings.pick_workflow` 与 `.env` 键 `WORKFLOW`（`auto`/`ocr`/`vision`，默认 `auto`）、`CROP_WORKFLOW`（按裁剪预设键或 crop 值指定，如 `{"1": "vision"}`）。`auto` 判定按 `frames` 的裁剪语义（上:下:左:右 边距）识别近整屏：拓也类 `--crop 1`（`0.03:0.02:0.02:0.02`）走视觉整读，只裁字幕条（`CROP` 默认 `0.78:0.02:0.01:0.01`）走百度 OCR。优先级：显式 > `CROP_WORKFLOW` > `WORKFLOW` > 自动。命令行新增 `--no-vision`（本次强制 OCR，对应 `--vision` 的临时打开）；主页 ① 新增「识别」下拉（自动/文字OCR/视觉整读），随任务体 `workflow` 字段下发，`/api/boot` 回填 `.env` 默认值；`/job/run`、`/job/extract` 落成 `--vision`/`--no-vision`。文档 [docs/vision.md](docs/vision.md)、[docs/cli.md](docs/cli.md) §15b、[docs/home.md](docs/home.md)、[docs/settings.md](docs/settings.md)；验收 `tests/verify_vision.py`（工作流判定）、`tests/verify_webapp.py`（下拉 → 请求）
- **视觉整读工作流 `--vision`**：算法选完关键帧后不送百度 OCR，而是**一帧一张原图**按顺序送进同一个对话，让视觉模型读完直接产出日文原文 + 中文译文（`jpsub/vision.py`、`prompts/vision.txt`、`pipeline.vision_segments`、`WorkDir.vision_cache`）。不拼图：实测视觉 token ≈ 像素/1000（640×360 帧约 230 token），5 帧拼一张 640×800 要 597 token 而分 5 张只要 500，编号带纯白花且小字更糊；省 token 的是「一次请求带多张图」（实测单请求 80 张正常）。输出不用图内编号，图片顺序即帧序：每张图一个块（「原: / 译:」两行，无字幕帧一行「空」），块数不符同对话重问、仍不符对半拆开重读，绝不按位置硬贴；相邻帧同字幕时模型写的「译: 空/同上」按同上处理不丢字幕。`VISION_CONCURRENCY` > 1 按顺序切段并行提速。读图 `temperature=0`；`VISION_MAX_SIDE/MAX_BYTES/QUALITY/FRAMES_PER_REQUEST/CONCURRENCY/HISTORY_IMAGES/TIMEOUT/PROMPT_FILE` 可配。`.jpsub/vision-cache.json` 按模型与抽帧几何失效，无字帧以哨兵记「已读」。已知限制：单个假名/汉字仍可能漏（实测「AI拓也」读成「AI拓も」），逐字校对仍靠调整器。文档 [docs/vision.md](docs/vision.md)、[docs/cli.md](docs/cli.md) §15b；验收 `tests/verify_vision.py`（已并入 `verify_pipeline.py` 的 A7 套件）
- **日志启动时轮转，不再无限增长**：`logs/home.log` 与 `logs/debug.log` 原先只 `open("a")` 追加，没有任何上限（本机实测 home.log 9.5 MB、`logs/debug/` 19 MB）。现每次启动（主页 `home_page` 与 `jpsub` 命令行 `main`）调用 `utils.rotate_logs`：日志超过 `LOG_MAX_BYTES=5 MB` 改名成同名 `.1`（只留最近一份，覆盖旧的 `.1`），`logs/*.log.1` 与 `logs/debug/` 下的 OCR 拼接图超过 `LOG_KEEP_DAYS=7` 天删除；运行中不轮转，避免把一次运行的输出劈成两半，任何 IO 异常都吞掉不影响主流程。`tests/verify_logs.py` 覆盖小文件不轮转、超限改名、只留一份 `.1`、debug.log 同规则、过期 `.1`/旧图删除、目录缺失不抛
### Changed
- **`--selected-only` + `--crop 1` 过滤低字数帧**:全屏裁剪会把标题卡、淡入淡出中间态、空镜一并框入,这些帧掩膜像素远低于正文却原样保留,预览里出现发白/重复帧。现 `--crop 1` 下段 key 掩膜像素占比低于掩膜面积 4.9%(掩膜固定 256×64、与抽帧分辨率无关,等价基准 800px)时,段内有够字帧则把 key 重选到该帧(正文不丢),否则整段跳过;实测餐饮视频 32→24 段、正常视频 29→28 段且满屏正文帧重选保留。**只在 crop 1 生效**,底部裁剪像素尺度不同不过滤,也不影响 OCR/正式字幕流程(`jpsub/pipeline.py`、`docs/cli.md` §7)
- **台词与说话人被换位、成分被提前**:译文逐句对应原句,原文 `「…」と言った` 的台词在前、说话人在后,模型为顺口常改写成 `A:「…」`;旧语序条款只约束状语位置(`遅い時間に帰宅`→`回家已经很晚了`),本身就在鼓励调序。现 `prompts/bb.txt` 换成一条覆盖全句式的「不调序」硬约束:原句先出现的成分译文也先出现,禁止把靠后的成分提前、前面的后置或两相调换(引述、让步、条件、动作、结果、说话人),通顺靠补主语、把/被结构、句内拆短句,拆句不跨行;`「」` 条同步写明前后位置照原文;`prompts/voiceroid.txt` 并入同条。校对提示词原要求「修正照搬{src}语序」会把调换过的句子当成待改项,改为「修正成分先后被调换的句子」(`jpsub/ai.py`、`jpsub/cli.py` 的 `--instruct` help、[docs/cli.md](docs/cli.md) §19)。翻译缓存按原句键存,改提示词不重译旧句,复验需清 `<工作目录>/cache.json` 或换 `--cache`
- **网页工具前端与服务端协议重构**（用户可见行为不变）
  - 前端从 Python 字符串常量搬到磁盘：`jpsub/web/{home,edit,mask}.html|css|js`，外加三页共用的
    `common.js`（`post`/`getJSON`/`boot`/`subscribe`）与 `autosave.js`；`jpsub/webassets.py` 负责读取与
    `Content-Type`，`GET /web/<file>` 由骨架内置提供（`.html` 模板不对外、`..` 与绝对路径 404），
    `pyproject.toml` 增加 `package-data` 让安装后也能读到；改样式/脚本不再需要动 Python。
  - 页面初始数据改走 `GET /api/boot`（尺寸、时长、条目/行、样式、播放速度），模板里只剩标题这类必须
    服务端注入的文本，继续走 `render_page` 单遍替换与 `html_escape`。
  - 主页取消 `POST /cmd` 的 `{sub, flags[]}` 通用入口（它把 CLI 参数表抄了两遍，改一处漏一处就错位），
    改为 `POST /job/<action>`：`download`/`run`/`extract`/`translate`/`render`/`edit`/`proofread`/
    `mask`/`maskapply`/`burn`，请求体只有具名字段（`name`/`url`/`path`/`force`/`notrans`/`burn`/`debug`/
    `extra`/`label`）；服务端用 `JobSpec` 把它们翻译成 argv。
  - 状态轮询换成 SSE：`GET /events?ch=<apply|detect|tr|jobs>` 推送 `{seq, ...}`；新连接先收一帧当前
    快照，断开即退订，服务停止时统一 `hub.close()`。删除 `/jobs`、`/trstatus`、`/apply-status`、
    `/detect-status`（返回 404），打码页与编辑页不再有 0.5~1 秒的 `setInterval`。
  - 三个页面统一用 `common.js` 的 `post()`：失败一律 `{ok:false, err}` 并显示中文原因，不再各写一套
    fetch/解析（有的 alert、有的静默、有的把异常冒到控制台）；打码页补 `GET /ping` 供断线探活。
  - 数据文件坏掉时首页直接给恢复指引（`_h_index` 先校验一次），`/api/boot` 同样返回 `ok:false` + 原因，
    不再让页面拿到空列表。
  - 失败键名统一为 `err`（打码页 `/detect` 原先回 `error`，前端还得手工分辨两种键）；数据文件
    坏掉时 `/api/boot` 也给中文原因与恢复入口，不再把英文异常原文丢给页面。
  - `tests/verify_webapi.py` 增加「前端脚本里出现的每个请求路径都必须在服务端路由表里」断言
    （SSE 地址按精确匹配），上一轮 `/events` 与 `/api/events` 各写一边、端到端直接 404 而所有
    直连服务端的用例照样全绿的回归由此被抓住。
  - 收尾细化：错误文案脱敏覆盖到端点级 `short_err` 与各工具的 `on_error` 兜底（不再只有
    `_report` 一条路），`/events` 路由前缀注册但只对 `/events` 本身开流（`/eventsX` 404）；兜底异常与
    `/api/boot` 的错误文案统一走 `webapp.clean_text`（去 POSIX/Windows 绝对路径、截断，
    堆栈只进日志）；页面模板改为每次请求读盘（与静态资源同语义，改 `.html` 不必重启）；
    `JobSpec` 与字段取值按 brief 独立成 `jpsub/jobspec.py`。
  - 修复重构引入的回归：显式端点取 `name`/`path` 时不再把内部空白压成半角空格
    （`jobspec.field` 的折叠只保留给任务名文案）。日文目录名常用全角空格
    U+3000 分隔（如「…配達員　投稿者：…_sm42034436」），它落在 Python 的 `\s` 里，被压平后
    路径对不上，主页「编辑/翻译/生成字幕」会误报「请先选中一个有工作目录的条目」；
    `tests/verify_webapi.py` 增加带全角空格的工作目录回归用例（含"名字被改写时必须
    仍报不存在"的反向断言）。
  - 修复「重翻并没真的重翻」：长文模式（`--long`）下 `long_translate` 无条件读单句缓存，
    `--force` 形同虚设（把已缓存句子直接拼回去）。现在 `use_cache=not force`，重翻整条
    重新请求模型；续翻仍然命中缓存省 token。
  - 修复「续翻/重翻完成后编辑页自己退出」：页内重载（翻译完成、保存后）会触发 `pagehide`，
    而 `pagehide` 无条件发 `/quit`，服务端把它当成关页，一个 idle 窗口后退出。现在页内重载
    走 `reloadPage()` 不发 beacon；关页 beacon 带 `{"from":"pagehide"}`，服务端在"之后又有
    页面连上 SSE"时判定为刷新并取消退出，真的关掉页面才退；「退出」按钮不受影响。手动
    刷新编辑页/打码页也不再误退。
  - 协议彻底统一为「动作在路径、数据在 JSON body」：`POST /quit` 改用 `{"from":"button"|"pagehide"}`
    （页面卸载用 `sendBeacon` 发 Blob JSON），不再用 `?from=` 传值；`/quit` 路由回到精确匹配
    （`/quitxxx`、`/quit?x=1` 一律 404）；删除无调用者的旧端点 `POST /page-close`。
    现在 POST 动作端点的数据只在 JSON body（例外：`POST /upload-video?name=`，body 是文件
    字节本身；`GET /events?ch=` 因 `EventSource` 不允许带请求体，通道名只能放 query）。
  - 新增 `docs/webapp.md` 记录这套协议；`tests/verify_webapi.py`（39 项，已登记进 `verify_pipeline` 的
    A7）覆盖静态资源与类型、模板不对外、穿越被拒、`/api/boot` 结构、`/job/*` 错误契约、旧端点 404、
    SSE 首帧与推送、连接生命周期、`package-data`；`verify_page_js.py` 改为校验磁盘上的 JS 文件（71 项），
    `verify_webapp.py`/`verify_picker_detect.py`/`verify_gui_hardening.py` 改用 SSE 首帧读状态。
- **投稿简介末尾补上标签行**：投稿弹窗预填的简介原先只有「原标题/原作者/投稿时间/原视频 URL + 原简介」，`info.txt` 的「标签:」行只进 tag 字段，简介里看不到标签（原站简介通常列着标签）。现 `upload.build_meta` 在简介末尾追加一行「标签: <info 标签行>」（没标签行则不加空行），tag 字段照旧单独取自标签行；`tests/verify_upload_local.py` 新增 `BuildMetaTest`（末行带标签、tag 字段不被污染、无标签时不加），`docs/upload.md` 同步
### Fixed
- **关键帧筛漏整屏字幕（某视频 1:09 起 33 秒未识别）**：文字掩膜被缩到 128×32，全画面裁剪（`TAG_CROP` 预设 `0.03:0.02:0.02:0.02`）下每帧只剩 87–125 个文字像素，不同句子的掩膜交叠率高达 0.53（同屏 0.998），与合并门槛 0.5 只差毫厘；换段判定又要求前帧文字像素 ≥ 800（写死的绝对值），该场景永远不满足。结果 68.0–101.0 秒被判成「一段没变化」，只送 1 个关键帧且落点越到下一句上——整屏字幕（66 帧）从未送 OCR，`segments.json` 的时间轴与画面错位 33 秒。现 `frames._DIFF_SIZE` 128×32 → 256×64、缩放改 LANCZOS 再按 127 二值化（`_shrink_mask`），换段门槛改按掩膜面积比例（`trigger._MIN_TEXT_RATIO=0.01`），事后合并交叠门槛 0.5 → 0.7（`_MERGE_OVERLAP`）；该视频关键帧 184 → 255 帧，68.0–101.0 秒被切成 68.0–90.5 与 90.5–101.0 两段、各送一个关键帧（前者即被漏掉的那屏）。`tests/verify_trigger.py` 覆盖换屏切开、同屏抖动不切、稀疏文字（1% 面积）仍能切开、关键帧取静止末帧；`docs/settings.md` 同步
- **取消勾选「长文」后翻译仍逐句拆句**：`settings.TAG_LONG` 命中的视频（如标签含「拓也」）在 `pipeline.translate` 里会被无条件改成 `long=True`，网页调整页取消勾选「长文」也无效，翻译完还写回 `segments.json` 的 `long:true`，下次打开页面又被自动勾上。`TranslateRequest.long` 现为三态（`None`=未指定、`True`/`False`=显式），只有 `None` 时才按 `TAG_LONG` 自动启用；网页端把勾选框状态原样当显式值传，命令行 `translate`/`download` 的 `--long/--hard` 改 `BooleanOptionalAction`（新增 `--no-long`/`--no-hard`）。顺带修掉「全部已译 + 标签命中」时误改 `segments.json`（无待翻句子只在显式 `--long` 时补写长文标记）。关掉长文就与长文无关：单句段不再拿去翻译，`translate` 在 `long=False` 时用 `segments.orig.json` 的 OCR 原始分段替换 `segments.json`（替换前备份）后按整条重翻，没有 orig 备份时保持现有段落不动。`tests/verify_pipeline.py` 新增 A17（显式关闭不被标签顶开、未指定时仍按标签启用）、A18（关闭长文按 OCR 原始分段送翻、段落回到原始分段、`long=False`、缺 orig 不动段落），`tests/verify_workdir.py` 断言网页取消勾选按显式 `False` 传下去；`docs/settings.md`、`docs/cli.md` 第 12 节、`docs/edit.md`、`docs/workdir.md` 同步
- **info 里的敏感词替换把标题和原作者也改了**：`info.txt` 的术语表替换（下载写盘 `render_info` 与主页「复制info」保存）原先覆盖标题/原作者，复制出去对照原投稿时对不上源站（`淫夢を語る` 落盘成 `银梦を語る`）。现只替换「原简介」段与「标签」行，URL/标题/原作者/投稿时间保留原文；文本级替换抽成 `download.glossary_sub_info`（与 `upload.read_info` 同一区间，保留换行与关键字行），主页弹窗提示改为「已保存,并按术语表替换了简介/标签里的敏感词」（jpsub/download.py、jpsub/home.py、docs/home.md、docs/upload.md）。`tests/verify_webapp.py` 的 A5 相应改动：下载 info 标题/原作者保留原文、原简介/标签过术语表、`glossary_sub_info` 只动这两处、`/info-save` 只替换简介与标签（120 项，主页 GET / golden 基线随提示文案更新 43058→43077）
- **GUI 三个页面（主页/译文调整/打码）安全与体验整修**（`docs/home.md`、`docs/edit.md`、`docs/mask.md` 同步）：
  - 任意网页可驱动本机 GUI：骨架只比对 method+path，浏览器 no-cors 的简单请求能直接 POST 到 `/del`、`/quit`、`/api-config`、`/save`、`/apply`。`webapp.App` 现统一校验 Host（挡 DNS 重绑定）与 POST 的 `Origin`/`Sec-Fetch-Site`（跨站 403；无 Origin 的本机脚本/测试照旧放行）（jpsub/webapp.py）
  - 编辑页/打码页把字幕原文、掩码 `effect`、页面标题直接拼进内联 `<script>`/`<h3>`：OCR 原文或导入字幕里出现 `</script>` 即提前闭合脚本标签执行任意 JS（实测复现）。新增 `webapp.js_json`（`<`/`>`/`&`/U+2028 转义）与 `webapp.html_escape`，`render_page` 改单遍替换（替换值里再出现 `@@TOKEN@@` 不会被二次展开）（jpsub/webapp.py、jpsub/edit.py、jpsub/mask.py）
  - `.env` 写入可被注入新键：已有键分支不压换行、新增键分支完全不转义，实测值里带换行即写出 `ANTHROPIC_BASE_URL = "http://attacker/v1"`；现所有值先压成单行（换行/回车/制表→空格）再按引号类型转义一次（jpsub/settings.py、docs/settings.md）
  - `/conv` 与备份还原可越界读写：`_resolve_file` 接受绝对路径并原地覆盖输出、`workdir.backup_src` 直接拼备份名（`..` 能读到当前 `segments.json`）。现只按文件名在工作目录/上一级找，备份名限定为 `backup/` 的直接子项（jpsub/edit.py、jpsub/workdir.py）
  - 编辑页「边翻译边改」互相覆盖：`/save` 用整份 rows 覆盖、翻译线程同时写 `segments.json`，双击「续翻」还能起两个翻译线程（`tr_busy` 先检查后置位）。现保存加锁、翻译检查与置位同锁、翻译期间自动保存让路并在消息区说明；`write_segments`/`save_masks` 改临时文件+`os.replace`，自动保存失败保留脏标记并提示（jpsub/edit.py、jpsub/handoff.py、jpsub/masks.py、jpsub/utils.py）
  - 编辑页/打码页「关闭页面即退出」不成立：`IdleQuit` 只检查一次而页面有 1s 心跳，退出按钮形同虚设。现 `on_quit` 每 0.2s 复查、最多等 4 个 timeout，两页关页用 `sendBeacon('/quit')`，编辑页退出前停心跳（jpsub/webapp.py、jpsub/edit.py、jpsub/mask.py）
  - 打码页后台线程静默死亡：空清单/图片丢失时 `apply_masks` 抛 `SystemExit`（继承 `BaseException`），`except Exception` 抓不到 → 页面永久停在「应用打码中…」。现捕获 `(SystemExit, Exception)`；`/save` 校验时间与坐标（倒序报「第 N 条结束时间必须大于开始时间」，越界夹取），`/apply` `/cutclip` 加进行中守卫，片段夹到片长；无音轨视频不再生成硬引用 `[0:a]` 的音量链（实测旧滤镜 ffmpeg exit 234）；`video_size` 按 `rotate` 元数据换算（竖拍视频画布 320×240 vs 抽帧 240×320 的错位）；上传图片改存工作目录 `.jpsub/mask_img/` 并带随机后缀（jpsub/mask.py、jpsub/frames.py、jpsub/masks.py、docs/mask.md）
  - 文案与交互：未选中提示统一为「请先在 ② 选中条目」/「请先在 ④ 选中任务」；按钮「翻译(run)」改「翻译」；「OCR」标注已有结果会跳过；「执行」跟随下拉项改名（任务名随之变）；打码页用户可见词统一为「打码」；省略号统一 `…`；生成字幕/烧录/转换/导出片段先确认覆盖，费用类按钮（重新OCR翻译）先确认并 1.5s 防连点；上传显示百分比；④ 输出区跟随选中任务；失败信息截断并指向 `logs/home.log`；`segments.json`/`masks.json` 损坏时给可读错误页与恢复指引（不再白屏）；主页 `post()` 捕获断连（jpsub/home.py、jpsub/edit.py、jpsub/mask.py）
  - 清理死代码：编辑页 `/frame` 端点、隐式全局 `preHard`、`render_msg`、打码页 `POST /backups`；`/delvid` 被覆盖的死变量与缺失的工作目录检查（jpsub/edit.py、jpsub/mask.py、jpsub/home.py）
- 新增 `tests/verify_gui_hardening.py`（55 项，已登记进 `verify_pipeline` 的 A7）：来源校验（跨站 Origin/Host 重绑定 403、同源与本机脚本放行）、`js_json`/`html_escape`/单遍替换、`.env` 注入不出新键且可回读、备份名与 `/conv` 路径限制、打码条目倒序/NaN/越界校验、竖拍 `rotate` 尺寸与音轨判定、原子写不留 `.tmp`、空闲退出有界复查。`tests/verify_webapp.py` 三页 `GET /` 与 `home POST /kill` 的 golden 基线随页面/文案更新（118 项全通过）；`verify_pipeline.py` 198 项、`verify_page_js.py` 30 项、`verify_workdir.py` 122 项、`verify_port_tools.py` 48 项、`verify_picker_detect.py` 72 项全通过（`verify_picker_detect` 的 A6 依赖可选依赖 numpy，本机未装该 extra，与本次改动无关）
- 上述改动的自审（子 agent 只读审查）又修掉一批**本轮引入或遗漏**的问题：打码页前端按 `ok` 判成败而 `/upload` 响应没有 `ok` 字段（图片打码整条链路不可用）、编辑页 `trLock` 翻译失败后永不复位（自动保存从此静默失效）、翻译进行中点「保存」仍会整份覆盖翻译结果（改为直接拒绝并说明，翻译结束无论成败都重载页面）、主页「选视频…」前端用 POST 而 `/upload-video` 只注册了 GET（上传必然 404，验收也只按 GET 探测）、`Origin` 只校主机不校端口（本机其它端口上的网页仍能驱动 GUI，改为与 `Host` 完全同源）、`.env` 裸值分支二次转义导致反斜杠逐次翻倍与纯数字回读成 int、`.env` 重复键只改第一处（回读取最后一行 → 保存静默无效，改为全改）、打码页 `/img` 预览仍读旧 `/tmp` 目录（新存储位置预览恒 404）、`video_size` 空流静默返回 (0,0)、`_clean_items` 的 NaN 音量被夹成 2.0、`atomic_write_text` 固定 tmp 名与缺 fsync、主页 `loginWithCookie` 里混进 `syncSubBtn` 初始化片段、`_save_rows` 静默改写倒序行（改为报错，零时长仍垫 0.05）；打码页提示区被 500ms 轮询的「空闲」冲掉（服务端消息改为仅在变化时写入）、应用打码失败只报退出码（改为带 stderr 末行并写 `logs/debug.log`）、无音轨视频里静音/音量条目静默无效（保存时提示）
- `tests/verify_webapp.py`：`/upload-video` 按前端真实方法（POST）探测，并新增 `POST /upload` 打码页上传的 ok 字段与落盘位置检查；`tests/verify_gui_hardening.py` 增至 55 项（同源端口、`.env` 反斜杠/重复键/数字往返、状态序号、损坏数据文件的可读错误页、上传缺文件名）；`verify_webapp.py` 120 项、`verify_page_js.py` 增至 30 项
- 第二轮复审（子 agent）再修 6 条：打码页「应用打码」丢弃了 `save()` 的返回值，校验失败时会拿磁盘上的旧清单出成品（改为保存不成功就不应用）；打码页消息区的「服务端状态只在文本变化时写入」把同段第二次导出的完成文案吞掉、并可能永久停在「导出片段中…」（改为按服务端状态序号判断，本地提示仍不被 500ms 轮询冲掉）；编辑页「重翻」无确认（与主页同口径补确认）；`pollTr` 读不到 `/trstatus` 时 `trLock` 卡死导致自动保存永久失效（改为复位并提示刷新）；`docs/edit.md` 仍写「服务端把倒序垫成 0.05 秒」（实现已改为报错，仅零时长垫 0.05）；`/upload-video` 路由 `"/upload-video?"` 前缀匹配漏掉不带 query 的请求（改回 `"/upload-video"`）并补「缺少文件名」校验；两页重复的损坏页模板合并为 `webapp.broken_page`
- 第三轮复审（子 agent）把上一轮没落地的 3 处补齐：打码页「应用打码」的 `save()` 返回值仍被丢弃（已改成 `if(!await save())return;`，与「导出片段」一致）；消息区序号原本只有一条通道（apply/detect 共用一个 `lastSrv`，会互相吞消息，改为 `{apply,detect}` 两条各记各的）；打码/导出的 ffmpeg 进度回调绕过了 `set_apply`（序号不前进 → 进度永远不显示，改为带序号的 `set_apply`）；编辑页 `pollTr` 读不到 `/trstatus` 时改为保持 `trLock` 并 3 秒后强制重载（不再解锁后让旧 rows 覆盖翻译结果）

- **任务列表的任务名和用户点的按钮对不上**：④ 里的名字一直用子命令默认名（`_OP` 映射），而按钮文案是另一套 —— 点「重新OCR翻译」显示「条目名 翻译」、点「重新OCR」显示「抽帧」、点「OCR」也显示「翻译」、点「重翻」显示「续翻」，用户没法确认自己点的是哪个操作、哪条任务在跑。现前端 `cmd(this, sub, flags)` 把按钮自身的 `textContent` 作为 `label` 一并 POST，后端优先用它拼任务名（缺省退回 `_OP`，命令行/批量脚本不受影响）；「烧录」在链式先打码时显示「烧录(先打码)」，不藏实际行为（jpsub/home.py、docs/home.md）
- `tests/verify_webapp.py` 新增 A6 标签一致性 5 项 + 更新 `home GET /` 的 golden 基线（页面按钮改为传 `this`，字节数 40390→40637）；主页 95 项、整体 115 项全通过
- **主页任务卡在「排队/加载模型中」**：两个原因叠加。(1) 内联任务队列只有 1 个工作线程，而 `pipeline.finish` 的单视频分支会同步调用 `editor(work)` 打开译文调整器并**阻塞到用户关闭网页** —— `run --force`（「重新OCR翻译」）任务翻译完就长期占着唯一的 worker，之后点的任务全部停在初始状态行；`logs/home.log` 里 `2026-11-08 15:54:50 / 15:58:03` 两次「翻译」任务都是打开调整器后队列才停。（2）状态行初始文案是「排队/加载模型中…」（本地 OCR 模型时代的残留，现在 OCR 走 HTTP API，没有模型可加载），worker 取到任务时也不更新它；百度引擎走 `run_many` 多帧合并识别时 `Reporter` 不逐帧输出，于是 OCR 全程无进度。连点两个工作目录的「重新OCR」时，正在跑的和排队的显示同一句，两个都像卡死。现：网页内联任务 `open_editor=False`（不开调整器、不占线程，译文用主页「编辑」按钮打开）、取到任务立即写「运行中…」、排队项写「排队中,等前一个任务结束」、OCR 逐帧进度写「OCR i/n 帧」（`ExtractRequest.progress` → `ocr_dedup(progress=...)`，总数按去重后帧数），并删掉「加载模型」旧文案（jpsub/home.py、jpsub/pipeline.py、docs/home.md）
- `tests/verify_webapp.py` 新增 A6（10 项，主页 90 项）：排队/运行中文案、OCR 进度上屏、串行顺序、去重后总数、网页任务不开调整器
- `tests/verify_pipeline.py` 新增 A15（4 项）、A16（2 项，总 197 项）：`ocr_dedup` 进度回调逐帧上报、总数按去重后帧数、进度不影响识别结果、`ExtractRequest.progress` 经真实 extract 路径传到 OCR；`open_editor=False` 不调 editor、CLI 默认仍调
- **主页「重新OCR翻译」不会重新翻译**：`run --force` 重跑 OCR 后，`save_work` 会把同键同原文的旧译文搬回新 `segments.json`，而 `finish` 只用 `has_pending(work)` 决定是否翻译 —— OCR 结果与上次一致（常态，同样的帧同样的识别）时判成「无待译」，一次 AI 请求都不发；只有 OCR 结果变化才触发翻译，且此时走 `force` 全量重翻，行为前后不一致。实测构造「两段均已译」的工作目录后跑 `RunRequest(extract.force=True, translate.force=True)`：修复前 `translate` 调用 0 次。现改为 `translate.force or has_pending(work)` 才决定翻译；`extract --force`（主页「重新OCR」）的 `--force` 只作用于抽帧/OCR，不连带整片重翻（jpsub/pipeline.py、jpsub/cli.py、docs/cli.md、docs/home.md）
- `tests/verify_pipeline.py` 新增 A14（4 项，总 191 项）：`run --force` 全部已译也重翻、无 force 仍不重复花钱、`run --force` / `extract --force` 的 `translate.force` 取值
- **长文拆句漏拆 OCR 漏闭引号的长段**：`split_sents` 只处理「开引号之后整段再无闭引号」，当 OCR 把 `「…?」と` 认成 `「…?と` 而闭引号落在很远（实测 AI 拓也素材 205 字一段，闭引号在倒数第 6 字），整段都在 `depth>0` 内、所有 `。?` 都不拆，200+ 字一句送翻。现加判据：引号内句末符号到最近闭引号还隔着 40 字（`_QUOTE_MISS_GAP`）以上即判为漏闭引号并就拆；闭引号在几个字内的正常引号句（含引号内多句台词）仍整句保留（jpsub/handoff.py、tests/verify_pipeline.py、docs/cli.md）。附带修正 docs 里句末符号写成 `。!?！？` 而实现只认半角 `。!?` 的失实描述；`_SENT_TAIL` 补入 `!?！？」』`，同段内拆出的孤立 `!`/`」` 段并入前句（全量语料实测孤立 `!` 片段 34→29；余 29 个是整段原文仅为 `!` 的 OCR 垃圾段，无前句可并，不在本修复范围）


- **投稿标题前缀未持久化**：`upload.save_prefix` 仅赋值 `settings.UPLOAD_PREFIX`，不写文件，重启后前缀回到 `.env` 的配置值，与主页弹窗「保存后长期有效」不符。改为经 `settings.save_env_values` 写回 `.env` 的 `UPLOAD_PREFIX`（保留该行缩进、引号与行尾注释，其余行不变）并同时更新进程内值；`/upload-prefix` 补 `OSError` 处理，写盘失败返回错误而非成功（jpsub/upload.py、jpsub/home.py、jpsub/settings.py、.env.example、docs/upload.md、docs/settings.md）
- **敏感词打码框偏移**：切词框原按「行框宽度 × 字符序号比例」计算，行框含左右留白与首行缩进，`。`、`…` 等窄墨迹标点的宽度也与全角字不等，640×360 素材上实测偏移 2~30px，部分框压到相邻字。改为按字符东亚宽度累加（全角 1、半角 0.5）、起点取行内墨迹起点、字宽取「0.9×行高」与「行内墨迹宽 ÷ 字宽单位数」的较大者，行首符号不计入正文范围（jpsub/sensitive.py）
- **打码区间越过相邻字幕段**：命中段的打码区间按 `start-pad` / `end+pad` 外扩，字幕段首尾相接，越界时会把相邻画面一并打码（实测段 83.0s 外扩至 82.5s、段 782.4s 外扩至 781.9s 均落在相邻段内）。改为外扩不越过相邻段边界（jpsub/sensitive.py）
- **OCR 坐标过期仍用于切框**：百度 OCR 在画面切换后可能仍按旧坐标返回上一屏文字。现要求命中行中的词仍存在于该段 OCR 原文，否则该段不出框（jpsub/sensitive.py）
- **算法定位路径框位不准**：该路径无 OCR 原文可核对，改为两道判据：跨帧多数投票（同一行框需在半数以上采样帧出现）；段原文仅一行且该行即该词时，仅保留容量与该词长度相称的行框。同时恢复该路径逐行保留结果，此前只输出首行（jpsub/sensitive.py）
- `tests/verify_sensitive_words.py` 新增 `locate` 组（A7，25 项，全量 57 项），覆盖切框位置与框宽、半角字宽、过期坐标拒绝、长行与词条短行锚定、跨帧投票、短行容量判据；`docs/mask.md` 同步切框与时间区间说明
- **长文拆句的时间分配会喂出闪现碎句**:原本只按字数比例切分整条时长，`えっ。` 这类短句算出不到 0.2 秒，观众根本来不及读；句与句之间的真实停顿也没算进去。改为「字数 + 句末标点停顿」加权，并按 `settings.MIN_SENT_DUR`（默认 0.8 秒）兜底短句，总和仍严格等于原段时长（jpsub/pipeline.py）
- **打码模糊强度存值与实际效果不一致**:`boxblur` 的 luma 半径必须 <50 且 ≤`min(w,h)//2-1`（实测边界，原代码 `min(58, …)` 对半径 ≥50 必然 `exit 234`），小区域设 58 实际只按区域上限生效，界面却仍显示 58。改为保存时按区域钳到生效值，所见即所得（jpsub/mask.py）
- **保存的 blur 强度可能直接让打码失败**:强度 ≥50 时 `boxblur` 报 `Invalid luma_param radius`，整条打码 `exit 234`（实测 40 组尺寸×强度组合中 58/200 全部失败）。现按实测边界钳制，40 组全部通过（jpsub/mask.py）
- **`settings._env_value` 的 `except ValueError, SyntaxError:`**:PEP 758 无括号写法，3.14 合法但 3.12/3.13 是语法错误。改为带括号写法，向后兼容（jpsub/settings.py）
- `settings.py` 新增 `MIN_SENT_DUR`（长文拆句最短单句时长），`docs/settings.md` 同步
- `tests/verify_pipeline.py` A12 扩到 43 项（总 123 项）：新增拆句时长守恒/无负值/标点加权/空输入、模糊强度钳制合法性、非 blur 效果不被改写
- **打码半径上限按尺寸算错**:`boxblur` 的 luma 半径唯一约束是 `<= min(w,h)//2-1`（逐尺寸实测 20→9、40→19、100→49、200→99、400→199），原代码多加的 `49` 上限在大区域上无故把强度压低。去掉额外上限，45 组尺寸×强度组合全部通过（jpsub/mask.py）
- **`_clamp_blur` 会把默认强度 20 降级**:因上面的多余上限，≥40px 区域的默认 `blur` 每次保存都被改写成 `blur:19`，用户的设置被静默修改。上限修正后不再发生；另外 `blur:0`/`blur:-5` 这类会让 build_filter 走 drawbox 的值统一按默认 20 记，避免「界面写 0、实际涂黑」（jpsub/mask.py）
- **极短段拆句会产出 0 时长字幕**:逐句 `round(到毫秒)` 累积后剩余额度耗尽，末几句被压平成 `start == end`，渲染出空条目（实测 3ms 段拆 5 句有 2 句 0 时长）。改为只在末句强制对齐 `s.end`，其余用未取整的累加值（jpsub/pipeline.py）
- **路由异常时连接被直接掐断**:`webapp.App` 只在显式传 `on_error` 时才兜住异常，而 `mask`/`edit` 两个服务都没传 —— POST 一个坏 JSON（或空体）就让浏览器收到 `RemoteDisconnected`，`fetch` 报 "Unexpected end of JSON input"，真实原因彻底丢失。改为未配 `on_error` 时也回 `{"ok": false, "err": ...}`（jpsub/webapp.py）
- **`/del` 的非法名哨兵可能撞上真实目录**:原先非法名返回 `root/".invalid-name"`，这是合法文件名，一旦该目录真实存在就会被 `rmtree`。改用含控制字符 `\x01` 的哨兵（浏览器提交的 JSON 里不会出现，也无法与真实目录撞名）；不用 NUL 是因为 pathlib 对含 NUL 的路径调 `lstat` 会抛 `ValueError`（jpsub/home.py）
- `jpsub/handoff.py` 的 `SENT_END` 去掉重复的 `!`（原为 `"。!?!"`），并公开为 `SENT_END` 供其它模块引用
- 修正两处注释误述：`handoff.py` 句末符号集合写成全角双 `！`、`ocr.py:_MAX_W` 说成「给小图放大留空间」（实际是横向缩放上限）
- `tests/verify_pipeline.py` A12 扩到 51 项：新增拆句零时长/末句对齐、路由异常回 JSON、异常强度输入归一
- **导出的字幕时间轴重叠,导入 B 站会丢字幕**:`write_ass`/`write_bcc` 原样搬运 `seg.start/end`,不做任何消重叠。ASS 允许同一时刻显示多条(渲染器自动堆叠),但 B 站 CC / 必剪 `.bcc` 是单轨 —— 导入时重叠条目只留一条、其余静默丢失;ASS 烧录进视频时同层多条也会互相遮盖。新增 `ass.normalize_timeline()`,两种产物在写出前统一归一化:按开始时间排序,冲突时**后句优先**(后句代表新台词开始),把前句 `end` 截到后句 `start`;截断后不足 `settings.MIN_DISPLAY_DUR`(默认 0.5s)的前句直接丢弃。`render()` 在有丢弃时打印条数,不静默改数据。实测三条互相重叠的字幕:修复前 BCC 原样输出 3 条重叠条目,修复后为 `0~1 / 1~2 / 2.5~4` 且 ASS 与 BCC 时间轴逐条一致（jpsub/ass.py, jpsub/pipeline.py）
- `settings.py` 恢复 `MIN_DISPLAY_DUR`（导出重叠截断后最短显示时长），上轮因无消费者而移除，本轮已接入 `normalize_timeline`
- `docs/cli.md` 补充 `--bcc` 与时间轴归一化说明，`docs/settings.md` 同步新常量
- `tests/verify_pipeline.py` A12 扩到 75 项（总 149 项）：新增归一化不重叠/后句优先/完全重叠只留后句/空与单条、ASS 与 BCC 时间轴一致性
- **主页 `/del` 路径穿越可删任意目录**:`_work_of_name` 只做 `root / name`，`name` 来自 POST 体且无校验。传 `".."` 或 `"../victim"` 解析到 output 根之外，随后 `shutil.rmtree` 真删（实测 `".."` 解析为 `/tmp`）。现限定为 root 直接子目录：含分隔符/`..`/解析后父目录不是 root 的一律拒绝（jpsub/home.py）
- **ASS 折行在 `max_chars` 极小时死循环**:硬切点 `br=cut`、行首标点悬挂、行尾开括号下放三方可能互相抵消回到起点，`start` 不推进 → 永久卡死（实测 `ass._wrap_line("ー"*5, 0.5)` 超时）。无推进会时强制吃掉一个字符（jpsub/ass.py）
- **中文缓存文件损坏直接崩掉整个流程**:`TranslationCache.__init__` 对半截 JSON/非 dict 不设防（`[]`/`null`/`{"a":1}` 分别抛 `JSONDecodeError`/`AttributeError`）。缓存是可再生数据，损坏时按空缓存继续（jpsub/cache.py）
- **抽帧 `--start`/`--end` 无校验**:`end<start` 拼出 `-t` 负数让 ffmpeg 抛一屏错；`--start` 为负被 ffmpeg 接受但从 0 抽帧，而时间轴 offset 仍按负数记 → 全片字幕偏移。改为抽帧前校验并抛 `ValueError`（jpsub/frames.py）
- **`extract_frames` 不清理输出目录**:返回的是目录里全部 `frame_*.jpg`，复用同一目录（更短区间/更低 fps）会把旧帧当新帧返回，时间轴错位。抽帧前清掉既有帧（jpsub/frames.py）
- **掩膜多进程在 3.14 上因 forkserver 必崩**:CPython 3.14 起 POSIX 默认 start method 改为 `forkserver`，宿主脚本没有 `__main__` 守卫时子进程重新导入主模块 → `RuntimeError`/`ConnectionResetError`（实测 `text_core_masks` 直接失败）。显式改用 `fork` 上下文（jpsub/frames.py）
- **极小区域 blur 让整条打码失败**:区域 ≤4px 时 `boxblur` 半径下限 `max(2, …)` 必然 ≥ `min(w,h)`，ffmpeg `exit 234`（实测 1x1/2x8/4x4 全失败）。合法半径不足 2 时改用纯色 `drawbox` 覆盖（jpsub/mask.py）
- **打码覆盖确认查错路径**:`/exists` 用 `video.with_name()`，而 `_apply` 用 `WorkDir.product()`，视频不在工作目录内时两者不是同一文件 → 前端覆盖确认永远查不到真实产物，旧成品被静默覆盖。统一走 `WorkDir.product`（jpsub/mask.py）
- **「还原改动」丢掉 `long` 与视频描述**:`restore_from_orig` 只继承 `comment`，`long` 未传导致键被删；还原后长文开关与续翻策略静默改变。两者一并从当前 segments.json 继承（jpsub/workdir.py）
- **空备份会伪造出工作目录**:`backup()` 先建 `.jpsub/backup/` 再判有没有文件，全不存在时留下空 `.jpsub/`，而 `WorkDir.of()` 正以 `.jpsub/` 存在判定工作目录 → 外部视频目录被误判成条目。改为先判后建（jpsub/workdir.py）
- **`--batch-size` 对翻译完全无效**:`_run(bs, …)` 收到批大小却没传给 `translate_texts_parallel`（一直用默认 20）。改为透传 `group_batch`（jpsub/pipeline.py）
- **重跑 OCR 后视频描述丢失**:`save_work` 只从 `comment.txt` 读 `comment`，不回读 segments.json 已有值，重跑/批量后变 `None`，翻译侧拿不到视频背景。回退到旧 meta（jpsub/pipeline.py）
- **位置版 OCR 把越界坐标的行塞进末帧**:`idx` 被 `min(n-1, …)` 钳制，`top` 超出拼接图的检测行混入最后一帧正文。改为按 `skip_out` 丢弃（jpsub/ocr.py）
- **竖屏帧缩放只按宽度算**:1080×1920 放大成 2160×3840，单帧就超 `_MAX_H` 与接口 4096 硬限，拼接退化成一帧一批且大概率报错。宽高上限同时钳制（jpsub/ocr.py）
- **无 BOM 的 UTF-16 字幕导入 0 条**:`decode_bytes` 只在有 BOM 时走 UTF-16，无 BOM 时按 UTF-8 解码得到满是 `\x00` 的串。按零字节分布识别 UTF-16，并用字符统计择优字节序（jpsub/subtitle.py）
- **投稿返回缺 `bvid` 仍报成功并永久卡住条目**:只校验了 `code`，`bvid` 为空也落盘 `upload.json`，之后该条目一律被「已投稿」拦截。缺 `bvid` 按失败处理且不落盘（jpsub/upload.py）
- **上传线路探测失败被静默转成 TypeError**:`probe()` 遇到非 200 直接 `return`（返回 None），调用方对 None 下标报出与真实原因无关的错。改为跳过该线路、全部失败抛 `RuntimeError`（jpsub/bili.py）
- **网页服务 `Content-Length` 非数字/负数导致连接被掐断**:`int()` 在路由外抛异常，负数让 `read()` 读走全部剩余数据。解析失败按 0 处理并加 512MB 上限（jpsub/webapp.py）
- **`/frame?t=abc` 无响应**:`float()` 在 `try` 之外，异常逃出路由兜底，浏览器只收到 `RemoteDisconnected`。挪进 try 并回 400（jpsub/edit.py）
- **保存时坏行静默丢光会把字幕写空**:`_save_rows` 逐行 `continue` 跳过时间无法解析的行，全部坏行则整份 segments.json 被写成 0 条且返回成功。全丢时抛错让前端提示（jpsub/edit.py）
- **掩膜多进程在 Windows/macOS 上会崩**:`fork` 启动方式只有 POSIX 有（macOS 上也不可靠），无条件使用会让 Windows 用户直接失败。改为 Windows/macOS 走平台默认（spawn），其余平台用 fork（jpsub/frames.py）
- **小区域打码的换位参数退化**:`swaprect` 方块尺寸下限 8 会超出小于 16px 的 `crop` 区域；把尺寸钳到区域内后，随机范围收窄又会让源/目标坐标双双退化成同一位置——`swaprect` 变成空操作，区域完全没打乱（实测 10×10/12×12/20×20 纯白画面下 100% 未被遮挡）。方块尺寸钳到「区域-2」以内并保证源/目标至少错开一档（jpsub/mask.py）
- **纯 ASCII 的 UTF-16 字幕仍导入 0 条**:首版用零字节占比 `count(0) > len//4` 判断，纯 ASCII 内容每两字节才有一个 0（占比恰为 1/2 但取样基数错），且后续用字符打分择优时两种字节序同分 → 判成 LE 乱码。改为统计零字节落在偶数位还是奇数位（LE 在奇数位、BE 在偶数位），占比 ≥0.6 才认定，纯 ASCII/CJK 的 LE/BE 全部正确，utf-8/sjis/binary 不再误判（jpsub/subtitle.py）
- **缓存路径是目录/无权限时被当成空缓存**:`TranslationCache` 把 `OSError` 一并吞掉，之后 `save()` 会静默覆盖掉原文件。只吞 JSON 损坏，`OSError` 原样抛出（jpsub/cache.py）
- **含 NUL 的译文会被当成有效译文**:`is_bad_tr` 不认 `\x00`，写进 ASS 会让渲染器截断/乱码。含 NUL 即判为无效译文（jpsub/handoff.py）
- **重跑时空的 `comment.txt` 会抹掉视频描述**:改为「txt 有效内容优先，否则沿用 segments.json 里已有的描述」（jpsub/pipeline.py）
- `tests/verify_pipeline.py` 增加 A12（27 项）：坏缓存不崩、折行不死循环且正常参数不变、抽帧参数校验、列表名拒绝路径穿越、无 BOM UTF-16 可解析（含纯 ASCII 与两种字节序）、打码换位参数合法且极小区域改用 drawbox（tests/）
：坏缓存不崩、折行不死循环且正常参数不变、抽帧参数校验、列表名拒绝路径穿越、无 BOM UTF-16 可解析（tests/）
- **改 `--crop`/`--fps` 重跑时 OCR 缓存会把旧文字套到新画面上（整片字幕错位）**:OCR 缓存以帧文件名为键，而帧名是抽帧序号（`frame_000001.jpg`），元数据只校验引擎/语言/放大/模型。改了裁剪区（如默认底部带到 `--crop 1` 全屏）或帧率后同序号帧的画面完全不同，旧识别文本仍被复用，再按它分段翻译即整片错位。缓存元数据升到 v3，纳入抽帧几何（crop/fps/start/end），几何变化整批作废重识别；无几何的旧缓存一并作废。批量模式把 crop/start 写进 `_batch/meta.json` 供阶段B 校验（jpsub/pipeline.py、jpsub/batch.py）
- **位置版 OCR 把分隔带编号当正文塞进下一帧**:多帧拼接图的分隔带内画了帧编号，位置版切帧时只有 `words.isdigit()` 才丢弃编号。实际识别常带尾点/括号/空格（`1.`、`(1)`、`1 2`），这些会被当作正文归到下一帧，该帧文本多出噪声行 → 分段与翻译错位。改为与无位置版共用的编号判据（`_marker_only`：数字 + 尾随标点/括号）（jpsub/ocr.py）
- **`is_bad_tr` 把句中双方括号的译文判废**:占位判据原来是 `re.search(r"\[\[.+\]\]")`，匹配任意位置的 `[[..]]`，模型漏改注释或用户手写注（`他说了[[什么]]`、`「[[重要]]」`）都会被当成 `[[原句]]` 占位 —— 长文模式逐句全废后退回整条 `[[原文]]`，译文丢失且反复重翻。改为锚定整段（`_PLACEHOLDER_ONLY` 全匹配：整段只由 `[[..]]` 块构成才算占位）（jpsub/handoff.py）
- `tests/verify_pipeline.py` 增加 A11：缓存随抽帧几何作废（改 crop/fps 作废、同几何复用、无几何旧缓存作废、`--force` 忽略）、编号带尾点/括号不混进正文、占位判据锚定整段、含双方括号译文不被判废且能进缓存、OCR→分段→翻译→展开每条译文对应自己的原文且时间轴连续（tests/）
- **长文拆句在闭引号处拆出碎标点句**:`split_sents` 原来只要闭引号后不是续接助词就切段，`「あ」。`、`『引用』。`、`「あ」「い」。` 都会拆出单独的 `。` 送翻，译文标点由模型自由生成（多一个句号或换成一个字），`「あ」！次。` 拆出的 `！` 又与前句脱开。改为闭引号紧邻句末符号时不断开（交给标点自身判定），并加收尾标号归并：只由 `。!?、，…` 构成的碎句原位并入前一句。拼接保真不变（`''.join(split_sents(t)) == t`）（jpsub/handoff.py）
- **长文模式下无句末标点的整条会丢译文**:OCR 常丢句号，`そんなこと言われても困るんだよなあ` 这类整条拆不出句，缓存未命中时 `long_translate` 拼出的空串覆盖了段上的 `tr`，随后 `expand_long_segments` 走「保持整条」分支，把日文原文当译文渲染。现在整条一句都没译成时记为 `[[原文]]`（续翻整条重试），不再写空串；部分句失败仍是只丢那一句（jpsub/pipeline.py）
- **译文调整器的自动保存把 `[[未译]]` 写进翻译缓存**:segments.json 带 `long` 时页面自动展开，未命中缓存的句子填 `[[未译]]`，60 秒自动保存把每个展开行的 `src → text` 一股脑 `cache.put`。改为跳过 `[[未译]]` 与 `[[原句]]` 占位，只把真正的译文写进缓存（jpsub/edit.py）
- `tests/verify_pipeline.py` 增加 A10：碎标点不独立成句、句中残段归并、拼接保真、无句末标点整条保留译文、整条失败记占位、占位不进缓存（tests/）
- **编辑器里新增字幕只填译文、原文留空时，原文被写成译文**:`_save_rows` 原来用 `src or t` 兜底，把空原文替换成译文落盘，之后翻译/校对都把这段当有日文原文处理。改为原文留空就写空（译文只进 `tr`），渲染不受影响（`handoff.resolve` 取 `tr`；「全片无译文才回退原文」的兜底仍在）。回归测试钉住「只填译文的新增行原文必须为空、且译文不被写进原文」（jpsub/edit.py、tests/verify_workdir.py、docs/edit.md）

### Fixed

- **重问/补问轮没有做术语预替换**:`ai.py` 的「返回行数与要求不符」重问与「缺行补问」两处都用原始 `srcs[j]` 拼消息,首轮替换好的 `⟦译名⟧` 到这两轮又变回日文原文,模型于是自行翻译术语、破坏全篇一致。两处改用 `_glossary_sub(...)`;实测补问消息由 `1 ホモが股間を叩いた` 变为 `1 ⟦木毛⟧が⟦股间⟧を叩いた`（jpsub/ai.py）
- **含术语的句子被逐句单发**:`_run_group` 把 `glossary` 词条当「毒句」判据,命中就单发,实测 172 句含术语 → 172 个请求(重翻全片 200 请求),且单句批次走 `count==1` 兜底,模型任何无编号单行都会被当译文收下。改为整组按 `group_batch` 成批,被内容审查拒掉或格式不符时仍由 `_flush` 二分降级到单句,只在真需要时付代价（jpsub/ai.py、tests/verify_pipeline.py、docs/perf.md）
- **内容审查整批被拒时整组句子静默消失**:`_flush` 里 `censored += 1` 缺 `nonlocal censored`(`censored` 在 `_run_group` 定义),一旦走到这条分支就 `UnboundLocalError`,被 `ThreadPoolExecutor` 吞掉——该组剩余句既没有译文也不写 `[[未译]]`,`fail_log` 里也没有,续翻根本不知道要重试。`CENSOR_RESET=True`(payload 级审查的端点)时必现。补 `nonlocal`;同时给线程池加 `_run_group_safe` 兜底(单组异常时把未写回的句子记未译并打警告);`_send` 改成记录进入时的消息长度,出错整段回滚(旧实现异常时只 pop 一条,重问轮会留下连续两条 user 污染后续批次)。实测 `CENSOR_RESET=True` + 全部请求被拒:改前 `{}`(两句凭空消失),改后 `{'あ':'[[未译]]','い':'[[未译]]'}`。兜底路径同时补 `on_batch`/进度通知——非长文流程靠 `on_batch=acc.update` 落盘,只写返回值的话未译句只留在 `translate-fails.txt`、segments 里看不到;实测整片 41 句全失败时 41/41 都写成 `[[未译]]`（长文模式按既有设计落 `[[原句]]` 占位）（jpsub/ai.py、tests/verify_pipeline.py）
- **空批次除零**:`ai.translate_texts_parallel([])` 走 `n_groups = 0` 后 `size` 计算除零崩溃(pipeline 有 `if not texts: return` 保护,cli/batch 直接调用时空列表会炸)。入口加空列表早退返回 `{}`（jpsub/ai.py）

### Changed
- **校对会把定稿译名改回去**:`proofread` 不加载名词对照表,校对提示词只有「修正不自然表达」,已定译名容易被回译成日文或换同义词,与 translate 的「同一术语全篇一致」冲突。`ai.proofread` 新增 `glossary` 参数,校对 system 增加「术语硬约束」段(禁止回译/改写/换同义,漏译时补上),只把本批原文里真出现的词条(最多 20 条)列进提示词;`jpsub proofread` 按与 translate 相同的来源加载对照表并传入（jpsub/ai.py、jpsub/cli.py、docs/cli.md、tests/verify_pipeline.py）
- **翻译端点改为 3 组配置,全部存在 `.env`**:`~/.jpsub/api-presets.json` 与 `jpsub preset list/add/use/del`、`--preset` 参数、`resolve_config` 的预设分支、`aiassist` 里的 `load_presets`/`set_preset`/`get_preset`/`delete_preset` 全部移除。改成 `.env` 里平铺 `API_BASE`/`API_KEY`/`MODEL`、`_2`、`_3` 三套键,加 `AI_PROFILE` 记当前组;启动时按 `AI_PROFILE` 把选中组展开成生效的三键。优先级收敛为「命令行 `--api-base`/`--api-key`/`--model` > 环境变量 `JPSUB_API_*`/`OPENAI_*` > `.env` 的当前组」。原因是预设文件会静默盖住 `.env`,而主页弹窗只显示预设、看不到 `.env`，放着两个占位预设(`http://a`/`http://b`)时整批翻译全部打到解析不了的域名（jpsub/settings.py、jpsub/ai.py、jpsub/aiassist.py、jpsub/cli.py、jpsub/pipeline.py）
- **主页「AI 接口/预设」改为「AI 接口」,3 组并排填 + 切换**:`GET /api-config` 返回三组现值、当前组、实际生效端点/模型/来源;`POST /api-config` 用 `settings.save_env_profiles` 一次写回 10 个键（保留缩进、引号风格与行尾注释，其余行逐字不动），当前组立即生效、不用重启;`POST /api-test` 按某一行填的值发一次最小对话请求，表格每行都能单独「测试」并显示可读失败原因。当前组端点或模型为空、组号越界、配置为空都会被拒绝，避免误切到空槽位后静默用错端点。旧的 `GET/POST /presets` 两个端点删除（jpsub/home.py、jpsub/settings.py、docs/home.md、docs/cli.md、docs/settings.md）
- 验收同步:`tests/verify_port_tools.py` A15 改为三组 `.env` 配置（切换组即换生效配置、显式参数/环境变量覆盖、非法组号归 1、写回后立即生效）;`tests/verify_webapp.py` A5 覆盖 `/api-config` 三组读写、切组立即生效、行尾注释保留、四种拒绝场景与 `/api-test` 失败/空组提示,`GET /` 快照按新页面更新;`/usage` 与 `/api-config` 因依赖本机真实状态从逐字节快照中移除，改为结构断言（tests/）
- **译文语序照搬日语**:`prompts/bb.txt` 原来只要求「忠实原意、口语化」，没有一条约束目标语语序，模型按最小改动逐词对位，`遅い時間に帰宅` 译成「很晚回家」而非「回家已经很晚了」。规则里补一条「按{tgt}语序重组、不照搬{src}成分顺序」并给正反例，同时限定拆句只在句内（跨输入行拆分会破坏行对齐）。注意翻译缓存按原句键存 `<工作目录>/cache.json`，改提示词不会重译旧句，复验需清缓存或换 `--cache`（prompts/bb.txt）
- **译文漏掉原文的「」**:21 个工作目录统计，原文含「」的 774 行里 82 行（10.6%）译文没有「」——其中 25 行原文引号配平、译文非空仍丢，21 行原文只有开引号（OCR 跨行残缺）被当噪声删，另有换成 `『』`/`"` 的。规则里「保留「」」只是并列半句，同时又有「标点一律全角」「错位/缺失的符号自动补正」，模型把它当待修正的日式标点。改为硬约束：原样保留同样的「」，不改用 `“”『』`、不删不合并，只有半个引号时也照原样保留、不补齐。丢在翻译阶段而非渲染（`_norm_punct` 与 `ass._wrap_line` 都不删字符）（prompts/bb.txt）
- **提示词改为契约式,并删掉代码内的第二份副本**:`jpsub/ai.py` 原来在 `PROMPT_FILE` 留空时用硬编码 f-string,与 `prompts/bb.txt` 已严重漂移(缺语序/引号契约、却要求「人名周围加空格」和「不写编号」);而 `docs/cli.md`、`settings.py`、`cli.py help` 都写「留空用内置默认(`prompts/bb.txt`)」,文档与实现不一致。现删除该 f-string,`_prompt_path` 统一解析「`--prompt` > `PROMPT_FILE` > 程序根目录 `prompts/bb.txt`」,相对路径按来源区分顺序(`--prompt` 先 cwd 再程序根,`PROMPT_FILE` 先程序根再 cwd),文件缺失直接抛 `FileNotFoundError`——打错路径时静默换一份提示词比报错危险。`prompts/bb.txt`、`prompts/voiceroid.txt`、`ai.proofread` 的校对提示词、`ai._chat` 的 OCR 提示词、视频背景/类型/术语追加段统一改为契约式(角色/输入契约/输出契约/硬约束),并把输出格式从「不写编号」改为与 `_parse_reply_lines` 主协议一致的「行号 + 空格 + 译文」:模型原先不回编号,只能由 `ai.py` 的「你的返回行数与要求不符」纠正轮补救,每批多一次请求;无法翻译的行约定写 `[[未译]]`(`handoff.is_bad_tr` 判为未译,不进缓存、不回显原文)。实测 3 句(含 OCR 残引号 `「死ねや!!`)一次请求全解析成功,单开引号按契约原样保留（prompts/bb.txt、prompts/voiceroid.txt、jpsub/ai.py、jpsub/ocr.py）
- **非源码部署需自带 `prompts/`**:删掉硬编码副本后,提示词只剩程序根目录 `prompts/*.txt` 一个来源,而 `pyproject.toml` 只打包 `jpsub` 包、wheel 里不含 `prompts/`——装机环境下 `translate` 会抛 `FileNotFoundError`。提示词按项目既有约定保持为程序根目录资源(与 `.env`、`glossary.txt`、`sensitive.txt` 同一分发方式,用户可直接编辑;放包内等于让用户去改 site-packages,改不动),报错信息里给出文件路径、程序根 `prompts/`、`--prompt`/`PROMPT_FILE` 指引与「非源码部署需自带该目录」提示;`docs/cli.md` §15、`docs/mask.md` 分发说明、`CHANGELOG` 升级注意都写明「非源码部署需自带 `prompts/`」。`_ROOT` 改用 `settings.program_root()`(源码=仓库根,冻结=exe 目录) （pyproject.toml、jpsub/ai.py、prompts/）
- **单句兜底会把译文开头的数字当行号剥掉**:`_NUM_PREFIX` 原先匹配任意数字前缀,「2 people showed up」→「people showed up」、「3 年后的故事」→「年后的故事」;同时编号行分隔符里的 `.` 会把「1.5 倍速」当行号 1 + 译文「5 倍速」。改为只剥行首的 `1`(单句批次唯一行号)并排除小数写法,`num_re` 的 `.`/`．` 后接数字时不再当分隔符（jpsub/ai.py、tests/verify_pipeline.py）
- **`{punct}` 占位在自定义模板里放在行首/行末时留空行**:替换逻辑原先只认「前后都有换行」的独占一行写法,其余情况非中文目标语会留下一行空行。改为:有标点规则直接替换,无规则用 `(?m)^[ \t]*\{punct\}[ \t]*\n?` 删掉整行(行首/行末/行内都能处理)（jpsub/ai.py）
- **编号行解析漏了全角/连字符分隔**:`_parse_reply_lines` 的分隔符集合只有 `\t . 、 。 : ： ) ） ]` 与空格,模型写「1，译文」「1-译文」时多句批次判为不可信、整批重问,单句批次则把行号一起当译文返回(实测 `1，译文` → 整行收下)。分隔符补 `,，-－–—`,单句兜底再按 `_NUM_PREFIX` 剥掉行首行号;docstring 补明「单句批次只有一行、不存在错位,允许按整行接受」（jpsub/ai.py）
- 同步文档:`docs/cli.md` §15 说明提示词查找顺序与「缺失即报错」;`docs/settings.md`、`jpsub/settings.py`、`jpsub/cli.py --prompt help`、`.env`、`.env.example`(新增该键)改为「留空用程序根目录 `prompts/bb.txt`」,`docs/readme.md` 目录表、`docs/perf.md` 对照表、`docs/mask.md` 分发说明同步。**升级注意**:提示词仍是程序根目录资源,wheel/打包部署要自带 `prompts/`;翻译缓存按原句键存,换提示词后需清 `<工作目录>/cache.json` 才生效

### Added

- **打码选取器新增「自动检测」分组**：**自动去人**（等价 `jpsub mask --auto`）与 **敏感词打码**（等价 `jpsub mask --sensitive`）两个按钮。检测在后台线程运行，页面每秒轮询 `/detect-status`，检出条目增量并入右侧列表末尾供复核，不覆盖已有条目、不写 `masks.json`（仍由「保存」落盘）；敏感词打码与命令行 `--sensitive` 一致会留下 `.jpsub/masks.sensitive.json`，自动去人只在内存里返回结果。新增 `POST /detect` 与 `GET /detect-status` 两个端点；检测进行中再点按钮提示「已有检测进行中」。检测失败（含缺敏感词表这类 `SystemExit`）只在页面提示「失败:…」，服务不退出（jpsub/mask.py）
- 新增 `tests/verify_picker_detect.py`：页面分组、`/detect` 端点、增量并入、失败与互斥、回归（tests/）

### Fixed

- **主页「翻译(run)」必崩（`argument should be a str or an os.PathLike object where __fspath__ returns a str, not 'NoneType'`）**：主页与批量脚本发的 `TranslateRequest` 不带 `work`，`pipeline.translate` 却直接 `Path(req.work)` → `run` 每次走到翻译阶段都抛 `TypeError`，任务板上只留这句 Python 内部报错，看不出原因。`TranslateRequest` 增加 `video`，`work` 缺省时由 `_work_of` 按视频推工作目录（命令行/调整器/批量行为不变）；主页任务失败时 `logs/home.log` 的一行记录与任务板提示现在带「异常类型 + 出错文件:行号」（jpsub/pipeline.py、jpsub/home.py、docs/home.md）
- **`run --force` 重跑时 OCR/筛选失败会把旧结果当新结果写回**：旧代码在 `finally` 之后的 `save_work` 用 `segs`，识别中途异常时它不是本次结果 —— 一次实测失败后 259 句的 `segments.json` 被覆盖成 29 句 0 译文的陈旧 OCR 结果（旧文件只剩 `.jpsub/backup/`）。现在异常直接向上抛、不动 `segments.json`，并打印「本次识别失败,保留已有 …(未改动)」（jpsub/pipeline.py）
- `tests/verify_pipeline.py` 增加 A8（缺 `work` 时按视频推断）与 A9（OCR 失败后 `segments.json` 逐字节不变、不写备份）回归（tests/）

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
- **主页「复制info」丢标签行且不能改**:`/info` 后端把 `标签:` 开头的行过滤掉了，复制出来的 info 缺标签，得再去「复制tag」逐个点。现在「复制info」打开弹窗显示 `info.txt` 全文（含标签行），可直接编辑后「保存」原子写回（`POST /info-save`，改「标签:」行后「复制tag」同步），再点「复制」进剪贴板（jpsub/home.py）
- **info.txt 只有简介/标签过术语表，标题和作者是原文**:下载写盘时 `title`/`uploader` 直接取自 yt-dlp 原始信息，含敏感词的标题（如「淫夢」）原样落进 `info.txt`，再被投稿/翻译读到。抽出 `download.render_info()`，标题/原作者/原简介/标签全部先过 `glossary_sub`（长词优先）；主页「复制info」弹窗保存同样替换，并把替换后的文本回传覆盖编辑框、提示「已按术语表替换了敏感词」，不静默改内容（jpsub/download.py、jpsub/home.py）
- **主页术语表与下载侧替换读的不是同一个文件**:主页「术语表」写 `~/.jpsub/glossary.txt`，而下载写 `info.txt` 时只读程序根 `glossary.txt` —— 在弹窗里加的词条对 info 替换完全无效，看起来像「替换功能没了」。现统一到程序根 `glossary.txt`（翻译侧 `pipeline.load_glossary`、主页读写、下载替换三处同源）（jpsub/home.py、jpsub/pipeline.py）
- **运行数据散落用户主目录 `~/.jpsub`**:术语表、用量统计、百度 OCR 额度状态、投稿 cookies 都写 `~/.jpsub/`，与「所有东西都在程序文件夹」的约定不符，用户也找不到。改为程序根下 `data/`（`settings.data_dir()`）：`usage.json`、`baidu_ocr_state.json`、`cookies.json`，并在 `.gitignore` 里排除整个 `data/`（jpsub/settings.py、jpsub/aiassist.py、jpsub/ocr.py、jpsub/upload.py）
- **B 站登录态改为 `.env` 的单个量 `BILI_COOKIE`**:原先登录态是 `data/cookies.json` 文件、`jpsub upload --login` 与主页各写各的，用户还得自己找文件。现在唯一真源是 `.env` 的 `BILI_COOKIE`（只放 bilibili 域，`SESSDATA=...; bili_jct=...; ...`）：`jpsub upload --login` 校验后写这一行，主页「登录B站」弹窗预填并编辑同一行，投稿时 `upload.sync_cookie_file()` 把它派生成 `BILIUP_COOKIE`(`data/cookies.json`) 供 `bili.py` 使用（jpsub/settings.py、jpsub/upload.py、jpsub/home.py）
- `.env` 写回逻辑抽成 `settings.save_env_values()`，AI 三组配置与 `BILI_COOKIE` 共用一份（原先只有 `save_env_profiles` 一套，且补键时 `hints` 键名写成 `API_PROFILE` 导致 `AI_PROFILE` 行尾注释从不生效）（jpsub/settings.py）
- **B 站登录依赖已归档的 biliup-rs，且主页没有登录入口**:投稿要 cookie，但唯一生成 cookie 的路径是外部二进制 `biliup login`（biliup-rs 仓库已归档），主页只有「投稿」按钮、没有登录入口。新增内置 `jpsub/bili_login.py`：复用浏览器里已登录 B 站的 cookie（`SESSDATA`/`bili_jct` 等），解析 → 调 `nav` 接口校验 → 原子写 `data/cookies.json`（biliup 兼容格式，`bili.py` 直接可用），全程不扫码、不依赖任何外部二进制；`jpsub upload --login [--cookie '...'|-]` 与主页「登录B站」弹窗（粘贴 + 保存并校验）都走它（jpsub/bili_login.py、jpsub/upload.py、jpsub/cli.py、jpsub/home.py）
- `jpsub upload --login` 不再要求位置参数 `work`（登录与具体条目无关）（jpsub/cli.py）
- `--cookie` 额外支持 yt-dlp/浏览器扩展导出的 Netscape `cookies.txt`（7 列 Tab 分隔，含 `#HttpOnly_` 行），可直接 `--cookie - < cookies.txt`（jpsub/bili_login.py）
- **译文调整器预览的是打码后的视频**:`WorkDir.video()` 的回退分支按扩展名 glob 后 `sorted()` 取第一个，而 `X.masked.mp4` 排序在 `X.mp4` 之前（`a` < `p`），只要目录里有打码产物，`video()` 就返回产物 —— 编辑页预览、`mask` 再打码、烧录、主页「有视频」判断全都作用在已处理画面上（实测 6 个条目中招）。新增 `workdir.is_product()`（`.masked`/`.burned`/`.cut`），`video()` 两个分支都跳过产物，原视频没了才返回 `None`（jpsub/workdir.py）
- `tests/verify_workdir.py` 选片规则新增「只剩产物 → None」「原视频+cut 产物 → 原视频」，并把「带 id 目录命中产物」的旧期望改成原视频（tests/verify_workdir.py）
- `tests/verify_webapp.py` 新增 A5 多项：`/info` 全文含标签行、`/info-save` 写回、按术语表替换敏感词、改标签行后 `/tags` 同步、越界名与无工作目录回 `ok:false`；另加 `check_config_paths` 五项：用量/OCR 状态/cookies 落 `data/`、`data/` 已 gitignore、翻译侧与下载侧术语表同源、主页术语表全局指向程序根（tests/verify_webapp.py）；并新增「下载 info 的标题/原作者/标签过术语表」「剔除网盘行」断言（tests/verify_webapp.py）
- 术语表解析抽成 `utils.read_glossary()`，`pipeline.load_glossary` 与 `download._load_glossary` 共用一份实现（原先两份逐行复制，路径还各指一处）（jpsub/utils.py）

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
- **翻译提示词可替换**：`PROMPT_FILE` / `--prompt` 指定提示词文件（支持 `{src}/{tgt}/{punct}` 占位符），默认提示词 `prompts/bb.txt`；从任意目录启动都能找到（相对路径解析失败回退程序根目录）。提示词位置其后未变（见 Unreleased 的分发说明）。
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
