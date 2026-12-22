# Issue tracker：本地 Markdown

本仓库的 issue 与 spec 以 markdown 文件存放在 `.scratch/`。`.scratch/` 在 `.gitignore` 中，是本地工作记录，不进版本库。

## 约定

- 一个功能一个目录：`.scratch/<feature-slug>/`
- spec 是 `.scratch/<feature-slug>/spec.md`
- 实现 issue 一个 ticket 一个文件：`.scratch/<feature-slug>/issues/<NN>-<slug>.md`，从 `01` 开始编号，不要合并成单个 tickets 文件
- Triage 状态写在每个 issue 文件靠前的 `Status:` 行（角色字符串见 [triage-labels.md](triage-labels.md)）
- 评论与对话历史追加到文件底部 `## Comments` 标题下

## 当技能说 "publish to the issue tracker"

在 `.scratch/<feature-slug>/` 下新建文件（目录不存在则创建）。

## 当技能说 "fetch the relevant ticket"

读取引用路径的文件。用户通常直接给出路径或 issue 编号。

## Wayfinding 操作

供 `/wayfinder` 使用。map 是一个文件，每个 ticket 一个子文件。

- **Map**：`.scratch/<effort>/map.md`（Notes / Decisions-so-far / Fog 正文）。
- **子 ticket**：`.scratch/<effort>/issues/NN-<slug>.md`，编号从 `01`，正文写问题；`Type:` 行记 ticket 类型（`research`/`prototype`/`grilling`/`task`），`Status:` 行记 `claimed`/`resolved`。
- **Blocking**：靠前位置的 `Blocked by: NN, NN` 行。列出的文件全部 `resolved` 才算解除阻塞。
- **Frontier**：扫描 `.scratch/<effort>/issues/`，取未关闭、未阻塞、未认领的文件，按编号最小者优先。
- **Claim**：先把 `Status: claimed` 写盘，再开工。
- **Resolve**：把答案追加到 `## Answer` 标题下，置 `Status: resolved`，再把上下文指针（gist + link）追加到 `map.md` 的 Decisions-so-far。
