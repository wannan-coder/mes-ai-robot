# Bug 修复与优化建议

## 1. Bug 判定

- Jira：DEN-26993
- 是否判定为 bug：是。
- 判断依据：后端允许 `clinicalSituation` 接收任意长度字符串，但数据库 `ace_patients_visit.clinical_situation` 仅支持 `varchar(200)`；超长输入直接进入 MyBatis 更新，导致 MySQL `DataTruncation` 并把底层数据库异常返回给前端。
- 置信度：高。
- 非 bug 时的原因：不适用。

## 2. 研发修复摘要

- 修复目标：提交阶段/重启矫治器订单前，对 `baseInfo.clinicalSituation` 增加长度校验和友好错误提示；如业务需要长文本，配套调整表结构与前端限制。
- 预期效果：用户输入超长时不会触发数据库异常，页面能明确提示“阶段临床情况最多 200 字”或保存到合适长文本字段。

## 3. 精确代码路径

| 仓库 | 文件路径 | 类/方法/函数 | 关键分支/日志/字段 | 说明 |
|------|----------|--------------|--------------------|------|
| dentalx-backend | `order-manage/src/main/java/cn/linkedsmile/dentalx/ordermanage/controller/VisitOrderController.java` | `addVisitBraceOrder` | `line 88` 调用保存，`line 95` 返回异常消息 | 当前会把数据库异常透传给前端 |
| dentalx-backend | `order-manage/src/main/java/cn/linkedsmile/dentalx/ordermanage/service/VisitOrderFacadeService.java` | `saveVisitBraceOrder` | `line 238-239` 设置 `clinicalSituation`，`line 272` 更新阶段 | 缺少长度校验 |
| dentalx-backend | `order-manage/src/main/java/cn/linkedsmile/dentalx/ordermanage/controller/request/VisitOrderBaseInfo.java` | DTO 字段 | `clinicalSituation` | 普通 String，无长度约束 |
| dentalx-backend | `common/src/main/resources/mappers/AcePatientsVisitMapper.xml` | `updateByPrimaryKeySelective` | `clinical_situation = #{clinicalSituation,jdbcType=VARCHAR}` | 直接写入 varchar 字段 |
| shared/services | `ace_patients_visit.md` | 表结构 | `clinical_situation varchar(200)` | 数据库容量上限 |

## 4. 现有逻辑问题

- 触发条件：阶段/重启矫治器订单提交时，`baseInfo.clinicalSituation` 超过 200 字符。
- 当前状态流转：接口进入 `saveVisitBraceOrder` 后先构造订单和阶段对象，再更新 `ace_patients_visit`；更新阶段时数据库拒绝超长字段，接口失败。
- 异常点：`VisitServiceImpl.updateVisit` 调用 `AcePatientsVisitMapper.updateByPrimaryKeySelective`。
- 缺失防护：DTO、Controller、Service 均未对 `clinicalSituation` 做长度校验；前端限制未知，至少线上请求可提交超长值。
- 关联表/字段：`ace_patients_visit.clinical_situation`。

## 5. 建议修改方案

- 输入校验：在后端提交入口或 `VisitOrderFacadeService.check` 中校验 `clinicalSituation` 长度不超过 200；返回业务错误提示，避免透传数据库异常。
- 状态流转：校验应放在创建/更新订单、阶段、产系等写操作之前，避免局部写入风险。
- 异常处理：`VisitOrderController` 不应直接返回底层 SQL 异常消息；应包装为用户可理解的业务提示。
- 事务与幂等：确认 `saveVisitBraceOrder` 所在事务边界，保证阶段更新失败不会留下不完整订单；如当前无事务，建议补充事务注解或拆前置校验。
- 重试或补偿：本问题不适合自动重试；需要用户修改输入后重新提交。
- 日志与监控：保留 traceId、patientId、字段名和长度，但不要完整打印敏感地址、token 或过长医疗文本。

## 6. 验证建议

- 单元测试：构造 `clinicalSituation` 长度 201 的 `VisitOrderReqDto`，断言返回明确业务错误，且不调用 Mapper 更新。
- 集成测试：模拟 `/api/v1/order/addVisitBraceOrder` 或对应路由提交超长字段，确认不会出现 `MysqlDataTruncation`。
- 回归 SQL：
  ```sql
  SELECT
    id,
    patients_id,
    CHAR_LENGTH(clinical_situation) AS clinical_situation_len
  FROM ace_patients_visit
  WHERE patients_id = :patient_id
    AND deleted_at = 0
  ORDER BY created_at DESC
  LIMIT 20;
  ```
- 日志验证点：超长输入时日志应出现业务校验失败信息，不应出现 `Data too long for column 'clinical_situation'`。
- 手工回归路径：医生提交阶段/重启矫治器订单，分别验证 200 字以内成功、201 字提示失败。

## 7. 风险提示

- 可能影响接口：阶段矫治器订单新增/提交接口、SaaS 侧调用该保存链路的接口。
- 可能影响任务/消费者/定时任务：无直接异步任务触发；若订单提交成功后有 SaaS 同步、时间线事件、业务按钮移除等后置动作，需回归。
- 可能影响表和字段：`ace_patients_visit.clinical_situation`；如改表结构，需同步实体、Mapper、前端展示和历史数据兼容。
- 可能影响状态枚举：无直接影响。
- 发布风险：若仅加 200 字校验，风险低但可能改变医生可输入内容；若扩容为 text，需评估下游展示、打印、同步和报表字段长度。
