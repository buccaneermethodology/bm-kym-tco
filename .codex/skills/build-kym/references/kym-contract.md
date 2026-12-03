# KYM Contract

## Authority and statements

`source snapshot -> draft -> validated candidate revision -> rendered reader Markdown -> candidate handoff`.

Every statement has stable `id`, `statement_type`, `temporal_status`, `support_status`, `authority`, exact `source_refs`, and `tree_node_ids`. `inferred` remains provenance-bound; external enrichment is a separate ingested source.

## Fixed tree

```text
Customer
├── Customers
├── Users
└── Stakeholders
Product
├── Info
├── Naming Conventions
├── Scope
├── Exclusions
├── Business Rules
├── Documents
├── Problems Unsolved
└── Standards
Project
├── Deliverables
├── Equipments and Tools
├── Schedule
└── Team
```

Keep fixed second-level nodes, in order, even when empty; do not rename or add them. Third-level nodes may follow source meaning.

Roles are exclusive by primary product relation: Customers pay/request/accept; Users directly use; Stakeholders govern or are affected/benefit. Source speaker/assistant/authority is provenance, not Product actor role; do not map “User” or a speaker name automatically. Do not repeat the same actor. A product-direction decision maker belongs in Stakeholders when governance is supported.

`Info` is context; `Naming Conventions` terminology/taxonomy; `Scope` included boundary; `Exclusions` excluded/later behavior; `Business Rules` conditions, constraints, behavior, failure boundaries; `Documents` source/reference artifacts; `Problems Unsolved` unresolved problems; `Standards` protocols/policies/formats. `Deliverables` are artifacts; `Equipments and Tools` tools; `Schedule` time semantics; `Team` roles/collaboration. Do not turn capabilities into deliverables or rules into feature lists. Business Rules可用源支持或显式inferred的语义能力组与M编号/TSP解释；它仍是KYM树组织，不创建独立TCO model或Coverage。TCO沿该对应详细展开，拆并需说明业务理由。

Naming root must not own statements directly. Apply the remove-term test and split mixed definition/rule text. Ambiguous UI/API stays unresolved. Source-silent interpretations are optional but must be `inferred` with authority and refs.

## Target, revision, lint

Target Profiles live under `Product/Scope/Target Profiles`; ordinary drafts keep `target_profiles=[]`, while revisions preserve prior profiles. Only current-source explicit enduring Targets open Profile generation. Each Profile needs unique `id`, source-supported `label` and `objective`, non-empty `requirement_refs`, `claim_ceiling`, and `exclusions`; never copy a label or paired structure from a shipped example. Store complete candidate revisions and retain superseded statements.

Only an unchanged validated-base Profile is preserved. New or changed Profiles need current-source Target authority, label, objective, and requirement text; otherwise `KYM_TARGET_PROFILE_SOURCE_NOT_EXPLICIT` blocks. Candidate output never self-authorizes.

Reader Markdown is deterministic output, never free-form model prose. Canonical form uses bare ATX headings, ASCII spaces, two-space list indentation, and byte-identical rerender; NBSP, Tab, bold-wrapped headings, noncanonical indentation, trailing double spaces, or byte drift block packaging.

`kym lint` is read-only/model-free. It preserves finding fields and adds `confidence`, `resolution_required`, `current_node_ids`, `suggested_node_ids`. Exit `0` clean, `1` deterministic error or strict high-confidence risk, `2` input/contract error. No lint/Markdown/test result creates accepted state.


明确集体目标来源：同一来源、同一句同一行中，用户肯定确认/采用/设定/划分的目标列表，可以逐项支持各自明确TP-ID与名称；名称可含TP-ID或仅业务名称。必须匹配各项声明头，不能从另项正文、下一句/行或另一来源借authority。集体否定/疑问/提议、组尾明确全组待确认不得放行；单项待确认只约束该项。label、objective与每条要求仍分别核原文支持，候选输出不自授权。不要求用户为迎合工具改写已有原文；失败时保留完整目标与原始来源并说明阻断。


## 对话确认与机器登记验收

用户明确长期产品/用户目标后，登记候选TP不等待实现、Coverage或业务验收。把TP写入新KYM JSON的`target_profiles`，让下游读取结构化记录；Scope保留目标语义，HTML只是投影。reader中出现TP、proposed_profiles有建议或文字说“已确认”，都不能代替机器数组。

原始用户确认是来源authority。直接明确用户Target声明及exact-base preservation继续走既有路径。对于“assistant具名提案→user明确采纳并要求据此生成”的上下文指代，不用自由文本正则决定采纳，也不合成用户未说过的确认句。按真实角色、顺序、完整原文和行范围保存snapshot；解释逐项记录完整六字段、adopted/not_adopted/unresolved及全部限定，实际独立Source/Semantic reviewer读取完整上下文和要求映射，分别给supported/contradicted/unresolved。仅actor名称不同、普通JSON或reviewed=true不能证明独立审查。

此条件路径使用reports中的`kym_tco.target_source_interpretation.v1`与`kym_tco.target_source_review.v1`双sidecar；严格schema随CLI分发。绑定完整candidate（只排除package生成的revision/created_at）、真实base、完整source closure及精确原文；review另绑定interpretation原字节。控制记录不能作为普通source、statement primary来源或新用户批准。宿主实际观察独立lane交付后，以该lane交付的精确review摘要及host evidence显式调用内部`adopt_host_review`建立不可变ReviewContext，再传同一共享package引擎；逐目标adopted且supported、无open blocker才准入。输入或记录漂移失效，其他原字段/来源/placement/Markdown/保护读取gate照常执行。该通道只核完整性，不认证actor身份，也不证明自然语言理解正确；trusted-host是明确前提。

使用`scripts/package_contextual_targets.py --help`查看便携包装入口；按实际全局`kym`解析出的runtime/解释器执行，不在业务项目安装副本、不静默切开发源码。它复用共享package函数，公开kym CLI参数与KYM/source manifest/package wire不变。cold CLI不自动发现sidecar。旧正式CLI缺少该模块时输出能力诊断，保留完整draft/TP与来源；Skill更新不等同CLI升级。没有实际独立核验时不捏造review，也不清空TP凑包或要求用户复述已明确意思。包只以既有artifact-index携带控制证据和窄输入信任说明，仍是candidate_not_approved、approval_status=not_requested。

可执行验收：

1. 在原始义务清单冻结预期TP ID和来源，直接来源按当前真实CLI运行`kym ... package-candidate`；上下文路径先完成上述实际独立审查，由宿主包装入口传同一ReviewContext贯穿audit、归一化及staging/readback。有基线绑定真实base。
2. 从`artifact-index.json`中定位`path_scope=product_root`的实际`kym/revisions/kym-*.json`，读回`target_profiles`；逐项与预期ID、label、objective、requirement_refs比较，六字段（含claim_ceiling/exclusions）逐项一致，数量相等且无遗漏。每个requirement_ref都存在并有真实来源，不拿HTML计数代替。
3. 读回package manifest，成功必须是候选状态且`approval_status=not_requested`。登记成功只允许下游候选预览，外部管线消费还须原有source-ledger/selection/passing bundle，不从数组非空推导consumable、Met或批准。
4. 任一合法TP丢失/变零时失败；门禁误拒时保留完整draft、原始来源和拒绝报告，不删TP、跳过门禁或伪造批准。报告实际运行的CLI/Skill版本和身份；Skill更新不能证明旧CLI门禁已升级。

维护者回归：`PYTHONPATH=src:tests python3 -B -m unittest test_s158_target_source_context test_s158_target_dialogue test_kym_collective_target_source test_s153_kym_projection`。它测试真实lint/package读回、原文不改和无approval，不能代替任意业务语义验收。

## 显式分析旁路

修订关系不扩旧KYM v1字段，采用[独立分析工件](revision-relations.md)及配套input/output/reader-index schemas。正常修订语义变化必须显式结论与入口对账。原件通过FileRef/role捕获，registry来源不能自证；包后output-binding绑定draft原字节与归一化实际revision，再生成reader索引，无自引用。省略参数保持既有模式，传参失败不降级。

## 显式规则场景伴随的兼容边界

规则场景trace为独立版本化候选伴随，不改变kym_model_v1、Target归属或TCO assessment.requirement_ids原义；精确shape与审计见[rule-scenario-trace](rule-scenario-trace.md)。load/freeze/audit/project/render的不可变字节和重放不是人类authority签名。原draft/可选原detail被归档，包后actual revision/detail另由output-binding证明三metadata-only转换和真实当前绑定，禁止原位改trace SHA追未来created_at。

通过显式analysis-index接入：lint使用--input，package-candidate使用--candidate，产品用--product-id；reader validate/render使用真实--kym/--detail和--require-full。index原件、registry/context/evidence角色、model可选身份沿单一capture/index合同，不自动扫描目录。无analysis旧调用不受影响；新公共context必须v3，不接受删字段退legacy/v2。输入审计成功不等reader full、语义接受、Coverage或发布权。


## Target机器登记的完整执行要求

用户明确持久产品/用户TP后，必须在新候选JSON的`target_profiles`登记，不能只写Scope正文、HTML导航或proposed_profiles。直接明确用户Target声明及原基线Profile沿用既有门禁；具名提案加上下文同意需按[Target来源与下游读回](kym-contract.md#对话确认与机器登记验收)生成原文绑定解释，由实际独立来源审查后通过宿主显式采纳的ReviewContext打包。不能靠自由文本正则或自写reviewed=true授权，不要求用户再次以固定句式确认。尚未明确或只有Goal/trial计划才保持空数组。label/objective/requirement逐字段绑定真实来源，保留旧Profile；登记仍是candidate，不代表Target实施或批准。
