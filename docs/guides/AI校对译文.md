# 用 AI 校对已有译文

结果：逐条校对译文，保持原意、语气与长度。

前置：[译文编辑](../learn/14-译文编辑.md#edit)、[术语表](../learn/09-术语表.md#glossary)。

1. 先看将校对的条数（不请求 AI）：
   ```bash
   jpsub proofread output/sm114514.jpsub --dry-run
   ```
2. 带要求校对（可省略 `--instruct` 用默认三条）：
   ```bash
   jpsub proofread output/sm114514.jpsub --instruct "统一称呼为「前辈」"
   ```
3. 校对完 `render` 生成字幕——校对本身不写 ASS。

校对加载术语表，把本批定稿译名作硬约束；失败批次保留原译文。

