# kym-tco

[中文说明](README.zh-CN.md)

Deterministic tooling for two agent workflows:

- `build-kym`: immutable source snapshots, KYM revisions, Markdown views, deltas, baseline approvals, and Target approvals.
- `build-tco-coverage`: approved-Target TCO models, evidence proposals, allowlisted verification, Coverage approvals, profile comparison, and HTML/JSON reports.

The CLIs never call an LLM. An invoking agent performs semantic synthesis; the tools enforce provenance, revision, approval, graph, vocabulary, and evidence boundaries.

## Install

```bash
uv tool install --editable .
kym --help
tco --help
```

Python 3.9+ is supported. Project data lives under `<workspace>/.kym-tco/<product-id>/`.

For a step-by-step Chinese guide covering both Codex Skills and CLI setup, see
[`docs/INSTALLATION_AND_USAGE.zh-CN.md`](docs/INSTALLATION_AND_USAGE.zh-CN.md).
For a beginner-friendly explanation of the KYM -> TCO generation principle,
see [`docs/KYM_TO_TCO_WORKFLOW.zh-CN.md`](docs/KYM_TO_TCO_WORKFLOW.zh-CN.md).
Contribution and security policies are in
[`CONTRIBUTING.md`](CONTRIBUTING.md) and [`SECURITY.md`](SECURITY.md).

## Recommended Codex workflow

Use the two bundled Skills for semantic work. Start a new Codex task with the
following prompt, replacing `<conversation-or-document-path>` with the path to
the input you want to analyze:

```text
$build-kym

Create a KYM from this product conversation.
- Product ID: <product-id>
- Workspace: <workspace-path>
- Input file: <conversation-or-document-path>
- First produce a reviewable KYM draft. Do not automatically approve a baseline or Target.

The agent must:
1. Save an immutable input snapshot.
2. Produce KYM JSON with source references, statement types, temporal status, and support status.
3. Render a Markdown view.
4. List conflicts, unresolved questions, and the source boundary.
5. Stop at "draft ready for review".
```

After reviewing the draft, send a new, explicit reply:

```text
Approve the current KYM revision as the baseline.
```

Review the Target separately, then send another explicit reply:

```text
Approve Target-<target-id>.
```

Only after both the baseline and Target have valid receipts can TCO work begin.
Start or continue a Codex task with:

```text
$build-tco-coverage

Using the approved <product-id> KYM baseline and Target-<target-id>:
1. Create a stable TCO feature coverage tree.
2. Write a TSP for every M node.
3. Create a Coverage proposal.
4. Verify repository evidence.
5. Report the Target profile Met, Gap, and claim ceiling.
6. Do not automatically approve Coverage.
```

After reviewing the proposal package, explicitly approve it with:

```text
Approve the current TCO model and Coverage proposal.
```

The Skills perform the semantic drafting and decomposition. They keep every
approval separate from the request that creates the draft or proposal.

## KYM template and Golden examples

KYM drafts use a fixed reader-facing hierarchy: `Customer` contains
`Customers / Users / Stakeholders`; `Product` contains `Info / Naming
Conventions / Scope / Exclusions / Business Rules / Documents / Problems
Unsolved / Standards`; and `Project` contains `Deliverables / Equipments and
Tools / Schedule / Team`. Required first- and second-level nodes remain visible
when empty. Machine provenance stays in JSON and source manifests; rendered
Markdown contains no HTML validation annotations.

## Direct CLI use

### Installed CLI workflow for external business repositories

The v0.4.4 candidate keeps source Skill manifests marked unreleased and uses a deterministic release overlay for exact released identities. External host checks pin both Skill manifests, file trees, and `SKILL.md` bytes. The overlay and rights packet are local candidate evidence only until a payload-specific rights receipt authorizes any external action.

An external repository needs the installed `kym`/`tco` CLI and the two Skills. It does not need this tool's `src/kym_tco/`, internal host registry, or source checkout. Skill invocation does not automatically run the deterministic host pipeline on arbitrary platforms; an operator runs it after both Skill candidate packages are ready.

1. Prepare a workspace-relative `source_input_manifest_v1`, then freeze and recheck its original bytes and source bytes:

   ```bash
   tco --workspace "$PWD" source-ledger build \
     --input-manifest .kym-tco/<product-id>/source-inputs.json \
     --output .kym-tco/runtime/source-ledgers/<revision>.json
   tco --workspace "$PWD" source-ledger verify \
     --input-manifest .kym-tco/<product-id>/source-inputs.json \
     --ledger .kym-tco/runtime/source-ledgers/<revision>.json
   ```

   Repeat `--input-manifest` for additional manifests. The ledger preserves every declared input and denominator; mismatched raw manifest/source bytes block `external-run`.
2. Inspect the host's actual Skill selection. Project Skills take precedence; a broken or incompatible project copy blocks instead of falling back to global. If the host cannot provide verifiable resolver attestation, write a review note and create a durable operator assertion:

   ```bash
   tco --workspace "$PWD" selection-record create \
     --build-kym-skill-dir <build-kym-directory> --build-kym-skill-source <project|global> --build-kym-reason '<selection reason>' \
     --build-tco-coverage-skill-dir <build-tco-coverage-directory> --build-tco-coverage-skill-source <project|global> --build-tco-coverage-reason '<selection reason>' \
     --operator-id <operator-id> --evidence-ref .kym-tco/runtime/skill-selection/selection-review.md \
     --output .kym-tco/runtime/skill-selection/current.json
   ```

   `operator_confirmed` records the operator's assertion; it does not claim CLI observation of the host UI. Use `--project-copy-exists <skill-id>` when that project copy exists. Run `tco host-preflight --host-profile installed_cli_external_workspace_v1 --skill-id <skill-id> --skill-dir <selected-directory> --skill-source <project|global>` for each Skill. Preflight checks identity only.
3. After both candidate packages exist, explicitly run `tco external-run` with both selected Skills, the raw source manifest(s), normalized ledger, selection record, candidate file refs, and a unique attempt ID:

   ```bash
   tco --workspace "$PWD" external-run \
     --host-profile installed_cli_external_workspace_v1 \
     --build-kym-skill-dir <build-kym-directory> --build-kym-skill-source <project|global> \
     --build-tco-coverage-skill-dir <build-tco-coverage-directory> --build-tco-coverage-skill-source <project|global> \
     --source-manifest .kym-tco/<product-id>/source-inputs.json \
     --source-ledger .kym-tco/runtime/source-ledgers/<revision>.json \
     --skill-selection-record .kym-tco/runtime/skill-selection/current.json \
     --output <kym-candidate-file> --output <tco-candidate-file> \
     --attempt-id <unique-attempt-id>
   ```

4. The returned `bundle_ref` is the CLI validation evidence bundle, separate from each Skill's candidate package. Check each candidate and bundle together using `tco --workspace "$PWD" external-consume-check --candidate <candidate-file> --evidence <bundle-ref>`. Only `consumable=true` means the exact candidate bytes match a passing deterministic bundle; lifecycle remains `candidate_not_approved`. Failures, unknown evidence, and retained partial outputs are not consumable. Inspect `.kym-tco/runtime/host-failure-records/`; use a new attempt ID after changing inputs or bytes.

To initialize a project directly from its repository:

```bash
cd /path/to/your/project

kym --workspace . init \
  --product-id <product-id> \
  --coverage-mode repo

kym --workspace . ingest \
  --product-id <product-id> \
  --source /path/to/conversation.txt
```

The project data is stored at:

```text
<workspace>/.kym-tco/<product-id>/
```

List all available commands with:

```bash
kym --help
tco --help
```

The CLI performs deterministic ingest, validation, diffing, receipts,
verification, and rendering. It does not interpret a conversation or generate
semantic KYM content by itself; use the two Skills above for semantic drafting.

## Version-pinned Skill distribution

For team use and reproducible results, select a specific release tag and use
the Skills committed in that tag. Do not copy an unversioned global Skill
directory between projects.

```bash
git clone --branch <release-tag> --depth 1 https://github.com/buccaneermethodology/bm-kym-tco.git
cd kym-tco

python3 tools/install_codex_skills.py \
  --source .codex/skills \
  --target /path/to/target-project/.codex/skills \
  --dry-run

# Install only the two generation Skills.
python3 tools/install_codex_skills.py \
  --source .codex/skills \
  --target /path/to/target-project/.codex/skills \
  --skill build-kym \
  --skill build-tco-coverage \
  --dry-run

python3 tools/install_codex_skills.py \
  --source .codex/skills \
  --target /path/to/target-project/.codex/skills \
  --skill build-kym \
  --skill build-tco-coverage \
  --install
```

The default operation is a dry-run. Installation creates only missing Skills,
verifies copied files, and refuses to overwrite a non-identical target Skill.
Repeat `--skill NAME` to install a selected subset; omit it to install every
repo-local Skill. A selected name must exist and may be specified only once.
Upgrading is an explicit new-tag selection followed by another dry-run and
installation; Skills never update automatically. A release tag, successful
tests, or an installer report does not create source/license authority or any
KYM/TCO approval.

## Candidate-only generation audit

After normal validation, maintainers and agents can run a read-only semantic
risk audit before asking for human review:

```bash
python3 tools/audit_generation_quality.py kym \
  --workspace <workspace> \
  --product-id <product-id> \
  --candidate <kym.json> \
  [--base <base-kym.json>]

python3 tools/audit_generation_quality.py tco \
  --workspace <workspace> \
  --product-id <product-id> \
  --model <tco.json> \
  [--coverage <coverage.json>] \
  [--base-model <base-tco.json>]
```

The utility writes stable JSON to stdout and never writes workspace artifacts
or receipts. Exit `1` means audit errors block candidate review readiness;
warning-only output exits `0` but still requires human judgment; contract or
I/O failure exits `2`. The report has no approval verdict. Schema validation,
an empty finding set, Golden similarity, or a passing verification command does
not approve a KYM baseline, Target, TCO model, or Coverage proposal.
Installed Skills carry a bundled wrapper for the same API, so they do not depend
on the target project containing this repository's `tools/` directory.

## Authority chain

```text
source snapshot
-> KYM draft
-> human- or bound-authorized-system KYM baseline receipt
-> human- or bound-authorized-system Target receipt
-> TCO model draft
-> Coverage proposal
-> allowlisted verification
-> human- or bound-authorized-system Coverage receipt
-> TCO Coverage report
```

A Markdown view, passing command, embedded status word, or model file cannot create approval.

## KYM commands

```bash
kym init --product-id <id> [--coverage-mode repo|not_evaluated]
kym ingest --product-id <id> --source <conversation-or-document>
kym inspect-legacy --input <legacy-kym.md>
kym validate --product-id <id> --input <draft.json>
kym store-initial --product-id <id> --candidate <draft.json>
kym render --product-id <id> --input <revision.json>
kym diff --product-id <id> --base <revision.json> --candidate <candidate.json>
kym merge --product-id <id> --base <revision.json> --candidate <candidate.json>
kym approve baseline --product-id <id> --revision <revision.json> --approval-ref <ref> [--approval-source human|authorized_system --approved-by <principal> --authorization <workspace>/.kym-tco/<id>/automation/authorizations/<authorization>.json]
kym approve target --product-id <id> --revision <revision.json> --target-id <id> --approval-ref <ref> [--approval-source human|authorized_system --approved-by <principal> --authorization <workspace>/.kym-tco/<id>/automation/authorizations/<authorization>.json]
```

Every approved statement has stable identity, type, temporal/support status, authority, and source/turn/line provenance. Baseline and Target receipts bind both the reviewed artifact and a source-closure digest covering manifest identity/content, snapshot digest, chunk IDs/refs/digests, and turn metadata. Old revisions are never overwritten. Conflicts and unresolved statements may remain in an approved baseline but cannot become approved Target requirements.

## TCO commands

```bash
tco init --product-id <id> [--coverage-mode repo|not_evaluated]
tco validate-model --product-id <id> --model <model.json>
tco validate-coverage --product-id <id> --model <model.json> --coverage <proposal.json>
tco verify --product-id <id> [--node <node-id>] --output <results.json>
tco approve-coverage --product-id <id> --model <model.json> --proposal <proposal.json> --approval-ref <ref> --approved-by <principal> [--approval-source human|authorized_system --authorization <workspace>/.kym-tco/<id>/automation/authorizations/<authorization>.json]
tco render --product-id <id> --model <model.json> --coverage <approved-coverage.json>
tco compare-profiles --product-id <id> --model <model.json> --coverage <approved-coverage.json>
tco diff --base <json> --candidate <json>
```

Reserved Coverage states are:

```text
unknown < not_started < design_only < schema_validator < test_bound < bounded_runtime < integrated_runtime
```

Projects may add states or change labels, but cannot change reserved IDs, ranks, or definitions. Passing verification only refreshes results; it never changes Coverage state. In `not_evaluated` mode, profiles report `N/A`, not `0/N`.

## Verification and automation boundary

Verification commands are registered in project config as `argv`, restricted cwd, timeout, node IDs, and allowed environment names. `argv[0]` must be an absolute executable path; the child receives only environment variables named by `allowed_env`, with no implicit host `PATH`. Coverage JSON cannot inject shell commands.

No scheduled automation is included in v1. Automation may rerun `tco verify`, `tco render`, and emit change reports. It must stop for semantic model changes, Target changes, Coverage proposals, authorization changes, or governance-checkout drift. It may create an approval receipt only when `--approval-source authorized_system` is paired with a workspace-local, pre-existing authorization that binds the system principal, Goal, product, scope, Targets, expiry, and approval-reference prefix; the receipt records that binding and is never labeled `human`.

### v0.4.7 详细阅读交付

两项构建Skill支持可选择的用途引导、TP/Mc/共享M详细展开与固定离线HTML/Markdown，逐行为解释证据适用性和最小下一步。见 [阅读流程](docs/KYM_TO_TCO_WORKFLOW.zh-CN.md)。候选检查与阅读质量通过不创建语义批准。


### 每M的努力、功能实现与质量（v0.4.9）

统一reader用三卡回答“做过什么、功能实现到多少、质量怎样、下一步做什么”：

- E：有证据的Session与具体贡献；同Session跨多个M时全局去重，计划不算已执行。
- C：按原始业务要求估计功能实现份额，未知保留未知；TP运行目标单列，拆验收点不增加权重，回归可以下调估计。
- Q：本M关键要求的适用验证、问题与风险，区分观察、报告、未运行和过期；默认不给综合质量分。

可沿用有明确完整绑定依据的旧观察，优先核对适用性；共享结果只支持其实际覆盖的职责。每M有逐要求、前后变化、来源及候选下一步，已移除M的历史贡献仍可查。固定离线样式与UTF-8安全来源阅读页保持一致，原Coverage与状态字段在详情中追溯。

使用当前版本配套的build-tco-coverage，按其[E／C／Q合同](.codex/skills/build-tco-coverage/references/ecq-assessment.md)准备候选输入，再见[reader工作流](.codex/skills/build-tco-coverage/references/reader-workflow.md)。这些是只读候选投影，不自动执行建议或创建业务批准。


## v0.4.11: Requirements, evidence, and pinned KYM handoffs

KYM distinguishes unique requirements from their memberships across targets. TCO presents evidence, gaps, and acceptance criteria for each capability. Use `tco package-candidate --source-kym-sha256` to pin the bytes of a stored KYM revision during a TCO update. Offline evidence pages provide line links, return navigation, and the raw downloads.

## v0.4.10：修订结论与逐条件证据阅读

本版把结论适用范围、当前/历史/争议、TP要求与能力的直接责任/必要支撑，连接到局部规则、条件、场景和观察。使用显式可选`--analysis-index`接入正常lint/package/完整reader；不带该参数时保持旧合同，不自动扫描旁路。

规则按父子层级显示，共享规则/能力正文唯一，多父和跨能力关系可回溯。局部证据只支持实际覆盖条件；父规则独有条件、未知和来源不足继续显示缺口，不把计划/转述当实际通过，也不改assessment.requirement_ids原义。

本版还交付受控Target来源context及共享能力完整阅读。正式分发两Skill与kym/tco CLI版本配套；工具/reader运行通过不等于业务、Target或Coverage批准。公开导出在source端跳过明确排除整子树，正式目标仍严格拒绝链接/未知文件；发行工具使用无链接的物理输出路径，不删除原测试证据取绿。
