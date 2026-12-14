---
type: feat
scope: plugin
packages:
  python@aki-stock: patch
---

新增大盘工具 aki_stock__a_share_overview，并将慢查询 ack 改为不进入模型上下文；命令最终结果继续通过命令通道记录。
