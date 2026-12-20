# <a id="debug"></a>用 debug 复盘一次运行

结果：定位时间轴/OCR 异常原因。

前置：[危险操作与调试](../learn/23-危险操作与调试.md#safety)。

1. 主页 ① 勾选「Debug 日志」再跑任务，或命令加 [`--debug`](../reference/共享参数.md#--debug)。
2. 看 `logs/debug-<日期>.log`（纯 JSONL，可 `jq` 过滤）：`extract params`、`trigger spans`、`ocr texts`、`ocr stitch`、`segment merged` 等阶段；`stage=ai evt=reply` 是每次 AI 回答的索引，完整原始回答在它记录的 `logs/debug/ai-<日期>-<run>-<序号>.txt`。
3. 拼接图在 `logs/debug/ocr_batch_<首帧名>.png`，看分隔带里的帧编号是否画对。
4. 超过 7 天的日志与调试图自动清理；`JPSUB_LOG_DIR` 可改目录。
