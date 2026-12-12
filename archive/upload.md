> **本页为历史细节归档。** 规范文档见 [概览](../docs/readme.md)：概念在 Learn、任务在 Guides、导出在 Reference，入口见仓库根 AGENTS.md 的 Docs Index。

# 投稿(upload)

把工作目录成品投稿到 B 站:默认投打码视频(没有则原视频),弹窗下拉可改投烧录版/原视频;标题默认 info.txt 原标题(弹窗可改),封面 `cover.jpg` 自动上传。

> 投稿已内置（`jpsub/bili.py`，自 biliup 裁剪的 vendored 实现），登录也内置（`jpsub/bili_login.py`，复用浏览器 cookie），不需要任何外部二进制。实现细节与上游同步流程见 [bili.md](bili.md)。

## 登录(复用浏览器 cookie)

不做二维码/账号密码登录:直接用浏览器里已登录的 B 站 cookie。**登录态只存 `.env` 的
`BILI_COOKIE` 一个量**(`SESSDATA=...; bili_jct=...; ...`),投稿时在内存里组装成
`bili.py` 要的 cookie 文档直接传进去,不落任何文件。

1. 浏览器登录 B 站,`F12` → 网络 → 点任意 bilibili 请求 → 复制请求头里的 `Cookie`(含 `SESSDATA`、`bili_jct`)。
2. 写进登录态(会先调 `nav` 接口校验,通过才写 `.env`):

```bash
jpsub upload --login --cookie 'SESSDATA=...; bili_jct=...; DedeUserID=...'
jpsub upload --login --cookie -     # 从 stdin 读,便于剪贴板直接灌入
jpsub upload --login                # 不给 --cookie 时也从 stdin 读
```

主页「登录B站」按钮做同一件事:弹窗预填当前 `BILI_COOKIE`,粘贴/改完点「保存并校验」→ 写 `.env`。

`--cookie -` 也吃 **yt-dlp 导出的 Netscape cookies.txt**(7 列 Tab 分隔),可以直接
`jpsub upload --login --cookie - < cookies.txt`。导出方法见 [faq.md](faq.md)。

cookie 过期时投稿会报「登录失败」,重新贴一次即可(登录态只有 `.env` 一处,没有要清的派生文件)。

## 配置(.env)

| 变量 | 说明 |
| --- | --- |
| `BILI_COOKIE` | B 站登录 cookie(唯一真源,只放 bilibili 域),主页「登录B站」读写 |
| `UPLOAD_TID` | 分区 tid,默认 22(鬼畜调教);26 音MAD / 126 人力VOCALOID / 216 鬼畜剧场 |
| `UPLOAD_PREFIX` | 标题前缀(如 `[搬运]`),主页「保存前缀」写回 `.env` 这一项并立即生效 |
| `UPLOAD_TAGS` | 兜底标签(info.txt 无标签行时用),逗号分隔 |
| `UPLOAD_DELAY` | 定时发布延迟秒数,0=立即(B 站 可选范围 5 分钟 ~ 15 天,如 3600=1 小时后) |

## 命令行

```bash
jpsub upload <工作目录>                        # 标题默认原标题+前缀,标签取 info
jpsub upload <工作目录> --title "..." --desc "..." --tags "a,b" --tid 22 --delay 3600
jpsub upload <工作目录> --video "标题.masked.burned.mp4"   # 指定投稿哪个视频
```

- 视频成品定位:不指定时投 **纯打码版 > 原视频**(与旧行为逐项一致,原视频沿用「优先与目录同名」);`--video <文件名>` 可指定工作目录内任一视频。烧录版 `<名>.burned.mp4`、打码+烧录 `<名>.masked.burned.mp4`、切片 `<名>.cut.mp4` 只在显式指定时投;目录里只剩这类产物时 `--video` 必填,网页下拉会显示空选项逼你选
- 标题:默认 info.txt 原标题(不翻译),可在网页弹窗里改;标题前缀存 `.env` 的 `UPLOAD_PREFIX`(网页「保存前缀」写回该键,重启后仍有效),投稿时自动拼在标题前
- 简介:原标题/原作者/投稿时间/原视频 URL + 多行原简介(网盘行下载时已剔除) + 末尾一行「标签: ...」（照原站简介的写法带上标签；info.txt 没有「标签:」行时不加）
- 标签:直接用 info.txt 标签行;无标签行时回退 `UPLOAD_TAGS`
- 分区:主页下拉选(中文),默认 `UPLOAD_TID`(鬼畜调教)
- 转载声明(copyright=2)自动填 info.txt 首行的原视频 URL
- 成功后 BV 号写入工作目录 `upload.json`(`{bvid, aid, time}`);**重复投稿先查此文件拦截**,重投需手动删除
- 定时发布:`--delay`/`UPLOAD_DELAY`/主页「定时」框都按「从现在起多少秒」算,`0`=立即;B 站 可选范围是 5 分钟 ~ 15 天,超出范围会打印提示(可能被按立即发布处理,也可能被接口拒绝、投稿按失败处理)。提交后自动回读稿件的 `dtime` 校验是否真的排上,没排上打印警告(不再静默按立即发布处理)

## 主页

选中条目 →「投稿」按钮:弹窗列出工作目录里的全部视频(标签｜文件名｜大小,默认选中打码版),再预填标题(默认 info 原标题)/简介/标签/分区(中文下拉)/定时发布(秒),可编辑后「确认投稿」,标题前缀文本框保存到 `.env` 的 `UPLOAD_PREFIX`,重启后仍有效;进度显示在任务列表。**元信息是异步拉取的,加载期间弹窗表单禁用**,预填只在空框里填(不覆盖你已输入的内容);标题下方实时预览「前缀+标题」的最终视频标题,提交时状态行也带一遍,免得填了标题却被预填/前缀改掉。批量脚本同样支持:

```
upload <条目名>
upload <条目名> --delay 3600
```

## 风险提示

- 标题/简介含敏感词可能过审失败:info.txt 里只有「原简介」段与「标签」行按 glossary 替换(长词优先),标题/原作者/URL 保留源站原文;投稿前可在弹窗里手动改标题与简介
- 登录态只存在 `.env` 的 `BILI_COOKIE`,该文件已被 `.gitignore` 排除,不要提交进仓库
