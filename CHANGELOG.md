# Changelog

## 0.4.12

- 联合交接时，KYM 检查、审计和封包使用同一份上版修订。读回时核对原件摘要。
- 项目与覆盖提案均未评估时，运行验证不适用。模型和覆盖结构检查、审计及候选封包仍须执行。未执行的验证不会计为通过。
- 拒绝在新交接中复用遗留的验证结果。直接调用验证命令仍拒绝空命令集。

## 0.4.11

- KYM 全景分别显示唯一要求和目标内归属，直接责任与必要支撑可双向回查。
- TCO 把每项能力的实际证据、缺口和下一步放进同源离线读面，原始机器报告保留在技术入口。
- 固定 KYM 时可为 TCO 候选封包指定源修订 SHA-256。修订身份或原字节不符会拒绝交接。
- 修复完整 TCO 读面对未评估提案遗漏必需条件时的误通过，以及 KYM 原树对含直属陈述分支的空标记。
- 离线中文证据支持按行定位、返回和原件下载，修复窄屏上长目标选项撑宽页面。

## 0.4.10

- 增加显式analysis-index正常链、修订结论范围对账和TP能力direct/support关系。
- 增加逐规则/条件/场景证据追踪、父直接条件缺口、多父及跨能力阅读。
- 交付受控Target来源context和完整共享能力阅读；旧无参数/requirement_ids语义保持。
- 修复公开导出对已排除测试目录的误阻断，保持选中来源和正式目标严格链接检查，投影与sidecar写前检查。
- 两Skill和CLI作为同一0.4.10分发，不产生业务/Coverage批准。

## 0.4.9

- 修复ECQ对合法相对模型名称与同内容别名的误拒；按发行源payload核验Skill，正常Python缓存不触发源漂移，源码/额外文件/软链接检查保持严格。

- 修复同句明确确认多个Target Profile被来源门禁误拒绝的问题，保留逐项标签和否定／待确认边界。

- 每M新增Session努力、功能实现覆盖估计与质量摘要、实际贡献及共享候选下一步；逐要求、直接前后与历史完整数据独立保留。
- 两Skill默认完整展开所有实际TSP与步骤，正式full_detail.v1采用--require-full；充分具体的来源原文可直接复用。
- 主阅读改用树形与中文表格，传统离线SVG保留全部分支/回路并支持图步跳转；取消JSON折叠及繁琐逐条件/前后技术对照。
- 明确原始要求分母、未知／回退、完整替代路径、每M验证适用范围与历史观察的精确闭包复用。
- 文本来源通过明确UTF-8的安全阅读页打开，保留原始字节和摘要；减少重复／晦涩说明，原Coverage字段保留详情。
- 扩充实际使用prompt与受控Markdown／日志来源输入；公开CI固定Ubuntu24.04并保留Python3.9—3.12矩阵。

## 0.4.8

- 修复能力移除两版后合法进展历史被误拒绝的问题，保留同对象关联及完整基线校验。
- 历史能力可筛选并追溯基线来源，保持当前能力分母、Coverage和新增事件计数准确。
- 增加真实CLI四快照正例及历史扩权、关联中断、祖先篡改等负例；保持现有v1格式与命令兼容。

## 0.4.7

- 两个构建 Skill 支持用途引导或直接候选、共享 TP/Mc/M 对应、固定离线详细阅读器。
- TSP、同源流程/IPO、必要设计图、逐行为证据适用性与最小下一步；新增已知低质量模式审计。
- 保留已有 CLI、模型 schema、workspace wire 与候选 authority；原始 CLI preview 继续提供。

## [0.4.6] - Prepared for release

- Make default tests reproducible from a clean checkout using explicit synthetic inputs.
- Preserve strict identity, coverage denominators, tamper checks and candidate-only outputs.
- Add CI guards against dependence on ignored local runtime data.
- Align CLI and both bundled Skill identities to 0.4.6.

## [0.4.5] - Prepared for release

- Add portable TCO contribution/progress references and preserve the full original Target Profile set.
- Repair version-matched test workspaces, archived evidence resolution, and report projection regressions.
- Replace arbitrary Skill link limits and brittle governance checks with scoped structural checks and synthetic negative fixtures.
- Keep strict Skill identity pairing and candidate-only KYM/TCO/Coverage semantics.
- Release preparation and local regression results do not grant redistribution rights or product approval.

## [0.4.4] - Unreleased candidate

- Add an explicit released-identity overlay for the two Skills while keeping source manifests marked `v0.4.4-candidate/unreleased`.
- Add an external-host profile pinned to exact v0.4.4 released Skill manifests, trees, and SKILL.md bytes; mixed, candidate, or modified identities fail closed.
- Add deterministic local public projection, package evidence, and a dynamic file-level rights ledger/receipt template. These remain candidate evidence and do not authorize publication or Skill installation sync.
- Align the CLI runtime version with package metadata at 0.4.4. KYM/TCO/Coverage outputs remain candidate-only.

## [0.4.3] - Unreleased candidate

- Add an installed-CLI host workflow for external business workspaces. The target workspace does not need the tool source tree or internal host registry.
- Add deterministic source-ledger, Skill-selection, host-preflight, external-run, and candidate-consumption checks with fail-closed handling for invalid or partial results.
- Make the two bundled Skills and end-user guides usable without the tool's development-only governance Skill or repository-local knowledge files.
- Preserve candidate-only lifecycle and keep semantic review, human approval, release authorization, and runtime validation as separate decisions.
- This is an unreleased candidate. It does not claim external rights approval, a published package, universal host automation, or approved KYM/TCO/Coverage results.
