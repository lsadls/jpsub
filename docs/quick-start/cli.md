# 命令行快速开始

一条命令跑完下载→识别→翻译，再在调整器点「生成字幕」得 `.ass`。

安装打包版（内置 ffmpeg / yt-dlp），或用源码运行：Python ≥ 3.14，见[安装准备](../../archive/install.md)。按 [Learn §2 配置](../learn/02-配置与优先级.md#config) 复制 `.env.example` 为 [`.env`](../reference/环境配置.md#.env)，在[`AI_PROFILE`](../reference/环境配置.md#AI_PROFILE) 指向的那组填端点、密钥、模型；按 [Learn §3 运行环境](../learn/03-运行环境与代理.md#runtime) 开启代理**全局模式**或给[`PROXY`](../reference/环境配置.md#PROXY) 赋值。

在程序目录打开命令行，运行：

```bash
jpsub sm42567589
```

这是 [`download`](../reference/流水线子命令.md#download) 子命令：下载视频 → 识别 → 翻译 → 自动打开译文调整器。确认译文后点「生成字幕」，得到 `sm42567589.ass`；用 PotPlayer / MPC-HC 打开同目录视频即可。

也可以手动生成字幕，不打开调整器：

```bash
jpsub translate output/sm42567589.jpsub
jpsub render output/sm42567589.jpsub
```

产物落在[工作目录](../learn/01-工作目录与权威数据.md#workdir)：[`screens.json`](../reference/工作目录.md#screens.json) 存屏与子项（原文与译文）。命令与参数逐项见 [Reference](../reference/约定与入口.md)；概念顺序见 [Learn](../learn/00-问题与目标.md)。
