# 目标

敏感词表改为**只有文件一个来源**：删掉 `jpsub/sensitive.py` 里的内置 `DEFAULT_WORDS`，词表一律来自 `sensitive.txt`（工作目录 → 程序目录，或 `--sensitive-words` 显式指定）；找不到词表就明确报错，不再静默回退到内置表。

动机：内置表与仓库根 `sensitive.txt` 并存时，「现在到底按哪份词表打码」取决于文件是否存在，用户改了 `sensitive.txt` 也无法确定它是否生效；两份表的词条已经分叉（`sensitive.txt` 有单字 `死`/`堕`/`雌`、没有 `エロ`/`ホモ`/`デカマラ` 等片假名词，内置表反之）。保留内置表还会让「删词」失效——删掉 `sensitive.txt` 里的词，命中结果反而变成内置表。

# 范围

## 目录结构

### 新建

- 无（`sensitive.txt` 已在仓库根，本次入库）。

### 修改

- `jpsub/sensitive.py`：删除 `DEFAULT_WORDS`；`load_words` 找不到任何词表文件或词表为空时 `raise SystemExit`，文案给出可执行的下一步（放 `sensitive.txt` 或用 `--sensitive-words`）；`words_file` 与模块 docstring 同步。
- `jpsub/cli.py`：`--sensitive-words` 的 help 文案去掉「都没有时用内置词表」。
- `docs/mask.md`：敏感词小节的词表来源说明改为「只有文件」。
- `CHANGELOG.md`：记录词表来源收敛。
- `sensitive.txt`：入库（`glossary.txt` 同类的程序级数据文件）。

### 删除

- `jpsub/sensitive.py` 的 `DEFAULT_WORDS`（24 个词）。

### 明确不建

- 不改词表文件格式（每行一词、`#` 注释、空行忽略）。
- 不改匹配/定位/合并逻辑与 `masks.sensitive.json` 的格式和位置。
- 不在代码里重新引入任何默认词条；`sensitive.txt` 里带 `#` 注释说明单字词的风险，由用户自行增删。

## 词表查找顺序

1. `--sensitive-words <path>`（显式指定，文件不存在即报错）
2. `<工作目录>/sensitive.txt`
3. `<程序目录>/sensitive.txt`
4. 都没有 → `SystemExit`：`错误:找不到敏感词表。请在工作目录或程序目录放 sensitive.txt(每行一词,# 注释),或用 --sensitive-words 指定。`

# 非目标

- 不改变 `--sensitive` 的检测流程、`--sensitive-pad`/`--sensitive-locate` 的语义。
- 不做词表的 GUI 编辑界面。

# 验收示例

- A1：`jpsub/sensitive.py` 不再含 `DEFAULT_WORDS`；全仓无内置词条回退。
- A2：`load_words` 在无任何词表时 `raise SystemExit`，文案含「找不到敏感词表」且提到 `--sensitive-words`；`--sensitive-words` 指向不存在的文件时同样报错（不回退）。
- A3：有词表时 `load_words` 返回文件内容（含跳过 `#` 注释与空行），工作目录优先于程序目录。
- A4：`docs/mask.md`、`cli --sensitive-words` help、`CHANGELOG.md` 与实际行为一致。
- A5：`sensitive.txt` 入库，`jpsub mask --sensitive` 在真实工作目录上仍能命中（回归脚本覆盖）。
- A6：全量回归（`verify_port_tools`/`verify_webapp`/`verify_workdir`/`verify_pipeline`/`verify_deman_split`/`py_compile`）通过，`ruff check jpsub/` 无新增。
