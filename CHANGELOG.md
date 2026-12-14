# Changelog

<!-- qegg:release 0.1.4 -->
## v0.1.4 - 2026-12-14

### Features

- [`2bc58cf`](https://github.com/ABPolaris/aki_stock/commit/2bc58cffbd5e1ac48e5cbf1f4f50c3b54f55b812): 新增大盘工具 aki_stock__a_share_overview，并将慢查询 ack 改为不进入模型上下文；命令最终结果继续通过命令通道记录。

### Bug Fixes

- [`cbedb08`](https://github.com/ABPolaris/aki_stock/commit/cbedb08d63fb987c06c6820ac726243687e02f7f): 将单只与批量行情查询改为后台任务，并给整次查询设置 20 秒总超时预算，避免慢查询阻塞 NeoBot 入站消息处理。
- [`ac89ee5`](https://github.com/ABPolaris/aki_stock/commit/ac89ee5d04690d6c15a8ced4291bb53403c3b7cf): 补充ci门禁脚本

### Chores

- [`487e2a5`](https://github.com/ABPolaris/aki_stock/commit/487e2a5f213de214dc66bc07c9f81c26ef6f49d9): 修改版本跟踪的分支
- [`f4492a2`](https://github.com/ABPolaris/aki_stock/commit/f4492a2743c6ed46b5b3a4c343f392ea3b993028): 接入QuailEgg

**Full Changelog**: https://github.com/ABPolaris/aki_stock/compare/v0.1.3...v0.1.4
<!-- qegg:release:end -->
