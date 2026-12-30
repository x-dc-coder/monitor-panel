# 工程备忘录（Develop）

本目录属于工程文档扩展区，专门用于 AI 保留有价值的工程信息记录（如模块内部机制脉络、深水区踩坑笔记、复杂调试链路、历史评审与交叉审查报告等——即有长期参考价值、但不宜归入 `docs/engineering/{research,design,spec,runbook}` 四大受控模式的内容）。

- **无状态记录**：本目录文档**不需要保留记录状态**（严禁在文首写 `状态：draft/rfc/adr` 等过程状态字段），仅需在文首注明更新日期与涉及范围；
- **命名约定**：使用语义化 `<kebab-case>.md`，不强制四位数字编号，不纳入编号连续性检查。

## 备忘台账

| 文档 | 涉及模块 / Scope | 内容提要 | 更新日期 |
| --- | --- | --- | --- |
| [review-and-recheck-report.md](./review-and-recheck-report.md) | `monitor` | 技术方案 v1.0 的 t3 评审（阻塞项与修正项）及 v1.1 的 t5 复审结论（含 N1 修正与 DNS-01 插件核验） | 2026-08-15 |
| [arch-requirements-review-2026-10-20.md](./arch-requirements-review-2026-10-20.md) | `monitor` / `api` / `ops` | glm-5.3 与 Atria-Dawn 需求→架构符合度双模型审查（三档调整建议、服务器核实结果与触发条件） | 2026-10-20 |
| [cross-review-report-2026-10-20.md](./cross-review-report-2026-10-20.md) | `monitor` / `api` / `ui` / `ops` | glm-5.3 与 Atria-Dawn 代码级双模型交叉审查（21 项问题清单、PoC、测试盲区与当日修复落地记录） | 2026-10-20 |
