# 文档检查

本站用 perfect-docs 目标约束：事实只有一个 home，代码变文档跟着变。5 项自动检查在 CI 跑，违反即失败。运行：

```bash
.venv/bin/python tests/verify_docs.py
```

## 五项检查

1. **Links**：每个内部链接的文件存在、锚点解析得到。锚点来自标题 slug 或显式 `<a id="...">`。旧文档里的图片按所在目录解析。
2. **Cross-links**：Learn 与 Guides 里每次提及 public export（命令、参数、配置键、工作目录字段）都链接到 [Reference](reference/约定与入口.md) 的 entry；每个 entry 链接回 Learn。
3. **Coverage**：`jpsub/cli.py` 的 20 个子命令、`.env.example` 的配置键、代码里的参数，在 Reference 都有 entry；Reference 的 entry 都对应真实导出。
4. **Examples**：代码块必须显式标注语言（`bash`/`python`/`json`/`text`/`ini`/`console`）；shell 与输出块跳过编译检查，Python 块由项目类型检查覆盖。
5. **Redirects**：`urls.txt` 是已发布页面清单，改名/删除须在 `urls.redirects.txt` 写去向；旧文档正文归档到仓库根 `archive/`，`docs/` 根不再留跳转桩（直接删页 + 在 `urls.redirects.txt` 登记去向）。

## URL 清单与重定向

- [urls.txt](urls.txt)：当前全部页面。新增页面加入，改名产生 diff 供评审。
- [urls.redirects.txt](urls.redirects.txt)：离开清单的页面 → 新 home。锚点改名在新标题加 `<a id="旧锚点">`（服务器不能重定向 fragment）。

## 一个 home

概念定义在 Learn（每个概念一个二级标题 + 稳定锚点）；任务步骤在 Guides；导出做什么在 Reference。别处只写一行 gloss 并链接。术语拼写以 [GLOSSARY.md](GLOSSARY.md) 为准。旧文档正文已移到仓库根 `archive/`，`docs/` 根不放归档页，不再新增事实。
