"""调用 OpenAI 兼容 API,翻译句子列表(原文 -> 中文译文)。

提示词来自 --prompt / settings.PROMPT_FILE / 程序根 prompts/bb.txt
(见 archive/cli.md 第 15 节);分批请求,译文以 dict 形式返回,由调用方写回
screens.json。"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.request
from pathlib import Path

from . import aiassist, settings, utils
from .progress import Reporter

# 提示词是与 .env / glossary.txt 同类的程序根目录资源:用户可直接编辑,不做成包内
# 文件(site-packages 里改了等于没改)。程序根由 settings.program_root() 给出
# (源码部署=仓库根,冻结部署=exe 目录),非源码部署需自带 prompts/,缺失时报错提示。
_ROOT = settings.program_root()
DEFAULT_PROMPT_FILE = _ROOT / "prompts" / "bb.txt"


def _prompt_path(prompt_file: str | None) -> Path:
    """定位提示词文件:显式路径(--prompt)> settings.PROMPT_FILE > 程序根 prompts/bb.txt。

    相对路径解析顺序按来源区分:`--prompt` 先当前工作目录后程序根(命令行给的路径
    相对 cwd 更符合直觉),`.env` 的 `PROMPT_FILE` 先程序根后 cwd(配置文件里的路径
    相对程序更符合直觉,也避免 cwd 下同名文件被静默采用)。提示词只有程序根
    prompts/*.txt 一个来源,代码里不再保留硬编码副本(两份必然漂移:旧内置那份
    已缺语序/引号契约)。"""
    for cand, cwd_first in ((prompt_file, True), (settings.PROMPT_FILE, False)):
        if not cand:
            continue
        p = Path(cand).expanduser()
        if p.is_absolute():
            return p
        first, second = (Path.cwd(), _ROOT) if cwd_first else (_ROOT, Path.cwd())
        first_p = first / p
        return first_p if first_p.is_file() else second / p
    return DEFAULT_PROMPT_FILE


def system_prompt(
    src: str | None = None, tgt: str | None = None, prompt_file: str | None = None
) -> str:
    """生成系统提示词:读 --prompt / settings.PROMPT_FILE / 程序根 prompts/bb.txt,
    文件里可用 {src}/{tgt}/{punct} 占位符(缺哪个就原样留白,不报错);文件缺失
    直接抛 FileNotFoundError,不回退到代码内副本(--prompt 打错字时静默换一份
    提示词比报错危险得多)。"""
    src = settings.lang_name(src or settings.SOURCE_LANG)
    tgt = tgt or settings.TARGET_LANG
    zh_out = "中" in tgt  # 中文目标语才强制全角标点
    punct = (
        "- 标点一律用中文全角:?!,省略号用「……」,不要出现半角 ? ! 或「......」"
        if zh_out
        else ""
    )
    p = _prompt_path(prompt_file)
    if not p.is_file():
        raise FileNotFoundError(
            f"找不到翻译提示词文件:{p};用 --prompt 或 .env 的 PROMPT_FILE 指定,"
            f"或把提示词放到程序根 {_ROOT / 'prompts'}"
            f"(非源码部署/wheel 需自带该目录;程序根={_ROOT})"
        )
    tpl = p.read_text(encoding="utf-8")
    # {punct} 通常独占一行:标点规则为空(非中文目标语)时整行删掉,不留空行;
    # 行首/行末/行内写法都能处理(自定义模板可能把占位符写在任意位置)
    if punct:
        tpl = tpl.replace("{punct}", punct)
    else:
        tpl = re.sub(r"(?m)^[ \t]*\{punct\}[ \t]*\n?", "", tpl)
        tpl = tpl.replace("{punct}", "")
    return tpl.replace("{src}", src).replace("{tgt}", tgt)


# 额度/余额耗尽类错误的特征(中英文),命中则不重试、直接终止并提醒用户
_QUOTA_PATTERNS = (
    "insufficient",
    "quota",
    "balance",
    "arrears",
    "exceeded",
    "余额",
    "额度",
    "欠费",
    "充值",
)


def _is_quota_error(err: Exception) -> bool:
    text = str(err).lower()
    return any(p.lower() in text for p in _QUOTA_PATTERNS)


def _norm_punct(s: str) -> str:
    """译文标点规范化:省略号统一「……」,中文/全角字符后的半角标点转全角。"""
    s = re.sub(r"\.{3,}", "……", s)
    s = re.sub(
        r"(?<=[\u3000-\u9fff\uff00-\uffef「」『』—…·])([,!?;:~])",
        lambda m: {",": "，", "!": "！", "?": "？", ";": "；", ":": "：", "~": "～"}[
            m.group()
        ],
        s,
    )
    return s


# 公开别名:视觉整读(vision.py)与文本翻译共用同一套译文标点规范化
norm_punct = _norm_punct


# 内容审查拦截的特征(英文/中文),命中则本批整批失败,单句问题会连累同批其他句
_CENSOR_PATTERNS = (
    "data_inspection_failed",
    "inappropriate content",
    "content_policy",
    "content_filter",
    "content policy",
    "内容审核",
    "内容不合规",
)


class CensoredError(RuntimeError):
    """API 以内容审查为由拒绝了本次请求。

    批量请求时无法定位是哪一句触发,故由上层停止本轮并改用 batch_size=1 重跑。
    """


# 每次请求的 usage 累计(prompt_tokens/completion_tokens/...),供外部统计 token 消耗
_USAGE: list[dict] = []


def _is_censored_error(err: Exception) -> bool:
    text = str(err).lower()
    return any(p.lower() in text for p in _CENSOR_PATTERNS)


def _chat_body(
    cfg: dict, messages: list[dict], temperature: float, max_tokens: int | None = None
) -> dict:
    """一次 /chat/completions 请求体:输出封顶与推理强度按配置带上。

    max_tokens 显式传入时覆盖 settings.MAX_OUTPUT_TOKENS(视觉整读按本批图数放大)。
    """
    body: dict = {
        "model": cfg["model"],
        "temperature": temperature,
        "messages": messages,
    }
    limit = settings.MAX_OUTPUT_TOKENS if max_tokens is None else max_tokens
    if limit:  # 输出封顶:整屏字幕用不到 1000 token,防模型长篇解释按输出价烧钱
        body["max_tokens"] = limit
    if settings.REASONING_EFFORT:  # 关闭推理模型思考,省输出 token
        body["reasoning_effort"] = settings.REASONING_EFFORT
    return body


def _chat(
    messages: list[dict],
    cfg: dict,
    *,
    temperature: float = 0.3,
    retries: int = 3,
    quiet: bool = False,
    timeout: int = 8,
    max_tokens: int | None = None,
) -> str:
    """调用 OpenAI 兼容 /chat/completions 端点,带简单重试。

    cfg 含 api_base/api_key/model。API 请求不走代理(代理只用于
    pip/模型下载,见 .env)。
    messages 为完整对话历史;系统提示词只放在第一条,后续批次在同一
    对话上下文里继续,配合服务商 prompt cache 省去重复前缀的开销。
    """
    url = cfg["api_base"].rstrip("/") + "/chat/completions"
    body = _chat_body(cfg, messages, temperature, max_tokens)
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {cfg['api_key']}",
        },
    )
    # 用空 ProxyHandler 屏蔽环境变量代理,保证 API 直连
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    err: Exception | None = None
    for attempt in range(retries):
        try:
            with opener.open(req, timeout=timeout) as resp:
                data = json.loads(resp.read())
            try:
                content = data["choices"][0]["message"]["content"]
                u = data.get("usage") or {}
                _USAGE.append(u)  # 累计每次请求用量,供外部统计
                aiassist.record_usage(u)  # 同时持久化,重启后仍可查询
                last = messages[-1] if messages else {}
                body = last.get("content")
                is_list = isinstance(body, list)
                utils.debug_ai_reply(
                    content,
                    model=str(cfg.get("model") or ""),
                    usage=u,
                    meta={
                        "images": (
                            sum(
                                1
                                for c in body
                                if isinstance(c, dict) and c.get("type") == "image_url"
                            )
                            if is_list
                            else 0
                        ),
                        "last": (
                            " ".join(
                                str(c.get("text", ""))
                                for c in body
                                if isinstance(c, dict) and c.get("type") == "text"
                            )
                            if is_list
                            else str(body or "")
                        )[:160],
                    },
                )
                if not quiet:  # 输出每次请求的 token 用量,便于排查异常消耗
                    hit, miss, _ct = aiassist.split_tokens(u)
                    print(
                        f"  tokens: 输入 缓内{hit}/缓外{miss} "
                        f"输出{u.get('completion_tokens')} "
                        f"{u.get('completion_tokens_details') or ''}",
                        flush=True,
                    )
                return content
            except KeyError, IndexError, TypeError:
                raise ValueError(f"API 响应格式异常:{data}") from None
        except urllib.error.HTTPError as e:  # 读取响应体里的具体错误信息
            detail = e.read().decode("utf-8", "replace")
            # 非 JSON(尤其整页 HTML)时给出说明真实原因的可读提示
            e = RuntimeError(
                aiassist.readable_http_error(e.code, detail, str(e.reason))
            )
            if _is_quota_error(e):  # 额度/余额耗尽,重试无意义
                raise RuntimeError(f"API 额度不足,请充值或更换模型:{e}") from None
            if _is_censored_error(e):  # 内容审查,重试同一批无意义
                raise CensoredError(str(e)) from None
            err = e
            if attempt < retries - 1:
                if not quiet:
                    print(
                        f"  请求失败:{e}\n  {2 * (attempt + 1)}s 后重试...", flush=True
                    )
                time.sleep(2 * (attempt + 1))
        except Exception as e:  # noqa: BLE001 - 重试循环要先抓住再按异常类型分类；网络抖动/限流/响应异常,退避重试
            if _is_quota_error(e):  # 额度/余额耗尽,重试无意义
                raise RuntimeError(f"API 额度不足,请充值或更换模型:{e}") from None
            if _is_censored_error(e):
                raise CensoredError(str(e)) from None
            err = e
            if attempt < retries - 1:
                if not quiet:
                    print(
                        f"  请求失败:{e}\n  {2 * (attempt + 1)}s 后重试...", flush=True
                    )
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"API 调用失败(已重试 {retries} 次):{err}")


# 主页「测试连接」用的公开入口:一次最小对话请求,异常直接抛给调用方展示
chat = _chat


def tag_note(tags: str | None) -> str:
    """tag 不再整串发给 AI:本地按 tag 判断内容类型,只发一句短注。"""
    if not tags:
        return ""
    if "拓也" in tags:
        return "\n\n# 视频类型\n这是「AI拓也」类 AI 续写故事视频。"
    return ""


def _glossary_sub(text: str, glossary: dict[str, str] | None) -> str:
    """把原文里的对照表词条预先替换成译文词,套上 ⟦⟧ 标记让 AI 明确知道
    这是预替换术语(长词优先,避免短词吃掉长词);输出时 AI 会去掉标记。"""
    if not glossary:
        return text
    for k in sorted(glossary, key=len, reverse=True):
        if k in text:
            text = text.replace(k, f"⟦{glossary[k]}⟧")
    return text


def _trim_history(messages: list[dict]) -> None:
    """裁掉翻译对话里的旧轮次,只留 system + 最近 HISTORY_KEEP 轮。

    多轮对话每批都重发全部历史,批数多了 prompt token 线性膨胀;
    翻译连贯性只需最近几轮上下文。keep=0 视为不裁剪。
    """
    keep = settings.HISTORY_KEEP
    if keep <= 0 or len(messages) <= 1 + 2 * keep:
        return
    del messages[1 : len(messages) - 2 * keep]


def _parse_reply_lines(reply: str, count: int) -> list[str] | None:
    """把模型回复解析为与输入 batch 等长的译文列表。

    只认「编号<分隔>译文」格式(编号恰好覆盖 1..count 才可信)。多句批次里
    无编号回复即使行数恰好相等也不可信:模型可能漏译本轮句子并复读上一轮内容,
    行数守恒但内容错位,按位置回填会整批污染缓存——一律返回 None,调用方整批
    重问或记未译,禁止猜测式回填。单句批次(count==1)只有一行、不存在错位,
    允许按整行接受,只把可能残留的行号前缀剥掉。"""
    reply = re.sub(r"```[a-zA-Z]*\n?|```", "", reply)
    lines = [ln.strip().strip("*`") for ln in reply.splitlines()]
    lines = [ln for ln in lines if ln]
    # 分隔符里的「.」后接数字时按小数理解(「1.5 倍速」不是行号),其余分隔符照旧
    num_re = re.compile(
        r"^\s*(\d+)\s*(?:\t|[、。:：)）\]]|[.．](?!\d)|[,，\-－–—]|\s)\s*(.+?)\s*$"
    )
    numbered = {}
    for ln in lines:
        m = num_re.match(ln)
        if m:
            numbered[int(m.group(1))] = m.group(2)
    if numbered and set(numbered) == set(range(1, count + 1)):
        return [numbered[i] for i in range(1, count + 1)]
    # 兼容另两种返回协议(烤肉界面用):JSON 字符串数组 / %% 分隔。
    # 与编号行同理,只有长度恰好等于 count 才可信,否则整批作废。
    arr = _parse_json_array(reply)
    if arr is not None and len(arr) == count:
        return arr
    parts = [z.strip() for z in re.split(r"%{2,}", reply)]
    if count == 1 and len(parts) == 1 and parts[0]:
        # 单句:模型常把行号一起写回来(「1 译文」「1，译文」「1.译文」),剥掉再收
        one = _NUM_PREFIX.sub("", parts[0], count=1)
        return [one] if one.strip() else None
    if len(parts) == count and all(parts):
        return parts
    return None  # 编号缺失/跳号/合并:整批不可信,禁止按位置回填


# 单句兜底时可能残留的行号前缀:单句批次的唯一行号是 1,只剥行首的 1,
# 否则合法译文开头的数字会被吃掉(「2 people showed up」→「people showed up」、
# 「3 年后的故事」→「年后的故事」)。排除小数写法(「1.5 倍速」不是行号)。
_NUM_PREFIX = re.compile(
    r"^[ \t]*1(?![.．]\d)[ \t]*(?:[.、。:：)）\]]|[,，\-－–—]|[ \t])+[ \t]*"
)


def _parse_json_array(reply: str) -> list[str] | None:
    """从回复里抠出 JSON 字符串数组(允许前后有解释文字/代码块)。"""
    text = re.sub(r"```[a-zA-Z]*\n?|```", "", reply)
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(text[start : end + 1])
    except ValueError, TypeError:
        return None
    if isinstance(data, list) and all(isinstance(x, str) for x in data):
        return data
    return None


_ECHO_MIN = 2  # 参与回显判定的最短原文长度(1 字词/标点回显无意义)


def echo_ratio(srcs: list[str], got: list[str]) -> float:
    """译文与原文(去空白/NFKC 后)完全相同的比例,用于判「模型回显原文」。

    只看有效长度 >= _ECHO_MIN 的句子;返回参与统计句子的回显占比。"""
    n = hit = 0
    for s, z in zip(srcs, got):
        if not s or not z or len(s.strip()) < _ECHO_MIN:
            continue
        n += 1
        if normalize_text(s) == normalize_text(z):
            hit += 1
    return (hit / n) if n else 0.0


def normalize_text(s: str) -> str:
    """比对用归一化:NFKC + 去空白。"""
    import unicodedata

    return "".join(c for c in unicodedata.normalize("NFKC", s) if not c.isspace())


def calc_concurrency(items: list[tuple[str, str]]) -> int:
    """按基准实测标定动态并发:总字数 3792→G16,5230→G24,线性插值,钳制 8~32。

    依据:并发过低时组内对话历史滚雪球,prompt 暴涨;过高时 system 前缀
    ×G 与缺行补问轮增多,成本回升。实测谷底随体量(总字数)在 16~24 之间。
    """
    if not items:
        return 1
    s = sum(len(t) for _, t in items)
    g = round(16 + (s - 3792) * 8 / (5230 - 3792))
    return max(8, min(32, g))


def translate_texts_parallel(
    items: list[tuple[str, str]],
    cfg: dict,
    *,
    concurrency: int = 8,
    comment: str | None = None,
    glossary: dict[str, str] | None = None,
    quiet: bool = False,
    on_batch=None,
    progress=None,
    timeout: int = 8,
    src_lang: str | None = None,
    to_lang: str | None = None,
    prompt_file: str | None = None,
    tags: str | None = None,
    group_batch: int = 20,
    refuse_fix: bool = True,
    fail_log: str | None = None,
) -> dict[str, str]:
    """分组并发翻译:按时间轴顺序切成 concurrency 个连续块,每组一个独立
    多轮对话(共享组内上下文+system 前缀命中 prompt cache),组内小批多行
    请求(每批 group_batch 句,省前缀重复 token);批失败回退逐句重试,
    单句失败只丢一句,记 [[原句]] 占位,不连累其他句。
    refuse_fix=False:缺行/拒译句不补问(补问轮要整段重发历史),直接记
    [[原句]] 占位 留给续翻,长文模式用它省 token。
    fail_log:传入文件路径时,本轮所有失败句(拒译/乱码/缺行)追加写入,
    一句一行,供用户提取关键词加进 glossary。
    额度耗尽类错误终止整个任务。"""
    if not items:
        return {}  # 空批直接返回:调用方(批量/编辑页)可能传空列表,不能除零

    import threading
    from concurrent.futures import ThreadPoolExecutor

    from .handoff import is_junk_tr, is_untranslated, orig_mark

    GROUP_BATCH = group_batch  # 组内每次请求带的句子数

    rep = Reporter(quiet=quiet)
    tgt = to_lang or settings.TARGET_LANG
    zh_out = "中" in tgt
    system = system_prompt(src_lang, to_lang, prompt_file)
    if comment:
        system += f"\n\n# 视频背景\n{comment}\n用词与语气据此贴近背景,但不改变上面的输出契约。"
    if tags:
        system += tag_note(tags)
    if glossary:
        # 术语预替换本身已大幅降低拒译;再叠加多轮历史后,模型倾向整句回显
        # 或改写成自己的说法(实测 75 条含术语句里 43 条丢了预替换术语),
        # 所以规则写成强制命令式,并逐项点名禁止的改法。
        system += (
            f"\n\n# 术语硬约束(优先级高于上面所有规则,任何情况不得违反)"
            f"\n- ⟦⟧ 内的文字是已定稿的{tgt}术语。删掉 ⟦ 和 ⟧ 两个符号,"
            "括号内文字逐字原样写进译文。"
            "\n- 禁止回译,禁止改写,禁止替换成同义词或其它译法,禁止省略。"
            "\n- 不得因为觉得音译别扭、不自然、或位置不便就调整该术语。"
            "\n- 同一术语在全文必须完全一致。"
        )

    results: dict[str, str] = {}
    fails: list[str] = []  # 本轮失败的原句(拒译/乱码/缺行),结束时写 fail_log
    u0 = len(_USAGE)  # 本轮起始下标,结束时汇总本轮 token 消耗
    lock = threading.Lock()
    state = {"quota": None, "done": 0}
    total = len(items)
    t0 = time.monotonic()
    n_groups = max(1, min(concurrency, total)) if total else 0
    # 连续切块:相邻句落进同组对话,语境连贯;组大小≈total/n_groups
    size = (total + n_groups - 1) // n_groups
    groups = [items[i : i + size] for i in range(0, total, size)]

    def _send(msgs: list[dict], srcs: list[str]) -> list[str]:
        """发一个多行请求,返回等长译文列表(缺行/拒译记 [[原句]] 占位)。

        出错时把本次追加的消息全部回滚到进入时的长度:旧实现只在调用方 pop 一条,
        重问轮(assistant + user 两条)异常时会留下连续两条 user,污染后续批次。"""
        n0 = len(msgs)
        try:
            return _send_inner(msgs, srcs, n0)
        except Exception:
            del msgs[n0:]
            raise

    def _send_inner(msgs: list[dict], srcs: list[str], n0: int) -> list[str]:
        msgs.append(
            {
                "role": "user",
                "content": "\n".join(
                    f"{j + 1} {_glossary_sub(s, glossary)}" for j, s in enumerate(srcs)
                ),
            }
        )
        reply = _chat(msgs, cfg, quiet=True, timeout=timeout)
        got = _parse_reply_lines(reply, len(srcs))
        if got is None:
            # 行数/编号与请求不符(模型合并句子或漏行):按位置回填必错位。
            # 整批重问一轮(带编号);再失败就整批记未译,绝不猜测回填污染缓存。
            msgs.append({"role": "assistant", "content": reply})
            msgs.append(
                {
                    "role": "user",
                    "content": f"你的返回行数与要求不符。请严格每行以编号 1~{len(srcs)} 开头,"
                    f"一行一句重新输出全部 {len(srcs)} 句的{tgt}译文,禁止合并或省略:\n"
                    + "\n".join(
                        f"{j + 1} {_glossary_sub(s, glossary)}"
                        for j, s in enumerate(srcs)
                    ),
                }
            )
            reply2 = _chat(msgs, cfg, quiet=True, timeout=timeout)
            got = _parse_reply_lines(reply2, len(srcs))
            if got is None:
                del msgs[n0:]  # 本轮两次请求都没拿到可用回复:消息全回滚,历史保持干净
                return [orig_mark(x) for x in srcs]
        # 回显检测:多数句与原文逐字相同说明模型没在翻译(原样复读)。
        # 判无效后不直接放弃:缩小批处理,退化成单行逐句重试;单句仍回显才记未译,
        # 绝不把原文当译文写进缓存。清理本轮未闭合的消息。
        if echo_ratio(srcs, got) > 0.6:
            while msgs and msgs[-1]["role"] != "system":
                msgs.pop()
            if len(srcs) == 1:
                return [orig_mark(srcs[0])]
            return [_send(msgs, [s])[0] for s in srcs]
        if any(not z or is_junk_tr(z) for z in got):
            if not refuse_fix:
                # 降级策略:不补问(补问轮整段重发历史),缺行句直接记未译留给续翻
                msgs.append({"role": "assistant", "content": reply})
                return [
                    z if z and not is_junk_tr(z) else orig_mark(srcs[j])
                    for j, z in enumerate(got)
                ]
            # 缺行:在同一对话里补问一轮(带原编号,按编号精确回填)
            msgs.append({"role": "assistant", "content": reply})
            missing = [j for j, z in enumerate(got) if not z or is_junk_tr(z)]
            msgs.append(
                {
                    "role": "user",
                    "content": f"以下编号的句子没有返回译文,请每行以相同编号开头输出它们的{tgt}译文:\n"
                    + "\n".join(
                        f"{j + 1} {_glossary_sub(srcs[j], glossary)}" for j in missing
                    ),
                }
            )
            reply2 = _chat(msgs, cfg, quiet=True, timeout=timeout)
            got2 = _parse_reply_lines(reply2, len(missing))
            if got2:  # 编号仍不对齐(返回 None)时放弃补问,缺行句保持未译
                for j, z in zip(missing, got2):
                    if z:
                        got[j] = z
            _trim_history(msgs)
        else:
            msgs.append({"role": "assistant", "content": reply})
            _trim_history(msgs)
        return [
            z if z and not is_junk_tr(z) else orig_mark(srcs[j])
            for j, z in enumerate(got)
        ]

    def _run_group(group: list[tuple[str, str]]) -> None:
        msgs: list[dict] = [{"role": "system", "content": system}]
        censored = 0  # 本组审查命中次数;连续多次说明审查查整个 payload(历史连带拦截)

        def _reset() -> None:
            nonlocal censored
            msgs[:] = [{"role": "system", "content": system}]
            censored = 0

        def _finish(chunk: list[tuple[str, str]], got: list[str]) -> None:
            for (k, s), zh in zip(chunk, got):
                if is_untranslated(zh):  # 失败句记录,结束时写 fail_log
                    fails.append(s)
                    # 模型按契约写 [[未译]]、批失败写 [[原句]]:统一成 [[原句]],
                    # 占位形态只留一种,调整器里直接看到缺的是哪句
                    zh = orig_mark(s)
                zh = zh.replace("⟦", "").replace("⟧", "")  # AI 忘剥术语标记时兜底
                zh = _norm_punct(zh) if zh_out else zh
                with lock:
                    results[k] = zh
                    state["done"] += 1
                    if on_batch:
                        on_batch({k: zh})
                    if progress:
                        progress(min(state["done"], total), total)
            if not quiet:  # 进度与性能指标同行刷新
                done = state["done"]
                el = time.monotonic() - t0
                per = el / done if done else 0.0
                rem = per * (total - done)
                rep.line(
                    f"[并发 {len(groups)} 对话] {done}/{total} 句 "
                    f"[{int(el // 60):02d}:{el % 60:04.1f}"
                    f"<{int(rem // 60):02d}:{rem % 60:04.1f}, {per:.2f}s/句]"
                )

        def _flush(chunk: list[tuple[str, str]]) -> None:
            """发一批;批失败二分降级(拒译请求不计费,越分越便宜),单句仍失败才标记未译。"""
            nonlocal censored  # CENSOR_RESET 的累计命中次数,写它必须声明
            if state["quota"]:  # 额度已耗尽,余句直接放弃
                return
            try:
                got = _send(msgs, [s for _, s in chunk])
            except RuntimeError as e:
                if "额度不足" in str(e):
                    with lock:
                        state["quota"] = e
                    return
                if len(chunk) > 1:
                    mid = len(chunk) // 2
                    _flush(chunk[:mid])
                    _flush(chunk[mid:])
                    return
                if isinstance(e, CensoredError) and settings.CENSOR_RESET:
                    censored += 1
                    if censored >= 2:
                        _reset()
                if not quiet:
                    print(f"\n警告:{chunk[0][1][:20]}… 翻译失败:{e}", flush=True)
                got = [orig_mark(chunk[0][1])]
            except Exception:  # noqa: BLE001 - 单块翻译失败降级为未译标记,不中断整批
                got = [orig_mark(x) for _, x in chunk]
            _finish(chunk, got)

        # 整组按 GROUP_BATCH 成批发送:含术语/敏感词的句子不再单独发(旧实现把
        # 每个含术语的句子都单发,实测 172 句含术语 → 172 个请求);被内容审查拒掉
        # 或格式不符时由 _flush 二分降级,最终仍会切到单句,只是按需付代价。
        for off in range(0, len(group), GROUP_BATCH):
            _flush(group[off : off + GROUP_BATCH])

    def _run_group_safe(group: list[tuple[str, str]]) -> None:
        """单组异常兜底:没写回结果的句子记未译,不能整组静默消失。"""
        try:
            _run_group(group)
        except Exception as e:  # noqa: BLE001
            if not quiet:
                print(
                    f"\n警告:一组翻译中断({type(e).__name__}: {e}),该组未完成句标为未译",
                    flush=True,
                )
            for k, s in group:
                with lock:
                    if k in results:  # 该句已写回(同组正常完成的部分),不覆盖
                        continue
                    results[k] = orig_mark(s)
                    state["done"] += 1
                    if on_batch:  # 与 _finish 对齐:pipeline 靠它把未译写进 segments
                        on_batch({k: orig_mark(s)})
                    if progress:
                        progress(min(state["done"], total), total)
                fails.append(s)  # list.append 在 GIL 下原子(与 _finish 同一约定)

    with ThreadPoolExecutor(max_workers=n_groups) as ex:
        for g in groups:
            ex.submit(_run_group_safe, g)
    rep.close()
    if not quiet:  # token 消耗与价格估算(单价见 settings.PRICE_*,可在 .env 覆盖)
        us = [u for u in _USAGE[u0:] if u]
        hit = miss = ct = 0
        for u in us:
            h, m, c = aiassist.split_tokens(u)
            hit += h
            miss += m
            ct += c
        cost = (
            hit * settings.PRICE_HIT
            + miss * settings.PRICE_IN
            + ct * settings.PRICE_OUT
        ) / 1e6
        print(f"token 消耗: 输入 缓内{hit}/缓外{miss} 输出{ct} ≈¥{cost:.4f}")
    if fails and fail_log:  # 失败句落盘,供用户提取关键词加进 glossary
        try:
            with open(fail_log, "a", encoding="utf-8") as f:
                f.writelines(s + "\n" for s in dict.fromkeys(fails))
        except OSError:
            pass
    if state["quota"]:
        raise state["quota"]
    return results


def proofread(
    rows: list[tuple[str, str]],
    cfg: dict,
    *,
    batch_size: int = 10,
    prompt: str | None = None,
    quiet: bool = False,
    timeout: int = 60,
    glossary: dict[str, str] | None = None,
) -> list[str]:
    """对已有译文做校对:输入 [(原文, 当前译文)],返回等长校对后译文。

    编号行协议:每批发「编号|原文|当前译文」,要求按「编号|校对后译文」返回,
    编号一一对应、一行不能少;模型未返回的条目保留原译文。不改时间轴与条数。

    传 glossary 时加一段术语硬约束(只列本批原文里真出现的词条,避免整表塞进
    system):校对要求「修正不自然表达」很容易把已定译名改回原文或换同义词,
    而 glossary 的译名是全篇一致性的基线,校对不能动它。"""
    src_name = settings.lang_name(settings.SOURCE_LANG)
    tgt_name = settings.TARGET_LANG
    requirement = (
        prompt
        or "- 保持原意、人物语气与字幕长度\n- 修正错译、漏译、不自然表达(含成分先后被调换的句子:原文在前的成分不挪到后面)\n- 不改编号、不改行数、不合并或拆分句子"
    )
    system = "\n".join(
        (
            "# 角色",
            f"你是{src_name}→{tgt_name}字幕校对员:只改译文用词,不动条数。",
            "",
            "# 输入契约",
            f"每行:编号|{src_name}原文|当前{tgt_name}译文。",
            "",
            "# 输出契约",
            f"- 每行:编号|校对后的{tgt_name}译文,编号与输入一一对应、顺序一致、一行不能少。",
            "- 只输出编号行:不写原文、不写解释、不写思考过程,不加代码块或空行。",
            "- 某行无需改动时,原样写回该行当前译文。",
            "",
            "# 校对要求",
            requirement,
        )
    )

    def _glossary_note(chunk: list[tuple[str, str]]) -> str:
        """术语硬约束段:只列本批原文里真出现的词条(≤20 条),避免大词表塞爆 system。"""
        if not glossary:
            return ""
        hits = [
            f"{k}→{v}"
            for k, v in glossary.items()
            if k != v and any(k in src for src, _tr in chunk)
        ][:20]
        note = "\n\n# 术语硬约束(优先级高于校对要求)\n- 当前译文里的专有名词/例区用语保持原样:禁止回译成原文,禁止换成同义词或别的译法。\n- 原文含已定译名的词而当前译文漏译时,补成该译名。"
        if hits:
            note += "\n- 本批涉及的定稿译名(原文→译文):" + "、".join(hits)
        return note

    out = [tr for _src, tr in rows]
    total = len(rows)
    for off in range(0, total, batch_size):
        chunk = rows[off : off + batch_size]
        lines = "\n".join(f"{i + 1}|{src}|{tr}" for i, (src, tr) in enumerate(chunk))
        msgs = [
            {"role": "system", "content": system + _glossary_note(chunk)},
            {"role": "user", "content": lines},
        ]
        try:
            reply = _chat(msgs, cfg, temperature=0.0, quiet=True, timeout=timeout)
        except Exception:  # noqa: BLE001 - 探测调用失败按不可用处理
            if not quiet:
                print(f"  第 {off // batch_size + 1} 批校对失败,保留原译文")
            continue
        got = _parse_numbered_pairs(reply, len(chunk))
        for i, v in enumerate(got):
            if v:
                out[off + i] = v
    return out


def _parse_numbered_pairs(reply: str, count: int) -> list[str | None]:
    """解析「编号|译文」行,返回长度 count 的列表(缺失为 None)。"""
    res: list[str | None] = [None] * count
    for line in reply.splitlines():
        line = line.strip()
        if not line or "|" not in line:
            continue
        num, _sep, txt = line.partition("|")
        num = re.sub(r"[^0-9]", "", num)
        if not num.isdigit():
            continue
        i = int(num) - 1
        if 0 <= i < count and txt.strip():
            res[i] = txt.strip()
    return res


def resolve_config(
    args=None,
    *,
    api_base: str | None = None,
    api_key: str | None = None,
    model: str | None = None,
) -> dict:
    """解析出完整配置 dict(api_base/api_key/model)。

    优先级:显式传入的值(命令行/请求对象)> 环境变量 > 程序目录 .env。
    传 args 时从其 api_base/api_key/model 取值;也可直接传关键字。
    `.env` 是唯一持久配置源(主页「AI 接口」弹窗直接写回它)。
    """
    if args is not None:
        api_base = api_base or getattr(args, "api_base", None)
        api_key = api_key or getattr(args, "api_key", None)
        model = model or getattr(args, "model", None)
    cfg = {
        "api_base": api_base
        or os.environ.get("JPSUB_API_BASE")
        or os.environ.get("OPENAI_BASE_URL")
        or settings.API_BASE,
        "api_key": api_key
        or os.environ.get("JPSUB_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or settings.API_KEY,
        "model": model or os.environ.get("JPSUB_MODEL") or settings.MODEL or "",
    }
    if not cfg["api_base"]:
        raise SystemExit("缺少 API 端点:用 --api-base 或环境变量 JPSUB_API_BASE")
    if not cfg["api_key"]:
        raise SystemExit("缺少 API key:用 --api-key 或环境变量 JPSUB_API_KEY")
    if not cfg["model"]:
        raise SystemExit("缺少模型名:用 --model 或环境变量 JPSUB_MODEL")
    return cfg
