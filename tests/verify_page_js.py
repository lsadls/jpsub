"""三个网页的前端资源验收:页面模板可渲染、脚本能解析、占位符都有值。

前端已从 Python 字符串常量搬到 ``jpsub/web/``(HTML/CSS/JS 都是磁盘文件),所以
本脚本检查的对象也变成文件:

1. **源级**:``jpsub/web/*.js`` 里不允许出现控制字符(制表符/\\f/\\v)——它们通常
   来自「把 Python 转义写进了 JS」这类错误,会让整页脚本失效(2026-10-10 主页就
   因此空白过一次:JS 的 ``'\\n'`` 写成了真实换行,字符串未闭合)。同时抓「单引号
   未闭合」这种近似判据,精确判据交给 ``node --check``。
2. **渲染级**:真起三个页面的服务,取 ``GET /`` 的 HTML 与它引用的
   ``/web/<page>.js``、``/web/<page>.css``;断言资源 200、``Content-Type`` 正确、
   HTML 里没有未替换的 ``@@X@@``、JS 通过 ``node --check``。

用法:``.venv/bin/python tests/verify_page_js.py [--only source|rendered]``
"""

from __future__ import annotations

import argparse
import atexit
import os
import re
import shutil
import sys
import threading
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness

# 验收启动的主页会写日志:强制指到临时目录(外部设的也不行),跑完删掉
_LOG_DIR = harness.scratch(prefix="jpsub_logs_")
os.environ["JPSUB_LOG_DIR"] = _LOG_DIR
atexit.register(shutil.rmtree, _LOG_DIR, ignore_errors=True)

GOLDEN = ROOT / "tests" / "fixtures" / "webapp_golden"
WEB = ROOT / "jpsub" / "web"

PAGES = ("home", "edit", "mask")

PASSES = 0
FAILS: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASSES
    if cond:
        PASSES += 1
        print(f"[ok  ] {name}")
    else:
        FAILS.append(name)
        print(f"[FAIL] {name}{': ' + detail if detail else ''}")


def templates() -> dict[str, str]:
    """三个页面模板(占位符未替换)。"""
    from jpsub import webassets

    return {name: webassets.page(f"{name}.html") for name in PAGES}


def scripts() -> dict[str, str]:
    from jpsub import webassets

    return {name: webassets.read_text(f"{name}.js") for name in PAGES}


def js_function(js: str, name: str) -> str:
    """截出一个 JS 函数的完整源码(按花括号配对);找不到返回空串。

    断言只在目标函数体内做:同一份脚本里别的段落可以合法地写 ``.value=j.text``,
    整文件扫会把无关写法当成违规。"""
    m = re.search(rf"(?:async\s+)?function\s+{re.escape(name)}\s*\(", js)
    if not m:
        return ""
    i = js.find("{", m.end() - 1)
    if i < 0:
        return ""
    depth = 0
    for k in range(i, len(js)):
        if js[k] == "{":
            depth += 1
        elif js[k] == "}":
            depth -= 1
            if depth == 0:
                return js[m.start() : k + 1]
    return ""


# ---------------------------------------------------------------- 源级检查


def check_source_escapes() -> None:
    """JS 文件里不许出现控制字符(制表符/\\f/\\v)。"""
    for name, body in scripts().items():
        check(f"source {name} 有脚本文件", bool(body.strip()))
        bad_t = body.count("\t")
        bad_f = body.count("\f") + body.count("\v")
        check(f"source {name} 脚本无制表符", bad_t == 0, f"发现 {bad_t} 个真实制表符")
        check(f"source {name} 脚本无 \\f/\\v 转义", bad_f == 0, f"发现 {bad_f} 个")
        # 未闭合的字符串:同一行内引号数量为奇数的行(近似判据,精确判据交给 node)
        odd = [
            ln
            for ln in body.split("\n")
            if ln.count("'") % 2 and "//" not in ln and not ln.rstrip().endswith("\\")
        ]
        check(f"source {name} 无单引号未闭合行", not odd, f"{odd[:2]}")


def check_source_state_writes() -> None:
    """Python 侧的状态写入必须走 set_apply/set_detect(带序号)。

    源码里直接用 ``self.apply_msg = ...`` 会让序号不前进,页面按序号判断时
    这些状态(尤其 ffmpeg 进度)就永远显示不出来。
    """
    import re as _re

    from jpsub import mask as mask_mod

    src = Path(mask_mod.__file__).read_text(encoding="utf-8")
    direct = _re.findall(r"self\.apply_msg = ", src)
    # 允许的只有两处:__init__ 的初值 "" 和 set_apply 内部的 text
    allowed = _re.findall(r'self\.apply_msg = (?:""|text)', src)
    check(
        "source mask 状态写入走 set_apply",
        len(direct) == len(allowed),
        f"绕过 set_apply 的赋值 {len(direct) - len(allowed)} 处",
    )
    check(
        "source mask 进度回调把序号透传给 set_apply",
        len(prog := _re.findall(r"progress=lambda s: self\.set_apply\(([^)]*)\)", src))
        >= 2
        and all("{s}" in a for a in prog),
        str(prog),
    )


def check_source_placeholders() -> None:
    """模板里用到的占位符必须都在 ``render_page`` 的替换表里。"""
    for name, src in templates().items():
        used = set(re.findall(r"@@([A-Z0-9_]+)@@", src))
        text = (ROOT / "jpsub" / f"{name}.py").read_text(encoding="utf-8")
        provided = set(re.findall(r'"@@([A-Z0-9_]+)@@"', text))
        missing = used - provided
        check(f"source {name} 占位符都有替换值", not missing, str(sorted(missing)))


def check_mask_state_channels(js: str) -> None:
    """打码页消息区:两条状态通道各自记序号,应用前必须保存成功。

    这两条钉住两个真实故障:共用 lastSrv 时 select/apply 通道互相吞消息;
    丢弃 save() 返回值时,校验失败会用磁盘上的旧清单出成品。
    """
    check(
        "mask 状态通道各自序号", "lastSrv={apply:-1,detect:-1}" in js, "缺少双通道序号"
    )
    check(
        "mask apply 轮询用 apply 通道",
        "showSrv(j,'apply')" in js,
        "apply 未走 apply 通道",
    )
    check(
        "mask detect 轮询用 detect 通道",
        "showSrv(j,'detect')" in js,
        "detect 未走 detect 通道",
    )
    check(
        "mask 应用前先确认保存成功",
        js.count("if(!await save())return;") >= 2,
        f"只找到 {js.count('if(!await save())return;')} 处",
    )


def check_home_upload_prefill() -> None:
    """投稿弹窗的异步预填不得覆盖用户已输入的内容。

    2026-12-12 那次投稿:弹窗里填了中文标题,``/upload-meta`` 返回后
    ``t.value=j.title`` 把标题改回 info.txt 的日文原标题,提交上去的就是日文。
    现在加载期间禁用表单、填值只在空框里填,并且把「前缀+标题」的最终结果预览出来。
    """
    js = scripts()["home"]
    html = templates()["home"]
    up = js_function(js, "openUpload")
    # 只钉结构(不直写 .value、加载期禁用表单、标题走 fill),不钉 JS 里的文案
    check(
        "home 投稿预填不再无条件覆盖标题",
        bool(up) and re.search(r"\.value\s*=\s*j\.", up) is None,
        "仍有 .value = j.* 直写",
    )
    check(
        "home 投稿加载中禁用表单",
        js.count("disabled=true") >= 1 and js.count("disabled=false") >= 1,
        "未禁用或未恢复表单",
    )
    check(
        "home 投稿提交前拦加载中",
        re.search(r"if\s*\(\s*upLoading\s*\)", js) is not None,
        "提交未拦加载中",
    )
    check(
        "home 投稿标题只在空框里填",
        re.search(r"fill\s*=\s*\(", up) is not None
        and re.search(r"fill\(\s*t\s*,\s*j\.title\s*\)", up) is not None,
        "标题未走 fill()",
    )
    check(
        "home 投稿打开时先清空表单",
        re.search(r"forEach\(el\s*=>\s*el\.value\s*=\s*''\)", up) is not None,
        "未清空:上一条目的标题/简介/分区会残留",
    )
    check(
        "home 投稿弹窗有最终标题预览",
        "uppreview" in html and "upPreview()" in js,
        "缺少预览",
    )
    # 已投稿重投必须弹窗确认(不能静默拦截,也不能静默重投):确认后才带 force
    do = js_function(js, "doUpload")
    check(
        "home 投稿重投前弹确认",
        bool(do) and re.search(r"upUploaded\s*&&\s*!confirm\(", do) is not None,
        "已投稿重投未弹确认",
    )
    check(
        "home 投稿确认后才带 force",
        re.search(r"force\s*:\s*!!\s*upUploaded", do) is not None,
        "提交未按已投稿状态带 force",
    )
    check(
        "home 投稿弹窗读已投稿记录",
        re.search(r"upUploaded\s*=\s*j\.uploaded", up) is not None,
        "未从 /upload-meta 取 uploaded",
    )
    # 弹窗里改的前缀要随本次投稿提交(不能只靠已保存的 .env 值)
    check(
        "home 投稿提交带上弹窗当前前缀",
        re.search(r"prefix\s*:\s*\$\('upprefix'\)\.value", do) is not None,
        "提交未带弹窗里的前缀",
    )
    # 定时只露一个按钮,点它弹浏览器原生日期时间选择器(showPicker);真值藏在不显示的
    # datetime-local 里,弹层语言/12-24 小时随浏览器,暗色靠 color-scheme:dark
    check(
        "home 定时只露按钮,弹原生日期时间选择器",
        re.search(r"id=updelaybtn[^>]*onclick=openDelayPicker", html) is not None
        and re.search(r"id=updelay[^>]*type=datetime-local", html) is not None
        and "showPicker" in js
        and "id=updelayhour" not in html
        and "id=updelaymin" not in html,
        "定时不是「按钮 + showPicker + 隐藏 datetime-local」",
    )
    check(
        "home 原生日期选择器走暗色",
        re.search(
            r"#upbox\{color-scheme:dark\}",
            (WEB / "home.css").read_text(encoding="utf-8"),
        )
        is not None,
        "缺 color-scheme:dark",
    )
    check(
        "home 投稿提交把定时控件换算成秒数",
        re.search(r"const\s+dsecs\s*=\s*upDelaySecs\(\)", do) is not None
        and re.search(r"delay\s*:\s*dsecs\b", do) is not None,
        "提交未把定时控件换算成秒数",
    )
    check(
        "home 定时预填把秒数换成日期控件值",
        re.search(r"setDelayUI\(j\.delay\s*\|\|\s*0\)", up) is not None,
        "预填未把秒数转成定时控件值",
    )
    check(
        "home 投稿拦非法/已过定时",
        re.search(r"Number\.isNaN\(dsecs\)", do) is not None,
        "提交未拦非法或已过的定时时间",
    )


def check_home_delay_js() -> None:
    """网页定时的时区/解析/过去时间:用 node 真跑 upDelaySecs/dtLocal。

    静态断言看不出这些易错点:
    - datetime-local 的值是「本地时间无时区」,必须按本地字段构造再算差值;直接用
      ``new Date(字符串)`` 在空格写法/部分引擎下按 UTC 或 NaN,跨时区会偏几小时;
    - 已过时刻不能静默变成立即发布(后端只认秒数,0 就是立即发);
    - 不存在的时刻(02-30、夏令时缺口)不能静默顺延;
    - dtLocal 预填必须用本地字段(否则 UTC 下预填差 8 小时)。
    同一段脚本在 TZ=UTC 与 TZ=Asia/Shanghai 下都要给出正确秒数。
    """
    node = shutil.which("node")
    if not node:
        print("[skip] 无 node,跳过网页定时时区实跑")
        return
    import subprocess

    js = scripts()["home"]
    src = (
        js_function(js, "dtParts")
        + "\n"
        + js_function(js, "dtLocal")
        + "\n"
        + js_function(js, "upDelaySecs")
    )
    check(
        "home 定时换算函数可抽取",
        "function dtLocal" in src
        and "function dtParts" in src
        and "function upDelaySecs" in src,
        "抽不出 dtParts/dtLocal/upDelaySecs",
    )
    probe = (
        "const $=()=>({value:process.env.V||''});\n"
        + src
        + r"""
const pad=n=>String(n).padStart(2,'0');
const localStr=ts=>{const d=new Date(ts);  // 隐藏 datetime-local 的值:本地时间无时区
  return d.getFullYear()+'-'+pad(d.getMonth()+1)+'-'+pad(d.getDate())+'T'+pad(d.getHours())+':'+pad(d.getMinutes());};
const fail=m=>{console.error(m);process.exit(1);};
const now=Date.now();
// 1. 未来 3 小时的本地时刻:换算出的秒数与「目标-现在」一致(容差覆盖分钟截断)
const target=now+3*3600*1000;
process.env.V=localStr(target);
const s=upDelaySecs();
if(!Number.isFinite(s)||Math.abs(s-(target-now)/1000)>90)fail('相对秒数不对:'+s);
// 2. 已过时刻:必须 NaN(不能静默立即发布)
process.env.V=localStr(now-3600*1000);
if(!Number.isNaN(upDelaySecs()))fail('已过时刻未被拒');
// 3. 空 = 0(立即)
process.env.V='';
if(upDelaySecs()!==0)fail('空值不是 0');
// 4. 非法/不存在的时刻:NaN
for(const bad of ['abc','2030-13-01T10:00','2030-02-30T10:00','2030-01-02T25:00']){
  process.env.V=bad; if(!Number.isNaN(upDelaySecs()))fail('非法值被接受:'+bad);}
// 5. dtLocal 用本地字段(与本地构造互逆,24 小时制两位)
const ts=new Date(2030,0,2,3,4).getTime();
if(dtLocal(ts)!=='2030-01-02T03:04')fail('dtLocal 不对:'+dtLocal(ts));
// 6. 往返:dtLocal → upDelaySecs 得到的时刻就是原时刻(允许 1 分钟截断)
process.env.V=dtLocal(new Date(now+2*3600*1000).getTime());
const back=upDelaySecs();
if(!Number.isFinite(back)||Math.abs(back-2*3600)>120)fail('往返不一致:'+back);
// 7. 夏令时缺口:本地不存在的时刻必须 NaN(无 DST 的时区没有样本,自动跳过)
for(let day=1;day<=31;day++){
  const d=new Date(2030,2,day,2,30);
  if(d.getDate()!==day)continue;
  if(d.getHours()!==2){
    process.env.V='2030-03-'+String(day).padStart(2,'0')+'T02:30';
    if(!Number.isNaN(upDelaySecs()))fail('夏令时缺口未被拒');
    break;
  }
}
"""
    )
    fp = Path(harness.scratch(prefix="pagejs-delay-")) / "probe.js"
    fp.write_text(probe, encoding="utf-8")
    try:
        for tz in ("UTC", "Asia/Shanghai", "America/New_York"):
            r = subprocess.run(
                [node, str(fp)],
                capture_output=True,
                text=True,
                check=False,
                env={**os.environ, "TZ": tz},
            )
            check(
                f"home 定时换算在 TZ={tz} 下正确",
                r.returncode == 0,
                r.stderr.strip()[:200],
            )
    finally:
        shutil.rmtree(fp.parent, ignore_errors=True)


# ---------------------------------------------------------------- 渲染级检查


def build_home(tmp: Path):
    from jpsub import home as home_mod

    root = tmp / "out"
    root.mkdir(parents=True, exist_ok=True)
    return home_mod.Home(root)


def build_mask(tmp: Path):
    from jpsub import mask as mask_mod
    from jpsub import workdir

    video = tmp / "clip.mp4"
    shutil.copyfile(GOLDEN / "mask" / "clip.mp4", video)
    masks = tmp / "maskwork" / ".jpsub" / "masks.json"
    masks.parent.mkdir(parents=True, exist_ok=True)
    return mask_mod.Picker(video, masks, workdir.WorkDir.at(masks.parent.parent))


def build_edit(tmp: Path):
    from jpsub import edit as edit_mod

    work = tmp / "golden_case_sm99999"
    (work / ".jpsub").mkdir(parents=True, exist_ok=True)
    fixture = ROOT / "tests" / "fixtures" / "pipeline_golden"
    for f in ("screens.json", "style.json"):
        (work / ".jpsub" / f).write_bytes((fixture / f).read_bytes())
    (work / "info.txt").write_text(
        (fixture / "info.txt").read_text(encoding="utf-8"), encoding="utf-8"
    )
    return edit_mod.Editor(work)


BUILDERS = {"home": build_home, "mask": build_mask, "edit": build_edit}


def srv_of(tool):
    app = getattr(tool, "app", None)
    return app.srv if app is not None else tool.srv


def fetch(tool, path: str) -> tuple[int, str, str]:
    srv = srv_of(tool)
    addr = f"http://127.0.0.1:{srv.server_address[1]}"
    threading.Thread(
        target=lambda: srv.serve_forever(poll_interval=0.05), daemon=True
    ).start()
    try:
        with urllib.request.urlopen(addr + path, timeout=20) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read().decode("utf-8")
    finally:
        srv.shutdown()
        srv.server_close()


def check_reload_not_quit() -> None:
    """页内自我重载不能触发关页退出。

    重载会触发 ``pagehide``。以前 edit/mask 的 pagehide 无条件发 ``/quit``,
    于是「翻译完成自动重载」「保存后自动重载」都会让服务端以为页面关了,
    一个 idle 窗口后退出 —— 页面显示「程序已退出」。现在:
    - 所有页内重载走 ``reloadPage()``(置 selfReloading);
    - 关页 beacon 带 ``from=pagehide``,由服务端判断是重载还是真关页;
    - 显式「退出」按钮不带该参数,页面开着也能退。
    """
    for name in ("edit", "mask"):
        js = scripts()[name]
        check(
            f"source {name} 页内重载走 reloadPage",
            "location.reload()" not in js,
            "出现裸 location.reload()",
        )
        check(
            f"source {name} 关页 beacon 用 JSON 标来源",
            "beacon('/quit'" in js and "'pagehide'" in js,
            "关页 beacon 未用 JSON 标记来源",
        )
        check(
            f"source {name} 自我重载时不发 quit",
            "selfReloading" in js,
            "pagehide/quit 未检查 selfReloading",
        )
    # 退出按钮必须不带 from=pagehide(否则页面开着就退不掉)
    edit_js = scripts()["edit"]
    check(
        "source edit 退出按钮标 from=button",
        "quitNow('button')" in edit_js,
        "退出按钮未标 from=button",
    )
    common = (WEB / "common.js").read_text(encoding="utf-8")
    check(
        "source common.js 提供 reloadPage",
        "function reloadPage()" in common and "selfReloading = true" in common,
        "缺少统一的自我重载入口",
    )


def check_rendered() -> None:
    # node 只用于最后的语法检查:缺 node 只跳语法那步,渲染断言照跑
    node = shutil.which("node")
    if not node:
        print("[skip] 无 node,只跳过 JS 语法检查(渲染断言照跑)")
    import subprocess

    for name, build in BUILDERS.items():
        tmp = Path(harness.scratch(prefix=f"pagejs-{name}-"))
        try:
            status, ctype, html = fetch(build(tmp), "/")
        finally:
            pass
        check(f"rendered {name} 页面 200", status == 200, str(status))
        check(f"rendered {name} 是 HTML", "text/html" in ctype, ctype)
        check(
            f"rendered {name} 无未替换占位符",
            "@@" not in html,
            str(sorted(set(re.findall(r"@@[A-Z0-9_]+@@", html)))),
        )
        if name == "mask":
            check_mask_state_channels(scripts()[name])
        # 页面引用的静态资源必须能取到,类型必须正确
        for ref in re.findall(r'(?:src|href)="/web/([^"]+)"', html):
            r_status, r_ctype, body = fetch(build(tmp), f"/web/{ref}")
            check(f"rendered {name} 资源 {ref} 200", r_status == 200, str(r_status))
            want = {"js": "javascript", "css": "text/css"}[ref.rsplit(".", 1)[-1]]
            check(f"rendered {name} 资源 {ref} 类型正确", want in r_ctype, r_ctype)
            check(f"rendered {name} 资源 {ref} 非空", bool(body.strip()))
            if ref.endswith(".js") and node:
                fp = Path(harness.scratch(prefix="pagejs-src-")) / f"{name}.js"
                fp.write_text(body, encoding="utf-8")
                r = subprocess.run(
                    [node, "--check", str(fp)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                detail = r.stderr.strip().splitlines()
                check(
                    f"rendered {name} 资源 {ref} 语法正确",
                    r.returncode == 0,
                    detail[1].strip() if len(detail) > 1 else r.stderr.strip()[:200],
                )
                shutil.rmtree(fp.parent, ignore_errors=True)
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["source", "rendered"])
    args = ap.parse_args()
    if not args.only or args.only == "source":
        check_source_escapes()
        check_source_state_writes()
        check_source_placeholders()
        check_home_upload_prefill()
        check_home_delay_js()
    check_reload_not_quit()
    if not args.only or args.only == "rendered":
        check_rendered()
    print(f"\n通过 {PASSES} 项,失败 {len(FAILS)} 项")
    for f in FAILS:
        print(f"  失败:{f}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
