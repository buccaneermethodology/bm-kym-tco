# 候选规则、条件与场景模块

本模块只分析外层交入的候选快照，不读取工作区、不访问网络/时钟、不调用 CLI，也不修改调用者输入。规则原文和 ID 来自 KYM statement；TP 整体要求通过 SP-044 唯一关系与处置 registry 的适配对象消费。结果不是 Coverage、Met、人类批准或独立验收。

## 加载与同源投影

唯一实现为随本 Skill 分发的 `scripts/rule_trace.py`，严格输入合同为 `references/rule-trace.schema.json`。模块只依赖 Python 标准库，不导入开发仓 `src` 或全局安装中的新模块。外层读取文件原字节并校验路径/来源权限后调用：

```python
trace = load_trace(trace_raw, expected_sha256=trace_sha256, schema_raw=schema_raw)
context = freeze_context(adapter_context)
audit = audit_trace(trace, context=context)
projection = project_trace(trace, context=context, audit=audit)
html_fragment = render_trace(projection, markdown=False, source_links=source_links)
markdown_fragment = render_trace(projection, markdown=True, source_links=source_links)
```

TraceSnapshot、ContextSnapshot、AuditSnapshot 和 ProjectionSnapshot 只持 bytes/string。load 拒绝重复 JSON key、非 UTF-8、非有限数、未知字段、错误枚举/namespace 和错误原字节摘要；传入的 schema 真正参与校验，不支持的 schema 关键字拒绝处理。schema 仅使用明确支持的 object/array/string 与 required/additionalProperties 等子集。

audit/project 使用时重新计算实持 trace/schema/context 摘要。audit.raw 绑定 trace/context/schema 摘要、findings、去重 evidence_bindings。project 重放真实审计并逐字节比较；错配为 `TRACE_AUDIT_BINDING_MISMATCH`（不是当前输入的真实审计），真实 error 为 `TRACE_PROJECTION_BLOCKED`（不形成成功阅读投影）。render 仅核所持 projection 的严格根字段、三项内外摘要和候选身份，不声称重新读过原 trace/context/schema。内部摘要不是 authority 签名，不能防止恶意调用者重造全部对象。

## 输入与外层责任

trace 有且仅有 schema、bindings、capability_rules、condition_inventory、conditions、scenarios、observations 七个根字段；每个条目拒绝未知字段。所有引用使用 namespace/id，规则为 kym_statement、条件为 rule_condition、场景为 reader_scenario、处置为 conclusion_disposition、能力为 kym_node/tco_m、目标关系为 target_relation。既有 assessment.requirement_ids 仍属于当前 M 的真实 TCO coverage requirement，空数组保留历史未绑定主题，不猜规则映射。

context 根字段为 kym、capabilities、input_bindings、resolved_evidence、relations、observation_contexts、current_context_ref、dispositions、legacy_assessments。capabilities 是 id → `{namespace,source_statement_ids,coverage_requirement_ids}`；KYM-only 不制造 model/Coverage，TCO 能力/要求须有真实 model 绑定。input_bindings 与 resolved_evidence 必须由外层真实读回，不能从 trace 自述填入；纯模块只比较集合/摘要，不声称执行本地读回。

关系对象含 analysis_binding、requirement_ref、capability_ref、relation、basis、source_refs、contribution_scope、uncovered。处置对象含 analysis_binding、decision、statement_refs、covered_condition_refs、observation_context_ref、applicable_context_refs、basis、claim_ceiling。未交付 registry 可明确为空并保持未决；不得为测试临时 stub 声称公共链已集成。mapping 的 not_reviewed 明确表示适用性未核。

原挂靠陈述必须完整解释为本地规则、整体目标要求或未决；proposal 和真正整体 requirement 不能成为局部规则。内容归属与目标关联边分开：既有合法本地 rule 可同时被 TP requirement_refs 引用，也可有回指自己的目标关系，不能仅凭 TP 引用取消本地身份或重复计数；重复本地定义/跨能力归属仍拒绝。未决不能与已分类状态并列。原树与历史 JSON 保留，模块不删除 statement_refs。场景只有一个实体，可检验多个条件；流程步骤和 assessment 不是场景别名。

## 条件完整性和证据边界

condition_inventory 是此版本冻结分解清单。父规则取必需后代条件与直接条件的并集，按条件 ID 去重；跨 M 子规则必须有显式 rule_dependencies、来源和实际贡献关系，不能凭同 TP 拼接。父规则直接条件缺失、悬空/错 namespace、循环、清单不符均有具名错误。自身或任意必需后代的来源推断、具名未知、条件来源缺口及未建立具名必需清单，会沿全部必需父级传播；全部已命名条件有支持也不能消除此类完整性缺口。投影保留原 source_refs/inference/unknowns 和具体来源核对动作，双格式展开显示，不能只留一个不可解释的代码。作者同时改清单与条件时，结构检查无法证明自然语言义务未漏，仍需冻结预期差异与独立来源审查。

实现依据与验证结果分别投影。unknown（未知或待核）不变零或未实现；evidenced（已定位实现依据）只有相应实现证据在外层实测集合中且摘要匹配时才可消费，仍不能推出运行通过。空引用、未读回或错摘要保留作者 implementation_claim，但可消费 implementation_state 为 unknown，并在投影和阅读说明具体原因。confirmed_absent 保留原声称，但在机器无法证明独立缺实现 authority 时回到 unknown，并给“缺实现权威待核”警告，不把任意文件存在当作独立确认。

planned 显示未执行，reported 保留报告属性并待核，executed/independent_judgment 仍需已读回证据及处置覆盖的具体规则条件。证据与观察须匹配主体、版本/运行、输入、环境、权威和声明上限；当前适用处置只覆盖其明列条件，不扩散到同规则其他条件。旧环境、历史/被接替/争议处置保留原记录并限制当前支持，不按最新时间或多数决定。历史/接替 decision 的字面值不能消解当前失败；只有分析绑定、规则条件、实际观察身份、处置依据/声明上限和当前适用连接均有效时，才允许该处置从当前冲突集合中移除记录。无效、缺失或未核处置保留未决冲突或阻断，不能显示为当前支持。合法历史处置仍可保留，不一概拒绝历史记录。自然语言依据与上限是否蕴含目标范围仍需独立语义审查，不要求两个不同粒度的合法上限文字逐字相同。

观察与当前上下文的七项原始事实、原结果、逐条件支持范围、处置 decision/basis/覆盖范围/分析绑定、未适用理由，均进入同一投影，并在条件与场景中展开为中文说明/事实表；不猜拆 version_or_run，不把 context ID 当作事实本身，也不把 JSON 原块塞进阅读。原 pass 与当前适用性分开。当前同范围 pass/fail 无合法消解时显示 conflicting（存在未决冲突）。

验证标签只有 not_mapped（未建映射）、not_run（未执行）、evidence_pending（证据待核）、applicability_pending（适用性待核）、supported_within_scope（仅指定范围有支持）、failed_within_scope（指定范围失败）、conflicting（存在未决冲突）。它们不是产品通过或 Coverage 接受态。summary 只计唯一实体和具名条件缺口，不算比例。复制观察映射不增贡献；同证据两独立观察不因 digest 相同被合并。

## 阅读与安全

HTML/Markdown 消费同一 ProjectionSnapshot，不分别计算状态。能力和场景只生成一个实体，父规则对后代条件使用回链；条件与场景双向跳转。条件到场景的索引来自 intended_condition_refs，独立于 observations；零观察或部分条件尚无观察时，计划场景仍可从条件进入再返回，并明确未执行，不制造结果或证据。重复意图只生成一份导航，不增加贡献。未决归属陈述在独立区保留 ID、原文、来源、待核理由和最小下一步，不猜 local/direct，不因空 registry 隐藏原挂靠内容。文本安全转义，不执行输入脚本。source_links 的普通字符串键是证据原路径，值只接外层已经验证的安全本地来源页；缺链接显示未接入，不猜 URL。

目标要求仍由外层 TP 模块完整展示。其链接使用不同类型的键 `('target', 'kym_statement', requirement_id)`，值为外层核验过的相对页面（可选 `#anchor`）或本页 `#anchor`；不能用可能与真实证据路径相撞的字符串类型前缀。普通证据链接不带 fragment；两种链接均拒绝 scheme、netloc、query、路径越界、控制符和注入字符。模块不推导 TP 锚点，缺映射显示“目标链接待公共接入”。该内部映射澄清不增加函数参数或公共 wire；真正 TP 双向接线仍由后继公共 owner 验证。

外层负责真正读取/复制原始证据、来源页编码、package/index/lineage 同一性、staging 与公共 reader 接线；本模块不能证明这些步骤已执行。

发行收编、pyproject 显式文件清单、portable manifest、共享 reader/CLI/package/KB 更新均由另有租约的 owner 处理，新增文件本身不代表已纳入正式发行。不得要求消费项目复制 Skill 或在项目 venv 重装 CLI。

## 共享消费者第二版

旧九字段 context 是 `legacy_local_v1` 局部兼容输入；正常公共 analysis 链必须由公共 owner 的 `build_shared_rule_context` 从同一 CapturedBundle、真实 relations analysis/context/audit 与 trace snapshot 构造新输入。该 factory、真实文件捕获、保护面、归档映射、output-binding 与 normal reader 接线均不在本纯模块内。单元测试可以模拟已审形状，但不能因此声称真实 producer 已采用或正常链已运行。

共享根字段有且仅有 context_protocol、analysis_set_id、product_id、kym、capabilities、input_bindings、resolved_evidence、evidence_roles、relations、observation_entries、observation_contexts、current_context_ref、dispositions、legacy_assessments、entry_registry。protocol 必须为 `kym_tco.rule_registry_context.v2`，产品与 KYM 一致；未知版本、额外/缺失字段或去掉 protocol 后仍带新字段均拒绝，不能删字段转交 legacy。集合身份及实际 producer/registry 是否属于同一捕获快照由公共 factory 证明；纯模块保留身份和绑定，不冒称读取过这些原件。

observation_entries 按真实 reader_observation ID 保存来源、能力、原上下文、支持范围、condition_refs、basis_refs 和 `{role,sha256}` 集合；每条处置保留 old/new 来源及原生 context、明确新侧 observation_refs、逐 observation-condition-role 边和 conclusion_side。模块核对当前 trace observation ID、condition、capability、实际 entry、来源、covered 集合、原上下文和证据角色；每个 role 的原 path/sha 必须同时匹配捕获 map、实际 entry 与本 observation.evidence_refs。相同 hash、相同 run、同一个处置覆盖两个条件，都不能借给另一个观察或另一条条件。重复 ref/role/边、未知来源和冲突公共入口拒绝。

原生 observation context 保留 subject、version、run_id、input_ids、scope_ids、environment、authority、observed_at、claim_ceiling、run_comparability。输入/范围为 null 或未知比较状态时不作为通配；版本和 run 不压成显示字符串再作判断。比较先检查所有可判定轴的明确矛盾，mismatch 优先于其他轴的 unknown/null；只有不存在明确矛盾而仍有未知时才返回 unknown，全匹配才返回 matches。相同 run 不借未知跨 run 声明；不同 run 只有明确 same_closure（相同闭包）且有真实来源依据才可作结构候选，different_closure（不同闭包）或 unknown（未核）不升级。模块消费生产方已核的 matches/not_listed/mismatch/unknown：matches（结构范围可比）仍须具体边、实证据和原执行结果；not_listed（未列当前范围）/unknown保留观察待核；显式 mismatch（范围矛盾）或已列当前却原生环境等事实矛盾阻断。没有当前上下文时可用 not_reviewed，并保留无观察的计划草稿，不伪造事实。

新侧只有有效具体边、明确新侧名单和当前 matches 时，才按原 execution_kind/result 判断支持；superseded 表示旧侧被接替，新侧 pass/fail 仍是各自原结果。shared disposition 的 basis 与 claim_ceiling 必须是去空白后非空的文本；非文本对象、空串或纯空白在进入处置有效性判断和投影前阻断，不通过对象字符串化或渲染崩溃假装安全拒绝。旧侧 historical/superseded 只有在旧来源/context/边/role合法，且同一条件确有同处置的新侧已执行或独立判断观察时，才能退出当前冲突候选。planned、缺新侧观察/边、unknown side、未核处置不能隐藏旧 fail；旧记录始终保留。只有一份状态聚合与一份投影，不为共享模式另造 current/pass 账本。

公共 entry_registry 采用数组 `{entry_ref,anchor}`，anchor 是 `a-` 加 SHA-256(namespace + NUL + id) 前20位。实际 M 保留 kym_node/tco_m；业务 rule 的 UI 入口用 rule/原 statement.id，来源身份仍是 kym_statement；条件/场景/观察分别 rule_condition/reader_scenario/reader_observation。实际实体的缺入口、重复 ref/anchor 或错误摘要拒绝。共享输出不拿 legacy 的 trace 私有锚点冒充公共入口；观察的公共正文锚点只在所属场景生成一次。

共享 TP 链接键为 `('target', tp_id, 'kym_statement', requirement_id)`，值必须含与 relation.target_entry_ref 完全一致的公共片段。target_entry_ref 为 `reader_explanation:tp-requirement/<TP>/<requirement>`，必须属于实际 TP requirement；同一 q 位于两个 TP 的链接不能互借。缺链接、错片段或在共享模式使用 legacy 三元键均拒绝完整渲染；TP 完整正文仍由公共 reader owner 生成。legacy 三元键和可选片段的局部行为保持。

共享 ProjectionSnapshot.raw 在旧根字段上增加 context_protocol、analysis_set_id、product_id、entry_registry；render按mode核精确根与内外摘要。保留完整 `render_trace`，并提供两个仅选择同一投影视图的 helper：

```python
render_capability_trace(projection, capability_ref, *, markdown, source_links)
render_scenarios_trace(projection, *, markdown, source_links)
```

能力 helper 只输出选定 M 的规则/条件/目标关系与未决说明，不生成第二个 M wrapper 锚点；公共 reader 在唯一 M wrapper 内组合。场景 helper 全页调用一次。完整render使用同一writer组合，三入口都不重算状态。条件与场景使用同一公共锚点双向回链，公共守恒 gate 仍要在真实组合输出中核目标正文存在；纯模块的 registry/link 检查不是浏览器或正常包成功证据。

## 确定性验证入口

局部唯一测试 authority 是 `PYTHONPATH=src:tests python3 -B -m unittest test_s160_rule_trace`，BDD companion 仅链接该命令，不保存第二套结果。测试以实现前冻结合成来源/预期为依据，不能倒推 oracle。该命令的通过不等同完整 AC、真实 before、消费侧 15 能力、正常入口、浏览器或独立终验通过。

## 公共第三版的两阶段纯消费者

正常新公共 analysis 链采用 `context_protocol=kym_tco.rule_registry_context.v3`。上节第二版与旧九字段输入保留局部兼容；公共 wrapper 必须由同源捕获 factory 构造第三版，不能降级逃过阶段门禁。第三版完整保留第二版根字段，只增加 `phase_contract`，该对象恰含 `phase`、`reader_binding`、`legacy_check_mode`。未知 protocol、未知阶段、缺字段、额外阶段字段均拒绝。公开函数、四类快照及两个 helper 的签名保持。

`input-draft`（原始输入草稿）要求 `reader_binding=null`、`legacy_check_mode=not_applicable_input_draft`、`legacy_assessments=[]`，不得带 reader-kym、reader-detail、output-binding 三类当前阅读绑定。规则、条件、场景、观察、来源、证据角色、精确观察条件边、结论侧与原生适用性使用同一分析流程当场检查；缺 detail 不豁免这些检查。

第三版 trace 必须恰有一个原 draft 的 `kym` 绑定和一个原分析的 `relations` 绑定；`detail` 允许零或一个已实际捕获的原 detail，`model` 允许零或一个实际模型绑定。context 中四种原输入的 kind/path/sha256 必须与 trace 对应；原 trace 的原字节不在包后重绑。有原 detail 也不把它当作当前 reader detail。legacy 与第二版的原 detail 强制要求保持。纯层仍拒绝无 model 绑定的 tco_m 或 TCO requirement 声明；真实模型内容、m1 分类、product 与 source_kym_revision 必须由外层 owning schema/factory 校验，不接受“已验证”标记替代原件。

`reader-input`（当前阅读输入）要求 `legacy_check_mode=required_reader_input`；`reader_binding` 恰为 normalized_kym、detail、output_binding 三个 FileRef。每个 FileRef 恰含 path_scope/path/byte_sha256；normalized_kym 只允许 product_root，detail 只允许 reader_input 或已捕获 product_root，output_binding 只允许 package_dir，路径必须安全，SHA-256 必须是完整64位小写十六进制。context.input_bindings 分别用 kind=reader-kym、reader-detail、output-binding 各登记唯一一份相同 path/SHA，不以原 detail、同名路径或重复 kind 代替。这些是纯层形状与配对检查；实际 raw、scope root 解析、包/index/checksum/lineage、原 draft 到 normalized 的 metadata-only 差异、完整 detail schema 与 detail 绑定 normalized 的事实，仍由外层实际读取并独立验证。纯层不为此增加自述成功字段。

第三版 audit.raw 和成功 projection 都显式保留 `phase` 与 `check_scope`；后者恰含 `rule_condition_observation_audit`、`legacy_assessment_audit` 两字段。上下文有效且完成分析时，前者为 performed（已执行）；后者 input 为 not_run_input_draft（输入草稿阶段没有执行），reader 为 performed（已执行）。performed 不表示无错误，更不表示外层实际文件合格、整体 pass、Met、Coverage 或人类批准。上下文在形状门禁即被拒时，两项诊断为 not_run_invalid_context（无效上下文，未执行完整分析），未知阶段记为 null，不产生成功投影；这些诊断不能当作 reader 结果。

phase_contract 纳入 context 原字节摘要，audit/projection 继续绑定该 context 身份及真实重放的 audit 原字节。input 的审计不可复用给 reader；错误审计不能形成成功 projection。input 可以 project 作为包内结构审计证据，但完整 render_trace、能力 helper、场景 helper 都统一以 `TRACE_PHASE_READER_REQUIRED`（必须是已执行 legacy 审计的 reader-input）拒绝 input 投影。reader 的三入口继续选择同一投影，不重新聚合状态或新增批准根字段。

`tests/fixtures/rule-trace/phase-v3` 保存来源先行的阶段预期，以及与纯层绑定相符的实际合成文件字节。它们没有构造真实公共 factory/正常包，不是完整 KYM/detail schema oracle。外层工作仍须用实际 capture、当前 detail、metadata-only 差异、完整模型、正常 CLI/package/reader、来源归档与浏览器证据验收。
