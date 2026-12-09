---
name: build-kym
description: Build or revise source-traceable KYM JSON and product panorama HTML/Markdown from interviews, meetings, product or process documents, and optionally code. Use for drafts, revisions, actor classification, inference, conflicts, and candidate Target Profiles; not for TCO coverage, implementation evidence, or accepted state.
---

# Build KYM

先读[引导与用途](references/guided-generation.md)，复用上下文并询问关键未知。用户可选直接一稿。

## 默认产品全景与完整阅读

正式生成或更新默认交付[产品全景](references/reader-workflow.md#默认产品全景)。访谈、会议、流程和产品文档可直接作为来源。先读目标→要求→责任能力，再通过业务规则进入能力组与唯一 M 详情。起草前做[逐要求与责任检查](references/kym-reader-quality.md#逐要求与责任检查)，用本产品的场景贯穿全景，把具名未知留在实际影响的要求或能力中。

每次正式生成/更新按[阅读合同](references/reader-workflow.md)盘点全部实际TSP与步骤，细述对象、边界、目的及逐步输入/动作/结果，用树表和传统SVG交付。短prompt同样完整。正式reader声明`full_detail.v1`并在validate/render传`--require-full`；具体未知单列，旧稿标legacy。HTML必须逐级展示原始KYM每个节点（含空分支）；Business Rules内按TP→Mc→M组织导航，多个TP指向同一份M说明、流程与证据，原规则分组仍可展开。流程采用短纵主线、旁列分支、外缘回路；按阅读合同的可执行验收逐项核对。

## Preconditions

1. Run `kym --help`. If missing, fill placeholders in `references/doctor-cli-missing-report.json` and print the complete JSON to stdout only; this is environment diagnosis. Otherwise run `kym --workspace <workspace> doctor --product-id <product-id> --skill-dir <this-skill-dir> --expected-cli-version 0.4.11 [--output <report.json>]`. `ready` is not semantics or approval.
2. Choose a stable lowercase `product-id` and workspace.
3. Read [references/kym-contract.md](references/kym-contract.md) completely before drafting or validating JSON.
4. Read [references/kym-analysis-guide.md](references/kym-analysis-guide.md) completely for multi-actor, ambiguous, conflicting, inferred, or long-source analysis.
5. Read `references/kym-semantic-placement.md` completely for Product/Project placement, Naming Conventions, lint review, and pre-draft placement before any non-trivial KYM. The bundled reference is self-contained and applies to external workspaces. It keeps roadmap, taxonomy, protocol, Target, and lane concepts out of Business Rules. For Goal、Loop Goal、Stage Plan、执行计划或治理角色输入，also read `references/kym-reader-quality.md` before drafting.

## Workflow

### External business workspace handoff

Read `references/external-workspace-handoff.md` completely for installed-CLI source ledger, actual Skill selection, candidate handoff and external pipeline. Broken project copies block fallback. Only passing exact-byte bundles are consumable; candidate packages and CLI evidence remain separate and unapproved.

### Internal tool-development repository

When maintainers use this Skill in the tool's own source repository, retain its repo-local Supported Host registration and governance process. Those maintainer controls are separate from the external-workspace flow above and are not prerequisites for ordinary business repositories.

1. Initialize once:

   ```bash
   kym --workspace <workspace> init --product-id <product-id> --coverage-mode <repo|not_evaluated>
   ```

2. Snapshot sources with `kym ingest`; for visible chat, capture only verbatim in-scope turns.
3. Inspect legacy Markdown with `kym inspect-legacy`; findings are review inputs, not edits. Read manifests before chunks.
5. Before any write, gate intent: discussion, analysis, diagnosis, review, or design produces no KYM revision. A draft request produces candidate Target data only.
6. Classify source units as `product-domain`, `source-identity`, or `host-execution-metadata`. Exclude coding-host worktree/branch, global instructions, child-agent/session and model/tool/token budgets; retain Agent/Skill/CLI/LLM only as an explicit product capability. Then ledger authority/evidence, subject/predicate/purpose, statement/type/time/support, node/excluded neighbors, conflict/uncertainty/inference. Follow `source -> actor Who -> actor Why -> Product boundary/rules -> Project execution`.
7. Use the fixed `Customer / Product / Project` template. Preserve every required second-level node even when empty; do not rename, reorder, omit, or add nodes.
8. Separate source identity from Product actor: speaker/authority is provenance, not a role. Classify each actor once by its primary role: Customer pays/requests/accepts; Users directly use; Stakeholders govern or are affected/benefit. A supported product-direction decision maker is a Stakeholder; never infer a role from “User”.
9. Split mixed source text before placement. If one sentence defines a term and states a rule, create separate statements. Apply the remove-term test: if the remainder still says what must, must not, should remain, or when something happens, it is not only a Naming Conventions definition.
10. Draft complete `kym_model_v1`. Each statement needs stable ID, type, time/support status, authority, exact source refs, and node IDs. Mark non-explicit interpretation `support_status=inferred`; inferred sets need not be identical across runs.
12. Run the placement gate before topic branches. Put facts in `Info`, definitions/taxonomies in `Naming Conventions`, Target and claim boundaries in `Scope`, explicit non-goals in `Exclusions`, protocols/formats in `Standards`, roadmap/maturity/ordering in `Project/Schedule`, and concrete artifacts in `Deliverables`; keep ambiguous UI/API unresolved. Only implementation-enforced conditions, constraints, behavior, and failure boundaries may enter `Business Rules`. Business Rules用源支持的语义能力组组织，可用M编号/TSP解释供TCO对应；不是功能清单、Coverage树或复制示例标题。
13. Preserve conflict and uncertainty as `disputed` or `unresolved`; never invent consensus or treat `unsupported` as baseline.
14. 用户明确持久产品/用户TP后，须按已要求全读的[Target机器登记完整要求](references/kym-contract.md#target机器登记的完整执行要求)在新候选JSON登记并逐字段读回；上下文同意须真实独立来源审查和宿主显式采纳，不能靠自由文本正则或自写reviewed=true授权。登记仍是candidate。
15. 在 `coverage_mode=repo` 且配置 `evidence_roots` 时，于首个 candidate 前运行 `kym ingest-repo --product-id <id> --path <configured-relative-path>`；repo facts 必须保持 `externally_enriched` provenance、不得覆盖用户声明，冲突保持 disputed/unresolved。未配置 roots 才可明确退回 source-only。
16. Run the reader-quality pass in `references/kym-reader-quality.md`. Separate source-file snapshot/status, verified fact, proposal, Target, effect status and final verdict. JSON keeps statement refs; reader omits them. Inventory covers manifest/source/snapshot/content identities; content digest excludes `ingested_at` and matches closure/package. v2 shows Git/dirty/kind; v1 says not applicable. Drift blocks.
17. 按读者工作任务补充产品全景、白话解释与适用的实例化 G-W-T。盘点全部 TP 要求，检查每项是否有具名直接责任、必要支撑或实际缺口。分组、显示编号和标题只用于阅读，保留精确来源与稳定身份。示例只用于检验，不作为领域模板。
18. Run placement checks, then package once; revisions add `--base`:

   ```bash
   kym --workspace <workspace> package-candidate --product-id <product-id> --candidate <draft.json> [--base <base-revision.json>]
   ```

   It uses one validate/lint/audit engine and staged readback, emitting revision/delta/reader/inventory/evidence/lineage/index/manifest/checksum. Initial delta is not applicable; revisions bind a real delta. Failure emits no revision/reader. `completed` stays `candidate_not_approved`, `approval_status=not_requested`.
19. Use manual commands or `scripts/audit_candidate.py` only for diagnosis; same-engine calls are not independent evidence.
20. JSON is provenance truth. reader-facing Markdown contains no machine HTML comments and comes only from renderer/package. Require byte-identical rerender, bare `#`, ASCII/two-space lists, no NBSP/Tab/bold heading/trailing spaces; preserve empty nodes/inventory.
21. 从实际package artifact-index定位已写入的KYM revision，读回`target_profiles`并核数量、ID、label、objective、requirement_refs及来源绑定；交付JSON路径、digest和下游候选边界。预期非空却读回零、漏TP或只在reader出现时不得宣布TP登记完成。门禁失败保留完整draft/来源/错误，不能清空合法TP来凑包。Present revision, delta, conflicts, bounds and findings.
22. The terminal state is a validated candidate package plus rendered reader Markdown, artifact index, manifest, and checksum. 封包后按[完整阅读入口](references/reader-workflow.md#执行与完整性检查)运行配套 reader；以全景 HTML 为主入口，原包技术 Markdown 供回查。
23. For KYM-to-TCO Automation, hand off only candidate revision/profile paths and source boundaries to `$build-tco-coverage`.

## Hard Boundaries

- Do not call an external Provider or claim CLI-generated semantics.
- KYM可在既有树节点表达源支持或显式推断的能力分组与TSP，供TCO详细展开；不得创建独立TCO model、赋Coverage或运行实现gate。
- KYM分组与TCO默认直接对应，必要拆并说明理由；父级分解不成为Coverage分母。
- Draft, render, scheduled run, or passing gate is not accepted state. Do not create accepted-state artifacts from this Skill.
- Do not treat omitted optional inference as a defect; never label inference `source_supported`.
- Do not fabricate Why content, duplicate an actor to fill role branches, turn Business Rules into a feature list, or treat a capability as a concrete Deliverable.
- Do not equate Goal/Session/trial/plan with Target, merge verdict/effect axes, or call source-only status verified current state.
- Do not pad `Equipments and Tools` with roles, artifacts, or unnamed generic tooling; keep execution dependencies out of `Deliverables` and governance participants out of Customer branches.
- Source silence is not `N/A`: use an unresolved statement or leave the fixed node empty.
- Do not place capability maturity, roadmap, lane relationship, observation envelope, failure taxonomy, Candidate/Formal M1 terminology, or Target Lane definitions under `Business Rules` just because they are important. Route them through the placement gate; only implementation-enforced constraints belong in `Business Rules`.
- KYM, Target, manifest, snapshot, chunk/turn metadata, or source identity changes require a fresh validate/lint/audit/store/render cycle.
- Preserve earlier Target Profiles when creating a new revision.

## Output

Report paths, conflicts/questions, inference and gates. End at `draft ready for review` or `candidate ready for downstream preview`, never accepted state.

## 修订结论与逐规则场景阅读

涉及旧结论更新、TP能力关系或当前逐规则情况，必须先读[修订与共享context完整执行要求](references/revision-relations.md#修订一致性与目标贡献分析)及[规则场景合同](references/rule-scenario-trace.md)，保留全量条件/父直接义务、精确观察边和两套namespace；显式analysis-index不产生业务或Coverage批准。
