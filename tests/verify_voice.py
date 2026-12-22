"""语音对齐验收：RMS 解析、语段/BGM、mora/分句、DP 对齐、不变量与工作流集成。

用法：`.venv/bin/python tests/verify_voice.py`
不调模型、不联网；音频夹具用 `tests/fixtures/media/` 的既有多媒体。
"""

from __future__ import annotations

import contextlib
import io
import re
import shutil
import sys
from itertools import pairwise
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness

from jpsub import handoff, pipeline, segment, voice, workdir

PASSED = 0
FAILED = 0
FAILURES: list[str] = []

AUDIO_FIXTURE = ROOT / "tests" / "fixtures" / "media" / "withaudio.mp4"
SILENT_FIXTURE = ROOT / "tests" / "fixtures" / "media" / "plain.mp4"


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASSED, FAILED
    if cond:
        PASSED += 1
        print(f"[ok  ] {name}")
    else:
        FAILED += 1
        FAILURES.append(name)
        print(f"[FAIL] {name}{': ' + detail if detail else ''}")


def close(a: float, b: float, tol: float = 1e-6) -> bool:
    return abs(a - b) <= tol


def pairs_close(
    got: list[tuple[float, float]],
    want: list[tuple[float, float]],
    tol: float = 1e-6,
) -> bool:
    return len(got) == len(want) and all(
        close(a, c, tol) and close(b, d, tol) for (a, b), (c, d) in zip(got, want)
    )


def grid(
    total: float = 4.0,
    dt: float = 0.05,
    active: tuple[tuple[float, float], ...] = (),
    *,
    on: float = -20.0,
    bg: float = -90.0,
) -> list[tuple[float, float]]:
    n = round(total / dt)
    return [
        (round(i * dt, 6), on if any(a <= i * dt < b for a, b in active) else bg)
        for i in range(n)
    ]


def bgm_mix_frames() -> list[tuple[float, float]]:
    """数字静音素材(静音占比高)里带一段 8 秒 BGM(覆盖 27% < 30% 判据)与一段语音。"""
    return [
        (
            round(i * 0.5, 6),
            -50.0 if i * 0.5 < 8 else (-20.0 if 10.0 <= i * 0.5 < 11.0 else -90.0),
        )
        for i in range(60)
    ]


def check_rms_fixture() -> None:
    frames = voice.rms_frames(AUDIO_FIXTURE)
    check("rms_frames 解析到帧", len(frames) > 10, str(len(frames)))
    check(
        "rms_frames 时间单调递增",
        all(a[0] < b[0] for a, b in pairwise(frames)),
    )
    check(
        "rms_frames 音量在 [-90,0]",
        all(-90.0 <= db <= 0.0 for _, db in frames),
        str((min(db for _, db in frames), max(db for _, db in frames))),
    )
    raised = ""
    try:
        voice.rms_frames(SILENT_FIXTURE)
    except SystemExit as e:
        raised = str(e)
    check("rms_frames 无音轨报错", "音轨" in raised, raised)


def check_utterances_bgm() -> None:
    utts = voice.utterances(grid(4.0, 0.05, ((0.0, 1.0), (1.3, 3.3))))
    check(
        "utterances 静音>=0.10s 切成两段",
        pairs_close(utts, [(0.0, 1.0), (1.3, 3.3)], 1e-6),
        str(utts),
    )
    short = voice.utterances(grid(2.0, 0.05, ((0.0, 1.0), (1.05, 2.0))))
    check(
        "utterances 静音<0.10s 合并",
        pairs_close(short, [(0.0, 2.0)], 1e-6),
        str(short),
    )
    edge = voice.utterances(
        [(0.0, -20.0), (0.05, -85.0), (0.10, -90.0), (0.20, -20.0), (0.25, -20.0)]
    )
    check(
        "utterances 静音阈值含等号",
        pairs_close(edge, [(0.0, 0.05), (0.20, 0.30)], 1e-6),
        str(edge),
    )
    bgm_frames = bgm_mix_frames()
    bgm = voice.bgm_spans(bgm_frames)
    check("bgm_spans 连续>=8s 识别", pairs_close(bgm, [(0.0, 8.0)], 1e-6), str(bgm))
    check(
        "bgm_spans 短于8s 不认",
        voice.bgm_spans([(0.0, -50.0), (1.0, -50.0), (2.0, -50.0)]) == [],
    )
    dt_frames = [(0.0, -50.0), (0.1, -50.0), (0.2, -50.0)]
    dt_bgm = voice.bgm_spans(dt_frames, min_len=0.3)
    check(
        "bgm_spans 末帧按实际帧间隔",
        pairs_close(dt_bgm, [(0.0, 0.3)], 1e-6),
        str(dt_bgm),
    )


def check_mora_clauses() -> None:
    check(
        "mora 假名/小假名/长音/汉字/拉丁",
        (voice.mora("あ"), voice.mora("ゃ"), voice.mora("ー"), voice.mora("漢"))
        == (1.0, 0.0, 1.0, 1.8),
    )
    check("mora 拉丁数字权重", close(voice.mora("A1"), 2.0))
    check("mora 标点不计", close(voice.mora("、。"), 0.0))
    check(
        "mora 复合词",
        close(voice.mora("きょう"), 2.0),
        str(voice.mora("きょう")),
    )
    check(
        "clauses 按停顿标点切分",
        voice.clauses("おはよう、こんにちは。") == ["おはよう", "こんにちは。"],
    )
    check("clauses 开头纯标点丢弃", voice.clauses("、あい。") == ["あい。"])
    check("clauses 纯标点并回前句", voice.clauses("あ、。") == ["あ。"])
    check("clauses 无文本原样", voice.clauses("") == [""])


def check_solve() -> None:
    spans, ratios = voice.solve([1.0, 2.0], [(0.0, 1.0), (1.0, 3.0)], 1.0, set())
    check(
        "solve 1:1 精确对齐",
        pairs_close([s for s in spans if s], [(0.0, 1.0), (1.0, 3.0)]),
        str(spans),
    )
    check("solve 比例含两条", len(ratios) == 2 and all(close(r, 1.0) for r in ratios))

    spans12, ratios12 = voice.solve([1.0], [(0.0, 0.5), (0.5, 1.0)], 1.0, set())
    check(
        "solve 1:2 合并两个语段",
        pairs_close([s for s in spans12 if s], [(0.0, 1.0)]),
        str(spans12),
    )
    check("solve 1:2 比例", len(ratios12) == 1 and close(ratios12[0], 1.0))

    spans21, ratios21 = voice.solve([1.0, 3.0], [(0.0, 4.0)], 1.0, set())
    check(
        "solve 2:1 按权重切分语段",
        pairs_close([s for s in spans21 if s], [(0.0, 1.0), (1.0, 4.0)]),
        str(spans21),
    )
    check(
        "solve 2:1 比例",
        len(ratios21) == 2 and all(close(r, 1.0) for r in ratios21),
    )

    spans_u, ratios_u = voice.solve([1.0, 1.0], [(0.0, 10.0), (10.0, 11.0)], 1.0, {0})
    check(
        "solve 不确定句固定代价仍吸收",
        pairs_close([s for s in spans_u if s], [(0.0, 10.0), (10.0, 11.0)]),
        str(spans_u),
    )
    check(
        "solve 不确定句不进比例自估",
        len(ratios_u) == 1 and close(ratios_u[0], 1.0),
        str(ratios_u),
    )
    spans_none, ratios_none = voice.solve([1.0], [], 1.0, set())
    check("solve 无语段返回 None", spans_none == [None] and ratios_none == [])

    # 1:k:长分句的语音被句中短停顿切成三段,整句仍要跨三段配上(实测该条 4.8s 的
    # 句子只剩 0.48s 的句中语气停顿可用,是因为 DP 宁丢不配)
    long_ut = [(35.48, 36.664), (36.966, 37.315), (38.243, 40.705), (41.146, 41.866)]
    spans_k, _ = voice.solve([38.0, 9.6], long_ut, 0.1274, set())
    check(
        "solve 1:k 长句跨三段语段",
        pairs_close(spans_k, [(35.48, 40.705), (41.146, 41.866)], 1e-6),
        str(spans_k),
    )
    check(
        "solve 长分句不被丢弃(丢弃代价 > 匹配封顶)",
        spans_k[0] is not None and voice._ALIGN_DROP > voice._ALIGN_CAP,
    )
    # 真人录音里的弱音被压成碎音:4 个碎音共 0.14 秒、跨度 1.55 秒,而后面才是
    # 36.8 mora 长句真正的 4.94 秒语音;只按跨度算会把长句错配到碎音上
    tiny_ut = [
        (273.9258, 273.9722),
        (274.4366, 274.4599),
        (274.9243, 274.9475),
        (275.4351, 276.48),
        (276.9444, 276.9676),
        (277.432, 277.4552),
        (278.4305, 283.3763),
    ]
    spans_f, _ = voice.solve([10.4, 36.8], tiny_ut, 0.1277, set())
    check(
        "solve 长句不配到碎音(真实语音下限)",
        pairs_close(spans_f, [(273.9258, 276.48), (276.9444, 283.3763)], 1e-3),
        str(spans_f),
    )
    # 2:1 把一段语音劈成两半时每半也要够预期时长的下限,两句长台词不能压进同一短语段
    spans_g, _ = voice.solve([26.2, 15.4], [(10.0, 10.2)], 0.1277, set())
    check(
        "solve 2:1 每半真实语音不足时不硬劈",
        spans_g[0] is None and pairs_close([s for s in spans_g if s], [(10.0, 10.2)]),
        str(spans_g),
    )
    spans_gu, _ = voice.solve([26.2, 15.4], [(10.0, 10.2)], 0.1277, {0})
    check(
        "solve 2:1 不确定分句仍按权重切分",
        pairs_close(spans_gu, [(10.0, 10.125962), (10.125962, 10.2)], 1e-4),
        str(spans_gu),
    )
    # 收尾不白丢语段:最后一句配到前一段更"准"(1:1 代价更低)时也要把后面
    # 没人认领的真实语音吃进来,否则整屏分句被挤得错位一位
    spans_t, _ = voice.solve(
        [16.4], [(181.719, 183.113), (183.948, 185.04)], 0.1277, set()
    )
    check(
        "solve 收尾不白丢真实语段",
        pairs_close(spans_t, [(181.719, 185.04)], 1e-6),
        str(spans_t),
    )
    # 但尾部的底噪碎音(23 毫秒)不到一个 mora,不逼最后一句吞进去
    spans_b, _ = voice.solve(
        [6.6], [(271.325, 271.952), (272.927, 272.951)], 0.1277, set()
    )
    check(
        "solve 尾部碎音不吞进最后一句",
        pairs_close(spans_b, [(271.325, 271.952)], 1e-6),
        str(spans_b),
    )
    # 跨段代价也按跨掉的停顿计:宁可让前一句只配自己那段,也不吞掉中间 1.5 秒静音
    spans_p, _ = voice.solve(
        [33.2, 12.0],
        [
            (206.959, 211.487),
            (212.973, 213.484),
            (213.972, 213.995),
            (214.343, 214.994),
            (215.713, 216.178),
        ],
        0.1277,
        set(),
    )
    check(
        "solve 不吞长停顿(跨段按停顿计时)",
        pairs_close(spans_p, [(206.959, 211.487), (212.973, 216.178)], 1e-6),
        str(spans_p),
    )


def check_align_screens() -> None:
    frames = grid(4.0, 0.05, ((0.0, 1.0), (1.3, 3.3)))
    screen = handoff.Screen(
        0.0,
        4.0,
        [segment.Segment(0.0, 2.0, "あ"), segment.Segment(2.0, 4.0, "ああ")],
    )
    result, stats = voice.align_screens([screen], frames)
    check(
        "align_screens 窗内两子项贴合语段",
        pairs_close(
            [result.get((0, 0)), result.get((0, 1))],
            [(0.0, 1.15), (1.15, 3.5)],
            1e-6,
        )
        if (0, 0) in result and (0, 1) in result
        else False,
        str(result),
    )
    check(
        "align_screens 统计与 c",
        stats["aligned"] == 2 and stats["same"] == 0 and close(stats["c"], 1.0, 1e-6),
        str(stats),
    )
    check(
        "align_screens 只读不改入参",
        [(s.start, s.end) for s in screen.segments] == [(0.0, 2.0), (2.0, 4.0)],
    )

    clip_frame = grid(3.0, 0.05, ((0.0, 3.0),))
    clip = handoff.Screen(0.0, 2.0, [segment.Segment(0.0, 1.0, "あ")])
    res_clip, _ = voice.align_screens([clip], clip_frame)
    check(
        "align_screens 不越屏窗(裁剪语段)",
        (0, 0) in res_clip and pairs_close([res_clip[(0, 0)]], [(0.0, 2.0)], 1e-6),
        str(res_clip),
    )
    away = handoff.Screen(2.0, 3.0, [segment.Segment(2.0, 3.0, "あ")])
    res_away, stats_away = voice.align_screens([away], clip_frame)
    check(
        "align_screens 窗内无语音保持原时间",
        res_away == {} and stats_away["same"] == 1,
        str((res_away, stats_away)),
    )

    # 30s 数字静音素材里 8s BGM(覆盖 27% < 30% 判据)+ 10~11s 语音
    bgm_frames = bgm_mix_frames()
    bgm_screen = handoff.Screen(
        0.0,
        12.0,
        [
            segment.Segment(0.0, 5.0, "あ"),
            segment.Segment(5.0, 10.0, "あ"),
            segment.Segment(10.0, 12.0, "ああ"),
        ],
    )
    res_bgm, stats_bgm = voice.align_screens([bgm_screen], bgm_frames)
    check(
        "align_screens BGM 内子项保持原时间",
        set(res_bgm) == {(0, 2)}
        and pairs_close([res_bgm[(0, 2)]], [(10.0, 11.2)], 1e-6),
        str(res_bgm),
    )
    check(
        "align_screens BGM 统计",
        stats_bgm["kept_bgm"] == 2
        and stats_bgm["same"] == 0
        and stats_bgm["aligned"] == 1
        and stats_bgm["bgm_utterances"] == 1,
        str(stats_bgm),
    )


def check_align_pad() -> None:
    """对齐结果前后各留 _ALIGN_PAD 秒:夹在屏窗内,相邻两项不重叠,重复对齐不累积。"""
    frames = grid(3.0, 0.05, ((1.0, 2.0),))
    sc = handoff.Screen(0.0, 3.0, [segment.Segment(0.0, 3.0, "あ")])
    result, _stats = voice.align_screens([sc], frames)
    check(
        "对齐结果前后各扩 _ALIGN_PAD",
        close(voice._ALIGN_PAD, 0.2) and pairs_close([result[(0, 0)]], [(0.8, 2.2)]),
        str(result),
    )
    again, _ = voice.align_screens([sc], frames)
    check("重复对齐不累积余量", pairs_close([again[(0, 0)]], [(0.8, 2.2)]), str(again))

    edge = grid(2.0, 0.05, ((0.0, 1.0),))
    sc_edge = handoff.Screen(0.0, 2.0, [segment.Segment(0.0, 2.0, "あ")])
    res_edge, _ = voice.align_screens([sc_edge], edge)
    check(
        "余量夹在屏窗内(不越屏窗起点)",
        pairs_close([res_edge[(0, 0)]], [(0.0, 1.2)]),
        str(res_edge),
    )

    two = grid(4.0, 0.05, ((1.0, 2.0), (2.3, 3.3)))
    sc_two = handoff.Screen(
        0.0,
        4.0,
        [segment.Segment(0.0, 2.0, "あ"), segment.Segment(2.0, 4.0, "あ")],
    )
    res_two, _ = voice.align_screens([sc_two], two)
    check(
        "相邻两项余量重叠时各让一半(中点)",
        pairs_close(
            [res_two.get((0, 0)), res_two.get((0, 1))], [(0.8, 2.15), (2.15, 3.5)]
        )
        if (0, 0) in res_two and (0, 1) in res_two
        else False,
        str(res_two),
    )
    check("余量后仍无违规", voice.violations([sc_two], res_two) == [], str(res_two))

    # 后句语音紧贴前句(同一语段按 2:1 切分):前句的余量不许盖住后句语音开头
    touch = grid(2.0, 0.05, ((0.5, 1.5),))
    sc_touch = handoff.Screen(
        0.0,
        2.0,
        [segment.Segment(0.0, 1.0, "あ"), segment.Segment(1.0, 2.0, "あ")],
    )
    res_touch, _ = voice.align_screens([sc_touch], touch)
    check(
        "后句语音紧贴时前句余量不越过语音边界",
        pairs_close(
            [res_touch.get((0, 0)), res_touch.get((0, 1))], [(0.3, 1.0), (1.0, 1.7)]
        )
        if (0, 0) in res_touch and (0, 1) in res_touch
        else False,
        str(res_touch),
    )


def check_violations() -> None:
    screen = handoff.Screen(
        0.0,
        2.0,
        [segment.Segment(0.0, 1.0, "あ"), segment.Segment(1.0, 2.0, "い")],
    )
    check("violations 合法时间为空", voice.violations([screen], {}) == [])
    bad = voice.violations([screen], {(0, 0): (-0.2, 0.5), (0, 1): (0.4, 0.43)})
    # 只钉「三条各自成立且报出了越界的数值」,不钉中文文案
    nums = [float(x) for x in re.findall(r"-?\d+\.\d+", " ".join(bad))]
    check(
        "violations 越窗/过短/重叠三条",
        len(bad) == 3
        and len(set(bad)) == 3
        and any(abs(n + 0.2) < 1e-3 for n in nums)  # 越窗的起点 -0.2
        and any(abs(n - 0.03) < 1e-3 for n in nums)  # 过短的时长 0.03
        and any(abs(n - 0.4) < 1e-3 for n in nums),  # 早于前项终点的起点 0.4
        str(bad),
    )


def check_align_video() -> None:
    screens = [
        handoff.Screen(
            0.0,
            1.1,
            [
                segment.Segment(0.0, 0.5, "あ", tr="旧A"),
                segment.Segment(0.5, 1.0, "ああ"),
            ],
        )
    ]
    before = [(s.start, s.end) for s in handoff.flatten(screens)]
    check(
        "align_to_video 无视频跳过",
        voice.align_screens_to_video(screens, None, quiet=True) is None
        and [(s.start, s.end) for s in handoff.flatten(screens)] == before,
    )
    check(
        "align_to_video 无音轨跳过",
        voice.align_screens_to_video(screens, SILENT_FIXTURE, quiet=True) is None
        and [(s.start, s.end) for s in handoff.flatten(screens)] == before,
    )
    stats = voice.align_screens_to_video(screens, AUDIO_FIXTURE, quiet=True)
    flat = handoff.flatten(screens)
    check(
        "align_to_video 真音频写回",
        stats is not None
        and stats["applied"] is True
        and stats["violations"] == []
        and close(flat[0].start, 0.0, 1e-3)
        and close(flat[0].end, 0.341, 1.1e-3)
        and close(flat[1].start, 0.341, 1.1e-3)
        and close(flat[1].end, 1.1, 1.1e-3),
        str((stats, [(s.start, s.end) for s in flat])),
    )

    bad_frames = bgm_mix_frames()
    bad_screens = [
        handoff.Screen(
            0.0,
            12.0,
            [segment.Segment(0.0, 11.5, "あ"), segment.Segment(10.0, 11.5, "ああ")],
        )
    ]
    old_pairs = [(s.start, s.end) for s in handoff.flatten(bad_screens)]
    orig_rms = voice.rms_frames
    voice.rms_frames = lambda _p: bad_frames
    try:
        bad_stats = voice.align_screens_to_video(bad_screens, AUDIO_FIXTURE, quiet=True)
    finally:
        voice.rms_frames = orig_rms
    check(
        "align_to_video 屏内不可行则保持原时间不写回",
        bad_stats is not None
        and bad_stats["applied"] is False
        and bad_stats["dropped_screens"] == 1
        and bad_stats["violations"] == []
        and [(s.start, s.end) for s in handoff.flatten(bad_screens)] == old_pairs,
        str((bad_stats, [(s.start, s.end) for s in handoff.flatten(bad_screens)])),
    )

    # 30s 素材:BGM 0~8s(覆盖 27%)、其余数字静音 → 语段全在 BGM 内
    bgm_only_frames = [
        (round(i * 0.5, 6), -50.0 if i * 0.5 < 8 else -90.0) for i in range(60)
    ]
    bgm_only_screen = [handoff.Screen(0.0, 10.0, [segment.Segment(0.0, 10.0, "あ")])]
    orig_rms = voice.rms_frames
    voice.rms_frames = lambda _p: bgm_only_frames
    try:
        bgm_stats = voice.align_screens_to_video(
            bgm_only_screen, AUDIO_FIXTURE, quiet=True
        )
    finally:
        voice.rms_frames = orig_rms
    bgm_pairs = [(s.start, s.end) for s in handoff.flatten(bgm_only_screen)]
    check(
        "align_to_video 全程BGM返回未写回统计",
        bgm_stats is not None
        and bgm_stats["applied"] is False
        and bgm_stats["bgm_utterances"] == bgm_stats["utterances"] == 1
        and bgm_pairs == [(0.0, 10.0)],
        str((bgm_stats, bgm_pairs)),
    )


def _copy_audio_work(root: Path, name: str) -> tuple[Path, Path]:
    work = root / name
    (work / ".jpsub").mkdir(parents=True)
    video = work / f"{name}.mp4"
    shutil.copyfile(AUDIO_FIXTURE, video)
    return work, video


def check_save_work_aligns() -> None:
    tmp = Path(harness.scratch(prefix="verify_voice_save_"))
    try:
        work, video = _copy_audio_work(tmp, "align_sm1")
        seg_file = work / ".jpsub" / "screens.json"
        handoff.write_screens(
            [
                handoff.Screen(
                    0.0,
                    1.1,
                    [
                        segment.Segment(0.0, 0.5, "あ", tr="旧A"),
                        segment.Segment(0.5, 1.0, "ああ", tr="旧B"),
                    ],
                )
            ],
            seg_file,
        )
        new_screens = [
            handoff.Screen(
                0.0,
                1.1,
                [segment.Segment(0.0, 0.5, "あ"), segment.Segment(0.5, 1.0, "ああ")],
            )
        ]
        pipeline.save_work(
            pipeline.ExtractRequest(video=video, work=work, quiet=True),
            handoff.flatten(new_screens),
            work,
            fresh=True,
            screens=new_screens,
        )
        flat = handoff.flatten(handoff.read_screens(seg_file))
        check(
            "save_work 新识别自动语音对齐",
            len(flat) == 2
            and close(flat[0].start, 0.0, 1e-3)
            and close(flat[0].end, 0.341, 1.1e-3)
            and close(flat[1].end, 1.1, 1.1e-3),
            str([(s.start, s.end) for s in flat]),
        )
        check(
            "save_work 对齐后仍按对齐前键保留旧译文",
            [s.tr for s in flat] == ["旧A", "旧B"],
            str([s.tr for s in flat]),
        )
        check(
            "save_work 对齐写回前备份",
            bool(workdir.WorkDir.at(work).backup_names("screens.json")),
        )

        work2, video2 = _copy_audio_work(tmp, "align_sm2")
        seg_file2 = work2 / ".jpsub" / "screens.json"
        handoff.write_screens(
            [
                handoff.Screen(
                    0.0,
                    1.1,
                    [
                        segment.Segment(0.0, 0.5, "あ", tr="旧C"),
                        segment.Segment(0.5, 1.0, "ああ", tr="旧D"),
                    ],
                )
            ],
            seg_file2,
        )
        segs2 = [segment.Segment(0.0, 0.5, "あ"), segment.Segment(0.5, 1.0, "ああ")]
        pipeline.save_work(
            pipeline.ExtractRequest(video=video2, work=work2, quiet=True),
            segs2,
            work2,
            fresh=False,
        )
        flat2 = handoff.flatten(handoff.read_screens(seg_file2))
        check(
            "save_work 沿用识别(fresh=False)不对齐",
            [(s.start, s.end) for s in flat2] == [(0.0, 0.5), (0.5, 1.0)],
            str([(s.start, s.end) for s in flat2]),
        )
        check(
            "save_work fresh=False 仍保留旧译文",
            [s.tr for s in flat2] == ["旧C", "旧D"],
            str([s.tr for s in flat2]),
        )
        work3, video3 = _copy_audio_work(tmp, "align_sm3")
        seg_file3 = work3 / ".jpsub" / "screens.json"
        handoff.write_screens(
            [
                handoff.Screen(
                    0.0,
                    1.0,
                    [segment.Segment(0.0, 1.0, "あ", tr="旧E")],
                ),
                handoff.Screen(
                    1.0,
                    2.0,
                    [segment.Segment(1.0, 2.0, "ああ", tr="旧F")],
                ),
            ],
            seg_file3,
        )
        segs3 = [segment.Segment(0.0, 1.0, "あ"), segment.Segment(1.0, 2.0, "ああ")]
        orig_rms = voice.rms_frames
        voice.rms_frames = lambda _p: grid(2.0, 0.05, ((0.0, 0.8), (1.2, 2.0)))
        try:
            pipeline.save_work(
                pipeline.ExtractRequest(video=video3, work=work3, quiet=True),
                segs3,
                work3,
                fresh=True,
            )
        finally:
            voice.rms_frames = orig_rms
        flat3 = handoff.flatten(handoff.read_screens(seg_file3))
        check(
            "save_work OCR 建屏路径(fresh)也按音频对齐",
            len(flat3) == 2
            and close(flat3[0].start, 0.0, 1e-3)
            and close(flat3[0].end, 1.0, 1.1e-3)
            and close(flat3[1].start, 1.0, 1.1e-3)
            and close(flat3[1].end, 2.0, 1.1e-3),
            str([(s.start, s.end) for s in flat3]),
        )
        check(
            "save_work OCR 建屏对齐后保留旧译文",
            [s.tr for s in flat3] == ["旧E", "旧F"],
            str([s.tr for s in flat3]),
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_save_work_old_key_fallback() -> None:
    """对齐后键命中但原文不同时,仍回退对齐前键取旧译文。"""
    tmp = Path(harness.scratch(prefix="verify_voice_oldkey_"))
    try:
        work, video = _copy_audio_work(tmp, "align_oldkey")
        seg_file = work / ".jpsub" / "screens.json"
        handoff.write_screens(
            [
                handoff.Screen(
                    0.0,
                    2.0,
                    [
                        segment.Segment(0.0, 0.8, "其他", tr="错译"),
                        segment.Segment(0.0, 1.0, "あ", tr="旧译"),
                    ],
                )
            ],
            seg_file,
        )
        segs = [segment.Segment(0.0, 1.0, "あ")]
        orig_rms = voice.rms_frames
        voice.rms_frames = lambda _p: grid(2.0, 0.05, ((0.0, 0.8),))
        try:
            pipeline.save_work(
                pipeline.ExtractRequest(video=video, work=work, quiet=True),
                segs,
                work,
                fresh=True,
            )
        finally:
            voice.rms_frames = orig_rms
        flat = handoff.flatten(handoff.read_screens(seg_file))
        check(
            "save_work 对齐后键原文不同仍回退对齐前键",
            len(flat) == 1
            and flat[0].text == "あ"
            and close(flat[0].start, 0.0, 1e-3)
            and close(flat[0].end, 1.0, 1e-3)
            and flat[0].tr == "旧译",
            str([(s.start, s.end, s.text, s.tr) for s in flat]),
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _fake_ai(todo, cfg, **kw):
    d = {k: "译文" for k, _ in todo}
    if kw.get("on_batch"):
        kw["on_batch"](d)
    return d


def check_translate_paths() -> None:
    tmp = Path(harness.scratch(prefix="verify_voice_tr_"))
    orig = pipeline.ai.translate_texts_parallel
    cfg = {"api_base": "http://127.0.0.1:1", "api_key": "k", "model": "m"}
    try:
        # 关长文:屏子项塌回整条后仍按音频对齐
        work, _video = _copy_audio_work(tmp, "tr_sm1")
        src = "おはよう。こんにちは。"
        handoff.write_screens(
            [
                handoff.Screen(
                    0.0,
                    1.1,
                    [
                        segment.Segment(0.0, 0.55, "おはよう。", tr="旧1"),
                        segment.Segment(0.55, 1.1, "こんにちは。", tr="旧2"),
                    ],
                    text=src,
                )
            ],
            work / ".jpsub" / "screens.json",
        )
        calls: list[list[str]] = []

        def fake_capture(todo, cfg, **kw):
            calls.append([k for k, _ in todo])
            return _fake_ai(todo, cfg, **kw)

        pipeline.ai.translate_texts_parallel = fake_capture
        pipeline.translate(
            pipeline.TranslateRequest(
                work=work, long=False, force=True, quiet=True, cfg=cfg
            )
        )
        flat = handoff.flatten(handoff.read_screens(work / ".jpsub" / "screens.json"))
        check("translate 关长文按整屏原文送翻", calls == [[src]], str(calls))
        check(
            "translate 关长文塌回整条后对齐",
            len(flat) == 1
            and flat[0].text == src
            and close(flat[0].start, 0.0, 1e-3)
            and close(flat[0].end, 1.1, 1.1e-3)
            and flat[0].tr == "译文",
            str([(s.start, s.end, s.text, s.tr) for s in flat]),
        )

        # 长文:展开单句段后按音频对齐,屏 text 与屏区间保留
        work2, _video2 = _copy_audio_work(tmp, "tr_sm2")
        handoff.write_screens(
            [
                handoff.Screen(
                    0.0,
                    1.1,
                    [segment.Segment(0.0, 1.1, src)],
                    text=src,
                )
            ],
            work2 / ".jpsub" / "screens.json",
        )
        pipeline.ai.translate_texts_parallel = _fake_ai
        pipeline.translate(
            pipeline.TranslateRequest(
                work=work2, long=True, force=True, quiet=True, cfg=cfg
            )
        )
        screens2 = handoff.read_screens(work2 / ".jpsub" / "screens.json")
        flat2 = handoff.flatten(screens2)
        check(
            "translate 长文展开成两句并保留屏 text/区间",
            len(screens2) == 1
            and screens2[0].text == src
            and (screens2[0].start, screens2[0].end) == (0.0, 1.1)
            and [s.text for s in flat2] == ["おはよう。", "こんにちは。"]
            and [s.tr for s in flat2] == ["译文", "译文"],
            str(
                [
                    (sc.start, sc.end, sc.text, [(s.text, s.tr) for s in sc.segments])
                    for sc in screens2
                ]
            ),
        )
        check(
            "translate 长文展开后按音频对齐",
            len(flat2) == 2
            and close(flat2[0].start, 0.0, 1e-3)
            and close(flat2[0].end, 0.454, 1.1e-3)
            and close(flat2[1].start, 0.454, 1.1e-3)
            and close(flat2[1].end, 1.1, 1.1e-3),
            str([(s.start, s.end) for s in flat2]),
        )
        check(
            "translate 展开写回前备份",
            bool(workdir.WorkDir.at(work2).backup_names("screens.json")),
        )
        # 普通翻译路径(非长文、不塌回):_persist 写回前也对齐
        work3, _video3 = _copy_audio_work(tmp, "tr_sm3")
        handoff.write_screens(
            [
                handoff.Screen(
                    0.0,
                    1.1,
                    [
                        segment.Segment(0.0, 0.55, "おはよう。"),
                        segment.Segment(0.55, 1.1, "こんにちは。"),
                    ],
                    text=src,
                )
            ],
            work3 / ".jpsub" / "screens.json",
        )
        pipeline.ai.translate_texts_parallel = _fake_ai
        pipeline.translate(
            pipeline.TranslateRequest(work=work3, force=True, quiet=True, cfg=cfg)
        )
        flat3 = handoff.flatten(handoff.read_screens(work3 / ".jpsub" / "screens.json"))
        check(
            "translate 普通路径 _persist 写回前对齐",
            len(flat3) == 2
            and close(flat3[0].start, 0.0, 1e-3)
            and close(flat3[0].end, 0.454, 1.1e-3)
            and close(flat3[1].start, 0.454, 1.1e-3)
            and close(flat3[1].end, 1.1, 1.1e-3)
            and [s.tr for s in flat3] == ["译文", "译文"],
            str([(s.start, s.end, s.tr) for s in flat3]),
        )
    finally:
        pipeline.ai.translate_texts_parallel = orig
        shutil.rmtree(tmp, ignore_errors=True)


def check_finish_video() -> None:
    tmp = Path(harness.scratch(prefix="verify_voice_fin_"))
    work = tmp / "fin_sm1"
    (work / ".jpsub").mkdir(parents=True)
    orig = pipeline.translate
    seen: list[Path | None] = []
    try:

        def fake(req):
            seen.append(req.video)
            return work

        tr_req = pipeline.TranslateRequest(work=work, force=True, quiet=True)
        pipeline.translate = fake
        pipeline.finish(
            pipeline.RunRequest(
                extract=pipeline.ExtractRequest(video=AUDIO_FIXTURE, work=work),
                translate=tr_req,
                batch=True,
                open_editor=False,
            ),
            work,
        )
        # 用户已显式指定 video 时不得被抽取视频覆盖
        pipeline.finish(
            pipeline.RunRequest(
                extract=pipeline.ExtractRequest(video=AUDIO_FIXTURE, work=work),
                translate=pipeline.TranslateRequest(
                    video=SILENT_FIXTURE, work=work, force=True, quiet=True
                ),
                batch=True,
                open_editor=False,
            ),
            work,
        )
    finally:
        pipeline.translate = orig
        shutil.rmtree(tmp, ignore_errors=True)
    check(
        "finish 把抽取视频补进未指定 video 的翻译请求(对齐需要音频)",
        seen == [AUDIO_FIXTURE, SILENT_FIXTURE] and tr_req.video is None,
        str(seen),
    )


def check_align_cli() -> None:
    """align 子命令:dry-run 不落盘、实跑备份写回、条目名解析、无视频报错。"""
    from jpsub import cli

    tmp = Path(harness.scratch())
    work = tmp / "火星条目"
    work.mkdir()
    shutil.copyfile(AUDIO_FIXTURE, work / AUDIO_FIXTURE.name)
    wd = workdir.WorkDir.at(work)
    wd.write_screens(
        [
            handoff.Screen(
                0.0,
                1.1,
                [
                    segment.Segment(0.0, 0.5, "あ", tr="旧A"),
                    segment.Segment(0.5, 1.0, "ああ"),
                ],
            )
        ]
    )
    file = wd.screens
    before = file.read_bytes()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        cli.run(["align", str(work), "--dry-run"])
    check("CLI align dry-run 不写盘", file.read_bytes() == before)
    check("CLI align 打印对齐统计", "排上" in buf.getvalue(), buf.getvalue())
    check(
        "CLI align dry-run 不备份",
        not list((work / ".jpsub" / "backup").glob("align*.tar.gz")),
    )
    with contextlib.redirect_stdout(io.StringIO()):
        cli.run(["align", str(work)])
    flat = handoff.flatten(wd.read_screens())
    check(
        "CLI align 实跑写回时间",
        abs(flat[0].end - 0.341) < 1.1e-3 and abs(flat[1].end - 1.1) < 1.1e-3,
        str(flat),
    )
    check(
        "CLI align 覆盖前备份(R2)",
        len(list((work / ".jpsub" / "backup").glob("align*.tar.gz"))) == 1,
    )
    after = file.read_bytes()
    with contextlib.redirect_stdout(io.StringIO()):
        cli.run(["align", str(work)])
    check("CLI align 幂等不再写盘", file.read_bytes() == after)

    orig_root = workdir.WorkDir.output_root
    workdir.WorkDir.output_root = classmethod(lambda cls: workdir.WorkDir.at(tmp))
    named = io.StringIO()
    try:
        with contextlib.redirect_stdout(named):
            cli.run(["align", work.name, "--dry-run"])
    finally:
        workdir.WorkDir.output_root = orig_root
    check("CLI align 支持条目名", "排上" in named.getvalue(), named.getvalue())

    novideo = tmp / "无视频条目"
    workdir.WorkDir.at(novideo).write_screens(
        [handoff.Screen(0.0, 1.0, [segment.Segment(0.0, 1.0, "あ")])]
    )
    raised = ""
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            cli.run(["align", str(novideo), "--dry-run"])
    except SystemExit as exc:
        raised = str(exc)
    check("CLI align 无视频报错", "视频" in raised, raised)


def check_mapping() -> None:
    triggers = harness.triggers("verify_voice.py")
    check(
        "verify_voice 在 precommit 映射中",
        "jpsub/voice.py" in triggers,
        str(triggers),
    )


def check_threshold_fallback() -> None:
    """无数字静音的素材(真人录音/带底噪)用 Otsu 阈值切语段且不判 BGM。"""
    frames = grid(4.0, 0.05, ((0.0, 0.6), (1.2, 2.0)), on=-20.0, bg=-45.0)
    screens = [
        handoff.Screen(
            0.0,
            2.0,
            [segment.Segment(0.0, 1.0, "あ"), segment.Segment(1.0, 2.0, "ああ")],
        )
    ]
    result, stats = voice.align_screens(screens, frames)
    check(
        "无数字静音素材用自适应阈值切语段(不整片判BGM)",
        stats["bgm_utterances"] == 0
        and stats["kept_bgm"] == 0
        and set(result) == {(0, 0), (0, 1)}
        and pairs_close(
            [result[(0, 0)], result[(0, 1)]], [(0.0, 0.8), (1.0, 2.0)], 1e-3
        ),
        str((result, stats)),
    )
    flat_frames = [(i * 0.5, -21.0) for i in range(20)]
    q, use_bgm = voice._quiet_threshold(flat_frames)
    check(
        "音量分布过窄回退 -85dB 且不启用 BGM",
        q == voice._QUIET_DB and use_bgm is False,
        str((q, use_bgm)),
    )


def check_digital_silence_ratio() -> None:
    """零星数字静音帧不算数字静音素材:占比判据,避免整片锁死 -85dB 使对齐不生效。"""
    # 带底噪素材(-25~-30dB 起伏)里夹 1 帧 -90dB(0.05s < _MIN_PAUSE 不成段):占比 0 → 走 Otsu
    frames = [
        (round(i * 0.05, 6), -90.0 if i == 5 else -25.0 - (i % 6)) for i in range(40)
    ]
    check(
        "零星数字静音帧占比为 0(不成段不计)",
        voice._digital_silence_ratio(frames) == 0.0,
        str(voice._digital_silence_ratio(frames)),
    )
    q, use_bgm = voice._quiet_threshold(frames)
    check(
        "零星数字静音帧不判数字静音素材(走自适应阈值、不启用 BGM)",
        use_bgm is False and q != voice._QUIET_DB,
        str((q, use_bgm)),
    )
    # 成段数字静音占比 >= 3% 才算数字静音素材
    frames2 = grid(4.0, 0.05, ((0.0, 1.0), (1.4, 2.4)))  # 静音 1.6s / 4.0s = 40%
    check(
        "成段数字静音占比 >= 3% 判数字静音素材",
        voice._quiet_threshold(frames2) == (voice._QUIET_DB, True),
        str(voice._quiet_threshold(frames2)),
    )


def check_noisy_min_pause() -> None:
    """带底噪素材用更长的停顿判据:语音内 0.2s 弱音不把一句切碎。"""
    # 语音 0~1.0s 中间 0.4~0.6s 掉到 -60dB(低于 Otsu 阈值,但只 0.2s)
    frames = [
        (round(i * 0.05, 6), -60.0 if 0.4 <= i * 0.05 < 0.6 else -25.0)
        for i in range(40)
    ]
    q, use_bgm = voice._quiet_threshold(frames)
    check("带底噪素材走自适应阈值", use_bgm is False, str((q, use_bgm)))
    uts = voice.utterances(frames, quiet_db=q, min_pause=voice._MIN_PAUSE_NOISY)
    check(
        "0.2s 弱音不切碎语段(带底噪用 0.30s 停顿)",
        len(uts) == 1,
        str(uts),
    )
    uts_short = voice.utterances(frames, quiet_db=q, min_pause=voice._MIN_PAUSE)
    check(
        "同一素材用 0.10s 停顿会被切碎(对照)",
        len(uts_short) > 1,
        str(uts_short),
    )


def check_fill_gaps() -> None:
    """未匹配子项填进锚点间隙:同屏单调不重叠,不硬造时间。"""
    # 锚点只有第 2 项(1.0~2.0);第 0、1 项未匹配(原时间按字数分摊)
    sc = handoff.Screen(
        0.0,
        3.0,
        [
            segment.Segment(0.0, 1.0, "あ"),
            segment.Segment(1.0, 2.0, "ああ"),
            segment.Segment(2.0, 3.0, "あああ"),
        ],
    )
    out, dropped, filled = voice._fill_gaps([sc], {(0, 2): (1.0, 2.0)})
    check(
        "填缝后同屏单调且不违规",
        dropped == 0
        and filled == 2
        and voice.violations([sc], out) == []
        and [round(out[(0, k)][0], 6) for k in range(3)] == [0.0, 0.5, 1.0],
        str((out, dropped, filled)),
    )
    check(
        "填缝按原时长比例(1:2)分配间隙",
        pairs_close([out[(0, 0)], out[(0, 1)]], [(0.0, 0.5), (0.5, 1.0)], 1e-6),
        str(out),
    )
    # 间隙不够(0.06s 分给 2 项,每项 < 0.05s):该屏不填充,匹配项原样返回
    sc2 = handoff.Screen(
        0.0,
        2.0,
        [
            segment.Segment(0.0, 1.0, "あ"),
            segment.Segment(1.0, 2.0, "ああ"),
            segment.Segment(2.0, 2.0, "あああ"),
        ],
    )
    out2, dropped2, filled2 = voice._fill_gaps([sc2], {(0, 2): (0.06, 2.0)})
    check(
        "间隙不够则该屏放弃(不返回匹配,保持原时间)",
        dropped2 == 1 and filled2 == 0 and out2 == {},
        str((out2, dropped2, filled2)),
    )
    # BGM 内保持原时间的子项(reserved)当锚点,不进新表
    sc3 = handoff.Screen(
        0.0,
        2.0,
        [segment.Segment(0.0, 1.0, "あ"), segment.Segment(1.0, 2.0, "ああ")],
    )
    out3, dropped3, filled3 = voice._fill_gaps(
        [sc3], {(0, 1): (1.0, 2.0)}, frozenset({(0, 0)})
    )
    check(
        "reserved 子项当锚点且不进新表",
        dropped3 == 0 and filled3 == 0 and out3 == {(0, 1): (1.0, 2.0)},
        str((out3, dropped3, filled3)),
    )
    # 给了 c:间隙分给未匹配子项后短于预期时长的一半(长句塞进一小段语气停顿)则该屏放弃
    sc4 = handoff.Screen(
        0.0,
        3.0,
        [
            segment.Segment(0.0, 1.5, "あ" * 20),
            segment.Segment(1.5, 3.0, "あ" * 20),
        ],
    )
    out4, dropped4, filled4 = voice._fill_gaps([sc4], {(0, 1): (2.9, 3.0)}, c=0.3)
    check(
        "填缝短于文本预期一半则整屏放弃",
        dropped4 == 1 and filled4 == 0 and out4 == {},
        str((out4, dropped4, filled4)),
    )
    out5, dropped5, _f5 = voice._fill_gaps([sc4], {(0, 1): (2.9, 3.0)})
    check(
        "不给 c 时不查预期时长(旧行为)",
        dropped5 == 0 and pairs_close([out5[(0, 0)]], [(0.0, 2.9)], 1e-6),
        str(out5),
    )


def check_align_long_clause_in_tone_pause() -> None:
    """回归:长句前有一小段语气停顿,长句不能只拿到那点时间。

    语音 1.0~2.2、2.4~2.8、3.6~6.0(句中 0.2s 停顿 + 句前 0.8s 语气停顿),
    屏 0~6.0 两个子项(权重 30:10 → 预期 3.0s : 1.0s)。长句应跨前两段语段,
    而不是被压进 0.0~1.0 的句前停顿。
    """
    frames = grid(6.0, 0.05, ((1.0, 2.2), (2.4, 2.8), (3.6, 6.0)))
    sc = handoff.Screen(
        0.0,
        6.0,
        [segment.Segment(0.0, 3.0, "あ" * 30), segment.Segment(3.0, 6.0, "い" * 10)],
    )
    result, _stats = voice.align_screens([sc], frames)
    a, b = result.get((0, 0), (None, None))
    check(
        "长句跨语段而非塞进句前语气停顿",
        a is not None and close(a, 0.8, 1e-6) and close(b, 3.0, 1e-6),
        str(result),
    )
    check("长句回归无违规", voice.violations([sc], result) == [], str(result))


def check_align_fill_in_workflow() -> None:
    """回归:屏内首个子项没被念(未匹配)时,后面的子项仍单调,不因违规整次不写回。"""
    # 0~2.0 静音,2.0~3.0 语音;屏 3 个子项,文本权重 1:1:1
    frames = grid(4.0, 0.05, ((2.0, 3.0),))
    sc = handoff.Screen(
        0.0,
        3.0,
        [
            segment.Segment(0.0, 1.0, "あ"),
            segment.Segment(1.0, 2.0, "い"),
            segment.Segment(2.0, 3.0, "うううううううううう"),
        ],
    )
    result, stats = voice.align_screens([sc], frames)
    check(
        "首项未匹配时对齐结果仍单调(违规 0)",
        voice.violations([sc], result) == [] and stats["aligned"] >= 1,
        str((result, stats)),
    )


def check_rms_cache() -> None:
    """RMS 帧缓存:第二次对齐不重解码;缓存键变了重新取帧。"""
    tmp = Path(harness.scratch(prefix="verify_voice_cache_"))
    try:
        work, video = _copy_audio_work(tmp, "cache_sm1")
        cache = work / ".jpsub" / "voice-rms.json"
        screens = [
            handoff.Screen(
                0.0,
                1.1,
                [segment.Segment(0.0, 0.5, "あ"), segment.Segment(0.5, 1.0, "ああ")],
            )
        ]
        first = voice.align_screens_to_video(
            screens, video, quiet=True, cache_path=cache
        )
        check(
            "RMS 缓存首次写盘",
            cache.is_file() and first is not None and first["applied"] is True,
            str(first),
        )
        orig_rms = voice.rms_frames

        def boom(_p):
            raise AssertionError("缓存命中后不应重解码音轨")

        voice.rms_frames = boom
        try:
            second = voice.align_screens_to_video(
                screens, video, quiet=True, cache_path=cache
            )
        finally:
            voice.rms_frames = orig_rms
        segs = screens[0].segments
        check(
            "RMS 缓存命中不重解码且对齐一致",
            second is not None
            and second["applied"] is True
            and close(segs[0].start, 0.0, 1e-3)
            and close(segs[0].end, 0.341, 2e-3)
            and close(segs[1].end, 1.1, 2e-3),
            str((second, [(s.start, s.end) for s in segs])),
        )
        # 缓存键(视频路径)变了 → 未命中,重新取帧
        data = cache.read_text(encoding="utf-8")
        cache.write_text(
            data.replace(str(video.resolve()), "other.mp4"), encoding="utf-8"
        )
        called: list[Path] = []

        def fake(p):
            called.append(p)
            return orig_rms(p)

        voice.rms_frames = fake
        try:
            voice.align_screens_to_video(screens, video, quiet=True, cache_path=cache)
        finally:
            voice.rms_frames = orig_rms
        check("RMS 缓存键变了重新取帧", called == [video], str(called))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    for fn in (
        check_rms_fixture,
        check_utterances_bgm,
        check_mora_clauses,
        check_solve,
        check_align_screens,
        check_align_pad,
        check_violations,
        check_align_video,
        check_threshold_fallback,
        check_digital_silence_ratio,
        check_noisy_min_pause,
        check_fill_gaps,
        check_align_fill_in_workflow,
        check_align_long_clause_in_tone_pause,
        check_rms_cache,
        check_save_work_aligns,
        check_save_work_old_key_fallback,
        check_translate_paths,
        check_finish_video,
        check_align_cli,
        check_mapping,
    ):
        fn()
    print(f"\n通过 {PASSED} 项,失败 {FAILED} 项")
    if FAILURES:
        print("  失败:" + "、".join(FAILURES))
    return 0 if FAILED == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
