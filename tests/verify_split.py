"""本地拆句验收:split_tr 中文切句、split_translated 对齐与时间、CLI 与视觉整读形态。

用法:`.venv/bin/python tests/verify_split.py`
不调模型、不联网;所有样本在内存或临时目录里。
"""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness

from jpsub import cli, handoff, segment, workdir
from jpsub import split as split_mod

passed = 0
failed = 0
failures: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    global passed, failed
    if cond:
        passed += 1
        print(f"[ok  ] {name}")
    else:
        failed += 1
        failures.append(name)
        print(f"[FAIL] {name}{': ' + detail if detail else ''}")


def check_tr() -> None:
    """split_tr:中文句末、紧跟闭引号、碎标点、空串。"""
    check(
        "split_tr 中文全角+半角句末",
        handoff.split_tr("今天。明天！后天？") == ["今天。", "明天！", "后天？"],
    )
    check(
        "split_tr 句末紧跟闭引号归前句",
        handoff.split_tr("说「快走！」。然后走了。")
        == ["说「快走！」。", "然后走了。"],
    )
    check(
        "split_tr 连续标点不生碎句",
        handoff.split_tr("今天!!!明天") == ["今天!!!", "明天"],
    )
    check(
        "split_tr 空串不产空句",
        handoff.split_tr("") == [] and handoff.split_tr("   ") == [],
    )


def check_equal() -> None:
    """① 数量相等:正确拆开,时间单调,总和等于原段。"""
    s = segment.Segment(
        10.0,
        14.0,
        "今日はいい天気ですね。明日は雨だそうです。",
        tr="今天天气真好。听说明天要下雨。",
    )
    out, stats = split_mod.split_translated([s])
    check(
        "① 拆成两句且原文对齐",
        [x.text for x in out] == ["今日はいい天気ですね。", "明日は雨だそうです。"],
    )
    check(
        "① 译文逐句对齐", [x.tr for x in out] == ["今天天气真好。", "听说明天要下雨。"]
    )
    check(
        "① 时间单调且首尾对齐",
        out[0].start == s.start and out[1].start >= out[0].end and out[-1].end == s.end,
        str([(x.start, x.end) for x in out]),
    )
    check(
        "① 总时长不变",
        abs((out[-1].end - out[0].start) - (s.end - s.start)) < 1e-9,
    )
    check(
        "① stats",
        stats
        == {
            "segments": 1,
            "expanded": 1,
            "cut": 0,
            "sentences": 2,
            "aligned": 0,
        },
        str(stats),
    )


def check_mismatch() -> None:
    """② 原子数不足也必须拆(按原文句长比例切译文);富余走单调对齐,译文字符不改。"""
    s = segment.Segment(
        0.0, 6.0, "今日はいい天気ですね。明日は雨だそうです。", tr="今天天气真好。"
    )
    out, stats = split_mod.split_translated([s])
    check(
        "② 原子不足仍拆成两句",
        len(out) == 2
        and [x.text for x in out] == ["今日はいい天気ですね。", "明日は雨だそうです。"],
        str([(x.text, x.tr) for x in out]),
    )
    check(
        "② 按比例切译文:拼接还原且每段非空",
        "".join(x.tr for x in out) == "今天天气真好。" and all(x.tr for x in out),
        str([x.tr for x in out]),
    )
    check(
        "② 计入 cut 且算 expanded",
        stats["cut"] == 1 and stats["expanded"] == 1 and stats["aligned"] == 0,
        str(stats),
    )
    # 译文把两句并进一个引号原子(原子数 1 < 2):同样不许整条保留
    merged_q = segment.Segment(
        0.0,
        6.0,
        "今日はいい天気ですね。明日は雨だそうです。",
        tr="「今天天气真好，听说明天要下雨。」",
    )
    out4, stats4 = split_mod.split_translated([merged_q])
    check(
        "② 引号并句原子不足仍拆",
        len(out4) == 2
        and "".join(x.tr for x in out4) == "「今天天气真好，听说明天要下雨。」",
        str([x.tr for x in out4]),
    )
    check("② 引号并句计入 cut", stats4["cut"] == 1, str(stats4))
    # 译文比原文多一句:单调 DP 切成 2 组,译文一字不丢
    more = segment.Segment(
        0.0,
        6.0,
        "今日はいい天気ですね。明日は雨だそうです。",
        tr="今天天气真好。听说明天要下雨。不过也难说。",
    )
    out2, stats2 = split_mod.split_translated([more])
    check(
        "② 译文多一句走 DP 拆两段",
        len(out2) == 2
        and stats2["aligned"] == 1
        and "".join(x.tr for x in out2) == "今天天气真好。听说明天要下雨。不过也难说。",
        str([(x.text, x.tr) for x in out2]),
    )
    # 引号跨两句:引号原子不可切开
    quoted = segment.Segment(
        0.0,
        6.0,
        "今日はいい天気ですね。明日は雨だそうです。",
        tr="「今天天气真好。听说明天要下雨。」不过也难说。",
    )
    out3, stats3 = split_mod.split_translated([quoted])
    check(
        "② 引号跨句不被切成两段",
        len(out3) == 2
        and out3[0].tr == "「今天天气真好。听说明天要下雨。」"
        and stats3["aligned"] == 0,
        str([x.tr for x in out3]),
    )


def check_single() -> None:
    """③ 单句段:不拆、不计数。"""
    s = segment.Segment(0.0, 1.5, "今日は", tr="今天")
    out, stats = split_mod.split_translated([s])
    check("③ 单句段原样", out == [s])
    check(
        "③ 单句段不计数",
        stats
        == {
            "segments": 1,
            "expanded": 0,
            "cut": 0,
            "sentences": 0,
            "aligned": 0,
        },
        str(stats),
    )


def check_idempotent() -> None:
    """④ 幂等:拆过的结果再跑一遍不变。"""
    s = segment.Segment(
        2.0,
        7.0,
        "今日はいい天気ですね。明日は雨だそうです。",
        tr="今天天气真好。听说明天要下雨。",
    )
    once, _ = split_mod.split_translated([s])
    twice, stats2 = split_mod.split_translated(once)
    check("④ 二次运行结果一致", twice == once)
    check(
        "④ 二次运行不再拆",
        stats2["expanded"] == 0 and stats2["sentences"] == 0 and stats2["aligned"] == 0,
    )


def check_vision_shape() -> None:
    """⑤ 视觉整读形态:一整条 122 字原文 + 一整条长译文拆成多条。"""
    src_parts = [f"その{i}番目の場面が続いている。" for i in range(1, 9)]
    src_parts[0] = src_parts[0].replace("場面", "長い場面")  # 120 -> 122 字
    src = "".join(src_parts)
    tr = "".join(f"第{i}个场景在继续。" for i in range(1, 9))
    check("⑤ 样本确为 122 字整条", len(src) == 122 and len(handoff.split_tr(tr)) == 8)
    s = segment.Segment(0.0, 60.0, src, tr=tr)
    out, stats = split_mod.split_translated([s])
    check("⑤ 拆出 8 条单句段", len(out) == 8 and all(len(x.text) < 30 for x in out))
    check(
        "⑤ stats",
        stats
        == {
            "segments": 1,
            "expanded": 1,
            "cut": 0,
            "sentences": 8,
            "aligned": 0,
        },
        str(stats),
    )
    check(
        "⑤ 时间单调首尾对齐",
        all(out[i].start >= out[i - 1].end for i in range(1, len(out)))
        and out[0].start == 0.0
        and out[-1].end == 60.0,
    )


def check_merge_short() -> None:
    """碎句合并:两三字的短句不单独成字幕,并入相邻句(字幕读不完就消失)。"""
    check(
        "碎句 日文短句并回整条",
        handoff.merge_short_sents(handoff.split_sents("マジ?それってお誘い?"))
        == ["マジ?それってお誘い?"],
    )
    check(
        "碎句 四字整句不被并",
        handoff.merge_short_sents(["今日は。", "明日は。"]) == ["今日は。", "明日は。"],
    )
    # 3 字感叹句与同一条原文的后半句并成一条(同一行内合并,不跨条)
    check(
        "碎句 三字感叹句并入同句后半",
        handoff.merge_short_sents(["拓也!", "もう止めてくれよ。"])
        == ["拓也!もう止めてくれよ。"],
    )
    # 用户实测样本:一条 11 字日文,旧版拆成「真的吗?」「那是邀请?」两条
    real = segment.Segment(0.0, 2.0, "マジ?それってお誘い?", tr="真的吗?那是邀请?")
    out, stats = split_mod.split_translated([real])
    check(
        "碎句 真的吗?那是邀请? 不拆", out == [real], str([(x.text, x.tr) for x in out])
    )
    check("碎句 不拆时不计入 expanded", stats["expanded"] == 0, str(stats))


def check_invariants() -> None:
    """不变量:拼接还原、起止各自严格递增、末句对齐、总跨度不变。"""
    s = segment.Segment(
        10.0, 14.0, "「行くぞ」と言った。次だ。", tr="说「走吧」。然后走了。"
    )
    out, _ = split_mod.split_translated([s])
    check(
        "不变量 text 拼接还原",
        "".join(x.text for x in out) == s.text,
        repr("".join(x.text for x in out)),
    )
    check(
        "不变量 tr 拼接还原",
        "".join(x.tr for x in out) == s.tr,
        repr("".join(x.tr for x in out)),
    )
    check(
        "不变量时间严格递增",
        all(
            out[i].start > out[i - 1].start and out[i].end > out[i - 1].end
            for i in range(1, len(out))
        ),
        str([(x.start, x.end) for x in out]),
    )
    check("不变量末句对齐 s.end", out[-1].end == s.end)
    check(
        "不变量总跨度不变",
        out[0].start == s.start
        and abs(sum(x.end - x.start for x in out) - (s.end - s.start)) < 1e-9,
    )


def check_edges() -> None:
    """边界:省略号不对称、tr 为空、span<=0、尾部空白拼接。"""
    # 原文侧 split_sents 不认 …,句数为 1 → 走单句分支,不会拆
    s = segment.Segment(0.0, 4.0, "待って…行こう…", tr="等等…走吧…")
    out, stats = split_mod.split_translated([s])
    check(
        "省略号在原文侧不切句",
        out == [s] and stats["expanded"] == 0 and stats["cut"] == 0,
        str(stats),
    )
    # 原文多句、译文用 … 多切一句 → 原子富余,走 DP 对齐
    s2 = segment.Segment(
        0.0, 4.0, "待って…行こう。次は君の番だ。", tr="我们等等…还是走吧…然后再说…"
    )
    out2, stats2 = split_mod.split_translated([s2])
    check(
        "省略号译文偏多走 DP 对齐",
        len(out2) == 2 and stats2["aligned"] == 1 and stats2["cut"] == 0,
        str(stats2),
    )
    empty = segment.Segment(
        0.0, 4.0, "今日はいい天気ですね。明日は雨だそうです。", tr=""
    )
    out2, stats2 = split_mod.split_translated([empty])
    check(
        "tr 为空也拆成两句且译文仍空",
        len(out2) == 2
        and all(x.tr == "" for x in out2)
        and stats2["cut"] == 1
        and stats2["expanded"] == 1,
        str([(x.text, x.tr) for x in out2]),
    )
    zero = segment.Segment(
        3.0,
        3.0,
        "今日はいい天気ですね。明日は雨だそうです。",
        tr="今天天气真好。听说明天要下雨。",
    )
    out3, stats3 = split_mod.split_translated([zero])
    check(
        "span<=0 不为负且首尾对齐",
        len(out3) == 2
        and all(x.start == x.end == 3.0 for x in out3)
        and stats3["expanded"] == 1,
        str([(x.start, x.end) for x in out3]),
    )
    check(
        "split_tr 尾部空白不丢",
        "".join(handoff.split_tr("今天。   ")) == "今天。   ",
    )


def check_cli() -> None:
    """CLI:dry-run 不落盘、实跑写回并保留屏 text、备份(R2)、幂等。"""
    tmp = Path(harness.scratch(prefix="jpsub_verify_split_"))
    try:
        work = tmp / "clip"
        wd = workdir.WorkDir.at(work)
        screen_text = "今日はいい天気ですね。明日は雨だそうです。"
        wd.write_screens(
            [
                handoff.Screen(
                    0.0,
                    4.0,
                    [
                        segment.Segment(
                            0.0,
                            4.0,
                            screen_text,
                            tr="今天天气真好。听说明天要下雨。",
                        )
                    ],
                    text=screen_text,
                )
            ]
        )
        seg_file = wd.screens
        before = seg_file.read_bytes()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cli.run(["split", str(work), "--dry-run"])
        check("CLI dry-run 不写盘", seg_file.read_bytes() == before)
        check(
            "CLI 打印三类中文 stats",
            all(
                token in buf.getvalue()
                for token in (
                    "拆句:",
                    "拆开 1 段",
                    "一一对应",
                    "单调对齐",
                    "按比例切",
                    "原样",
                )
            ),
            buf.getvalue(),
        )

        with contextlib.redirect_stdout(io.StringIO()):
            cli.run(["split", str(work)])
        data = json.loads(seg_file.read_text(encoding="utf-8"))
        kids = [s for sc in data["screens"] for s in sc["segments"]]
        check("CLI 实跑写回两段", len(kids) == 2, str(kids))
        check(
            "CLI 保留屏 text 与区间",
            [(sc.get("text"), sc["start"], sc["end"]) for sc in data["screens"]]
            == [(screen_text, 0.0, 4.0)],
            json.dumps(data["screens"], ensure_ascii=False)[:200],
        )
        check(
            "CLI 覆盖前备份(R2)",
            len(list((work / ".jpsub" / "backup").glob("split*.tar.gz"))) == 1,
        )
        after = seg_file.read_bytes()
        with contextlib.redirect_stdout(io.StringIO()):
            cli.run(["split", str(work)])
        check("CLI 幂等不再写盘", seg_file.read_bytes() == after)
        check(
            "CLI 不改写屏 text",
            [sc.get("text") for sc in json.loads(after)["screens"]] == [screen_text],
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    for fn in (
        check_tr,
        check_equal,
        check_mismatch,
        check_single,
        check_idempotent,
        check_vision_shape,
        check_invariants,
        check_edges,
        check_merge_short,
        check_cli,
    ):
        fn()
    print(f"\n通过 {passed} 项,失败 {failed} 项")
    if failures:
        print("  失败:" + "、".join(failures))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
