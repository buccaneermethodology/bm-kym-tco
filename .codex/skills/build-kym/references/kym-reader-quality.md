# KYM Reader Quality And Execution Projection

Use for every formal KYM after the source ledger and before validation. The execution projection also applies to Goal, Loop Goal, Stage Plan, and governance-heavy input. Improve reader usefulness without relaxing provenance or candidate-only boundaries.

## Time and authority

Classify status as **source snapshot** (ingested file statement), **verified current fact** (separate current evidence), or **candidate/proposal** (requested future state). With one Goal file, say source-only and do not call it current.

## Node pass

- **Customer** answers who benefits and why; Builder/reviewer/source speaker is not automatically a Product actor.
- **Info** states product/experiment and source boundary. **Naming** defines terms only. **Scope/Exclusions** hold maximum claim and non-authorizations.
- **Business Rules** group required/fail-closed/separated behavior under a semantic parent; preserve constraints. **Documents/Problems/Standards** hold materials, questions, protocols.
- **Deliverables** concrete outputs; **Tools** named tools; **Schedule** order/dependency/pause-resume; **Team** execution, authority, review, independence. Leave source-silent nodes empty.
- **Target Profiles** answer enduring user/product value. A Goal or trial is evidence for a Target, not automatically the Target itself.

For controlled experiments, keep effect status, functional/safety/claim acceptance, and final verdict separate. Preserve mode, approval, no-write, non-promotion; never generalize one bounded result into generic, semantic, production, or approval authority.

Before render, ensure populated nodes answer their question with source-supported text, key Product branches have plain language, verification gaps remain explicit, and Target candidate/approval boundary is visible.

Reader Markdown is renderer-owned: bare ATX headings, ASCII spaces, two-space list indentation, no NBSP/Tab/bold-wrapped headings/trailing double spaces, and byte-identical rerender. A model must not hand-format or post-process the rendered reader.

节点标题使用简短完整的语义短语，不截正文，不重复整句；正文解释条件、行为和必要实例。先检查固定reader质量与源对应，不把byte-identical rerender当语义或阅读通过。

## 面向读者的证据说明

先说明对象和证据实际覆盖的行为、版本与使用范围，再写当前缺什么、谁可以确认、怎样算查清。计划写成具体预期，要求写成可观察判据，已发生结果注明来源。历史报告只引用它实际检验的行为；本次适用条件未知时，列出需要对照的对象、范围或环境。保留原报告、时间、处置和证据结果供技术复核。共用说明可写一次，每条独有的限制明确保留。

逐条检查读者是否能仅从当前行回答自己要做什么、怎么判断结果。资料沉默时指出需要补的具体信息。处理长期范围、临时项目任务或产品中同名术语时，保留各自的归属和语义。数字、历史通过及已经分配责任分别只支持其有据的结论。

## 分析阅读质量

启用[显式分析](revision-relations.md)时，同一投影驱动Markdown和HTML：TP完整要求可见、direct/必要support/gap区分、M正文唯一，历史/未来/争议与当前复核不混。matches或检查performed均不是pass或批准；原旧失败与未覆盖条件保留。actual detail绑定实际normalized revision，读取包内归档后可复核来源，不能只看draft。

## 逐要求与责任检查

- 根据实际目标和原要求做清单。核对目标身份与授权、原句和出处，以及要求所在目标。分别数唯一 Req 和目标内归属。同一 Req 可服务多个目标，任一归属仍需复核该目标的条件。技术细项只有原来源表达父子关系时才附到主要求。
- 每条要求写出可观察结果。直接边解释该能力交付哪一段结果，支撑边说明它给直接责任者提供哪份材料、先决条件或检查。写出尚无人承担的行为及核对动作，并保留无归属的能力。用动作说明分工，避免把要求原句或边的动作复制成承担范围。先从 Req 找到 M，再从 M 反查所有归属。
- 用本产品的一次代表情境串起输入、处理、输出和交接。标明哪些来自已有规则、哪些实际发生、哪些仅作示意。给关键判断一个有名字的正向情境和一个失败或停止情境，写清触发条件、预期和来源位置。若没有当次观察，说明需要怎样确认。
- 逐条读回标题、判据、关系理由和下一步。流程或证据不同却出现相同的下一步、理由或状态句时，返回原来源补足独有含义。全局边界只解释一次。原值、限定和证据原字节保留在完整树、来源阅读或技术附件。检查中文来源的具体行、返回路径、筛选后的深链和原件下载。

## 当前规则、条件与场景质量

按[规则场景合同](rule-scenario-trace.md)逐全部实际M检查：自身rule和TP完整要求分区；零rule M及提案/未决可见；所有必需条件/父直接条件有映射或具名缺口；场景与条件双向且共享M/场景唯一；来源原文、安全页及role字节相符。实现依据、原结果、适用性和处置不同轴，不从pass字样/空引用/计划/旧环境/已有代码推整体通过。

专门试漏父独有条件、删必需条件、错命名空间/跨M无贡献、同context借观察、复制场景增贡献、无证据pass和无效historical隐藏失败等负例。实际确认桌面/窄屏可展开与来源返回；HTMLParser/链接计数只作结构检查，不能冒充浏览器观察或独立语义。input投影不得成功render，reader必须有真实当前detail与output-binding；performed和合法FileRef只表示纯层检查，不能当实际IO合格。
