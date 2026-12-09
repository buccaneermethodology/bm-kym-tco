# 固定离线阅读伴随合同

reader-detail是候选的阅读解释，原KYM/TCO/Coverage及ECQ来源仍为真源。保留原CLI包与技术预览，主入口统一为随Skill发布的reader.html，并交付reader.md、本地SVG和独立原始数据。使用固定navy/浅灰/白卡模板，不每轮重写样式。

## 默认产品全景

正式生成或更新 KYM 时，将可读全景作为标准完整 reader 的入口。适用于只有访谈、政策、会议纪要、产品方案或业务流程说明的任务，也适用于有代码的产品。先理解谁使用、输入和工作过程、得到什么结果。资料有例证时用一个有来源的例子串起来；推演例子明确为示意，信息不足说明缺什么。

- 首次出现缩写时解释它各回答什么。TP 问用户想达到什么结果，Req 问为了达到结果要兑现什么，Mc 问相关能力如何分组，M 问具体哪项行为由谁承担。领域里的同名词交代所属层次。
- 新稿的 reader-detail 写入可选的 `panorama` 内容。overview 用本产品的场景贯穿输入、处理、输出与交接，区分规则、观察与未知。requirements 按实际目标与要求成对填写标题、范围、用途、可观察判据及具名待确认项。首页分别统计唯一原要求和目标内归属。技术细项可指向同目标的上层要求，正文及原承诺均须保留。无已确认目标时使用空要求清单及实际已有能力，保留拟议目标的身份与来源。
- 按[关系合同](revision-relations.md#先分析来源再写关系)逐条登记有依据的直接责任、必要支撑和缺口。配套工具支持显式分析且有实际责任关系时，在正式入口使用该分析数据。证据或责任有缺项时，说明缺失对象和最小确认动作；没有同包关系数据的旧稿只展示已知范围及待确认关系。
- 生成顺序为全景、目标→要求→承担能力、Product / Business Rules 下目标→能力组→能力，再到规则、流程、证据及回查。以来源支持的业务语义划分能力组，无可信分组时明确待确认。共享 M 只维护一份详情，按实际业务树的顺序显示 M01 起的编号，链接继续使用稳定身份。
- HTML 顶部提供读者常用入口。要求、矩阵、M 反查与能力分组来自同一份投影，并以目标和要求共同限定关系。HTML/Markdown 均能查看原要求、原树、正反向责任和来源。窄屏可以按目标查看矩阵、横向滚动和用列表反查。
- 交付前从首页走通目标→要求→能力→原规则或证据，以及能力→服务的要求。结构检查覆盖空目标、同一要求在不同目标中复用、共享和未分配能力。语义阅读核对实例、每条责任贡献和仍有的证据缺口。工具或模板改版在实际桌面和窄屏复核筛选、展开、跳转、返回及宽表。

## 每次正式生成或更新都完整展开

用户只说“生成TCO”也执行以下要求，不要求用户补长prompt。先盘点实际节点和步骤，选代表能力确认表达尺度，再全量展开并逐M复核。用户要求直接一稿时照做，业务未知具体标出；只读解释旧稿不自动扩成重建。

1. 以实际输入递归建立清单：KYM/TCO命名空间、节点ID、实际TSP字段、全部M、步骤及条件边。共享和未分配M都在清单，不能只检查当前TP筛选结果；Mc不进能力分母。
2. 每个实际TSP都详细解释：Topic说明能力对象和动作；Scope说明边界、输入输出、适用条件和源支持的排除；Purpose说明为谁解决什么问题、为何需要。保留原值，解释不改原Scope。TCO有TSP的Mc/policy也展开；KYM无TSP的普通树标题不新造合同。全部M及KYM-only实际规则能力均须有三项解释，源缺项就列具体未知与最小确认动作。
3. 每一步写清输入、对什么做什么、得到什么结果，以及何时去哪个步骤。明确流程入口、结束结果或持续/停止条件；不按数组首项猜入口。不要仅复述标题、写“同上/详见/完成处理”，也不要为凑字数填通用段落。
4. source_refs绑定来源，inference列推断和根据，unknowns列缺哪项及确认动作。不能编造分支、来源、用户答复、运行状态或停止条件。资料不足可以诚实详细，不等于未实现或0%。
5. 正式伴随文件设置`reading_profile: full_detail.v1`，按同目录reader-detail.schema.json填写node_reading.kym/model、每M的entry_step_ids/entry_description/termination和每step的kind/inputs/result/source_refs/inference/unknowns；原字段完整保留。解释三项来源数组必须存在，不得全空冒充有据。全量审计完成后用`--require-full`验证和渲染。

## 树形、表格与传统流程图

HTML必须递归展示原始KYM的每个节点及原父子关系，包括Customer/Product/Project、无TSP标题、空分支、历史与未知；不能用能力摘要或有TSP的节点清单替代完整树。Business Rules内以TP→Mc→M组织阅读导航，原规则分组在同一分支仍能按原层级展开。目标语义仍属于Scope，导航投影不得把Target定义迁入canonical Business Rules。显示共享能力与未分配能力。TSP、IPO和步骤用中文字段表；E/C/Q先给量化和文字摘要，随后列真实Session努力、当前质量/缺口和最小下一步。不要把字典、数组或JSON代码块塞进任何主阅读折叠区。

流程图从同一process/transitions生成离线SVG：开始/真实结束用椭圆，处理用矩形，真实判断用菱形，箭头标条件。所有步骤、分支、回路和业务边守恒，多个真实终点都显示；持续流程不虚构终点。图节点和详细步骤双向跳转，Markdown引用同源本地SVG，不只交Mermaid代码。主流程用短纵线连接（按逐行实际节点高度留短间隙），条件分支放旁列，回路先经安全行间通道再绕节点区外缘；所有边均不得穿过非端点节点，尤其同排跨列回边和跳过中间步骤的分支。不能为每条普通前进边分配一条巨大侧轨。多个入口和真实终点都保留，不能把数组顺序当业务主流程。大图可滚动而不裁掉步骤、条件标签或边。共享M只生成一份详页及同源流程/证据，TP/Mc与原规则分组的多个入口都链接到同一个稳定M锚点；不在各TP下复制完整详页。

复杂分支给具体例子。必要Modeling/UI图只在有来源或显式推断且有助判断时加入；diagram.content保持安全文本，工具生成图，不执行HTML或脚本。全局问题只列一次，局部问题随对应M。

当前规则/条件的实现依据、验证、场景和判断当前证据所需的原范围/观察时间/复用依据，按[规则场景合同](rule-scenario-trace.md)恢复。其余逐历史要求进展、与上一评估相比、本M前后完整指标、逐要求前后指标和历史精确归属仍不在主阅读出现，也不换名恢复。原始数据、要求分母、历史及Coverage字段保持独立机器文件；原Coverage另用简明真实字段表展示当前轴与TP目标，不能用C功能实现百分比替代运行/验证状态。

## 输入、映射与逐行为判断

bindings绑定实际KYM及可选TCO/Coverage相对路径和原字节sha256。来源变化须重新解释、审计并绑定，不能只改摘要沿用旧结论。intake保留真实guided/direct方式、目的/读者、回答或假设和建议Profile。projections保留源支持Business Rules语义组至共享M的direct/split/merge关系与业务理由，不按Session机械建M。

逐行为判断保留behavior、evidence_summary、evidence_refs、applicability、next_action和acceptance：说明应证明什么、已有证据实际说明什么、还需最小动作和通过条件。共同证据/边界只显示一次，每行独有支持点仍保留。requirement_ids只引用本M真实要求，不能统一套“输入/输出合同”取代独立业务行为。gap_kind只是主要下一步，其他限制仍在证据/适用性中说明；先核旧证据，再判断是否重跑或补最小反例。

来源未确认时交付KYM-only完整阅读和proposed建议；已明确目标但工具尚不能建立合法打包上下文时保留完整draft中的TP和诊断，不回退清空数组。不伪造Profile或空数组TCO v4来凑包。KYM-only省略model/coverage，不能由KYM创造Coverage。Coverage缺失或not_evaluated时允许空requirement映射但解释原因、最小动作和判据，显示未评估而非0/N或缺实现。已评估时全部mandatory要求必须映射。

## 执行与完整性检查

```bash
python3 <skill-dir>/scripts/audit_reader_quality.py --kym <kym.json> --model <tco.json> --coverage <coverage.json> --detail <reader-detail.json>
python3 <skill-dir>/scripts/reader.py validate --workspace <workspace> --kym <kym.json> --model <tco.json> --coverage <coverage.json> --detail <reader-detail.json> --require-full
python3 <skill-dir>/scripts/reader.py render --workspace <workspace> --kym <kym.json> --model <tco.json> --coverage <coverage.json> --detail <reader-detail.json> --require-full --output-dir <new-directory>
```

真实未提供model/coverage时省略对应参数，不制造空文件。结构/绑定/已知简写模式/入口可达/条件/图守恒及穿框几何错误阻断正式交付；声明full也自动严格检查，不传flag不能降级。旧无profile文件仍可在明确只读legacy模式渲染并醒目标识“旧稿仅可读，未按新版完整阅读验收”；旧稿可读不等于正式full合格。

生成方还须逐M交叉核对：原scope的明确排除与解释中的待确认不能互相矛盾，来源沉默不能写成“不包含”；已有检查但缺逐条件绑定，不能概括成“没有检查结果”。这两项检查每次默认执行，不要求用户在prompt重复。

生成方逐M全量复核：TSP是否具体、每步输入动作结果是否清楚、图文同源无漏项、来源/推断/未知是否诚实、E/C/Q和行为判断是否可用于决策。报告实际检查与未观察项。字数、字段存在和相似度都不能单独证明语义正确；审计pass不能创建业务批准。独立审查按宿主/项目合同触发，普通出稿不因没有独立actor或Safari而拒绝生成候选。

工具profile/reader/Skill自身变更和发行须另做独立Validation/Semantic、隔离安装陌生项目前向及真实浏览器验收；这是维护者发布验证，不是业务项目每次出稿都重装工具或再造项目。公开权利和发行authority另按发布合同处理。

## 完整原树与共享能力的可执行验收

正式HTML生成后执行以下检查；校验通过仍不证明业务批准或真实浏览器观察：

- 原树递归清单与HTML节点清单逐项相等：节点ID、父ID、子节点顺序及statement_refs均守恒，每个原节点可逐级展开；空节点显示“未提供/空分支”而不被隐藏或虚构N/A业务结论。含空子孙的空父分支也必须递归。
- 在Business Rules内检查TP→Mc→M路径；原规则分组和节点原文仍可展开。未分配M可访问，无TP时诚实显示未登记，并保留完整树与候选建议。
- 按唯一M ID计数详页、流程和证据；多个TP到同M的href完全相同，指向唯一存在的稳定锚点。筛选任一关联TP后该M均可打开；片段直达应展开父级，零匹配/乱码片段不能使页面报错。TP/Mc不增加M分母。
- SVG按同源process/transitions核全步骤、条件边、回路、显式入口及真实终点，保留图步双向链接。选择含分支/回路/多终点的代表图实看：主纵线短、旁列与外缘回路可读，标签/箭头不压节点，视口不裁掉内容。
- 维护者执行`PYTHONPATH=src:tests python3 -B -m unittest test_s158_reader test_reader_full_detail test_s153_reader`；每次业务出稿直接执行上述清单与reader的validate/render，不要求业务仓复制工具源码或安装项目Skill。渲染后完整树/共享身份检查失败不得产成功full标识。

## 来源与E/C/Q

文本正文进入带 UTF-8 BOM、明确编码并转义正文的离线 HTML 阅读页。原件下载保留原字节及摘要，二进制保留原访问。含中文与空格的相对路径做 UTF-8 百分号编码。要求和完整树的来源链接用材料名及行号指向具体锚点。交付时从最终入口实际检查 Safari 中文链接、证据行、返回与筛选后深链。受限时保留静态检查与实际阻塞。

E/C/Q数据按build-tco-coverage的ecq-assessment.md整理。E仅真实有证据的Session努力；C主口径是功能实现覆盖估计，Q另报当前质量与资料边界。未整理/未接入不变零；需求本身不证明实现。每次Session更新保留旧快照和原始分母；前后逐要求/条件/归属仍由引擎计算并完整存独立数据，不搬回主阅读技术对照。多M共享候选下一步只维护一份，计划不计E，不自动执行。

```bash
python3 <build-tco-skill>/scripts/ecq.py validate --workspace <workspace> --assessment <ecq.json>
python3 <build-tco-skill>/scripts/ecq.py project --workspace <workspace> --assessment <ecq.json> --output-dir <new-data-directory>
python3 <build-tco-skill>/scripts/reader.py render --workspace <workspace> --kym <kym.json> --model <tco.json> --detail <reader-detail.json> --ecq <ecq.json> --require-full --output-dir <new-reader-directory>
```

需要且实际提供Coverage时加同一真实文件的--coverage。KYM-only不加--ecq；ECQ引擎随TCO Skill发布，不能从缺失/不兼容项目Skill静默切全局副本。主阅读和独立机器数据使用同一验证投影，来源未接入明确not_connected，不回写或批准原候选。建议动作不等于实施授权。

## 产品检查失败时仍提供完整候选阅读

模型/Coverage的结构、语义和原字节绑定通过，而产品verification失败时，继续完成未受阻的完整TSP、流程/IPO、E/C/Q、实际努力和下一步。在全局说明及来源链接中明确包未ready和真实失败。原失败和非零退出保留，建议动作不授权修产品；不得换常过检查或降低目标来凑成功，也不得从full_detail_checked推导包ready或产品通过。没有passing消费bundle时，不能写consumable=true；外部链路原失败仍保留。

若模型、来源、摘要或full门禁自身失败，保留诊断及草稿，不得产生成功full标识或用未知吞错。真实Coverage不得改not_connected来绕过错误；手工估计要明确尚未通过引擎，不能冒称ECQ计算成功。

## 显式分析阅读入口

按[修订分析合同](revision-relations.md)使用`--analysis-index <reader-index.json>`，索引只在实际package成功后建立并绑定当前revision/detail/output-binding及同包归档。无自动发现或失败回退。新模式要求full_detail与`--require-full`，仅向不存在的新目录无覆盖发布；归档来源、outer绑定检查与pure规则check_scope各保留证据。

## 当前规则与场景的统一阅读

显式relations-and-rules采用[规则场景合同](rule-scenario-trace.md)：M规则区只列local rule，完整TP要求在具体TP入口，M保留direct/必要support及条件贡献。零rule但有合法来源的实际M仍保留库存/未知，不由process捏造；eligible语义组候选不是实际M分母。实际reader-detail选中的组与子不重复计M，共享M一个正文。原始树另留真实挂靠，不把外部TP关系伪造成canonical来源。

每条规则展开全部必需条件及父直接条件，计划场景无观察也双向可达；实现/验证/转述/执行分开，旧空assessment诚实显示尚未绑定规则。条件、场景、观察及来源使用公共稳定anchor，TP四元目标键含具体TP，不能借同context/同hash/别观察或错role。全页一次场景正文、每M一次规则helper，Markdown/HTML同一projection及engine。

input-draft只做包审计：规则/条件/观察完整执行，legacy明确not_run_input_draft，render及helper拒绝。reader-input实际捕获normalized revision/detail/output-binding，旧trace保持原draft/可选原detail原字节；pure performed/FileRef配对不代替外层真实IO/full schema。旧无analysis行为保持，显式采用后漂移/未知版本/错误包不得降级。没有后继转移仅说明本图未声明，真实终止仍按来源确认。
