# 配置详解（.env）

在程序目录新建 `.env`（打包版内置默认值，这个文件可覆盖它们），填入你的 AI 服务信息。程序目录下另有一份 `.env.example` 是同样的带注释模板，可直接复制改名为 `.env` 使用。只有你想修改的项才需要写，其余保持默认。

格式为每行 `KEY = VALUE`，`#` 起为注释；值可直接写数字/布尔/字符串，也可用 Python 字面量（元组/字典/集合，如 `OUTLINE_COLOR = (255, 165, 0)`），字符串可跨行（三引号）。

```python
COOKIES_FROM_BROWSER = ""  # 登录/地区限制时填浏览器名,如 "chrome"(见 cli.md 第 9 节)
# 翻译端点/密钥/模型:3 组平铺在本文件,AI_PROFILE 选当前组(1/2/3)
# 主页「AI 接口」弹窗可填/切换,写回的就是下面这些键;命令行 --api-base/--api-key/--model
# 与环境变量 JPSUB_API_* 只临时覆盖那一次运行
API_BASE = ""   # 第 1 组,例如 "https://maas.qianwenaiapi.com/compatible-mode/v1"
API_KEY = ""    # 例如 "sk-xxx"
MODEL = ""      # 例如 "qwen3.7-flash"
API_BASE_2 = "" # 第 2 组
API_KEY_2 = ""
MODEL_2 = ""
API_BASE_3 = "" # 第 3 组
API_KEY_3 = ""
MODEL_3 = ""
AI_PROFILE = "1"  # 当前使用的组
# 翻译速度很大程度上受各家模型影响,deepseek每秒token在200-300,且会听话的按提示词不多想,其他家的模型明显慢一些,有些还会自作聪明的试图理清人物关系和剧情导致更慢
# qwen容易对输入应激(特别是AI拓也), 使用mimo, 基本不会应激

PROXY = ""  # 例如 "http://127.0.0.1:1080",留空不走代理

# niconico 下载质量
# VIDEO:"lowest"=最低画质,"best"=最高画质,"360p"/"480p"/"720p"=指定分辨率
NICO_VIDEO_QUALITY = "360p"
# AUDIO:"lowest"=最低码率,"best"=最高码率, 一般只有64k/192k 两种
NICO_AUDIO_QUALITY = "lowest"

# 在线 OCR 二选一,详见上方注释
OCR_PROVIDER = "baidu"
BAIDU_OCR_API_KEY = ""       # 百度智能云 AK
BAIDU_OCR_SECRET_KEY = ""    # 百度智能云 SK
# openai:OpenAI 兼容视觉 API(OCR_MODEL 必填,如 "qwen-vl-plus";KEY/BASE 留空回退上面的翻译配置)
OCR_API_BASE = ""
OCR_API_KEY = ""
OCR_MODEL = ""

# ---------- 语言 ----------
# 源语言用百度 OCR 简写,OCR 与翻译提示词共用一份配置
# 常用:JAP=日语 ENG=英语 CHN_ENG=中英 KOR=韩语 FRE=法语 GER=德语 RUS=俄语 SPA=西班牙语
SOURCE_LANG = "JAP"
TARGET_LANG = "简体中文"     # 目的语言(写自然语言名);含「中」才做中文全角标点规范化
OCR_LANGUAGE = ""            # 百度识别语言,留空自动用 SOURCE_LANG(需不同时才填,如 CHN_ENG)

# ---------- 字幕生成参数 ----------

# 抽帧:每秒抽几帧;CROP:截取视频底部高度的比例(字幕区域)
FPS = 2.0
CROP = "0.78:0.02:0.01:0.01"
# --crop 快捷预设:--crop <键> 即用对应值
# CROP_PRESETS = {"1": "0.03:0.03:0.02:0.02"}
# 标签自动化:info 标签含键时生效(TAG_CROP 值可为 CROP_PRESETS 的键或 crop 值)
# TAG_CROP = {"拓也": "1"}   # 该标签的视频自动用对应裁剪
# TAG_LONG = {"拓也"}        # 该标签的视频自动启用长文拆句翻译(--long)

# 关键帧筛选:掩膜差异阈值(越小越灵敏,漏段少但误判多);静止多少帧算停顿(越小越容易收尾);连续变化超过多少帧强制识别
DIFF_THRESHOLD = 2.0
SETTLE_FRAMES = 1
MAX_RUN = 10

# 段落合并:文本相似度阈值
SIMILARITY = 0.85

# 翻译:每次请求翻译的句数(实际每批还会按字符总量自动收缩)
BATCH_SIZE = 30
BATCH_CHAR_TARGET = 1500     # 每批翻译的字符总量上限,长句自动减少批内句数
# 翻译并发数不用配:按待译总字数自动计算(3792字→16、5230字→24,钳 8~32)

# 省 token / 降拒译
REASONING_EFFORT = "none"    # 关闭推理模型思考,建议 "none" 或 "low";留空=不发送该参数(部分端点不认会报错)
HISTORY_KEEP = 3             # 翻译对话只保留最近几轮历史(0=全保留)
PROMPT_FILE = ""             # 翻译提示词文件,留空用程序根目录 prompts/bb.txt;支持 {src}/{tgt}/{punct} 占位;文件缺失直接报错,不回退内置副本(另有 voiceroid.txt 供 --prompt 选用)
GLOSSARY_FILE = "glossary.txt"  # 默认名词对照表路径(工作目录 glossary.txt 与 --glossary 优先级更高,加载顺序见 cli.md 第 13 节)

# token 单价(人民币/百万 token),用于翻译结束与主页「翻译用量」的费用估算;按端点实际价格修改
PRICE_HIT = 0.02   # 命中缓存(缓存输入)
PRICE_IN = 1.0     # 未命中输入
PRICE_OUT = 2.0    # 输出
# ASS 字幕样式(位置交给播放器默认处理)
FONT = "微软雅黑"  # 字体
FONT_SIZE = 20  # 字号
MAX_CHARS = 20  # 每行最大字数(超出折行)
MIN_SENT_DUR = 0.8  # 长文拆句时单句最短显示秒数(短句按此值兜底,总时长不变)
MIN_DISPLAY_DUR = 0.5  # 导出时重叠字幕截断后的最短显示秒数(不足则丢弃该条)
OUTLINE_COLOR = (255, 165, 0)  # 描边颜色(RGB,当前为橙色)
OUTLINE_WIDTH = 1  # 描边宽度
SHADOW = 0  # 阴影宽度

# 译文调整器
EDIT_PLAYBACK_RATE = 1.0  # 视频默认播放速度,如 0.5/1.25/2.0

# ---------- B 站投稿（upload，详见 upload.md） ----------
BILI_COOKIE = ""  # B 站登录 cookie(唯一真源,只放 bilibili 域;`jpsub upload --login` 或主页「登录B站」写入)
BILIUP_COOKIE = "data/cookies.json"  # 派生 cookies.json 路径(相对程序根目录,由 BILI_COOKIE 生成)
UPLOAD_TID = 22     # 投稿分区 tid,默认鬼畜调教(22);26 音MAD / 126 人力VOCALOID / 216 鬼畜剧场
UPLOAD_PREFIX = ""  # 投稿标题前缀,如 "[搬运]";主页「保存前缀」写回这里并立即生效
UPLOAD_TAGS = ""    # 兜底标签(info.txt 无标签行时用),逗号分隔
UPLOAD_DELAY = 0    # 定时发布:从现在起延迟秒数(3600=1小时后);0=立即
```
