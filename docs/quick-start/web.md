# 网页快速开始

装好并配置后，从下载到生成字幕全程在浏览器点按钮。

安装打包版：到仓库 Releases 下载并解压（内置 ffmpeg / yt-dlp 与 Python 库）。然后按 [Learn §2 配置](../learn/02-配置与优先级.md#config) 复制 `.env.example` 为 [`.env`](../reference/环境配置.md#.env)，在[`AI_PROFILE`](../reference/环境配置.md#AI_PROFILE) 指向的那组填端点、密钥、模型；按 [Learn §3 运行环境](../learn/03-运行环境与代理.md#runtime) 开启代理**全局模式**或给[`PROXY`](../reference/环境配置.md#PROXY) 赋值。

双击程序运行；它自动打开主页，等价于命令 [`jpsub home`](../reference/译文与编辑.md#home)。

1. 在 ① 输入 sm 号或视频网址，点「下载并翻译」。
2. 翻译完成后自动打开译文调整器。逐条确认译文，点「生成字幕」输出 `.ass`。
3. 在 `output/<条目>/` 里得到视频和同名 `.ass`，用 PotPlayer / MPC-HC 打开即见中文字幕。

验证产物：

```bash
ls output/*/
```

按钮每一步在做什么、概念为什么这样设计，见 [Learn](../learn/00-问题与目标.md)；换成本地视频、只出日文原文、打码烧录等任务见 [Guides](../guides/下载并翻译视频.md)。所有按钮对应的命令与参数见 [Reference](../reference/约定与入口.md)。
