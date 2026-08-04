---
name: online-issue-troubleshooting
description: 当需要基于一个 Jira issue 进行只读线上问题排查时使用。用户只提供 Jira issue key，所有时间窗口、业务标识、异常现象和补充信息均从 Jira 读取；结合线上日志系统、后羿 SQL 平台、Graphify 知识图谱和本地代码仓库完成链路归因，并在 spec/<jira-issue-key>/ 下输出三份排查文档。禁止执行任何生产写操作、重启、发布、数据修复或危险命令。
---

# online-issue-troubleshooting

用于在悦见项目中进行只读线上问题排查。目标是以 Jira issue 为唯一任务入口，把“Jira + 日志平台 + 后羿只读生产库 + Graphify 知识图谱 + 本地代码工作空间”串成一条稳定的排查链路，并把结论沉淀到 `spec/<jira-issue-key>/` 下的标准化文档中。

## 核心原则

1. 先定位服务，再查日志和数据库。
2. 全程只读，禁止任何生产写操作。
3. 用户只提供 Jira issue key，排查线索必须从 Jira issue 的描述、评论、附件说明或链接中提取。
4. 不在 skill 中存储明文密码或敏感凭据。
5. 代码链路分析优先使用 Graphify 缩小范围，再回到源码做事实校验。
6. 排查结论必须落到 `spec/<jira-issue-key>/` 下的三份 Markdown 文档。

## 适用场景

- 用户反馈线上报错、超时、状态异常、数据不一致
- 需要根据订单号、患者ID、请求时间、traceId、接口路径排查
- 需要从日志、SQL、代码和业务表之间做关联分析
- 需要给出“根因 / 影响范围 / 临时绕过 / 后续修复建议”

## 不适用场景

- 需要改线上数据
- 需要执行修复 SQL
- 需要重启服务、发版、改配置
- 需要调用生产接口进行写操作

这些都超出本 skill 边界，必须人工接管。

## 依赖资源

首次使用时，按需读取：
- `references/platforms.md`
- `references/checklist.md`
- `references/query-patterns.md`
- `assets/triage-report-template.md`
- `assets/temporary-solution-template.md`
- `assets/bugfix-recommendation-template.md`

可直接执行的脚本：
- `scripts/houyi_query.py`：后羿只读 SQL 批量查询脚本。数据库查询必须优先使用它，避免手写 here-doc、嵌套 shell 引号或在命令行直接拼接 SQL。

Graphify 相关资源：
- 项目本地图谱目录：`graphify-out/`
- 项目本地命令：`.venv-graphify/bin/graphify`
- 首选图谱文件：`graphify-out/graph.json`
- 可视化入口：`graphify-out/graph.html`、`graphify-out/GRAPH_TREE.html`
- 总览报告：`graphify-out/GRAPH_REPORT.md`

Graphify 只用于定位、理解和缩小代码/文档范围；最终结论仍必须由日志、SQL 真实结果和源码阅读共同支撑。


## 执行步骤

### 第一步：读取 Jira 并提取最小排查线索

必须输入有效的 Jira issue key，例如 `AP-5146`、`DEN-12345`。用户不需要在对话中额外提供时间窗口、订单号、traceId、接口路径或异常现象；这些信息必须先维护到 Jira。

从 Jira 中至少提取以下 3 项中的 2 项：

1. 问题发生时间窗口
2. 业务标识
   - 订单号
   - order ID
   - patient ID
   - 请求路径
   - traceId / requestId
3. 异常现象
   - 报错文案
   - 状态异常
   - 页面表现
   - 接口返回

如果 Jira 中线索过少，必须停止排查，并在 `spec/<jira-issue-key>/triage-report.md` 中记录 P0 阻塞项和需要补充到 Jira 的字段。禁止在对话中接收散落补充后继续排查。

### 第二步：定位服务和代码入口

必须先结合本项目工作空间定位服务：
 
1. 从问题描述提取服务关键词
2. 在 `code/` 中定位真实仓库
3. 涉及表语义时读取 `shared/services/`下关于表结构的定义和具体的【字段名】
4. 如果 `graphify-out/graph.json` 存在，必须先用 Graphify 查询候选服务、入口、业务概念和相关表，再进入源码细读

默认不要跨 3 个以上服务同时排查。

#### Graphify 定位流程（强制优先）

当 `graphify-out/graph.json` 存在时，代码链路分析必须先运行 Graphify，再使用 `rg` 或源码阅读校验。禁止直接从全仓库盲目 grep 开始。

首选命令：

```bash
.venv-graphify/bin/graphify query "<用户问题 + 业务标识 + 接口路径/报错关键词/表名>" --budget 2000
```

根据线索类型选择追加查询：

1. 已知类名、方法名、接口名、表名或业务概念时：
   ```bash
   .venv-graphify/bin/graphify explain "<节点或概念名>"
   ```
2. 需要串联两个对象关系时，例如“接口 -> service”、“service -> 表”、“异常类 -> 调用方”：
   ```bash
   .venv-graphify/bin/graphify path "<起点>" "<终点>"
   ```
3. 需要判断某个方法、配置、表或业务概念影响范围时：
   ```bash
   .venv-graphify/bin/graphify affected "<节点或概念名>" --depth 2
   ```
4. 查询结果过宽时，追加更具体的问题，带上服务名、接口路径、日志关键词、SQL 表名或字段名。

Graphify 查询输出中重点记录：

1. 候选服务/仓库路径
2. 候选 Controller / API / Job / Consumer 入口
3. 候选 Service / Mapper / DAO / RPC 调用
4. 相关表、字段、状态枚举、业务文档
5. Graphify 返回的节点、边和来源文件位置

Graphify 输出不是最终证据。必须继续打开来源文件，阅读关键代码分支，并用日志和 SQL 结果进行交叉验证。

### 第三步：日志优先

日志平台通常是第一现场。排查时优先：

1. 按时间窗口缩小范围
2. 按服务名 / 关键词 / traceId 检索
3. 先找错误日志，再找同时间上下文日志
4. 记录关键字段：
   - 时间
   - 服务
   - traceId
   - 错误堆栈
   - 关键业务参数

如果日志里已经能定位根因，SQL 只作为验证手段，不要反过来。

#### 日志锚点递进策略

为减少无效日志和 token 消耗，日志搜索必须优先采用“锚点递进”方式，而不是一次性使用大时间窗和大量 OR 关键词。

最低要求：

1. 先从 Jira、SQL、业务日志中提取最小时间窗和高唯一性标识，再查日志。
2. 首轮搜索优先控制在关键时间点前后 `±5~15` 分钟，`size` 默认不超过 `50`；无结果时再逐步扩大。
3. 锚点优先级：`traceId/requestId` > 表主键/记录 ID > 业务主键/单号 > 接口路径 > 字段名 > 业务文案。
4. 生成链路和修改链路分开搜索，避免单次 query 堆叠过多关键词。
5. 每轮搜索都必须产出下一轮锚点，例如 TID、requestId、接口路径、用户、方法名、字段名或更精确时间戳；若没有产出，再扩大时间窗或更换锚点。

### 第四步：SQL 只读验证

**本 skill 的数据库查询是强制执行的，没有可跳过的备选路径。** 每次排查必须实际执行 SELECT 查询并拿到真实返回结果，才能继续后续分析。不得仅靠”查一下”而不执行，也不得用推测数据替代真实结果。

#### 必读参考脚本

数据库查询的【唯一标准实现】参考自：
`~/工作/YueJianCode/houyi-mcp/query_doctor_address.py`

该脚本实现了完整的后羿平台查询流程（含 cookie 解析、X-CSRFToken 头构造、form 提交、JSON 结果解析）。所有 SQL 查询必须遵循此脚本的请求构造方式。

#### 查询集群配置

- 集群别名：`MES&PMS`
- 实例名：`悦见-生产-MES及数据中心`
- 数据库：`prod_acedental_v3`
- 查询端点：`http://houyi.lcops.xyz/query/`（POST）
- 请求方式：x-www-form-urlencoded，必须携带 headers：
  - `X-CSRFToken`（从 cookie 中解析 `csrftoken`）
  - `Cookie`（完整的 HOUYI_COOKIE）
  - `Origin` / `Referer`（后羿平台域名）
  - `X-Requested-With: XMLHttpRequest`
- form 参数：
  - `instance_name`: `悦见-生产-MES及数据中心`
  - `db_name`: `prod_acedental_v3`
  - `sql_content`: SQL 语句
  - `limit_num`: 默认 `100`

#### 执行流程（强制）

1. **优先使用本 skill 自带脚本执行后羿查询**。固定脚本路径：`skills/online-issue-troubleshooting/scripts/houyi_query.py`。不要把 houyi MCP 作为首选路径；线上排查中 MCP 经常因为 cookie 来源或登录态失效返回 HTML 登录页，反复尝试会浪费时间和 token。

2. **每次查询前都从 `~/.zshrc` 读取 `HOUYI_COOKIE`**。禁止从当前 shell 环境直接读取，禁止复用对话里残留的 cookie 判断。`houyi_query.py` 会在子进程中执行 `zsh -lc 'source ~/.zshrc ...; printenv HOUYI_COOKIE'`，SQL 不进入 shell 命令行。

3. **先把 SQL 写入临时 JSON 文件，再执行脚本**。必须用文件传 SQL，禁止把 SQL 放进 shell here-doc、`python - <<PY`、`bash -lc '...'` 或命令行字符串中。临时 JSON 不得作为最终交付物保留到 `spec/<jira-issue-key>/`，推荐放到 `/tmp/<jira-issue-key>-houyi-queries.json`。

   JSON 格式：
   ```json
   [
     {
       "name": "order_by_no",
       "sql": "SELECT id, no FROM ace_patients_visit_order WHERE no = 'P202606020023801' LIMIT 10"
     }
   ]
   ```

   执行命令：
   ```bash
   python3 skills/online-issue-troubleshooting/scripts/houyi_query.py \
     --queries /tmp/<jira-issue-key>-houyi-queries.json
   ```

   关键点：
   - SQL JSON 文件可以用 `apply_patch` 创建或更新，避免 shell 引号吞掉字符串字面量。
   - 同一轮排查所需 SELECT 尽量合并到一个 JSON 数组中，由脚本顺序执行。
   - 脚本结果打印到 stdout 后，必须把关键 SQL 结果和证据摘要写入三份 Markdown 文档；不要在 `spec/<jira-issue-key>/` 保留 `houyi-queries*.json`、`houyi-results*.json` 等中间文件。
   - **必须实际运行**，拿到真实 JSON 结果后才能继续。不得跳过此步骤。

4. **结果判定**：
   - 某条结果 `ok=true` 且包含 `columns` 和 `rows`：查询成功，继续分析。
   - 某条结果 `error=html_login`：cookie 已失效，立即提示用户更新 `~/.zshrc` 中的 `HOUYI_COOKIE`，不要继续反复调用 MCP 或重复执行同一 SQL。
   - 脚本返回 `missing_HOUYI_COOKIE`：立即告知用户配置环境变量并中止 SQL 排查，不得绕过或伪造结果。
   - 某条结果 `error=request_exception` 且 detail 为 502/网关错误：只允许对失败的查询补跑一次；已成功返回的查询结果必须保留并用于分析，避免整轮重跑浪费 token。

5. **MCP 仅作为可选辅助**：只有当用户明确要求使用 houyi MCP，或 Python 脚本方式因本地环境缺失无法启动时，才加载 `mcp__houyimcp__list_clusters` / `mcp__houyimcp__query_sql` 尝试一次。若 MCP 返回登录页，立即回到第 1-4 步的脚本方式；不得 MCP、脚本来回重复试探。

6. **编写 SQL 并执行**：
   - 只执行只读语句，优先 `SELECT`；需要看表结构时允许 `DESC` / `DESCRIBE` / `SHOW`。禁止 UPDATE/DELETE/INSERT/DDL。
   - 先查主表，再查关联表，每条 SQL 有明确目的
   - 尽量把同一轮排查所需 SELECT 合并到一次脚本调用中顺序执行，并输出结构化 JSON，减少重复认证和重复查询；最终仅在文档中沉淀关键结果
   - 结果与日志、代码语义对应起来

#### 禁止事项

- 跳过数据库查询直接给结论
- 用推测或假设数据替代真实查询结果
- 在 MCP 返回 HTML 时继续反复重试 MCP
- 手写后羿请求脚本、把 SQL 塞进 shell here-doc、或每条 SQL 都重新 source / 重新写一段脚本，导致重复认证和重复试错
- 写入任何生产数据
- 存储明文密码或 cookie 到文件中

如果 Python 脚本方式无法执行查询（环境问题、权限问题、cookie 失效），应明确告知用户并中止排查流程，不得伪造数据。

### 第五步：回到代码确认

当日志或 SQL 指向某个链路后，回到 `code/` 中确认。此步骤必须复用第二步的 Graphify 候选结果，优先阅读 Graphify 返回的来源文件，再用 `rg` 补齐漏网路径：

1. 请求入口
2. 关键方法调用
3. 条件分支
4. 数据写入和状态流转逻辑
5. 异常处理、重试、异步任务、消息消费或定时任务入口
6. 与 SQL 查询结果对应的表字段、状态枚举和数据转换逻辑

必要时结合 `shared/services/` 的业务表说明确认【字段】语义，不要只看表名猜业务。

#### 状态/字段变化时间线校验

当问题表现为状态、数量、范围、金额、配置、标记位等数据异常时，不得仅根据当前 SQL 结果反推根因。必须先判断当前值是“初始生成结果”还是“后续修改结果”。

最低要求：

1. 确认关键字段语义：凡是结论依赖的字段，必须用源码、表定义、业务文档或日志样例确认含义。
2. 重建字段时间线：结合 `created_at`、`updated_at`、状态时间、业务日志和接口日志，区分初始写入、后续修改、当前状态。
3. 同时排查生成链路和修改链路：除生成/消费/定时任务外，还必须搜索可能修改该字段的接口、页面保存、人工操作、回写任务或补偿逻辑。
4. 如果无法确认字段是否被后续修改，结论置信度不得写“高”，必须在阻塞项或不确定项中说明。

代码确认的推荐顺序：

1. 先用 Graphify `query` 根据日志关键词、接口路径、表名和异常栈定位候选文件。
2. 对命中的核心类/方法/表使用 Graphify `explain` 理解上下游。
3. 对“入口 -> 数据写入”、“入口 -> 异常点”、“业务状态 -> 表字段”使用 Graphify `path` 串调用链。
4. 打开 Graphify 返回的 `source_file` 和 `source_location`，阅读真实代码。
5. 用 `rg` 在候选仓库中校验方法名、接口路径、表名、字段名、枚举值和日志文案。
6. 如果 Graphify 没命中或结果明显过旧，再退回常规源码搜索，并在结论中说明 Graphify 未提供有效定位。

如果排查过程中发现本地代码已有修改并需要更新图谱，只有在不影响用户工作区且确认是本次代码变更后，才运行：

```bash
.venv-graphify/bin/graphify update .
```

线上问题排查本身默认不修改代码，因此通常不需要更新图谱。

### 第六步：输出三份结构化文档

必须在最终路径 `spec/<jira-issue-key>/` 下只保留三份 Markdown：

1. `triage-report.md`：线上问题分析报告，面向问题归因和证据沉淀。
2. `temporary-solution.md`：临时解决方案，SQL 优先，面向技术支持或值班同学交叉验证。
3. `bugfix-recommendation.md`：后续优化建议，仅当判断为 bug 或高度疑似 bug 时生成有效内容，面向研发修复参考。

如果最终判断不是 bug，也必须生成 `bugfix-recommendation.md`，并明确写明“当前不判定为代码 bug”，列出依据和无需研发修复的原因。

优先使用以下模板：

1. `assets/triage-report-template.md`
2. `assets/temporary-solution-template.md`
3. `assets/bugfix-recommendation-template.md`

#### `triage-report.md` 必须包含

1. Jira 信息：Jira key、标题、信息来源、读取时间
2. 问题现象：时间窗口、业务标识、表现
3. 排查范围：服务、模块、Graphify 命中范围
4. 关键证据：日志、SQL、Graphify、源码
5. 字段/状态时间线：初始写入、后续变化、当前状态、是否存在人工/接口/任务修改证据
6. 初步结论：根因、已排除项、置信度
7. 影响范围：影响对象、影响时段、影响数量
8. 下一步建议：临时处理、研发修复、是否升级人工处理

#### `temporary-solution.md` 必须包含

1. 临时方案结论：是否存在可行临时方案、推荐方案、适用边界
2. SQL 验证语句：用于用户交叉验证的只读 SELECT SQL，必须说明每条 SQL 的目的、参数替换点、预期结果
3. SQL 优先的临时处置建议：先给出只读 SELECT 交叉验证；如确有 SQL 临时处理方案，可以提供给用户人工审核执行的具体写 SQL，但 Codex 不得执行任何 UPDATE/DELETE/INSERT/DDL
4. 风险与回滚：说明误判风险、需要二次确认的数据点、人工审批要求
5. 操作前检查清单：用户执行任何生产处理前必须确认的事项

如提供写 SQL 临时处理方案，必须满足：

1. 明确标注“仅供人工审核执行，Codex 不执行”。
2. 写 SQL 前必须提供对应 SELECT 校验语句，限定主键、业务单号、状态和影响行数。
3. 写 SQL 必须尽可能使用主键、业务唯一键、当前状态/版本/更新时间等条件收敛影响范围，避免宽条件更新。
4. 必须提供执行后 SELECT 验证语句。
5. 必须说明回滚或恢复思路；无法可靠回滚时必须明确标注。
6. 不得提供危险批量 SQL、无 WHERE SQL、跨库 DDL、清表、删库、重建索引、禁用约束等高危语句。

#### `bugfix-recommendation.md` 必须包含

1. Bug 判定：是否为 bug、判断依据、置信度
2. 研发修复摘要：一句话说明应该修什么
3. 精确代码路径：具体到仓库、文件路径、类/方法/函数、关键分支或日志语句
4. 现有逻辑问题：结合源码说明触发条件、错误状态流转或缺失防护
5. 建议修改方案：输入校验、状态流转、异常处理、事务、幂等、重试、补偿等
6. 验证建议：单元测试、集成测试、回归 SQL、日志验证点
7. 风险提示：可能影响的接口、任务、表、字段、状态枚举

关键证据中必须区分证据来源：

1. 日志证据：时间、服务、traceId、错误栈、关键参数
2. SQL 证据：实际执行的 SELECT、返回字段和关键记录
3. Graphify 证据：查询问题、命中节点、关联边、来源文件位置
4. 源码证据：真实文件、方法、分支、状态流转或数据写入点

不得只引用 Graphify 的推断边作为根因。若 Graphify 边标记为 `INFERRED`，必须额外用源码或运行时证据确认。

最终回复只输出三份文档的本地路径和阻塞状态，不在聊天中重复长篇报告内容。
最终交付目录不得包含 SQL 查询/结果 JSON 等中间文件；关键 SQL 结果和证据必须写入三份 Markdown。

## 安全规则

- 不要把账号密码写进 skill、reference、脚本或提交记录
- 只记录平台地址、用途和登录方式说明
- 如需凭据，优先使用人工输入。**HOUYI_COOKIE 必须从 `~/.zshrc` 中读取**，禁止从当前 shell 环境获取
- 如需截图或导出数据，避免包含敏感信息
- `houyimcp` 排查默认只面向 `悦见-生产-MES及数据中心 / prod_acedental_v3`
- 即使平台还能列出其他集群，也不要在本 skill 中把它们当作悦见生产库默认入口


## 常见误区

### 不要把后羿平台返回的全部集群都当作当前项目默认集群

错误做法：

- 看到 `houyimcp` 能列出多个实例，就随机挑库查

正确做法：

- 在悦见线上问题排查中，默认只使用 `悦见-生产-MES及数据中心`
- 默认数据库使用 `prod_acedental_v3`
- 若用户指定其他实例，再单独确认
- 查询数据库时，优先使用 `scripts/houyi_query.py`。MCP 只在用户明确要求或脚本无法启动时作为一次性辅助。

### 不要先查数据库再找服务

错误做法：

- 没定位服务就直接扫表

正确做法：

- 先确认服务入口和链路，再决定 SQL 怎么查

### 不要把 Graphify 查询结果当最终结论

错误做法：

- Graphify 命中某个类或推断边后，直接判断根因
- 只看图谱节点，不打开源码确认实际条件分支
- 图谱没命中就认为代码不存在

正确做法：

- Graphify 用来缩小范围、发现跨文件关系和候选入口
- 根因必须回到源码、日志和 SQL 真实结果交叉确认
- Graphify 未命中时，继续使用 `rg`、源码阅读和业务表说明补查

### 不要把日志关键词搜索当结论

错误做法：

- 只搜到报错关键字，就直接判断根因

正确做法：

- 要把日志、SQL、代码三方证据串起来

### 不要把排查 skill 变成运维执行器

错误做法：

- 由 Codex 直接执行修复 SQL 或重启流程
- 在没有 SELECT 验证、影响范围、审批和回滚说明的情况下给出写 SQL

正确做法：

- skill 只负责排查和结论，不负责线上变更
- 如需 SQL 临时处理方案，只能在文档中提供给用户人工审核执行的具体 SQL，并同时给出前置校验、执行后验证、风险与回滚说明

### 不要从当前 shell 环境获取 HOUYI_COOKIE，也不要反复试 MCP

错误做法：

- 直接使用 `os.environ.get('HOUYI_COOKIE')` 或 `$HOUYI_COOKIE` 从当前 shell 获取 cookie
- cookie 过期后不提示用户更新
- 默认先调 MCP，再发现 HTML 登录页，又反复 MCP / 脚本来回重试
- 每条 SQL 都新开一次认证和脚本，造成重复查询

正确做法：

- **必须从 `~/.zshrc` 中读取 `HOUYI_COOKIE`**
- 把本轮 SQL 写到 `/tmp/<jira-issue-key>-houyi-queries.json`，用 `scripts/houyi_query.py` 批量执行，并把关键结果写入三份 Markdown
- cookie 过期时（返回登录页），必须提示用户更新 `~/.zshrc` 中的 cookie
- houyi MCP 只作为可选辅助，不作为默认优先查询路径

## 结束标准

满足以下条件即可认为排查完成：

1. 已定位主要服务和代码入口
2. 已使用 Graphify 缩小代码链路范围，或明确记录 Graphify 未命中/不可用
3. 已完成日志和 SQL 的只读关联分析
4. 已用源码确认关键条件分支、状态流转或数据写入点
5. 已生成 `spec/<jira-issue-key>/triage-report.md`
6. 已生成 `spec/<jira-issue-key>/temporary-solution.md`
7. 已生成 `spec/<jira-issue-key>/bugfix-recommendation.md`
8. 已明确是继续修复代码、补证据，还是升级人工处理
