"""命令行入口:抽帧 -> OCR -> 合并 -> (导出/导入) -> ASS。程序零网络。"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


from . import ai, handoff, pipeline, settings, utils
from .cache import TranslationCache


def parse_time(s: str) -> float:
    """把时刻转成秒。支持 90 / 90.5 / 11:41 / 1:02:03 / 11分41秒 / 1时2分3秒。"""
    text = str(s).strip()
    if re.fullmatch(r"\d+(?:\.\d+)?", text):  # 裸数字 = 秒
        return float(text)
    m = re.fullmatch(r"(?:(\d+)时)?(?:(\d+)分)?(?:(\d+(?:\.\d+)?)秒?)?", text)
    if ":" in text:  # 冒号分隔:分:秒 或 时:分:秒
        parts = text.split(":")
        if not all(re.fullmatch(r"\d+(?:\.\d+)?", p) for p in parts) or len(parts) > 3:
            raise argparse.ArgumentTypeError(f"无法识别的时刻:{s!r}")
        nums = [float(p) for p in parts]
        if len(nums) == 2:
            return nums[0] * 60 + nums[1]
        return nums[0] * 3600 + nums[1] * 60 + nums[2]
    if not m or not any(m.groups()):
        raise argparse.ArgumentTypeError(f"无法识别的时刻:{s!r}")
    h = int(m.group(1) or 0)
    mi = int(m.group(2) or 0)
    sec = float(m.group(3) or 0)
    if h and not mi and not text.endswith("秒"):
        mi, sec = int(sec), 0.0  # 「1时41」按 1时41分 理解
    return h * 3600 + mi * 60 + sec


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="jpsub",
        description="日语视频(底部短句 / 全屏打字机长文) -> 中文外挂 ASS 字幕",
    )
    p.add_argument(
        "-s",
        "--script",
        type=Path,
        help="批量脚本:每行一条 jpsub 调用;下载/筛选并行,OCR 排队,翻译并发",
    )
    p.add_argument(
        "--dl-workers", type=int, default=0, help="批量模式下载/筛选进程数(默认自动)"
    )
    p.add_argument(
        "--tr-workers", type=int, default=0, help="批量模式翻译并发线程数(默认自动)"
    )
    sub = p.add_subparsers(dest="command")

    def add_pipeline(a):
        def _crop_preset(v: str) -> str:
            """--crop 快捷预设:命中 settings.CROP_PRESETS 的键时替换为预设值。"""
            presets = settings.CROP_PRESETS or {}
            return presets.get(str(v).strip(), v)

        a.add_argument("--fps", type=float, default=settings.FPS)
        a.add_argument(
            "--crop",
            type=_crop_preset,
            default=settings.CROP,
            help="字幕区裁剪:单数字=底部占比(如 0.25),或 上:下:左:右 四边距(如 0.75:0.03:0.03:0.03);"
            "也可用 settings.CROP_PRESETS 里的预设键(如 --crop 1)",
        )
        a.add_argument("--diff-threshold", type=float, default=settings.DIFF_THRESHOLD)
        a.add_argument(
            "--start",
            type=parse_time,
            default=None,
            help="只处理该时刻之后的画面,如 90 / 11:41 / 11分41秒",
        )
        a.add_argument(
            "--end",
            type=parse_time,
            default=None,
            help="只处理该时刻之前的画面,如 300 / 5:00 / 5分(避开片尾滚动的素材名单)",
        )
        a.add_argument("--similarity", type=float, default=settings.SIMILARITY)
        a.add_argument(
            "--settle-frames",
            type=int,
            default=settings.SETTLE_FRAMES,
            help="停顿触发:静止多少帧后识别一次",
        )
        a.add_argument(
            "--max-run",
            type=int,
            default=settings.MAX_RUN,
            help="停顿触发:连续变化超过这么多帧未停则强制识别",
        )
        a.add_argument(
            "--cache",
            type=Path,
            default=None,
            help="翻译缓存路径(默认 <工作目录>/cache.json,按视频隔离)",
        )
        a.add_argument(
            "--ocr-boost",
            action="store_true",
            help="OCR 文字凸显预处理(特殊画面:火焰等亮暖背景浅白字整行漏读时用)",
        )
        a.add_argument(
            "--selected-only",
            action="store_true",
            help="只抽帧并筛选,不 OCR;筛选帧保存到 -o/--work 工作目录",
        )
        a.add_argument(
            "--extract-only",
            action="store_true",
            help="只抽帧不 OCR,用于检查抽帧质量",
        )
        a.add_argument(
            "--notrans",
            action="store_true",
            help="只到 OCR 产出 segments.json 为止,不自动翻译不渲染",
        )
        a.add_argument(
            "--download-only",
            action="store_true",
            help="(仅 download)只下载视频,不抽帧不 OCR",
        )
        a.add_argument(
            "--force",
            action="store_true",
            help="强制重新抽帧 OCR(默认已有 segments.json 时跳过,读缓存)",
        )

    def add_api(a):
        a.add_argument(
            "--api-base", help="OpenAI 兼容端点,默认 $JPSUB_API_BASE/$OPENAI_BASE_URL"
        )
        a.add_argument("--api-key", help="默认 $JPSUB_API_KEY/$OPENAI_API_KEY")
        a.add_argument("--model", help="模型名,默认 $JPSUB_MODEL")
        a.add_argument(
            "--preset",
            default=None,
            help="使用已保存的 API 配置预设(~/.jpsub/api-presets.json;默认用当前选中项)",
        )
        a.add_argument(
            "--glossary",
            type=Path,
            default=None,
            help="名词对照表文件(默认读 ~/.jpsub/glossary.txt、工作目录 glossary.txt 与 settings.GLOSSARY_FILE)",
        )
        a.add_argument(
            "--batch-size",
            type=int,
            default=settings.BATCH_SIZE,
            help="每次请求翻译的句数",
        )
        a.add_argument(
            "--src-lang",
            default=None,
            help=f"源语言(默认 settings.SOURCE_LANG={settings.SOURCE_LANG!r},用百度简写)",
        )
        a.add_argument(
            "--to-lang",
            default=None,
            help=f"目的语言(默认 settings.TARGET_LANG={settings.TARGET_LANG!r})",
        )
        a.add_argument(
            "--prompt",
            type=Path,
            default=None,
            help="翻译提示词文件(默认 settings.PROMPT_FILE,内置默认);支持 {src}/{tgt}/{punct} 占位",
        )

    def add_style(a):
        a.add_argument("--font", default=settings.FONT)
        a.add_argument("--font-size", type=int, default=settings.FONT_SIZE)

    e = sub.add_parser("extract", help="抽帧/OCR/合并,产出 segments.json(+原始备份)")
    e.add_argument("video", type=Path)
    e.add_argument("-o", "--work", type=Path, help="工作目录(默认 <视频>.jpsub)")
    e.add_argument(
        "--comment",
        help="视频描述(如 剧场类型/背景设定),引导 AI 翻译时参考;默认读工作目录 comment.txt",
    )
    add_pipeline(e)
    add_api(e)
    add_style(e)

    r = sub.add_parser("render", help="用译文生成 ASS")
    r.add_argument("work", type=Path)
    r.add_argument("-o", "--output", type=Path, help="输出 .ass(默认 <work>.ass)")
    r.add_argument(
        "--bcc", action="store_true",
        help="输出必剪 .bcc(JSON)而不是 .ass(不做自动折行)",
    )
    r.add_argument(
        "--cache", type=Path, default=None, help="默认 <工作目录>/cache.json"
    )
    add_style(r)

    u = sub.add_parser("run", help="extract,若有译文则顺带 render")
    u.add_argument("video", type=Path)
    u.add_argument("-o", "--output", type=Path)
    u.add_argument("--work", type=Path)
    u.add_argument("--burn", action="store_true", help="把 ASS 烧录进视频(默认不烧录)")
    u.add_argument(
        "--comment",
        help="视频描述(如 剧场类型/背景设定),引导 AI 翻译时参考;默认读工作目录 comment.txt",
    )
    add_pipeline(u)
    add_api(u)
    add_style(u)

    s = sub.add_parser("status", help="查看工作目录进度")
    s.add_argument("work", type=Path)
    s.add_argument(
        "--cache", type=Path, default=None, help="默认 <工作目录>/cache.json"
    )

    t = sub.add_parser("translate", help="调用 AI API 翻译 segments.json(可续翻)")
    t.add_argument("work", type=Path, help="工作目录(含 segments.json)")
    t.add_argument(
        "--comment",
        help="视频描述(如 剧场类型/背景设定),引导 AI 翻译时参考;默认读工作目录 comment.txt",
    )
    t.add_argument(
        "--force",
        action="store_true",
        help="重新翻译全部句子(默认已译的跳过,读缓存)",
    )
    t.add_argument(
        "--long",
        "--hard",
        action="store_true",
        dest="long",
        help="把每条原文按「。」拆成单句逐句翻译后拼回,单句有问题不连累整条",
    )
    t.add_argument(
        "--cache", type=Path, default=None, help="默认 <工作目录>/cache.json"
    )
    add_api(t)

    x = sub.add_parser("text", help="翻译任意文本文件(逐行发给 AI,保留空行)")
    x.add_argument("file", type=Path, help="要翻译的文本文件(UTF-8)")
    x.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="输出文件(默认 <原文件名>.zh.txt)",
    )
    x.add_argument(
        "--comment",
        help="内容背景描述,引导 AI 翻译时参考",
    )
    x.add_argument(
        "--long",
        "--hard",
        action="store_true",
        dest="long",
        help="把每行按「。」拆成单句逐句翻译后拼回,单句有问题不连累整行",
    )
    add_api(x)

    def add_subtitle_in(a):
        a.add_argument(
            "--enc",
            default="auto",
            help="输入文件编码(auto=自动识别;或 utf-8/gb18030/shift_jis/euc-kr/big5/utf-16le/utf-16be)",
        )
        a.add_argument(
            "--format",
            choices=("auto", "srt", "ass", "txt"),
            default="auto",
            help="输入格式(默认按内容自动判定)",
        )
        a.add_argument(
            "--cap",
            type=float,
            default=3.0,
            help="合并的时间间隔上限秒(相邻两条间隔不超过它才可能合并,默认 3)",
        )
        a.add_argument(
            "--merge",
            action=argparse.BooleanOptionalAction,
            default=True,
            help="按间隔上限合并碎片/打字帧并智能去重(默认开;--no-merge 保留原条目)",
        )
        a.add_argument(
            "--same-style",
            action="store_true",
            help="仅合并相同样式的条目(ASS 有用;默认合并不同样式)",
        )
        a.add_argument(
            "--smart",
            action=argparse.BooleanOptionalAction,
            default=True,
            help="合并时智能去重(包含/前缀相似/模糊子序列,默认开)",
        )
        a.add_argument(
            "--layout",
            action="store_true",
            help="顺带把文本里的空格/换行转成 \\N",
        )
        a.add_argument(
            "--layout-space",
            action=argparse.BooleanOptionalAction,
            default=True,
            help="排版转换时把空格转 \\N(默认开)",
        )
        a.add_argument(
            "--layout-break",
            action=argparse.BooleanOptionalAction,
            default=True,
            help="排版转换时把换行转 \\N(默认开)",
        )

    im = sub.add_parser(
        "import", help="把现成字幕文件(SRT/ASS/TXT)导入工作目录 segments.json"
    )
    im.add_argument("file", type=Path, help="要导入的字幕文件")
    im.add_argument(
        "-o",
        "--work",
        type=Path,
        required=True,
        help="目标工作目录(写 <工作目录>/.jpsub/segments.json)",
    )
    add_subtitle_in(im)

    sm = sub.add_parser(
        "submerge", help="合并字幕文件里的碎片/重复条目并导出(不建工作目录)"
    )
    sm.add_argument("file", type=Path)
    sm.add_argument(
        "-o", "--output", type=Path, help="输出文件(默认 <原名>.merged.<格式>)"
    )
    sm.add_argument(
        "--out-format",
        choices=("srt", "ass", "txt"),
        default=None,
        help="输出格式(默认同输入)",
    )
    add_subtitle_in(sm)

    ly = sub.add_parser("layout", help="字幕排版:空格/换行 -> \\N(时间轴不变)")
    ly.add_argument("file", type=Path)
    ly.add_argument(
        "-o", "--output", type=Path, help="输出文件(默认 <原名>.layout.<格式>)"
    )
    ly.add_argument(
        "--out-format",
        choices=("srt", "ass", "txt"),
        default=None,
        help="输出格式(默认同输入)",
    )
    ly.add_argument("--enc", default="auto", help="输入文件编码(默认自动识别)")
    ly.add_argument(
        "--format",
        choices=("auto", "srt", "ass", "txt"),
        default="auto",
        help="输入格式",
    )
    ly.add_argument(
        "--space",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="空格转 \\N(默认开)",
    )
    ly.add_argument(
        "--break",
        dest="break_",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="换行转 \\N(默认开)",
    )

    cv = sub.add_parser(
        "convert", help="字幕格式转换(SRT/ASS/TXT 互转,不改时间与文本)"
    )
    cv.add_argument("file", type=Path)
    cv.add_argument(
        "-o", "--output", type=Path, help="输出文件(默认 <原名>.<格式>)"
    )
    cv.add_argument(
        "--out-format",
        choices=("srt", "ass", "txt"),
        required=True,
        help="输出格式",
    )
    cv.add_argument("--enc", default="auto", help="输入文件编码(默认自动识别)")
    cv.add_argument(
        "--format",
        choices=("auto", "srt", "ass", "txt"),
        default="auto",
        help="输入格式",
    )

    pr = sub.add_parser(
        "proofread", help="对工作目录已有译文做 AI 校对(编号行协议,保持原意/语气/长度)"
    )
    pr.add_argument(
        "-o", "--work", type=Path, required=True, help="工作目录(读 <工作目录>/.jpsub/segments.json)"
    )
    pr.add_argument(
        "--instruct",
        default=None,
        help="校对要求(默认「保持原意、人物语气和字幕长度,修正错译、漏译和不自然表达。」)",
    )
    pr.add_argument(
        "--dry-run",
        action="store_true",
        help="只显示将校对的条目数,不请求 AI",
    )
    add_api(pr)
    pr.set_defaults(batch_size=10)  # 校对每批行数(默认 10),复用 add_api 的 --batch-size

    ps = sub.add_parser("preset", help="管理 API 配置预设(~/.jpsub/api-presets.json)")
    pss = ps.add_subparsers(dest="preset_cmd")
    pss.add_parser("list", help="列出全部预设与当前选中项")
    ps_add = pss.add_parser("add", help="保存/覆盖一组预设")
    ps_add.add_argument("name", help="预设名")
    ps_add.add_argument("--api-base")
    ps_add.add_argument("--api-key")
    ps_add.add_argument("--model")
    ps_add.add_argument("--no-select", action="store_true", help="保存但不切换为当前组")
    ps_use = pss.add_parser("use", help="切换当前预设")
    ps_use.add_argument("name")
    ps_del = pss.add_parser("del", help="删除预设")
    ps_del.add_argument("name")

    gl = sub.add_parser(
        "glossary", help="术语表:从工作目录原文自动识别候选角色名"
    )
    gl.add_argument(
        "-o", "--work", type=Path, required=True, help="工作目录(读 segments.json 原文)"
    )
    gl.add_argument("--top", type=int, default=30, help="候选数量上限(默认 30)")
    gl.add_argument(
        "--append",
        type=Path,
        default=None,
        help="把候选(词=空)追加写入该术语表文件;不给则只打印",
    )

    us = sub.add_parser("usage", help="查看/清空本地记录的 AI 调用 token 用量")
    us.add_argument(
        "--clear", action="store_true", help="清空本地用量记录"
    )
    us.add_argument(
        "--json", action="store_true", help="以 JSON 输出(便于脚本处理)"
    )

    m = sub.add_parser("mask", help="打码选取器:鼠标框选区域,生成 masks.json")
    m.add_argument("video", type=Path)
    m.add_argument(
        "--masks",
        type=Path,
        default=None,
        help="打码清单(默认 <视频工作目录>/masks.json)",
    )
    m.add_argument(
        "--auto",
        action="store_true",
        help="自动去人:用肤色+像素分布检测真人肤色区域,结果写到 <工作目录>/.jpsub/masks.auto.json(不进入选取器、不改手工 masks.json)",
    )
    m.add_argument(
        "--sensitive",
        action="store_true",
        help="自动打码:对画面原文命中敏感词表的段自动生成掩膜(非交互),"
        "结果写 <工作目录>/.jpsub/masks.sensitive.json",
    )
    m.add_argument(
        "--sensitive-words",
        type=Path,
        default=None,
        help="敏感词表文件(每行一词,# 注释);默认取 <工作目录>/sensitive.txt,"
        "再取程序目录 sensitive.txt,都没有时用内置词表",
    )
    m.add_argument(
        "--sensitive-pad",
        type=float,
        default=0.5,
        help="命中段的打码区间向两端外扩的秒数(默认 0.5)",
    )
    m.add_argument(
        "--sensitive-locate",
        choices=("auto", "ocr", "algo"),
        default="auto",
        help="敏感词定位方式:auto=含位置版 OCR 优先、额度/可用性用尽降级算法(默认);"
        "ocr=只用含位置版;algo=只用算法定位(不调用含位置版接口)",
    )

    ma = sub.add_parser("maskapply", help="把 masks.json 的打码应用到视频")
    ma.add_argument("video", type=Path)
    ma.add_argument(
        "masks",
        type=Path,
        nargs="?",
        default=None,
        help="默认 <视频工作目录>/masks.json",
    )
    ma.add_argument(
        "-o", "--output", type=Path, default=None, help="默认 <视频>.masked.mp4"
    )
    ma.add_argument(
        "--burn",
        action="store_true",
        help="打码后接着把 <视频>.ass 烧进结果(一步得到打码+字幕的成品)",
    )

    v = sub.add_parser(
        "voice",
        help="朗读视频时间轴:按音量变化(静音检测)切出语音段,产出 segments.json(文本留空)",
    )
    v.add_argument("video", type=Path)
    v.add_argument("-o", "--work", type=Path, help="工作目录(默认 <视频>.jpsub)")
    v.add_argument(
        "--noise",
        default=None,
        help="静音判定音量阈值(如 -30dB);默认自适应(Otsu 分析音量分布)",
    )
    v.add_argument(
        "--min-silence",
        type=float,
        default=0.6,
        help="静音至少持续多少秒才算段落间隔(默认 0.6)",
    )
    v.add_argument(
        "--pad", type=float, default=0.2, help="每段两侧扩展的缓冲秒数(默认 0.2)"
    )
    v.add_argument(
        "--hyst",
        type=float,
        default=10.0,
        help="滞回带宽 dB:语音退到(阈值-hyst)以下才算静音开始,防软朗读被切碎(默认 10)",
    )
    v.add_argument("--start", type=parse_time, default=None, help="只处理该时刻之后")
    v.add_argument("--end", type=parse_time, default=None, help="只处理该时刻之前")
    v.add_argument(
        "--force", action="store_true", help="已有 segments.json 时强制重新生成"
    )

    ed = sub.add_parser(
        "edit", help="浏览器调整译文:编辑/删除/新增字幕,支持一键还原 OCR 原始结果"
    )
    ed.add_argument(
        "target", type=Path, help="工作目录(如 output/sm123.jpsub)或视频文件"
    )

    hm = sub.add_parser(
        "home", help="浏览器主页:选择视频/输入 sm 号,按钮发起下载/编辑/打码/烧录"
    )
    hm.add_argument(
        "--root", type=Path, default=None, help="产物根目录(默认 <项目根>/output)"
    )

    up = sub.add_parser("upload", help="把工作目录成品投稿到 B 站")
    up.add_argument("work", type=Path, help="工作目录(含视频/info.txt/cover.jpg)")
    up.add_argument("--title", help="稿件标题(默认 info.txt 原标题的 AI 译文)")
    up.add_argument("--desc", help="稿件简介(默认 info.txt 组装)")
    up.add_argument("--tags", help="逗号分隔标签(默认 settings.UPLOAD_TAGS)")
    up.add_argument("--tid", type=int, help="分区 tid(默认 settings.UPLOAD_TID)")
    up.add_argument(
        "--delay", type=int, help="定时发布:从现在起延迟秒数(默认 settings.UPLOAD_DELAY)"
    )
    up.add_argument("--login", action="store_true", help="扫码登录(biliup-rs),保存 cookies")

    d = sub.add_parser(
        "download",
        help="下载 niconico 视频(≥360p 中最小)并跑完整流水线:抽帧>OCR>翻译>ASS",
    )
    d.add_argument("url", help="niconico 视频 URL 或 id(如 sm43168834)")
    d.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="保存目录(默认 <项目根>/output)",
    )
    d.add_argument(
        "--cookies-from-browser",
        default=settings.COOKIES_FROM_BROWSER,
        help="把浏览器 cookies 传给 yt-dlp(如 chrome/firefox/edge),应对登录或地区限制",
    )
    d.add_argument("--burn", action="store_true", help="把 ASS 烧录进视频(默认不烧录)")
    d.add_argument(
        "-v",
        "--video-quality",
        default=None,
        help="视频画质:lowest/best/360p/480p/720p(默认取 settings.NICO_VIDEO_QUALITY)",
    )
    d.add_argument(
        "-a",
        "--audio-quality",
        default=None,
        choices=("lowest", "best"),
        help="音质:lowest/best(默认取 settings.NICO_AUDIO_QUALITY)",
    )
    d.add_argument(
        "--comment",
        help="视频描述(如 剧场类型/背景设定),引导 AI 翻译时参考",
    )
    d.add_argument(
        "--long",
        "--hard",
        action="store_true",
        dest="long",
        help="把每条原文按「。」拆成单句逐句翻译后拼回,单句有问题不连累整条",
    )
    add_api(d)
    add_pipeline(d)
    add_style(d)
    for _sp in sub.choices.values():  # 每个子命令都支持 --debug(仅记录本次运行的调试日志)
        _sp.add_argument(
            "--debug",
            action="store_true",
            help="记录本次运行的调试日志到 logs/debug.log(含抽帧/筛选/OCR/合并)",
        )
    args = p.parse_args(argv)
    if not args.command and not args.script:
        p.error("需要子命令、视频 URL 或 -s 脚本文件")
    return args


def _output_root() -> Path:
    """统一产物根目录:项目根(包上一级)下的 output/,与运行时 cwd 无关。"""
    return utils.output_root()


def _default_work(video: Path) -> Path:
    """默认工作目录:output/ 下以视频名新建。"""
    return utils.default_work(video)


def _work_of(video: Path) -> Path:
    """视频所属工作目录:视频已在工作目录内则为其所在目录,否则默认目录。"""
    return utils.work_of(video)


def _video_arg(video: Path) -> Path:
    """mask/maskapply 的视频参数:允许传工作目录或裸条目名,自动定位其中的视频
    (ffprobe 传目录会直接报错)。"""
    if video.is_file():
        return video
    for cand in (video, _output_root() / video.name):
        if cand.is_dir():
            v = utils.find_video(cand)
            if v:
                return v
    return video  # 原样返回,让后续报错信息可读


def _ass_path(work: Path) -> Path:
    """ASS 路径:工作目录内,以条目名命名(去掉尾部视频 id 如 _sm29889006)。"""
    return pipeline.ass_path(work)


def _find_ass(work: Path) -> Path:
    """找 ASS:工作目录内。"""
    return _ass_path(work)


def _find_video(work: Path) -> Path | None:
    """找视频:工作目录内(新布局)。"""
    return utils.find_video(work)


def _product_out(video: Path, suffix: str) -> Path:
    """打码/烧录产物路径:工作目录内,以视频名命名。"""
    return pipeline.product_out(video, suffix)


def _read_crop(work: Path) -> str | None:
    """读工作目录里保存的字幕区参数(crop.json {"crop": "上:下:左:右"}),无则 None。"""
    return pipeline.read_work_crop(work)


# ---- 阶段 adapter:argparse 命名空间 → pipeline 请求对象 ----
# 阶段实现全部在 jpsub.pipeline;这里只做参数搬运与默认值补齐。


def _extract_request(args) -> pipeline.ExtractRequest:
    """命令行参数 → 抽帧请求。crop 在此按工作目录 crop.json / 标签预设生效。"""
    work = getattr(args, "work", None) or _work_of(args.video)
    return pipeline.ExtractRequest(
        video=args.video,
        work=work,
        fps=args.fps,
        crop=pipeline.resolve_crop(work, args.crop),
        start=args.start,
        end=args.end,
        preview=getattr(args, "extract_only", False),
        selected_only=getattr(args, "selected_only", False),
        force=getattr(args, "force", False),
        similarity=getattr(args, "similarity", settings.SIMILARITY),
        diff_threshold=getattr(args, "diff_threshold", settings.DIFF_THRESHOLD),
        settle_frames=getattr(args, "settle_frames", settings.SETTLE_FRAMES),
        max_run=getattr(args, "max_run", settings.MAX_RUN),
        cache=getattr(args, "cache", None),
        quiet=getattr(args, "batch", False),
    )


def _translate_request(args) -> pipeline.TranslateRequest:
    """命令行参数 → 翻译请求。API 配置留到翻译真正开始时才解析(与旧行为一致)。"""
    return pipeline.TranslateRequest(
        work=args.work,
        api_base=getattr(args, "api_base", None),
        api_key=getattr(args, "api_key", None),
        model=getattr(args, "model", None),
        preset=getattr(args, "preset", None),
        cache=getattr(args, "cache", None),
        force=getattr(args, "force", False),
        long=getattr(args, "long", False),
        comment=getattr(args, "comment", None),
        glossary=getattr(args, "glossary", None),
        src_lang=getattr(args, "src_lang", None),
        to_lang=getattr(args, "to_lang", None),
        prompt_file=str(args.prompt) if getattr(args, "prompt", None) else None,
        batch_size=getattr(args, "batch_size", settings.BATCH_SIZE),
        quiet=getattr(args, "batch", False),
        progress=getattr(args, "tr_progress", None),
    )


def _render_request(args) -> pipeline.RenderRequest:
    """命令行参数 → 渲染请求。"""
    return pipeline.RenderRequest(
        work=args.work,
        output=getattr(args, "output", None),
        bcc=getattr(args, "bcc", False),
        cache=getattr(args, "cache", None),
        font=getattr(args, "font", settings.FONT),
        font_size=getattr(args, "font_size", settings.FONT_SIZE),
        quiet=getattr(args, "batch", False),
    )


def _run_request(args) -> pipeline.RunRequest:
    """命令行参数 → 整条链路请求(抽帧 + 翻译 + 渲染)。"""
    req = pipeline.RunRequest(extract=_extract_request(args))
    if not (
        getattr(args, "notrans", False)
        or getattr(args, "extract_only", False)
        or getattr(args, "selected_only", False)
    ):
        req.translate = _translate_request(args)
        req.render = _render_request(args)
    req.burn = getattr(args, "burn", False)
    req.batch = getattr(args, "batch", False)
    return req


def _extract(args) -> Path:
    """extract 子命令的 adapter。"""
    return pipeline.extract(_extract_request(args))


def _translate(args) -> Path:
    """translate 子命令的 adapter。"""
    return pipeline.translate(_translate_request(args))


def _render(args) -> Path:
    """render 子命令的 adapter。"""
    return pipeline.render(_render_request(args))


def _maybe_translate_render(args, work: Path) -> Path:
    """抽帧之后的流程(extract 子命令与批量脚本共用),实现见 pipeline.finish。"""
    args.work = work
    return pipeline.finish(_run_request(args), work)


def _backup(work: Path, *files: Path, name: str = "") -> None:
    """覆盖前备份到 work/backup/(复用 utils.backup)。"""
    utils.backup(work, *files, name=name)


def _backup_names(work: Path, fname: str) -> list[str]:
    """列出 backup/ 下含 fname 的备份(复用 utils.backup_names)。"""
    return utils.backup_names(work, fname)


def _backup_src(work: Path, name: str, fname: str) -> Path:
    """按备份名取 fname 的可读路径(复用 utils.backup_src)。"""
    return utils.backup_src(work, name, fname)

def _load_meta(work: Path) -> dict:
    """读翻译元信息(comment):优先 segments.json。"""
    return handoff.read_meta(handoff.seg_path(work))


def _load_tags(work: Path) -> str:
    """读工作目录 info.txt 的「标签:」行,返回逗号分隔串(无则空串)。"""
    return utils.load_tags(work)


def _translate_text(args) -> Path:
    """翻译任意文本文件:逐行发给 AI,译文按行写回输出文件(空行原样保留)。"""
    src: Path = args.file
    if not src.exists():
        raise SystemExit(f"错误:找不到文件 {src}")
    out: Path = args.output or src.with_name(src.stem + ".zh.txt")
    lines = src.read_text(encoding="utf-8").splitlines()
    texts = [ln for ln in lines if ln.strip()]
    if not texts:
        raise SystemExit(f"错误:{src} 没有可翻译的内容")
    cfg = ai.resolve_config(args)
    glossary = pipeline.load_glossary(Path.cwd(), getattr(args, "glossary", None))
    if glossary:
        print(f"名词对照表:{len(glossary)} 条")
    items = [(t, t) for t in texts]

    def _run(bs: int, todo: list[tuple[str, str]]):
        return ai.translate_texts_parallel(
            todo,
            cfg,
            concurrency=ai.calc_concurrency(todo),
            comment=args.comment,
            glossary=glossary or None,
            fail_log=str(src.parent / "translate-fails.txt"),
            src_lang=getattr(args, "src_lang", None),
            to_lang=getattr(args, "to_lang", None),
            prompt_file=str(args.prompt) if getattr(args, "prompt", None) else None,
        )

    if getattr(args, "long", False):
        # 长文模式:整行按「。」拆句逐句翻译,单句问题不连累整行(失败句回退原文)
        got = pipeline.long_translate(
                items, cfg, comment=args.comment, glossary=glossary or None,
                src_lang=getattr(args, "src_lang", None),
                to_lang=getattr(args, "to_lang", None),
                prompt_file=str(args.prompt) if getattr(args, "prompt", None) else None,
            )
    else:
        got = None

    try:
        if got is None:
            got = _run(args.batch_size, items)
    except ai.CensoredError as e:
        print(f"\n内容审查拦截:{e}\n改用 batch_size=1 逐句重跑...")
        got.update(_run(1, items))
    out_lines = []
    for ln in lines:
        if not ln.strip():
            out_lines.append(ln)
            continue
        tr = got.get(ln, "")
        out_lines.append(tr if tr and not handoff.is_untranslated(tr) else ln)
    out.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    n = sum(1 for ln in out_lines if ln and ln not in set(texts))
    print(f"完成:输出 {out}({n}/{len(texts)} 句已译)")
    return out


def _voice(args) -> Path:
    """朗读视频:静音检测切语音段,产出 segments.json(文本留空,edit 里填原文)。"""
    from .voice import detect_speech_segments

    work = args.work or _work_of(args.video)  # 视频已在工作目录内则沿用,否则默认目录
    work.mkdir(parents=True, exist_ok=True)
    seg_file = handoff.seg_path(work)
    if seg_file.exists() and not args.force:
        print(f"已有 {seg_file},跳过(--force 可强制重新生成)")
        return work
    print(f"静音检测:{args.video}(noise={args.noise}, min_silence={args.min_silence}s)")
    segs = detect_speech_segments(
        args.video,
        noise=args.noise,
        min_silence=args.min_silence,
        pad=args.pad,
        hyst=args.hyst,
        start=args.start,
        end=args.end,
    )
    if not segs:
        raise SystemExit("错误:没有检测到语音段,检查 --noise/--min-silence/--start/--end")
    print(f"切出 {len(segs)} 个语音段")
    _backup(work, seg_file)
    handoff.write_segments(segs, seg_file)
    print(f"工作目录:{work}(文本留空,请在 edit 里填入原文)")
    from .edit import editor

    try:
        editor(work)
    except KeyboardInterrupt:
        print("已跳过,之后可用 jpsub edit 继续填写原文")
    return work


def _download(args) -> Path:
    from . import download as dl
    from .download import download

    if args.cookies_from_browser:  # 命令行优先于 .env
        dl.settings.COOKIES_FROM_BROWSER = args.cookies_from_browser
    if args.video_quality:  # -v/-a 命令行优先于 .env
        dl.settings.NICO_VIDEO_QUALITY = args.video_quality
    if args.audio_quality:
        dl.settings.NICO_AUDIO_QUALITY = args.audio_quality
    args.output = args.output or _output_root()
    video = download(args.url, args.output, comment=args.comment)
    args.video = video
    work = _work_of(video)  # 新布局视频已在工作目录内
    # 已有 ASS 则跳过流水线直接烧录
    ass = _find_ass(work)
    if getattr(args, "burn", False) and ass.exists():
        return pipeline.burn(video, ass)
    if getattr(args, "download_only", False):  # 仅下载:拿到视频即停
        print(f"仅下载模式,不抽帧不 OCR:{video}")
        return video
    # 完整流水线:extract -> translate -> render(ASS 存工作目录内,以视频名命名)
    if not hasattr(args, "work"):  # download 子命令没有 --work 参数
        args.work = None  # 让 _extract 用默认 <视频>.jpsub
    work = _extract(args)
    args.output = _ass_path(work)
    return _maybe_translate_render(args, work)


def _status(args) -> None:
    work = args.work
    seg_file = handoff.seg_path(work)
    if not seg_file.exists():
        raise SystemExit(f"错误:找不到 {seg_file}")
    segs = handoff.read_segments(seg_file)
    cache = TranslationCache(args.cache or handoff.cache_path(work))
    total = len({s.text for s in segs if s.text})
    missing = len(handoff.pending_texts(segs, cache))
    print(
        f"段数:{len(segs)}  唯一句:{total}  已有译文:{total - missing}  待翻译:{missing}"
    )


def _import_subtitle(args) -> Path:
    """把字幕文件导入工作目录:解析/编码识别/按需合并去重/排版,写 segments.json。"""
    from . import subtitle

    if not args.file.is_file():
        raise SystemExit(f"错误:找不到字幕文件 {args.file}")
    fmt = None if args.format == "auto" else args.format
    seg_file, n = subtitle.import_to_work(
        args.file,
        args.work,
        enc=args.enc,
        fmt=fmt,
        cap=args.cap if args.merge else None,
        merge=args.merge,
        require_same_style=args.same_style,
        smart=args.smart,
        layout=args.layout,
        layout_space=args.layout_space,
        layout_newline=args.layout_break,
    )
    print(f"已导入 {n} 条 -> {seg_file}")
    print(f"接着可用:jpsub translate {args.work} 或 jpsub edit {args.work}")
    return seg_file


def _read_subtitle_in(args):
    """读入字幕文件并解析,返回 (Parsed, 格式, 编码标签)。"""
    from . import subtitle

    if not args.file.is_file():
        raise SystemExit(f"错误:找不到字幕文件 {args.file}")
    text, label = subtitle.read_text(args.file, args.enc)
    fmt = None if args.format == "auto" else args.format
    parsed = subtitle.parse(text, fmt)
    if not parsed.entries:
        raise SystemExit(f"错误:未能从 {args.file} 解析出任何字幕条目(格式={parsed.fmt})")
    return parsed, parsed.fmt, label


def _out_path(args, suffix: str, fmt: str) -> Path:
    out = getattr(args, "output", None)
    if out:
        return out
    return args.file.with_name(args.file.stem + suffix + "." + fmt)


def _submerge(args) -> Path:
    """合并碎片/重复条目后导出(不改源文件,不建工作目录)。"""
    from . import subtitle

    parsed, fmt, label = _read_subtitle_in(args)
    entries = parsed.entries
    suffix = ""
    if args.merge:
        groups = subtitle.build_groups(
            entries, args.cap, require_same_style=args.same_style
        )
        entries = subtitle.flatten(groups, join_with="\\N", smart=args.smart)
        suffix = ".merged"
        print(f"[{label}] {parsed.fmt} 原始 {len(parsed.entries)} 条 -> 合并后 {len(entries)} 条")
    else:
        print(f"[{label}] {parsed.fmt} {len(entries)} 条(未合并)")
    if args.layout:
        for e in entries:
            e.text = subtitle.layout_convert(
                e.text, space=args.layout_space, newline=args.layout_break
            )
    out_fmt = args.out_format or fmt
    out = _out_path(args, suffix, out_fmt)
    if out_fmt == "ass":
        base = parsed if parsed.fmt == "ass" else subtitle.Parsed("ass", [])
        out.write_text(subtitle.to_ass(base, entries), encoding="utf-8")
    elif out_fmt == "srt":
        out.write_text(subtitle.to_srt(entries), encoding="utf-8")
    else:
        out.write_text(subtitle.to_txt(entries), encoding="utf-8")
    print(f"已写出:{out}")
    return out


def _layout(args) -> Path:
    """字幕排版:空格/换行 -> \\N,时间轴与结构不变。"""
    from . import subtitle

    parsed, fmt, label = _read_subtitle_in(args)
    body = subtitle.to_layout_text(parsed, space=args.space, newline=args.break_)
    out_fmt = args.out_format or fmt
    out = _out_path(args, ".layout", out_fmt)
    out.write_text(body, encoding="utf-8")
    print(f"[{label}] {len(parsed.entries)} 条 排版完成 -> {out}")
    return out


def _convert(args) -> Path:
    """字幕格式转换(SRT/ASS/TXT),不改时间与文本。"""
    from . import subtitle

    parsed, _fmt, label = _read_subtitle_in(args)
    entries = parsed.entries
    out_fmt = args.out_format
    if out_fmt == "ass":
        base = parsed if parsed.fmt == "ass" else subtitle.Parsed("ass", [])
        body = subtitle.to_ass(base, entries)
    elif out_fmt == "srt":
        body = subtitle.to_srt(entries)
    else:
        body = subtitle.to_txt(entries)
    out = _out_path(args, "", out_fmt)
    out.write_text(body, encoding="utf-8")
    print(f"[{label}] {parsed.fmt} -> {out_fmt}:{len(entries)} 条 -> {out}")
    return out



def _proofread(args) -> Path:
    """对工作目录已有译文做 AI 校对,写回 segments.json(时间轴与条数不变)。"""
    work = args.work
    seg_file = handoff.seg_path(work)
    if not seg_file.exists():
        raise SystemExit(f"错误:找不到 {seg_file},先运行 translate")
    segs = handoff.read_segments(seg_file)
    rows = [(s.text, s.tr) for s in segs if s.text and s.tr]
    if not rows:
        raise SystemExit("错误:没有可校对的译文(先运行 translate)")
    if getattr(args, "dry_run", False):
        print(f"将校对 {len(rows)} 条(未请求 AI)")
        return seg_file
    _backup(work, seg_file)  # 校对会覆盖译文,先备份
    cfg = ai.resolve_config(args)
    bs = max(1, min(1000, args.batch_size))
    print(f"校对 {len(rows)} 条,每批 {bs} 条...")
    out = ai.proofread(
        rows, cfg, batch_size=bs, prompt=args.instruct, quiet=False
    )
    changed = 0
    it = iter(out)
    for s in segs:
        if s.text and s.tr:
            v = next(it)
            if v and v != s.tr:
                s.tr = v
                changed += 1
    handoff.write_segments(
        segs, seg_file, comment=_load_meta(work).get("comment")
    )
    print(f"校对完成:共 {len(rows)} 条,改动 {changed} 条")
    return seg_file


def _usage(args) -> None:
    """查看/清空本地记录的 AI token 用量。"""
    from . import aiassist as _a

    if args.clear:
        _a.clear_usage()
        print("已清空用量记录")
        return
    data = _a.load_usage()
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=1))
    else:
        print(_a.usage_summary(data))


def _preset(args) -> None:
    """管理 API 配置预设。"""
    from . import aiassist as _a

    cmd = getattr(args, "preset_cmd", None)
    d = _a.load_presets()
    if cmd in (None, "list"):
        cur = d.get("current") or "(未选中)"
        if not d["presets"]:
            print("暂无预设。用 jpsub preset add <名> --api-base ... --api-key ... --model ...")
            return
        print(f"当前预设:{cur}")
        for name, cfg in d["presets"].items():
            mark = "*" if name == d["current"] else " "
            print(
                f" {mark} {name}: base={cfg.get('api_base') or '(空)'} "
                f"model={cfg.get('model') or '(空)'} key={'***' if cfg.get('api_key') else '(空)'}"
            )
        return
    if cmd == "add":
        _a.set_preset(
            args.name,
            {"api_base": args.api_base, "api_key": args.api_key, "model": args.model},
            select=not args.no_select,
        )
        print(f"已保存预设 {args.name}")
        return
    if cmd == "use":
        if not _a.get_preset(args.name):
            raise SystemExit(f"错误:不存在预设 {args.name}")
        d = _a.load_presets()
        d["current"] = args.name
        _a.save_presets(d)
        print(f"当前预设 -> {args.name}")
        return
    if cmd == "del":
        if not _a.delete_preset(args.name):
            raise SystemExit(f"错误:不存在预设 {args.name}")
        print(f"已删除预设 {args.name}")
        return
    raise SystemExit(f"错误:未知 preset 子命令 {cmd}")


def _glossary(args) -> None:
    """从工作目录原文自动识别候选角色名并打印/追加。"""
    from . import aiassist as _a

    seg_file = handoff.seg_path(args.work)
    if not seg_file.exists():
        raise SystemExit(f"错误:找不到 {seg_file}")
    segs = handoff.read_segments(seg_file)
    cands = _a.auto_name_candidates([s.text for s in segs if s.text], top=args.top)
    if not cands:
        print("未识别出候选角色名")
        return
    print(f"候选角色名 {len(cands)} 个:")
    for c in cands:
        print(f"  {c}")
    if args.append:
        with open(args.append, "a", encoding="utf-8") as f:
            for c in cands:
                f.write(f"{c}=\n")
        print(f"已追加到 {args.append}(请填写译名后保存)")


def _apply_run_flags(args, argv: list[str] | None = None) -> None:
    """--ocr-boost / --debug:运行前的一次性设置(命令行入口与网页内联任务共用)。"""
    import sys

    if getattr(args, "ocr_boost", False):
        settings.OCR_BOOST = True  # 特殊画面 OCR 文字凸显(默认关)
    if getattr(args, "debug", False):  # 仅本次运行写 logs/debug.log
        utils.DEBUG = True
        utils.dbg(
            {
                "stage": "run",
                "evt": "start",
                "command": getattr(args, "command", None),
                "argv": [str(a) for a in argv] if argv else None,
                "cwd": str(Path.cwd()),
                "platform": sys.platform,
            }
        )


def prepare_run(argv: list[str]) -> pipeline.RunRequest:
    """把一整条 run/extract 命令行转成 pipeline 请求(进程内调用方用)。

    网页内联任务原本需要先拿到 Namespace 再调 cli.run;现在只认请求对象,
    --debug/--ocr-boost 这类运行前设置在这里统一生效,与命令行入口不分叉。
    """
    args = parse_args(argv)
    _apply_run_flags(args, argv)
    return _run_request(args)


def run(argv: list[str] | argparse.Namespace | None = None) -> Path | None:
    """程序入口。argv 既可以是命令行参数列表,也可以是已解析的 Namespace。"""
    import sys

    if argv is None:
        argv = sys.argv[1:]
    # 裸 `jpsub`(无参数):打开浏览器主页
    if isinstance(argv, list) and not argv:
        from .home import home_page

        return home_page()
    # 允许省略子命令:`jpsub [选项] <url或视频id>` 直接视为下载
    _SUBS = {
        "extract", "render", "run", "status", "translate", "text",
        "mask", "maskapply", "voice", "edit", "home", "download", "upload",
        "import", "submerge", "layout", "convert", "proofread", "usage",
        "preset", "glossary",
    }
    if isinstance(argv, list) and argv and argv[0] not in _SUBS:
        from pathlib import Path as _Path

        from .download import extract_video_id, is_youtube

        if not argv[0].startswith("-") and _Path(argv[0]).exists():
            # 本地文件(如 sm123.mp4)优先视为 run 的输入,避免被误当视频 id 走下载
            argv = ["run", *argv]
        else:
            # URL/sm 号可能在选项之后(如 jpsub --crop 1 <url>),扫描全列表
            if any(extract_video_id(a) or is_youtube(a) for a in argv):
                argv = ["download", *argv]
    args = argv if isinstance(argv, argparse.Namespace) else parse_args(argv)
    _apply_run_flags(args, argv if isinstance(argv, list) else None)
    try:
        return _dispatch(args)
    except SystemExit:
        raise
    except BaseException as e:  # noqa: BLE001
        # --debug 时把未捕获异常(含 ffmpeg 报错)落 logs/debug.log,便于事后复盘
        import traceback

        utils.dbg(
            {
                "stage": "run",
                "evt": "fatal",
                "command": getattr(args, "command", None),
                "error": f"{type(e).__name__}: {e}",
                "traceback": traceback.format_exc(),
            }
        )
        raise


def _dispatch(args) -> Path | None:
    """按子命令分派(由 run() 兜底记录异常)。"""
    if getattr(args, "script", None):
        from .batch import run_script

        run_script(args)
        return None
    if args.command == "download":
        return _download(args)
    if args.command == "extract":
        work = _extract(args)
        return _maybe_translate_render(args, work)
    if args.command == "render":
        return _render(args)
    if args.command == "translate":
        return _translate(args)
    if args.command == "text":
        return _translate_text(args)
    if args.command == "import":
        return _import_subtitle(args)
    if args.command == "submerge":
        return _submerge(args)
    if args.command == "layout":
        return _layout(args)
    if args.command == "convert":
        return _convert(args)
    if args.command == "proofread":
        return _proofread(args)
    if args.command == "usage":
        return _usage(args)
    if args.command == "preset":
        return _preset(args)
    if args.command == "glossary":
        return _glossary(args)
    if args.command == "status":
        _status(args)
        return None
    if args.command == "mask":
        from . import sensitive
        from .mask import auto_masks_path, detect_masks, picker, save_masks

        video = _video_arg(args.video)
        if args.auto:  # 自动去人:只写独立文件,手工 masks.json 保持不动
            entries = detect_masks(video)
            out = args.masks or auto_masks_path(video)
            save_masks(entries, out)
            print(
                f"自动去人:检出 {len(entries)} 条覆盖 -> {out}"
                "(人工复核后用 maskapply 应用,如:jpsub maskapply <视频> "
                f"{out.name})"
            )
            return None
        if args.sensitive:
            sensitive.detect(
                video,
                words_file_path=args.sensitive_words,
                pad=args.sensitive_pad,
                locate=args.sensitive_locate,
            )
            return None
        picker(video, args.masks)
        return None
    if args.command == "maskapply":
        from .mask import apply_masks, default_masks_path

        args.video = _video_arg(args.video)
        masks = args.masks or default_masks_path(args.video)
        out = args.output or _product_out(args.video, ".masked.mp4")
        apply_masks(args.video, masks, out)
        if args.burn:  # 链式:打码完成后接着烧字幕(无字幕则先生成)
            work = _work_of(args.video)
            ass = _find_ass(work)
            if not ass.exists():
                if handoff.seg_path(work).exists():
                    print(f"未找到字幕 {ass},先生成字幕")
                    ass = pipeline.render(pipeline.RenderRequest(work=work))
                else:
                    print(f"提示:无 segments.json 且未找到字幕 {ass},跳过烧录,只输出打码视频")
                    return None
            pipeline.burn(out, ass)
        return None
    if args.command == "voice":
        return _voice(args)
    if args.command == "edit":
        from .edit import editor

        return editor(args.target)
    if args.command == "home":
        from .home import home_page

        return home_page(args.root)
    if args.command == "upload":
        from . import upload as _up

        work = args.work
        if not work.exists():  # 裸条目名(批量脚本 upload <名>)按 output/ 下的条目找
            cand = _output_root() / work.name
            if cand.is_dir():
                work = cand
        if not work.is_dir():
            raise SystemExit(f"错误:找不到工作目录 {work}")
        if args.login:
            _up.login()
            return None
        return _up.upload(
            work,
            title=args.title, desc=args.desc, tags=args.tags,
            tid=args.tid, delay=args.delay,
        )
    # run = extract + (默认)translate + render
    work = args.work or _work_of(args.video)  # 视频已在工作目录内则沿用,否则默认目录
    # --burn 且已有 ASS:跳过流水线直接烧录(--force 时强制重跑)
    return pipeline.run(_run_request(args))


def main(argv: list[str] | None = None) -> None:
    settings.apply_proxy()  # settings.json 里的 proxy 用于 pip/模型下载
    run(argv)


if __name__ == "__main__":
    main()
