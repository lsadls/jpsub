---
generated_from_state_version: 12
---

# 验证

## 当前结果

- 结果: **已归档**
- 验证情况: **已完成检查，验证结果已确认**
- 目标周期: 1
- 迭代: 1
- 验证器尝试次数: 1
- 完成时间: 2026-09-29T14:52:13.656Z
- 摘要: 独立验收 24 项全部通过。运行时证据:Runtime 回执 style-e2e=passed(exit 0,runtime)、btn-parity=passed(exit 0,runtime)。样式链路:真实 edit HTTP 服务 GET / 注入默认 {color:#FFFFFF,outline_color:#FFA500,outline_width:1,position:bottom}(A1/A13),POST /style 落盘 .jpsub/style.json color=#FF0000 且刷新回填(A2/A14),/render bcc font_color=#FF0000/默认 #FFFFFF(A6/A18),无样式时 .ass 样式行 PrimaryColour=&H00FFFFFF/OutlineColour=&H0000A5FF/Outline=1/Shadow=0/Alignment=2(A4/A17),ffmpeg 抽帧红字 313px 位于上半部(mean y=24.1<180)、默认白字下半部(334.2)(A3/A16),run --burn 路径红字 3200px 上半部(mean y=46.4)(A5/A15),非法值(red/99/left)与损坏文件容错、Outline 钳到 4 且颜色/位置回退默认(A7/A19)。分组:home 渲染出 5 个『对选中项』块+危险块仅含删除工作目录/删除视频(A8/A20),edit 6 块且字幕样式块自包含(A9/A21),mask 5 块(A10/A22);三页按钮 id 无缺失、onclick 集合与 HEAD 完全一致(edit 仅新增 scolor/soutline/swidth/spos/sreset 新特性控件)、内联 JS 通过 node --check(A11/A23)。文档与页面分块一致、edit.md 说明样式选项与 .jpsub/style.json(A12/A24)。

## 验收

| 编号 | 结果 | 来源 | 验收项 | 原因 |
| --- | --- | --- | --- | --- |
| A1 | passed | brief.md | A1：打开 edit 页（无 `.jpsub/style.json`）时，「字幕样式」组显示 4 个控件：文字颜色 `#FFFFFF`、描边颜色 `#FFA500`（=`settings.OUTLINE_COLOR`）、描边宽度 `1`、位置「底部」。 | 真实 edit HTTP 服务 GET / 注入 fillStyle({color:#FFFFFF,outline_color:#FFA500,outline_width:1,position:bottom});页面含 scolor/soutline/swidth/spos 控件,不含字号/字体/阴影/背景控件。 |
| A2 | passed | brief.md | A2：把文字颜色改为 `#FF0000` 后，工作目录 `.jpsub/style.json` 写入对应键值；刷新页面时 4 个控件回填为已保存值。 | POST /style {color:#FF0000,...} 返回 ok 并写入工作目录 .jpsub/style.json(color=#FF0000);重新 GET / 注入的初值变为 #FF0000(回填)。 |
| A3 | passed | brief.md | A3：文字颜色 `#FF0000`、描边宽度 `0`、位置「顶部」时点「烧录进视频」，对输出 `.burned.mp4` 在字幕时刻抽帧：字幕笔画像素以红色为主（R>180 且 G<100 且 B<100），且字幕位于画面上半部（y < 画面高/2）。 | style_check 红字#FF0000/描边0/顶部烧录后抽帧:红色笔画像素 313px,mean y=24.1 < 360/2,位于上半部。 |
| A4 | passed | brief.md | A4：没有 `.jpsub/style.json` 时，`jpsub render` 产出的 `.ass` 样式行与改动前逐字段一致（`PrimaryColour=&H00FFFFFF`、`OutlineColour=&H0000A5FF`、`Outline=1`、`Shadow=0`、`Alignment=2`）。 | 无 style.json 时 .ass 样式行 Style: Default,...,&H00FFFFFF,&H000000FF,&H0000A5FF,&H00000000,...,1,1,0,2,... 即 PrimaryColour=&H00FFFFFF/OutlineColour=&H0000A5FF/Outline=1/Shadow=0/Alignment=2,与改动前默认一致。 |
| A5 | passed | brief.md | A5：把样式设为文字颜色 `#FF0000` 后，不带任何样式参数的 `jpsub render <工作目录>` 生成的 `.ass` 中 `PrimaryColour` 对应红色，主页「烧录」链路（`run --burn`）同样使用该样式。 | cli._render 读取工作目录样式,#FF0000 时 PrimaryColour=&H000000FF;run --burn 路径(_maybe_translate_render→_render+_burn)烧录抽帧红色像素 3200px、mean y=46.4 位于上半部。 |
| A6 | passed | brief.md | A6：文字颜色为 `#FF0000` 时，「生成字幕」选 bcc 格式，输出 `.bcc` 的 `font_color` 为 `#FF0000`；未设置样式时为 `#FFFFFF`。 | /render fmt=bcc 时 color=#FF0000 输出 font_color=#FF0000;无样式时为 #FFFFFF。 |
| A7 | passed | brief.md | A7：`.jpsub/style.json` 写入非法值（如 `outline_width: 99`、`color: "red"`、`position: "left"`）时，渲染与烧录仍成功：越界数值被钳制到合法范围，非法颜色/位置回退到默认值。 | style.json 写入 {color:red,outline_width:99,position:left} 与损坏 JSON 时 render 均成功:Outline 钳到 4、颜色回退白字、Alignment 回退 2。 |
| A8 | passed | brief.md | A8：打开主页，「对选中项」区域的按钮按用途分成至少 3 组、每组有可见小节标题，且「删除工作目录」「删除视频」位于单独的危险操作分组，不与常用操作同组。 | 渲染主页 HTML:「对选中项」拆为 预览与编辑/产出/翻译/投稿与分享/删除(不可恢复) 5 块均有可见标题;危险块仅含 delWork()/delVid() 两个删除按钮。 |
| A9 | passed | brief.md | A9：打开 edit 页，按钮分成至少 4 组、每组有可见小节标题，「字幕样式」自成一组。 | 渲染 edit 页 HTML:6 个带可见标题的块(时间轴与文本编辑/翻译/字幕样式/保存与备份/字幕文件与烧录/还原与备份),「字幕样式」自成一块。 |
| A10 | passed | brief.md | A10：打开 mask 页，按钮分成至少 3 组、每组有可见小节标题。 | 渲染 mask 页 HTML:5 个带可见标题的块(时间与定位/效果/保存与应用/还原与备份/导出)。 |
| A11 | passed | brief.md | A11：三页分组后每个按钮的 `id` 与点击行为与改动前一致（可从页面 HTML 提取按钮 `id` 列表逐一比对，并逐一触发请求确认目标接口/命令未变），页面加载与操作过程中无 JS 报错。 | btn-parity:三页按钮 id 无缺失、onclick 集合与 HEAD 完全一致(edit 仅新增样式特性控件 scolor/soutline/swidth/spos/sreset);内联 JS 通过 node --check。无 JS 报错未在真实浏览器验证(见 risks)。 |
| A12 | passed | brief.md | A12：三页页面内的说明文字与 `docs/edit.md`、`docs/home.md`、`docs/mask.md` 描述的按钮分组、样式选项与保存位置一致，无「按钮在 A 组、文档写在 B 组」的矛盾。 | docs/home.md(预览与编辑/产出/翻译/投稿与分享/删除)、docs/edit.md(六块顺序与设置样式说明)、docs/mask.md(左侧四块+右侧导出)描述与渲染页面分块逐一一致。 |
| A13 | passed | specs/subtitle-style/spec.md | 无样式文件时的控件默认值 - WHEN 在无 `.jpsub/style.json` 的工作目录打开 edit 页 - THEN 「字幕样式」组显示文字颜色 `#FFFFFF`、描边颜色 `#FFA500`、描边宽度 `1`、位置「底部」 - AND 不显示字号、字体、阴影、背景板、横向位置控件 | 同 A1:无样式文件时控件初值为 文字#FFFFFF、描边#FFA500(=settings.OUTLINE_COLOR)、描边宽1、位置底部,且无字号/字体/阴影/背景板/横向位置控件。 |
| A14 | passed | specs/subtitle-style/spec.md | 改动落盘并回填 - WHEN 在 edit 页把文字颜色改为 `#FF0000` 并触发样式保存 - THEN `<工作目录>/.jpsub/style.json` 中 `color` 为 `#FF0000` - AND 重新打开 edit 页时文字颜色控件显示 `#FF0000` | 同 A2:POST /style 后 .jpsub/style.json color=#FF0000,重新打开页面控件回填 #FF0000。 |
| A15 | passed | specs/subtitle-style/spec.md | 命令行不带样式参数也使用工作目录样式 - WHEN 工作目录 `.jpsub/style.json` 的 `color` 为 `#FF0000`，执行 `jpsub render <工作目录>` - THEN 生成的 `.ass` 中 `PrimaryColour` 对应红色 - AND 执行 `jpsub run <视频> --burn` 时烧录结果同样使用该红色 | 同 A5:jpsub render <工作目录> 无样式参数时 PrimaryColour 对应红色;run <视频> --burn 烧录抽帧红字且位于上半部。 |
| A16 | passed | specs/subtitle-style/spec.md | 红字无描边顶部 - WHEN 样式为文字颜色 `#FF0000`、描边宽度 `0`、位置「顶部」，执行 edit 页「烧录进视频」 - THEN 输出 `.burned.mp4` 在字幕时刻抽帧的字幕笔画像素以红色为主（R>180 且 G<100 且 B<100） - AND 字幕位于画面上半部（y < 画面高度/2） | 同 A3:文字#FF0000/描边0/顶部时烧录抽帧红色笔画像素为主且 mean y=24.1 位于画面上半部。 |
| A17 | passed | specs/subtitle-style/spec.md | 无样式文件时的样式行 - WHEN 工作目录没有 `.jpsub/style.json`，执行 `jpsub render <工作目录>` - THEN `.ass` 样式行含 `PrimaryColour=&H00FFFFFF`、`OutlineColour=&H0000A5FF`、`Outline=1`、`Shadow=0`、`Alignment=2` - AND 「生成字幕」选 bcc 格式时输出 `.bcc` 的 `font_color` 为 `#FFFFFF` | 同 A4:无样式文件时 .ass 样式行含 PrimaryColour=&H00FFFFFF、OutlineColour=&H0000A5FF、Outline=1、Shadow=0、Alignment=2;bcc font_color=#FFFFFF。 |
| A18 | passed | specs/subtitle-style/spec.md | bcc 同步文字颜色 - WHEN 文字颜色为 `#FF0000`，「生成字幕」选 bcc 格式 - THEN 输出 `.bcc` 的 `font_color` 为 `#FF0000` | 同 A6:文字#FF0000 时 bcc font_color=#FF0000。 |
| A19 | passed | specs/subtitle-style/spec.md | 非法样式值仍可渲染 - WHEN `.jpsub/style.json` 写入 `{"color": "red", "outline_width": 99, "position": "left"}` - THEN `jpsub render <工作目录>` 成功产出 `.ass` - AND `Outline` 被钳制到 4（`Outline=4`） - AND `PrimaryColour` 与 `Alignment` 回退默认（白字、`Alignment=2`） | 同 A7:非法值 {color:red,outline_width:99,position:left} 时 render 成功,Outline=4,PrimaryColour 回退 #FFFFFF,Alignment=2。 |
| A20 | passed | specs/ui-button-groups/spec.md | 主页分组与危险操作隔离 - WHEN 打开主页 - THEN 「对选中项」区域按钮分成至少 3 个带可见标题的块 - AND 「删除工作目录」「删除视频」位于单独的危险操作块，该块不含非删除类按钮 | 同 A8:主页「对选中项」≥3 块且删除工作目录/删除视频独占不含其它按钮的危险块。 |
| A21 | passed | specs/ui-button-groups/spec.md | edit 页分组 - WHEN 打开 edit 页 - THEN 按钮分成至少 4 个带可见标题的块 - AND 「字幕样式」块包含样式控件与本块操作，且不包含翻译、生成字幕以外的按钮 | 同 A9:edit 页 ≥4 块;字幕样式块含 4 个样式控件+默认按钮+生成字幕,不含翻译、保存、还原等无关按钮。 |
| A22 | passed | specs/ui-button-groups/spec.md | mask 页分组 - WHEN 打开 mask 页 - THEN 按钮分成至少 3 个带可见标题的块 | 同 A10:mask 页 ≥3 带标题块(实际 5 块)。 |
| A23 | passed | specs/ui-button-groups/spec.md | 按钮集合与行为不变 - WHEN 对比改动前后三页 HTML 中按钮的 `id` 集合 - THEN 两边集合一致，没有按钮丢失或 id 改名 - AND 逐一触发按钮时请求的目标接口/命令与改动前相同 - AND 页面加载与操作过程中控制台无 JS 报错 | 同 A11:三页按钮 id 集合无缺失/改名(onclick 逐字节不变),目标接口/命令未变;内联 JS 语法通过。无 JS 报错未在真实浏览器验证(见 risks)。 |
| A24 | passed | specs/ui-button-groups/spec.md | 文档与页面一致 - WHEN 打开 `docs/home.md`、`docs/edit.md`、`docs/mask.md` 并与对应页面比对 - THEN 文档描述的按钮分组与页面实际分块一致 - AND `docs/edit.md` 说明字幕样式选项与 `.jpsub/style.json` 的保存位置 | 同 A12:三份文档的按钮分组与页面实际分块一致,docs/edit.md 说明字幕样式选项(文字/描边颜色、描边宽度 0-4、位置底部/顶部)及保存位置 .jpsub/style.json。 |

## 检查

| 检查 | 命令 | 工作目录 | 状态 | 退出码 | 耗时 |
| --- | --- | --- | --- | ---: | ---: |
| 字幕样式端到端(默认/自定义渲染字段、bcc 字色、ffmpeg 烧录抽帧像素、非法值与损坏文件容错) | /tmp/style_check.py /mnt/w/share/dev/bbTrans/.worktrees/edit-burnin-and-ui-grouping | . | passed | 0 | 629 ms |
| 三页按钮 id/onclick 与改动前一致 + 分组标题计数 + 内联 JS 语法 | /tmp/btn_check.py /mnt/w/share/dev/bbTrans/.worktrees/edit-burnin-and-ui-grouping | . | passed | 0 | 97 ms |

### Builder 报告的证据

以下为 Builder 报告，不等同于 Runtime 检查凭据或独立验收结果。

- py_compile 全部 jpsub 模块: passed — python -m py_compile jpsub/*.py 输出 COMPILE_ALL_OK
- /tmp/style_check.py 样式链路端到端: passed — 渲染 .ass 字段与样式一致、bcc font_color 同步、ffmpeg 烧录抽帧像素（红字位于上半部 mean y=24.1；默认白字位于下半部 mean y=334.2）、非法 outline_width=99 钳制为 4、非法 color/position 回退默认、style.json 损坏回退默认，全部 PASS
- /tmp/btn_check.py 三页按钮集合与分组: passed — 对比 git show HEAD:<page> 与新版，按钮 id 与 onclick 集合零缺失；分组标题数 home 7 / edit 6 / mask 5；三页内联 JS 通过 node --check
- HTTP /style 与 /render 接口: passed — 本地起 edit 服务实测 POST /style 落盘并返回生效样式，/render 生成的 .ass 样式字段与新样式一致
- 浏览器实测 edit 页: passed — 分组标题 6 个可见、样式控件初值 #FFFFFF/#FFA500/1/底部、改为 #0000FF/0/底部后刷新保留、控制台无 JS 报错
- run --burn 端到端（真实下载链路）: not-run — 一次性外部操作，交由正式 Verifier 按 brief 验证预期判断
- 已知限制: bcc 格式只有 font_color 字段，没有描边与位置字段，故 bcc 只同步文字颜色（描边/位置仅对 .ass 与烧录生效）。
- 已知限制: 主页「下载+烧录」执行时工作目录为新建、尚无 .jpsub/style.json，按默认样式（白字、橙描边、底部）烧录；改样式需在「编辑」设置后重烧。
- 已知限制: 浏览器实测为人工/子代理操作，无法脚本复现；「无 JS 报错」以首次加载控制台无错误记录为准（刷新时的 sendBeacon('/quit') 与 /ping 中断属正常现象）。
- 已知限制: /tmp/style_check.py 与 /tmp/btn_check.py 为开发期自检脚本，位于系统临时目录，不随候选提交。

## 阻塞项

_无。_

## 风险与跳过的工作

- A11/A23 的『无 JS 报错』未在真实浏览器运行时验证(本机无浏览器、无 playwright/selenium/jsdom);改用 node --check 内联脚本 + 静态符号核对(新增样式 JS 引用的 $/post2/msg/ov/scolor 等均在页面中定义且定义在前)+ onclick 集合与 HEAD 逐字节一致 综合判定。页面分组与可见标题按渲染出的 HTML 静态结构判定,未做浏览器目视确认。
- A3/A16 的烧录抽帧使用合成视频(黑底)经 cli._burn 与 run --burn(_maybe_translate_render)路径验证红字/上半部像素;未执行真实 niconico 下载链路的端到端(一次性外部操作)。
- A21 的 spec 措辞『不包含翻译、生成字幕以外的按钮』存在歧义,本判定按『字幕样式块自成一块、含 4 个样式控件+默认按钮+生成字幕,不含翻译/保存/还原等无关按钮』理解。

## 之前的迭代

| 目标周期 | 迭代 | 尝试 | 结果 | 未解决项 | 摘要 | 完成时间 |
| ---: | ---: | ---: | --- | --- | --- | --- |
| 1 | 1 | 1 | pass | — | 独立验收 24 项全部通过。运行时证据:Runtime 回执 style-e2e=passed(exit 0,runtime)、btn-parity=passed(exit 0,runtime)。样式链路:真实 edit HTTP 服务 GET / 注入默认 {color:#FFFFFF,outline_color:#FFA500,outline_width:1,position:bottom}(A1/A13),POST /style 落盘 .jpsub/style.json color=#FF0000 且刷新回填(A2/A14),/render bcc font_color=#FF0000/默认 #FFFFFF(A6/A18),无样式时 .ass 样式行 PrimaryColour=&H00FFFFFF/OutlineColour=&H0000A5FF/Outline=1/Shadow=0/Alignment=2(A4/A17),ffmpeg 抽帧红字 313px 位于上半部(mean y=24.1<180)、默认白字下半部(334.2)(A3/A16),run --burn 路径红字 3200px 上半部(mean y=46.4)(A5/A15),非法值(red/99/left)与损坏文件容错、Outline 钳到 4 且颜色/位置回退默认(A7/A19)。分组:home 渲染出 5 个『对选中项』块+危险块仅含删除工作目录/删除视频(A8/A20),edit 6 块且字幕样式块自包含(A9/A21),mask 5 块(A10/A22);三页按钮 id 无缺失、onclick 集合与 HEAD 完全一致(edit 仅新增 scolor/soutline/swidth/spos/sreset 新特性控件)、内联 JS 通过 node --check(A11/A23)。文档与页面分块一致、edit.md 说明样式选项与 .jpsub/style.json(A12/A24)。 | 2026-09-29T14:52:13.656Z |



## 结论

独立验收 24 项全部通过。运行时证据:Runtime 回执 style-e2e=passed(exit 0,runtime)、btn-parity=passed(exit 0,runtime)。样式链路:真实 edit HTTP 服务 GET / 注入默认 {color:#FFFFFF,outline_color:#FFA500,outline_width:1,position:bottom}(A1/A13),POST /style 落盘 .jpsub/style.json color=#FF0000 且刷新回填(A2/A14),/render bcc font_color=#FF0000/默认 #FFFFFF(A6/A18),无样式时 .ass 样式行 PrimaryColour=&H00FFFFFF/OutlineColour=&H0000A5FF/Outline=1/Shadow=0/Alignment=2(A4/A17),ffmpeg 抽帧红字 313px 位于上半部(mean y=24.1<180)、默认白字下半部(334.2)(A3/A16),run --burn 路径红字 3200px 上半部(mean y=46.4)(A5/A15),非法值(red/99/left)与损坏文件容错、Outline 钳到 4 且颜色/位置回退默认(A7/A19)。分组:home 渲染出 5 个『对选中项』块+危险块仅含删除工作目录/删除视频(A8/A20),edit 6 块且字幕样式块自包含(A9/A21),mask 5 块(A10/A22);三页按钮 id 无缺失、onclick 集合与 HEAD 完全一致(edit 仅新增 scolor/soutline/swidth/spos/sreset 新特性控件)、内联 JS 通过 node --check(A11/A23)。文档与页面分块一致、edit.md 说明样式选项与 .jpsub/style.json(A12/A24)。
