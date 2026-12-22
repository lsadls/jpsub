# <a id="upload"></a>投稿到 B 站

结果：稿件已投稿，BV 号写回 `upload.json`。

前置：[投稿与登录态](../learn/18-投稿.md#upload)。

1. 先登录：浏览器登录 B 站 → F12 → 任意 bilibili 请求 → 复制请求头 `Cookie`，执行：
   ```bash
   jpsub upload --login --cookie 'SESSDATA=...; bili_jct=...'
   ```
   校验后写入 [`.env`](../reference/环境配置.md#.env) 的 [`BILI_COOKIE`](../reference/环境配置.md#BILI_COOKIE)（唯一真源）。也可 `--cookie -` 从 stdin 读 yt-dlp 导出的 cookies.txt。
2. 主页 ② 选中条目 → 「投稿」，弹窗选视频（默认打码版）、预填标题/简介/标签/分区/定时（标签可用「标签组」下拉从 [`.env`](../reference/环境配置.md#.env) 的 `UPLOAD_TAG_GROUPS` 选一组，也能手改），确认上传；或命令行：
   ```bash
   jpsub upload output/sm114514.jpsub --title "标题" --tid 22 --delay 3600
   ```
3. 成功后 BV 号写 `upload.json`；重复投稿默认拦截，网页弹窗确认后重投，命令行加 [`--force`](../reference/投稿与用量.md#--force)（旧记录先备份到 `.jpsub/backup/`）。
4. [`--delay`](../reference/投稿与用量.md#--delay) 从现在起算秒数（B 站范围 5 分钟~15 天），提交后回读 `dtime` 校验是否真排上；网页弹窗用日期控件 + 24 小时制「时」「分」下拉选发布时刻，提交时换算成秒数。

标题前缀存 [`.env`](../reference/环境配置.md#.env) 的 `UPLOAD_PREFIX`（点「保存前缀」才写）；弹窗里改的前缀随本次投稿生效。简介、标签与 info 替换规则见[投稿](../learn/18-投稿.md#upload)。登录态只存 [`.env`](../reference/环境配置.md#.env)，投稿实现与上游同步见 [bili-maintenance](../bili-maintenance.md)。
