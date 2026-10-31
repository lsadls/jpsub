# 敏感词表：只有文件一个来源（sensitive-words-file）

## Overview

`jpsub mask --sensitive` 的词表原先有三个来源：`--sensitive-words`、`<工作目录>/sensitive.txt`、`<程序目录>/sensitive.txt`，都不存在时回退到 `jpsub/sensitive.py` 里硬编码的 24 个词。

本 capability 删掉内置表，词表只从文件读；找不到词表就报错。这样「现在按哪份词表打码」永远只有一个答案，用户增删 `sensitive.txt` 里的词即刻生效，也不会出现「删掉某个词后它反而被内置表命中」。

匹配、定位、合并逻辑与输出文件都不变。

## Requirement: 无内置词表

代码里不再有任何默认词条。

- `jpsub/sensitive.py` 不含 `DEFAULT_WORDS`，也不含等价的硬编码词条列表。
- 仓库根的 `sensitive.txt` 是程序级词表，随仓库分发（与 `glossary.txt` 同类）；它是数据文件，不是代码里的默认值。

### Scenario: 删词即失效

- WHEN 从生效词表文件中删除某个词
- THEN 该词不再产生任何遮挡条目
- AND 不会因为「内置表里还有」而继续命中
Acceptance: A1

## Requirement: 找不到词表就报错

`load_words(work, path=None)` 按以下顺序找词表，取第一个存在且非空的文件：

1. `path`（`--sensitive-words`，显式指定）
2. `<work>/sensitive.txt`
3. `<程序目录>/sensitive.txt`

都没有时 `raise SystemExit`，文案：`错误:找不到敏感词表。请在工作目录或程序目录放 sensitive.txt(每行一词,# 注释),或用 --sensitive-words 指定。`

- `--sensitive-words` 指向不存在的文件时报错（文案含该路径），不回退到其它候选。
- 词表文件存在但只有注释/空行时，按「没有词表」处理（同样报错，不静默按空表跑）。

### Scenario: 无词表时报错而非静默

- WHEN 工作目录与程序目录都没有 `sensitive.txt`，且未指定 `--sensitive-words`
- THEN 命令以 `SystemExit` 结束，文案含「找不到敏感词表」与 `--sensitive-words`
- AND 不写出任何 `masks.sensitive.json`
Acceptance: A2

## Requirement: 词表文件格式与优先级

- UTF-8 文本，每行一个词；`#` 起始的行是注释，空行忽略；行首尾空白去掉。
- 工作目录 `sensitive.txt` 优先于程序目录 `sensitive.txt`（同名不同内容时以工作目录为准）。
- 匹配仍是对画面 OCR 原文的精确子串匹配，不区分大小写以外的任何规则变化。

### Scenario: 工作目录覆盖程序目录

- WHEN 工作目录与程序目录都存在 `sensitive.txt` 且内容不同
- THEN `load_words` 返回工作目录那份的词条
Acceptance: A3

## Requirement: 文档与帮助文案一致

- `jpsub mask --sensitive-words` 的 help 不再提「内置词表」。
- `docs/mask.md` 的敏感词小节说明词表只有文件来源，并列出查找顺序。
- `CHANGELOG.md` 记录本次行为变化（删掉内置表；缺词表时报错）。

### Scenario: 文案与行为一致

- WHEN 查看 `jpsub mask --help` 与 `docs/mask.md`
- THEN 都不再出现「内置默认词表」的说法
Acceptance: A4

## Requirement: 回归

- `tests/verify_sensitive_words.py` 覆盖：无 `DEFAULT_WORDS`、无词表报错、`--sensitive-words` 指向不存在文件报错、工作目录优先、注释与空行跳过、`sensitive.txt` 入库且能被 `load_words` 读到。
- 既有验收脚本与 `py_compile` 全部通过，`ruff check jpsub/` 无新增告警。

### Scenario: sensitive.txt 入库并被读到

- WHEN 在仓库根运行 `load_words`（工作目录无 `sensitive.txt`）
- THEN 返回程序目录 `sensitive.txt` 的词条，且该文件被 git 跟踪
Acceptance: A5

### Scenario: 全量回归

- WHEN 运行 `tests/verify_sensitive_words.py` 与既有六个验收脚本
- THEN 全部退出码 0
Acceptance: A6
