# 修订一致性与目标能力关联

## 适用入口

当生成或修订KYM，需要显式对账旧结论、当前上下文及TP要求与能力的关系时，使用本Skill配套的显式分析旁路。先核实际CLI帮助和Skill/candidate身份；只有支持`--analysis-index`的同源工具可执行该模式。全局旧工具不自动拥有candidate接口。省略参数沿既有入口执行，不扫描目录或自动发现侧件。新旁路失败必须保留失败，不退回旧模式伪装成功。

KYM旧schema保持不变。input-index、revision-relations body和registry均是独立新工件；新格式的字段以配套schema为准，禁止把它们塞进旧KYM/reader-detail或manifest的严格字段。

## 先分析来源，再写关系

每次先分离来源明确事实、未知、推断、权威、时间和适用对象。对旧结论逐项核主体、版本、run、输入集合、范围、环境、来源权威、观察时间与claim ceiling。后说或时间较新不自动覆盖旧结论。`run_comparability`必须有真实依据，unknown不通配。原旧记录保留可追溯。

`conclusion_reviews`使用稳定`disposition_id`，列真实old/new statement refs、各自原生context、依据和未覆盖范围；仅可retain、historical、superseded、coexist或disputed。正常新修订的实际语义变化和受影响入口必须显式对账，不能用空review/impact成功代替复核。`impact_dispositions`核本地能力、reader解释、规则/条件/场景/观察等实际登记入口。未登记的间接依赖仍须独立语义复核。

目标关系必须逐TP要求判断：直接承担该要求用direct；为完成该要求必需的前置/组成支撑用support并说明dependency_kind；仅相关、可选工具、同名或泛化有益不能冒充贡献。每条关系说明行为、理由、实际basis refs、contribution_scope和uncovered；缺直接责任或支持不足显式写gap。要求与能力没有同一statement ref不等于无贡献，必须读行为。一个M可服务多个TP，正文仍唯一，各TP链接同一能力；不复制M凑覆盖。

同一要求可在多个目标下出现。逐个目标判断贡献，并在正向表、矩阵、反向表使用同一目标与要求组合；一条边只在其登记目标内生效。直接责任尚未确认、贡献只覆盖局部或已有实施材料缺当前证据时，分别说明实际缺口。保留未分配能力，便于核对是否为其他目标服务。

## 显式捕获与归档

input-index列draft、真实base（如有）、relations、registry及可选rule_trace/model的FileRef。每个FileRef恰为path_scope/path/byte_sha256；所有路径必须位于允许workspace/product_root，不读取approval/receipt/authorization、Dashboard或KB truth等保护面。

sources.raw_artifacts只列manifest/snapshot/chunk；registry与观察证据不得伪装source。captures按role/kind/ref/alias_of列evidence、trace-detail或registry-source。registry_sources逐registry/current_context/context/entry列实际source_roles，不能让registry/relations自己或它们的别名自证。相同原路径复用须显式alias，禁止链式别名或同hash猜路径。上下文来源ledger只是捕获与追踪，不自动证明自然语言来源充分。

正常audit/package共享一次捕获原bytes；封包归档全部原件，保存original→archived映射、输入完整组合身份及单独output-binding。旧`kym-package-12hex`仅是locator；完整digest留output-binding，已有同locator或不同完整身份均硬拒，不覆盖空目录、文件或symlink。归一化只允许revision/base_revision/created_at，semantic字段变化要求重新分析，禁止原位改trace或模型。

## 两阶段规则与模型

relations-only不声称规则执行。relations-and-rules要求实际v3消费者，协议`kym_tco.rule_registry_context.v3`；禁止删字段降级legacy。input-draft当场审规则、条件、观察、证据role、精确观察条件边、处置及适用性，因尚无actual reader detail只跳过legacy阅读检查；不能伪造未来hash。trace原detail可0或1真实捕获输入。

reader-input必须绑定真实normalized KYM、actual detail与output-binding，outer先核实际包/checksum/artifact-index/归档和metadata-only差异；pure审计另行执行实际detail中的legacy归属。`check_scope=performed`只表示执行，不等于通过，更不等于人类批准。input投影不得调用完整render或阅读helper。

可选model必须显式捕获owning schema/product_id/source_kym_revision及原字节；无model不许tco_m。tco_m仅实际m1，Mc/policy不合格。模型source revision与归一化输出不符时硬拒，不自动改模型或新增模型生成义务。

## 命令与读回

```bash
kym --workspace <workspace> lint --product-id <id> --input <draft.json> [--base <base.json>] --analysis-index <input-index.json>
kym --workspace <workspace> package-candidate --product-id <id> --candidate <draft.json> [--base <base.json>] --analysis-index <input-index.json>
python <skill>/scripts/reader.py validate --workspace <workspace> --kym <actual-revision> --detail <actual-detail> --analysis-index <reader-index.json> --require-full
python <skill>/scripts/reader.py render --workspace <workspace> --kym <actual-revision> --detail <actual-detail> --analysis-index <reader-index.json> --require-full --output-dir <new-output-dir>
```

包成功后从artifact-index/output-binding取得actual revision，才生成actual detail和reader-index。reader-index引用完整同包归档与真实detail；不回写canonical包形成自引用环。阅读输出先staging，校验后无覆盖发布，失败不产生可消费成功目录。单一M正文、TP完整要求、direct/必要support/gap、旧历史与当前复核边界在Markdown/HTML保持一致。

所有成功仍是candidate_not_approved。projection.semantic_review=not_observed，matches只结构适用，planned不是运行、superseded不能隐藏新侧真实失败、unknown/not_listed不能升级支持。实际运行、来源权威、独立语义审查、人类批准、Coverage和发布各自需要独立证据。


## 修订一致性与目标贡献分析

涉及旧结论更新、上下文变化或TP与能力关联时，先读[修订一致性与目标能力关联](revision-relations.md)，逐旧结论/实际入口显式对账并区分direct、必要support和gap。新旁路仅在实际CLI支持时显式传`--analysis-index`；保存完整原件/角色来源与无环归档，最终reader绑定实际归一化revision。候选结构通过不表示当前结论或业务获批。

## 当前规则条件与场景阅读

需要恢复当前逐规则情况时，使用[规则与场景合同](rule-scenario-trace.md)及其严格七根trace伴随。先做全量local rule/TP关系/condition inventory，标明父直接义务，再从已有证据建立精确观察边；找不到就具名待核，不能固定每M两个场景或按材料条数造完整性。KYM陈述与TCO requirement_ids不同namespace，旧空映射不补写成通过。

正常显式analysis-index链使用共享context v3：input阶段无未来detail却执行完整规则audit，reader阶段核actual normalized/detail/output-binding且使用同BundleAudit的rule projection/同engine。新旁路和candidate身份不更新全局正式安装。完整TP要求、M自身规则、实现/验证轴、共享场景和安全来源均同源；unknown不通配、无证据不说未实现，候选支持/检查performed不产生批准。
