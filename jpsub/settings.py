"""全局设置:默认值内置,可被程序目录 .env 覆盖。

- API_BASE/API_KEY/MODEL:AI 翻译用的 OpenAI 兼容端点配置
- PROXY:访问国外资源用的代理;留空走系统代理
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# 系统标准可执行目录:优先于 PATH 解析,避免编辑器/工具链注入的残缺版本
# (如 Trae 自带的精简 ffmpeg 缺 image2 muxer,会导致抽帧报 "Unable to choose an output format")
_SYSTEM_BIN_DIRS = (
    "/usr/local/bin",
    "/usr/bin",
    "/bin",
    "/usr/local/sbin",
    "/usr/sbin",
    "/sbin",
)


def binary(name: str) -> str:
    """外部工具路径:Windows 依次找程序目录下 <name>.exe、bin/<name>.exe,都没有则用系统 PATH;
    其他平台优先取系统标准目录里的同名可执行文件,避开被污染的 PATH。"""
    if sys.platform == "win32":
        root = program_root()
        for p in (root / f"{name}.exe", root / "bin" / f"{name}.exe"):
            if p.is_file():
                return str(p)
    else:
        for d in _SYSTEM_BIN_DIRS:
            p = Path(d) / name
            if p.is_file() and os.access(p, os.X_OK):
                return str(p)
    return name


def program_root() -> Path:
    """程序根目录:打包后为 exe 所在目录,否则为项目根目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    """运行时数据目录(程序根下 data/):用量统计、OCR 额度状态、cookies 等,不入库。"""
    d = program_root() / "data"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------- 内置默认值 ----------

API_BASE = ""
API_KEY = ""
MODEL = ""
PROXY = ""
COOKIES_FROM_BROWSER = ""  # 传给 yt-dlp 的 --cookies-from-browser,如 "firefox"

NICO_VIDEO_QUALITY = "360p"
NICO_AUDIO_QUALITY = "lowest"

# 在线 OCR:baidu(默认,AK/SK 见下)或 openai(OpenAI 兼容视觉 API)
OCR_PROVIDER = "baidu"
BAIDU_OCR_API_KEY = ""  # 百度智能云 AK
BAIDU_OCR_SECRET_KEY = ""  # 百度智能云 SK
OCR_LANGUAGE = "JAP"  # 百度 OCR 语言,JAP=日文
OCR_UPSCALE = True  # 小图(<1600px)2x 放大后再送识别;False=关闭放大用原图
OCR_BOOST = (
    False  # 特殊画面(火焰等亮暖背景浅白字)文字凸显预处理;默认关,用 --ocr-boost 开启
)
OCR_API_BASE = ""  # openai 引擎用;留空回退 API_BASE
OCR_API_KEY = ""  # openai 引擎用;留空回退 API_KEY
OCR_MODEL = ""  # openai 视觉模型名,必填(openai 引擎时)

# ---------- 视觉整读工作流(--vision):关键帧逐帧送视觉模型,单对话按顺序读图出原文+译文 ----------
# 一帧一张原图(不拼图):每帧保持原始分辨率,读小字最准,token 也最低
# (实测视觉 token ≈ 像素/1000,拼图的编号带/分隔带只会白花 token)
VISION_MAX_SIDE = 4096  # 单帧长边上限,超过才缩放(千问建议 8K 内,OpenAI 高清档长边 2000)
VISION_MAX_BYTES = 8000000  # 单帧字节上限,超过才重编码(千问 base64 单图 ≤10MB)
VISION_QUALITY = 90  # 需要重编码时的 JPEG 质量
# 对话数:1=整篇同一个对话(术语/剧情最连贯);>1 把关键帧按顺序切成 N 段并行,各自一个对话,
# 只提速不改顺序,段与段之间不共享上下文(术语靠术语表与提示词保证)
VISION_CONCURRENCY = 1
VISION_HISTORY_IMAGES = 1  # 对话里保留原图的历史批数(1 批=一条含图消息,即 VISION_BATCH_IMAGES 帧),更早的批换成占位文本省 token
VISION_BATCH_IMAGES = (
    4  # 长文模式每次请求带几张图(帧)为一批:一屏多句输出长;批不合格自动退回逐帧单发
)
VISION_BATCH_IMAGES_SHORT = (
    20  # 非长文模式每批图数:一屏只有一句、输出短,图多就多带几张省历史重发
)
VISION_OUTPUT_TOKENS_MAX = (
    8192  # 按批图数放大的输出上限封顶:20 张×1000 会超过多数端点的 max_tokens 上限
)
VISION_TIMEOUT = 180  # 单次请求超时秒数(读图+长输出,比纯文本翻译慢得多)
VISION_PROMPT_FILE = "prompts/vision.txt"  # 追加在翻译提示词后面的读图提示词

# 识别工作流默认值:"auto"=看裁剪区自动决定(近整屏裁剪,即拓也类 crop 1,走视觉整读;
# 只裁字幕条等其他素材走百度 OCR),"ocr"=一律文字 OCR,"vision"=一律视觉整读。
# 命令行 --vision / --no-vision 与主页「识别」下拉只覆盖这一次运行
WORKFLOW = "auto"
# 按裁剪预设指定工作流:键可以是 CROP_PRESETS 的键(如 "1"),也可直接写 crop 值;
# 命中则覆盖上面的 WORKFLOW,如 {"1": "vision", "0.78:0.02:0.01:0.01": "ocr"}
CROP_WORKFLOW: dict[str, str] = {}

FPS = 2.0
CROP = "0.78:0.02:0.01:0.01"
# --crop 快捷预设:--crop <键> 时实际使用对应值,如 {"1": "0.03:0.03:0.02:0.02"}
CROP_PRESETS: dict[str, str] = {}
# 标签快捷裁剪:info 标签含键时采用对应值(可为 CROP_PRESETS 的键或 crop 值)
TAG_CROP: dict[str, str] = {}
# 标签自动长文:info 标签含任一关键词时翻译自动启用长文模式(--long);空 set=关闭。
# 只在调用方没显式指定长文时生效:--no-long / 网页取消勾选「长文」照样能关
TAG_LONG: set[str] = set()
DIFF_THRESHOLD = 2.0
SETTLE_FRAMES = 1
MAX_RUN = 10
SIMILARITY = 0.85
BATCH_SIZE = 30
BATCH_CHAR_TARGET = 1500  # 动态批大小:每批翻译的字符总量上限,长句自动减少批内句数
# 翻译并发数已改为按原文总字数动态计算(ai.calc_concurrency):3792字→16,5230字→24,钳制 8~32
CENSOR_RESET = False  # 内容审查触发时清空对话历史重建上下文:True=payload 级审查的 API 用(组内命中 2 次自动清史);False=只查单句的 API,保留历史
REASONING_EFFORT = "none"  # 关闭推理模型思考省输出 token:"none"=关闭;留空=不发送该参数(部分端点不认会报错)
MAX_OUTPUT_TOKENS = (
    1000  # 单次回答输出上限(max_tokens):整屏字幕远达不到 1000 token;0=不发送该参数
)
HISTORY_KEEP = 3  # 翻译对话历史保留最近几轮(不含 system);0=全保留。长对话每批重发全部历史,砍掉旧轮省 prompt token
# token 单价(人民币/百万 token):缓内(命中缓存)输入 / 缓外输入 / 输出。按所用端点的实际价格改这里
PRICE_HIT = 0.02
PRICE_IN = 1.0
PRICE_OUT = 2.0
# 源语言:直接用百度 OCR 语言简写,OCR 与翻译提示词共用,无需两处配置
# 常用:JAP=日语 ENG=英语 CHN_ENG=中英 KOR=韩语 FRE=法语 GER=德语 RUS=俄语 SPA=西班牙语
SOURCE_LANG = "JAP"
TARGET_LANG = "简体中文"  # 目的语言(翻译输出用,写自然语言名即可)
OCR_LANGUAGE = (
    ""  # 百度 OCR 识别语言;留空自动用 SOURCE_LANG,仅当需与源语言不同时才填(如 CHN_ENG)
)
PROMPT_FILE = ""  # 翻译提示词文件路径,留空用程序根目录 prompts/bb.txt;支持 {src}/{tgt}/{punct} 占位;--prompt 参数优先
GLOSSARY_FILE = (
    "glossary.txt"  # 默认名词对照表路径(工作目录 glossary.txt 与 --glossary 优先级更高)
)

# 下载时写入工作目录 info.txt 的模板;可用占位符
# {url} {title} {uploader} {date} {description} {tags},未知占位符原样保留
INFO_TEMPLATE = """{url}
原标题:{title}
原作者:{uploader}
投稿时间:{date}
原简介:{description}
标签:{tags}"""

FONT = "微软雅黑"
FONT_SIZE = 20
MAX_CHARS = 20  # 字幕每行显示宽度上限(全角1/半角0.5),超宽自动折行
MIN_SENT_DUR = 0.8  # 长文拆句时单句最短显示秒数(低于此值观众来不及读)
MIN_DISPLAY_DUR = 0.5  # 导出时重叠字幕截断后的最短显示秒数(不足则丢弃该条)
# 自动敏感词打码的时间余量(秒):命中段两端各外扩这么多,且不少于一个 OCR 抽帧间隔。
# 段边界来自抽帧,比真实画面最多晚/早一帧,所以宁多盖一秒也不漏帧;--sensitive-pad 优先
SENSITIVE_PAD = 1.0
OUTLINE_COLOR = (255, 165, 0)
OUTLINE_WIDTH = 1
SHADOW = 0

EDIT_PLAYBACK_RATE = 1.0  # edit 页视频默认播放速度,如 0.5/1.25/2.0

# ---------- 投稿(B 站) ----------
# 登录态只存这一个量:浏览器复制 / yt-dlp 导出后只保留 bilibili 域的 cookie,
# 拼成 `SESSDATA=...; bili_jct=...; ...`。`jpsub upload --login` 与主页「登录B站」
# 都写这里;投稿时由 upload.cookie_doc() 在内存里交给 bili.py,不落文件。
BILI_COOKIE = ""
UPLOAD_TID = 22  # 投稿分区 tid(鬼畜主区119的二级分区:22鬼畜调教 26音MAD 126人力VOCALOID 216鬼畜剧场)
UPLOAD_PREFIX = ""  # 投稿标题前缀(如 "[搬运]"),主页「保存前缀」写回 .env 并立即生效
UPLOAD_TAGS = ""  # 默认投稿标签(逗号/空格分隔),没选标签组也没手填时用
# 投稿标签是否沿用 info.txt 标签行:False(默认)=不用原标签,只取标签组/UPLOAD_TAGS/手填;
# True=旧行为(优先 info.txt 标签行,空则 UPLOAD_TAGS)
UPLOAD_USE_INFO_TAGS = False
# 投稿标签组:组名 → 标签(逗号/空格分隔的字符串或列表),主页投稿弹窗下拉选
UPLOAD_TAG_GROUPS: dict[str, str] = {}
UPLOAD_TAG_GROUP = ""  # 默认投稿用哪个标签组(空=不用);名字须在 UPLOAD_TAG_GROUPS 里
UPLOAD_DELAY = 0  # 定时发布:从现在起延迟的秒数;0=立即发布(B 站 可选范围 5 分钟 ~ 15 天)


def apply_proxy() -> None:
    """若配置了 PROXY,则设置下载用的环境变量(幂等,不覆盖已有值)。"""
    if not PROXY:
        return
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        os.environ.setdefault(var, PROXY)


# ---------- 语言简写 ↔ 中文名 ----------

# 百度 OCR 语言简写 -> 中文名(翻译提示词用)
_BAIDU_LANG_NAMES = {
    "CHN_ENG": "中文",
    "CHN": "中文",
    "ENG": "英语",
    "JAP": "日语",
    "KOR": "韩语",
    "FRE": "法语",
    "SPA": "西班牙语",
    "TH": "泰语",
    "GER": "德语",
    "ITA": "意大利语",
    "PT": "葡萄牙语",
    "RUS": "俄语",
}


def is_full_crop(crop: str) -> bool:
    """裁剪区是不是「整屏」:四边距都很小(裁掉不到一成),或只写了一个 >=1 的比例。

    crop 写法见 frames.frame_jpeg:四段是 上:下:左:右 的边距,
    单段比例 >=1 表示用整帧。拓也类全屏打字机长文就是这种近整屏裁剪。
    """
    try:
        parts = [float(x) for x in str(crop).replace(":", " ").split()]
    except TypeError, ValueError:
        return False
    if len(parts) == 1:
        return parts[0] >= 0.999
    if len(parts) != 4:
        return False
    top, bottom, left, right = parts
    return top + bottom <= 0.1 and left + right <= 0.1


def pick_workflow(crop: str, explicit: str | None = None) -> str:
    """这次运行用哪条识别链路:返回 "vision" 或 "ocr"。

    优先级:显式指定(命令行 --vision/--no-vision、主页下拉) > CROP_WORKFLOW 按预设命中
    > WORKFLOW > auto(近整屏裁剪,即拓也类 crop 1,走视觉整读;只裁字幕条走百度 OCR)。
    crop 是已经过 crop.json / 标签预设解析的实际裁剪区,所以「某个预设用某工作流」
    写 CROP_WORKFLOW 即可,不必关心它最终落在哪个键上。
    """
    if explicit in ("vision", "ocr"):
        return explicit
    table = CROP_WORKFLOW or {}
    hit = table.get(str(crop))
    if hit is None:
        for key, val in (CROP_PRESETS or {}).items():  # 预设键 → 实际 crop 值
            if val == crop and key in table:
                hit = table[key]
                break
    if hit in ("vision", "ocr"):
        return hit
    if WORKFLOW in ("vision", "ocr"):
        return WORKFLOW
    return "vision" if is_full_crop(crop) else "ocr"


def lang_name(v: str) -> str:
    """语言简写转中文名(如 JAP -> 日语);不是已知简写则原样返回(兼容直接写中文名)。"""
    return _BAIDU_LANG_NAMES.get(v.upper(), v) if v else v


def source_lang_name() -> str:
    """SOURCE_LANG 对应的中文名,给翻译提示词/OpenAI 视觉 OCR 提示用。"""
    return lang_name(SOURCE_LANG)


def ocr_language() -> str:
    """百度 OCR 识别语言:OCR_LANGUAGE 留空时自动用 SOURCE_LANG。"""
    return OCR_LANGUAGE or SOURCE_LANG


# ---------- CPU 自适应:并行参数按机器核数自动调优,不写死 ----------


def cpu_workers(n: int) -> int:
    """CPU 密集并行度:普通模式吃满全部逻辑核。"""
    return max(1, min(n, os.cpu_count() or 2))


def ffmpeg_threads() -> int:
    """单个 ffmpeg 实例的 -threads:吃满全部逻辑核。"""
    return os.cpu_count() or 1


def _parse_env(text: str) -> dict:
    """解析 .env:每行 KEY=VALUE,`#` 起始为注释。
    值按 Python 字面量解析(数字/布尔/元组/字典/集合/引号字符串),
    引号值可带行尾注释与转义,支持三引号跨行;字面量解析失败则按裸字符串。"""

    lines = text.splitlines()
    out: dict = {}
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if not s or s.startswith("#") or "=" not in s:
            i += 1
            continue
        key, _, val = s.partition("=")
        key, val = key.strip(), val.strip()
        if not key:
            i += 1
            continue
        quote3 = val[:3] if val[:3] in ('"""', "'''") else ""
        if quote3:
            while val.count(quote3) < 2 and i + 1 < len(lines):
                i += 1
                val += "\n" + lines[i]
        out[key] = _env_value(val)
        i += 1
    return out


def _env_value(val: str):
    """把单个值字符串解析成 Python 值:优先字面量,失败按裸字符串(去行尾注释)。"""
    import ast
    import re

    try:
        return ast.literal_eval(val)
    except ValueError, SyntaxError:
        pass
    m = re.match(
        r'^("""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\')',
        val,
    )
    if m:
        try:
            return ast.literal_eval(m.group(1))
        except ValueError, SyntaxError:
            pass
    return val.split("#", 1)[0].strip()


def _load_user_settings() -> None:
    """加载程序目录 .env(用户覆盖),用其中的大写变量覆盖上面的默认值。"""
    p = program_root() / ".env"
    if not p.is_file():
        return
    for k, v in _parse_env(p.read_text(encoding="utf-8")).items():
        if k.isupper():
            globals()[k] = v


# ---------- 多组 AI 配置(主页「AI 接口」弹窗) ----------
# `.env` 里平铺三套键,AI_PROFILE 记住当前用哪套;三套都在 .env 里,没有别的配置文件。
# 第一套沿用 API_BASE / API_KEY / MODEL,第 2、3 套加 _2 / _3 后缀。

AI_PROFILE_COUNT = 3


def env_path() -> Path:
    """程序目录 .env(与 _load_user_settings 读的是同一个文件)。"""
    return program_root() / ".env"


def profile_keys(slot: int) -> tuple[str, str, str]:
    """第 slot 套(1..3)的三键名。"""
    suffix = "" if slot <= 1 else f"_{slot}"
    return f"API_BASE{suffix}", f"API_KEY{suffix}", f"MODEL{suffix}"


def env_profile(slot: int) -> dict:
    """第 slot 套在 .env 里配的值(缺失为空串)。"""
    base, key, model = profile_keys(slot)
    return {
        "api_base": str(getattr(globals().get(base), "strip", lambda: "")() or ""),
        "api_key": str(globals().get(key) or ""),
        "model": str(getattr(globals().get(model), "strip", lambda: "")() or ""),
    }


def env_profiles() -> list[dict]:
    """三套配置(按 1..3 顺序),供主页弹窗渲染。"""
    out = []
    for slot in range(1, AI_PROFILE_COUNT + 1):
        out.append({"slot": slot, **env_profile(slot)})
    return out


def _profile_end_key() -> str:
    return profile_keys(AI_PROFILE_COUNT)[2]


def _env_value_span(body: str) -> tuple[int, int]:
    """一行 `KEY = 值` 里值所占的 [start, end):引号值取引号内,裸值到行尾注释前。"""
    start = len(body) - len(body.lstrip())
    if start < len(body) and body[start] in "\"'":
        q = body[start]
        i = start + 1
        while i < len(body):
            if body[i] == "\\":
                i += 2
                continue
            if body[i] == q:
                return start + 1, i
            i += 1
        return start + 1, len(body)  # 引号未闭合:替换到行尾
    hash_at = body.find("#", start)
    end = len(body) if hash_at < 0 else hash_at
    while end > start and body[end - 1] in " \t":
        end -= 1
    return start, end


def _env_one_line(val) -> str:
    """把配置值压成单行:换行/回车/制表压成空格。

    值里带换行会让 .env 一行变两行 —— 等于凭空注入一个键(把 API_BASE 指到
    别的地址、改 BILI_COOKIE 等),所以写入前必须压平。
    """
    return " ".join(str(val).split())


def _env_escape(val: str) -> str:
    """值写进 .env(双引号内)前的转义:反斜杠与双引号。"""
    return val.replace("\\", "\\\\").replace('"', '\\"')


def save_env_values(
    values: dict[str, str],
    *,
    order: list[str] | None = None,
    hints: dict[str, str] | None = None,
) -> Path:
    """把若干键值写回程序目录 .env,其余行逐字保留。

    已有键原地换值(保留缩进、引号风格与行尾注释);缺失键补在 `order` 里最后一个
    已存在的键之后(都不在就追加末尾),并按 `hints` 附行尾注释。返回 .env 路径。
    """
    import re

    # 值必须是单行:换行会让一行变两行,等于往 .env 里注入新键(如把 API_BASE
    # 指到别的地址)。所有来源(页面输入、命令行、环境变量)先压平再转义。
    values = {k: _env_one_line(v) for k, v in values.items()}

    p = env_path()
    lines = p.read_text(encoding="utf-8").splitlines() if p.is_file() else []
    seen: set[str] = set()
    for i, line in enumerate(lines):
        eq = line.find("=")
        if eq < 0 or line.lstrip().startswith("#"):
            continue
        name = line[:eq].strip()
        if name not in values:
            continue
        # 重复键全都改写:回读侧是「后写者赢」,只改第一处会让保存静默无效
        body = line[eq + 1 :]
        s, e = _env_value_span(body)
        quoted = s > 0 and body[s - 1] in "\"'"
        val = values[name]
        # 只转义「当前引号类型」一次的写法:先 _env_escape 再按引号再转一遍会把
        # 双引号转义两次(\\" ),回读时值被截断
        if quoted:
            q = body[s - 1]
            new_val = val.replace("\\", "\\\\").replace(q, "\\" + q)
        elif re.search(r"[\s#\"'\\]", val) or re.fullmatch(r"[-+.\d]+", val):
            # 含空白/#/引号/反斜杠,或长得像数字(裸值回读会被 literal_eval 成 int):
            # 一律加引号并转义,保证写进去什么就读回什么
            new_val = '"' + _env_escape(val) + '"'
        else:
            # 裸值读侧不反转义,写侧也就不能转义(否则每存一次反斜杠翻一倍)
            new_val = val
        lines[i] = line[: eq + 1] + body[:s] + new_val + body[e:]
        seen.add(name)

    keys = [k for k in (order or list(values)) if k not in seen]
    if keys:
        pos = len(lines)
        for i, line in enumerate(lines):  # 补在最后一个已有的同组键之后
            eq = line.find("=")
            if eq > 0 and line[:eq].strip() in values:
                pos = i + 1
        hints = hints or {}
        # 新写的键走与原地换值同一套转义(先前的 f-string 直接把带引号/反斜杠
        # 的值塞进双引号,能把一行拆成两行)
        lines[pos:pos] = [
            f'{k} = "{_env_escape(values[k])}"' + hints.get(k, "") for k in keys
        ]
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def set_bili_cookie(text: str) -> Path:
    """把 B 站 cookie 写进 .env 的 BILI_COOKIE(压成一行),并立即在进程内生效。"""
    one_line = " ".join(str(text).split())
    p = save_env_values(
        {"BILI_COOKIE": one_line},
        order=["BILI_COOKIE"],
        hints={
            "BILI_COOKIE": "  # B 站登录 cookie(只放 bilibili 域的 SESSDATA/bili_jct 等)"
        },
    )
    globals()["BILI_COOKIE"] = one_line
    return p


def save_env_profiles(profiles: list[dict], current: int) -> Path:
    """三套 AI 配置与当前选中项写回程序目录 .env,其余行逐字保留。

    profiles 是 1..3 套 {api_base, api_key, model};已有的键原地换值(保留缩进、
    引号风格与行尾注释),缺失的键补在最后一个 AI 键之后。写后同步进程内配置,
    主页改完立即生效,不必重启。
    """
    values: dict[str, str] = {}
    for p1 in profiles:
        slot = int(p1.get("slot") or 0)
        if not 1 <= slot <= AI_PROFILE_COUNT:
            continue
        for k, v in zip(("api_base", "api_key", "model"), profile_keys(slot)):
            values[v] = str(p1.get(k) or "")
    values["AI_PROFILE"] = str(current)

    order = [k for slot in range(1, AI_PROFILE_COUNT + 1) for k in profile_keys(slot)]
    p = save_env_values(
        values,
        order=order + ["AI_PROFILE"],
        hints={"AI_PROFILE": "  # 当前使用的配置序号 1/2/3"},
    )

    # 进程内立即生效:选中套展开为 API_BASE/API_KEY/MODEL
    for k, v in values.items():
        globals()[k] = v if k != "AI_PROFILE" else current
    apply_profile()
    return p


def apply_profile() -> int:
    """按 AI_PROFILE 把选中套展开成 API_BASE/API_KEY/MODEL(其余键保留原值)。

    选中套里为空(base/key/model 任一为空)时不覆盖,留空让 resolve_config 报错,
    避免选了一个没填的槽位却静默退回上一套配置。
    """
    slot = current_profile()
    prof = env_profile(slot)
    if prof["api_base"] and prof["api_key"] and prof["model"]:
        globals()["API_BASE"] = prof["api_base"]
        globals()["API_KEY"] = prof["api_key"]
        globals()["MODEL"] = prof["model"]
    return slot


def current_profile() -> int:
    """AI_PROFILE 的合法值 1..3(非法/缺失按 1)。"""
    try:
        slot = int(globals().get("AI_PROFILE") or 1)
    except TypeError, ValueError:
        return 1
    return slot if 1 <= slot <= AI_PROFILE_COUNT else 1


_load_user_settings()
apply_profile()
