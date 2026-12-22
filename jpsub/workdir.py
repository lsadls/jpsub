"""工作目录:`output/<条目>/` 的判定、布局、命名与备份。

工作目录是 jpsub 的产物单位:视频、ASS、`info.txt`、`cover.jpg` 在目录内,
屏/子项段落、缓存、打码、样式、备份在 `.jpsub/` 下。关于「什么是工作目录」「哪个
文件放哪里」的知识只在本模块出现,其它模块通过 `WorkDir` 取值,不再各自拼路径。

依赖方向:`workdir` 只依赖标准库与 `handoff`(屏/段落读写)、`utils`(视频扩展名)、
`settings`(crop 预设);不得 import `cli` / `pipeline` / `home` / `mask` / `edit` /
`webapp`。
"""

from __future__ import annotations

import json
import re
import shutil
import tarfile
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from . import handoff, settings, utils
from .segment import Segment

HIDDEN_DIR = ".jpsub"  # 工作目录里收内部文件的隐藏子目录
SCREENS_NAME = "screens.json"  # 唯一字幕数据文件(屏 + 子项)
ARCHIVE_DIR = "archive"  # 归档区:output/archive/<条目>/,视频已删只留工作文件

# 派生视频的命名后缀(打码/烧录/片段导出):识别原视频时要排除,见 WorkDir.video
PRODUCT_SUFFIXES = (".masked", ".burned", ".cut")


def is_product(path: Path) -> bool:
    """是否派生产物(如 `xxx.masked.mp4`),而非原视频。"""
    return Path(path).stem.lower().endswith(PRODUCT_SUFFIXES)


# 条目名尾部的视频 id(如 `_sm29889006`):ASS/产物命名时去掉,保持可读
_VIDEO_ID_RE = re.compile(r"_[a-z]{2}\d+$")


@dataclass(frozen=True)
class WorkDir:
    """工作目录的值对象:`root` 是目录本身,其余全部是它的布局与身份。"""

    root: Path

    def __post_init__(self) -> None:
        object.__setattr__(self, "root", Path(self.root))

    # ---- 构造与判定 ----

    @classmethod
    def output_root(cls) -> WorkDir:
        """产物根目录:项目根(包上一级)下的 output/,与运行时 cwd 无关。"""
        return cls(Path(__file__).resolve().parent.parent / "output")

    @classmethod
    def archive_root(cls) -> WorkDir:
        """项目根的归档区:`output/archive/`,归档条目都挂在这下面(主页折叠成一组)。

        条目自身的归档路径一律由 :meth:`archived` 按它所在目录推,不依赖本方法
        (验收/测试用临时 output 根,不能指到项目根的 output)。"""
        return cls(cls.output_root().root / ARCHIVE_DIR)

    @classmethod
    def at(cls, path: Path | str) -> WorkDir:
        """以给定目录为工作目录(不检查存在性)。"""
        return cls(Path(path))

    @classmethod
    def default(cls, video: Path) -> WorkDir:
        """默认工作目录:output/ 下以视频名新建。"""
        return cls.output_root() / Path(video).stem

    @classmethod
    def of(cls, video: Path) -> WorkDir:
        """视频所属工作目录:视频所在目录已是工作目录则用它,否则默认目录。

        parent 统一转绝对路径:相对路径(如在 work 目录内传 `<视频>.mp4` 得到 ".")
        会让条目名变空串,产物文件名退化成 ".ass" 这类无扩展名路径。
        """
        p = Path(video).parent.resolve()
        if (
            (p / HIDDEN_DIR).is_dir()
            or (
                p / "info.txt"
            ).is_file()  # download 新布局 <标题>_<id>/ 内必有 info.txt
            or (p / SCREENS_NAME).is_file()
        ):
            return cls(p)
        return cls.default(video)

    @classmethod
    def of_masks(cls, masks_path: Path) -> WorkDir:
        """按 masks.json 路径反推工作目录:默认位置是 `<work>/.jpsub/masks.json`,
        故父目录的父目录即工作目录(自定义 `--masks` 时备份跟着自定义路径走)。"""
        return cls(Path(masks_path).parent.parent)

    @classmethod
    def named(cls, name: str) -> WorkDir:
        """按列表名取工作目录:`output/<name>`。"""
        return cls.output_root() / name

    @staticmethod
    def is_work(path: Path) -> bool:
        """该目录是否算一个条目(主页列表用)。

        比 `of()` 的判定更宽:除了 `.jpsub/`/`screens.json`/`info.txt`,还认
        `cover.jpg` 与「目录内直接放着视频」的旧布局。
        """
        if not path.is_dir():
            return False
        if (path / HIDDEN_DIR).is_dir() or (path / SCREENS_NAME).is_file():
            return True
        if any((path / f).is_file() for f in ("info.txt", "cover.jpg")):
            return True
        return any(
            q.suffix.lower() in utils.VID_EXTS for q in path.iterdir() if q.is_file()
        )

    # ---- 身份 ----

    @property
    def name(self) -> str:
        """条目名(目录名)。"""
        return self.root.name

    @property
    def stem(self) -> str:
        """去掉尾部视频 id 的条目名(ASS 与产物命名用)。"""
        return _VIDEO_ID_RE.sub("", self.name)

    def exists(self) -> bool:
        return self.root.is_dir()

    def ensure(self) -> WorkDir:
        """建出目录与 `.jpsub/`(幂等)。"""
        self.hidden.mkdir(parents=True, exist_ok=True)
        return self

    # ---- 归档 ----

    def archived(self) -> WorkDir:
        """该条目在归档区里的对应目录:`<所在 output>/archive/<条目名>`。"""
        return WorkDir(self._out_root() / ARCHIVE_DIR / self.name)

    def is_archived(self) -> bool:
        """是否已在归档区(直接挂在某个 `archive/` 目录下)。"""
        return self.root.parent.name == ARCHIVE_DIR

    def _out_root(self) -> Path:
        """条目所属的产物根:归档条目取 `archive/` 的上一级,其余取父目录。"""
        return self.root.parent.parent if self.is_archived() else self.root.parent

    def archive(self) -> list[Path]:
        """归档:删掉目录顶层的视频文件(含 `.masked`/`.burned`/`.cut` 产物),
        其余工作文件原样保留,整个目录移到 `output/archive/` 下。返回删掉的视频。

        只删顶层,不递归子目录,也不碰 `output/` 根下的散视频(只删这个目录自己的)。
        先建出归档区再删视频,建目录失败不会先把视频删掉。

        视频不可恢复,调用方(主页)必须先让用户确认。已在归档区、目录不存在、
        归档区已有同名目录都报错,不做覆盖。
        """
        if not self.root.is_dir():
            raise FileNotFoundError("工作目录不存在")
        if self.is_archived():
            raise ValueError("该条目已在归档里")
        dest = self.archived()
        if dest.root.exists():
            raise FileExistsError(f"归档里已有同名目录:{dest.name}")
        removed = [
            q
            for q in sorted(self.root.iterdir())
            if q.is_file() and q.suffix.lower() in utils.VID_EXTS
        ]
        dest.root.parent.mkdir(parents=True, exist_ok=True)
        for q in removed:
            q.unlink()
        shutil.move(str(self.root), str(dest.root))
        return removed

    def unarchive(self) -> WorkDir:
        """反归档:从 `output/archive/` 移回 `output/`,返回移回后的工作目录。

        归档时视频已删,移回后不带视频;`output/` 下已有同名目录时报错。
        """
        if not self.root.is_dir() or not self.is_archived():
            raise FileNotFoundError("归档里没有这个条目")
        dest = WorkDir(self._out_root() / self.name)
        if dest.root.exists():
            raise FileExistsError(f"output 下已有同名目录:{self.name}")
        shutil.move(str(self.root), str(dest.root))
        return dest

    # ---- 布局 ----

    @property
    def hidden(self) -> Path:
        return self.root / HIDDEN_DIR

    @property
    def cache(self) -> Path:
        return self.hidden / "cache.json"

    @property
    def comment(self) -> Path:
        return self.hidden / "comment.txt"

    @property
    def masks(self) -> Path:
        return self.hidden / "masks.json"

    @property
    def ocr_cache(self) -> Path:
        return self.hidden / "ocr-cache.json"

    @property
    def vision_cache(self) -> Path:
        """视觉整读缓存:帧名 -> [原文, 译文](--vision 工作流用)。"""
        return self.hidden / "vision-cache.json"

    @property
    def voice_rms(self) -> Path:
        """语音对齐的音轨 RMS 缓存(视频路径+mtime+size 作键,视频变了自动失效)。"""
        return self.hidden / "voice-rms.json"

    @property
    def screens(self) -> Path:
        """唯一字幕数据文件:屏自带起止秒与整屏原文,子项是当前字幕条目。"""
        return self.hidden / SCREENS_NAME

    @property
    def crop_file(self) -> Path:
        return self.hidden / "crop.json"

    @property
    def style(self) -> Path:
        """字幕样式文件:edit 页设置的字色/描边/位置,渲染与烧录共用。"""
        return self.hidden / "style.json"

    @property
    def backups(self) -> Path:
        """防误操作备份目录(始终在隐藏子目录里)。"""
        return self.hidden / "backup"

    @property
    def info(self) -> Path:
        return self.root / "info.txt"

    @property
    def cover(self) -> Path:
        return self.root / "cover.jpg"

    @property
    def ass(self) -> Path:
        """工作目录内的 ASS 路径:以条目名(去尾部视频 id)命名。"""
        return self.root / (self.stem + ".ass")

    def product(self, video: Path, suffix: str) -> Path:
        """打码/烧录产物路径:工作目录内,以视频名 + 后缀命名。"""
        return self.root / (Path(video).stem + suffix)

    def video(self) -> Path | None:
        """目录内的原视频:优先与目录同名,否则按扩展名顺序取第一个。

        产物(`.masked`/`.burned`/`.cut`)一律跳过:它们由原视频派生,拿它们当原视频
        会让预览/再打码/再烧录都作用在已处理的画面上。扩展名顺序敏感、大小写敏感
        (与改动前一致);目录不存在时返回 None。
        """
        if not self.root.is_dir():
            return None
        for ext in utils.VID_EXTS:
            v = self.root / (self.name + ext)  # 目录全名,不去尾部视频 id
            if v.exists() and not is_product(v):
                return v
        for ext in utils.VID_EXTS:
            for v in sorted(self.root.glob(f"*{ext}")):
                if v.is_file() and not is_product(v):
                    return v
        return None

    # ---- 屏与段落 ----

    def read_screens(self) -> list[handoff.Screen]:
        """读 screens.json(旧工作目录自动迁移)。"""
        return handoff.read_screens(self.screens)

    def write_screens(self, screens: list[handoff.Screen]) -> None:
        """写 screens.json(子项按开始时间稳定排序)。"""
        handoff.write_screens(screens, self.screens)

    def restore_baseline(self) -> int:
        """回到识别基线,返回还原后的段数。

        有屏 `text` 的屏(OCR 链路)换回整条原文一条并清译文;无 `text` 的屏
        (视觉整读)保留子项原文、只清译文。调用方负责先备份当前文件。
        """
        out: list[handoff.Screen] = []
        for sc in self.read_screens():
            if sc.text:
                out.append(
                    handoff.Screen(
                        sc.start,
                        sc.end,
                        [Segment(sc.start, sc.end, sc.text)],
                        text=sc.text,
                    )
                )
            else:
                out.append(
                    handoff.Screen(
                        sc.start,
                        sc.end,
                        [Segment(s.start, s.end, s.text) for s in sc.segments],
                    )
                )
        self.write_screens(out)
        return sum(len(sc.segments) for sc in out)

    # ---- 标签与字幕区 ----

    def tags(self) -> str:
        """读 info.txt 的「标签:」行,返回逗号分隔串(无则空串)。"""
        if not self.info.is_file():
            return ""
        for ln in self.info.read_text(encoding="utf-8").splitlines():
            if ln.startswith("标签:"):
                return ln.partition("标签:")[2].strip()
        return ""

    def read_crop(self) -> str | None:
        """读 crop.json 里的字幕区参数(`{"crop": "上:下:左:右"}`),无则 None。"""
        if not self.crop_file.is_file():
            return None
        try:
            v = json.loads(self.crop_file.read_text(encoding="utf-8")).get("crop")
            return str(v) if v else None
        except Exception:  # noqa: BLE001
            return None

    def resolve_crop(self, crop: str) -> str:
        """抽帧前生效字幕区:显式 crop(不等于默认值)优先,否则
        crop.json > 标签匹配 settings.TAG_CROP(标签含关键词即命中)。"""
        if crop != str(settings.CROP):
            return crop
        wc = self.read_crop()
        if wc:
            return wc
        tags = self.tags()
        if not tags:
            return crop
        presets = settings.CROP_PRESETS or {}
        for key, val in (settings.TAG_CROP or {}).items():
            if key in tags:
                return presets.get(val, val)
        return crop

    # ---- 备份 ----

    def backup(self, *files: Path, name: str = "") -> None:
        """覆盖前把存在的文件打包为 `.jpsub/backup/<备份名|时间戳>.tar.gz`。

        name 为空用时间戳(人可读格式),指定则用自定义名;同秒/同名追加 -n 序号。
        """
        # 先判有无文件再建目录:全不存在时留一个空的 .jpsub/backup/ 会让外部
        # 视频目录被 WorkDir.of 误判成工作目录(它以 .jpsub/ 存在为判据)
        flist = [f for f in files if f.is_file()]
        if not flist:
            return
        ts = name.strip() or time.strftime("%Y%m%d-%H%M%S")
        ts = "".join(c if c not in '\\/:*?"<>|' else "-" for c in ts).strip("- ")
        self.backups.mkdir(parents=True, exist_ok=True)
        dest = self.backups / f"{ts}.tar.gz"
        n = 1
        while dest.exists():  # 同一秒多次保存:追加序号,保证每次备份独立
            dest = self.backups / f"{ts}-{n}.tar.gz"
            n += 1
        with tarfile.open(dest, "w:gz") as tf:
            for f in flist:
                tf.add(f, arcname=f.name)

    def backup_names(self, fname: str) -> list[str]:
        """backup/ 下含 fname 的备份,按备份时间(mtime)新→旧排序。"""
        if not self.backups.is_dir():
            return []
        out = []
        for p in sorted(
            self.backups.iterdir(), key=lambda q: q.stat().st_mtime, reverse=True
        ):
            if p.is_file() and p.name.endswith(".tar.gz"):
                try:
                    with tarfile.open(p, "r:gz") as tf:
                        if fname in tf.getnames():
                            out.append(p.name)
                except tarfile.TarError, OSError:
                    continue
            elif p.is_dir() and (p / fname).is_file():
                out.append(p.name)
        return out

    def backup_src(self, name: str, fname: str) -> Path:
        """按备份名取 fname 的可读路径:旧目录直接返回,tar.gz 解到临时文件。

        备份名来自页面 POST,只接受 backups/ 的直接子项:``../x``/绝对路径能把
        别的工作目录(甚至任意含同名文件的目录)当备份还原,等于覆盖当前数据。
        """
        name = Path(str(name).strip()).name
        # Path("..").name 仍是 "..":必须额外校验解析后的父目录,否则 backups/..
        # 就是工作目录本身,能读到当前 screens.json 等
        if not name or name in (".", ".."):
            raise FileNotFoundError(f"非法备份名:{name!r}")
        p = self.backups / name
        if p.parent.resolve() != self.backups.resolve():
            raise FileNotFoundError(f"非法备份名:{name!r}")
        if p.is_dir():
            src = p / fname
            if src.is_file():
                return src
        elif p.is_file() and p.name.endswith(".tar.gz"):
            with tarfile.open(p, "r:gz") as tf:
                m = tf.extractfile(fname)
                if m is None:
                    raise FileNotFoundError(f"找不到备份:{p / fname}")
                with tempfile.NamedTemporaryFile(
                    delete=False, suffix=Path(fname).suffix
                ) as tmp:
                    tmp.write(m.read())
                    return Path(tmp.name)
        raise FileNotFoundError(f"找不到备份:{p / fname}")

    def __truediv__(self, name: str) -> WorkDir:
        """`WorkDir / "子目录"` 得到子目录的工作目录。"""
        return WorkDir(self.root / name)

    def __str__(self) -> str:
        return str(self.root)
