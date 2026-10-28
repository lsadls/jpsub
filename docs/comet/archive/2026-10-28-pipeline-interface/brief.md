# 目标

把命令行外壳从流水线里剥出来。`extract` / `translate` / `render` / `run` 成为 `jpsub.pipeline` 的公开 interface，各自接受显式请求对象；`jpsub.cli` 与两个网页入口（`home`、`edit`）退化为 adapter，只负责把命令行参数或 HTTP 请求转成请求对象。用户可见行为、命令行参数、输出文案、文件格式全部不变。

动机：当前流水线的实际 interface 是「一条命令行」——`home.py` 用 `cli.parse_args([sub, str(p), *flags, *extra()])` 拼 argv 回灌，`edit.py` 直接调私有 `cli._translate(cli.parse_args(argv))`，`tests/verify_deman.py` 只能起子进程跑 `main(argv)`；`cli.py` 内 45 处 `getattr(args, …)` 让每个阶段都与 argparse 命名空间耦合。

# 范围

## 目录结构

### 新建

- `jpsub/pipeline.py`：四个请求对象与四个阶段入口，不依赖 argparse。
- `tests/verify_pipeline.py`：本 change 的验收脚本（golden 等价、进程内调用、跳过语义、回归）。
- `tests/fixtures/pipeline_golden/`：改动前用当前实现捕获的渲染产物与命令输出快照。
- `docs/comet/changes/pipeline-interface/specs/pipeline/spec.md`：本 change 的完整目标规格。

### 修改

- `jpsub/cli.py`：`_extract` / `_translate` / `_render` 变为「argparse 命名空间 → 请求对象」的 adapter；`_dispatch` 的分派顺序与短路逻辑不变。
- `jpsub/home.py`：命令编排直接构造请求对象，删除 argv 字符串拼接与 `cli.parse_args` 回灌。
- `jpsub/edit.py`：翻译线程直接调用 `pipeline.translate`，删除 `cli._translate(cli.parse_args(argv))`。
- `CHANGELOG.md`：记录本次内部重构（无用户可见变化）。

### 删除

- `cli.py` 阶段函数体内直接读 `getattr(args, …)` 的参数搬运（改由 adapter 一次性转换）。
- `home.py` / `edit.py` 中为复用流水线而拼接的 argv 列表。

### 明确不建

- 不新建第二套参数解析框架，不改 `parse_args` 的选项定义。
- 不动网页路由与页面（属于候选 2）、工作目录约定（候选 3）、打码（候选 4）。

# 非目标

- 不改变任何子命令的参数名、默认值、帮助文案、标准输出文案与退出码。
- 不改变 OCR、翻译、ASS/BCC 渲染算法与文件格式，不改变 `.jpsub/` 布局。
- 不引入新依赖，不改 `pyproject.toml`。
- 不重命名现有子命令、模块或公开函数。

# 验收示例

- A1：`jpsub/pipeline.py` 存在并公开 `ExtractRequest` / `TranslateRequest` / `RenderRequest` / `RunRequest` 与 `extract()` / `translate()` / `render()` / `run()`；该文件中不出现 `argparse`、`parse_args`，也不出现 `args.` 形式的命名空间属性访问。
- A2：`jpsub/home.py` 与 `jpsub/edit.py` 中不再出现 `parse_args(`、`cli._extract`、`cli._translate`、`cli._render`；两者改以 pipeline 请求对象调用流水线。
- A3：在进程内直接调用 `pipeline.render(RenderRequest(work=…))` 即生成 ASS 文件并返回其路径，全程不经 argv、不起子进程。
- A4：同一合成工作目录（`segments.json`，无译文）下，`render` 产出的 ASS 与改动前捕获的 golden 逐字节一致；`bcc=True` 产出的 BCC 与 golden 逐字节一致。
- A5：同一合成工作目录下，`jpsub status`、`jpsub render` 的退出码与标准输出与改动前捕获的 golden 一致。
- A6：向 `pipeline.extract` 注入记录调用的假引擎：工作目录已有 `segments.json` 且 `force=False` 时返回该工作目录且不调用引擎；`force=True` 时调用引擎。
- A7：`tests/verify_port_tools.py`、`tests/verify_deman.py`、`tests/verify_home_timeline.py`、`tests/verify_upload_local.py` 与新增 `tests/verify_pipeline.py` 全部通过，且 `python -m py_compile jpsub/*.py` 通过。

# 约束与不变量

- `jpsub.pipeline` 不得 import `jpsub.cli`（避免循环与反向依赖）；依赖方向为 `cli → pipeline → frames/ocr/ai/ass/handoff`。
- `cli.parse_args` 的选项集合与 `--help` 输出保持不变。
- 现有验收脚本不得为了配合重构而修改断言口径。

# 验证方式

- golden 等价：Build 第一步用改动前实现生成 `tests/fixtures/pipeline_golden/`，之后每次验收都用当前实现重跑并逐字节比对。
- 源码检查：对 A1/A2 用可重复的文本检索（模块级正则）判断，不依赖人工目视。
- 回归：五个验收脚本 + `py_compile`。
