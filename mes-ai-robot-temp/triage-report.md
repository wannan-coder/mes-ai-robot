# 线上问题排查结论

## 0. Jira 信息

- Jira：DEN-26993
- 标题：医生提交重启订单报错
- 信息来源：Jira issue 描述、Jira 变更记录、ELK 生产日志、后羿生产库只读 SELECT、本地 Graphify 与源码
- 读取时间：2026-06-14 14:00 左右（Asia/Shanghai）
- Jira 中缺失信息：未提供订单号、patientId、traceId；已通过患者名“许欢”和近一小时日志反查到 patientId=54748 与提交接口 traceId。

## 1. 问题现象

- 时间窗口：Jira 创建于 2026-06-14 13:25:13 +0800，描述要求“捕获近一小时日志”；日志命中实际提交异常发生在 2026-06-14 13:14:57、13:15:09、13:16:04 +0800。
- 业务标识：患者“许欢”，SQL 确认为 `ace_patients.id=54748`，病历号 `2025082600278`。
- 表现：医生提交阶段/重启矫治器订单时页面返回 `Error updating database. Cause: com.mysql.cj.jdbc.exceptions.MysqlDataTruncation`。

## 2. 排查范围

- 服务：`lc-pms` / `dentalx-backend/order-manage`。
- 相关模块：阶段矫治器订单提交、患者阶段 `ace_patients_visit` 更新。
- Graphify 命中范围：查询“医生提交重启订单 DataTruncation 患者 许欢 提交订单”命中 `code/ls-wb/ordermanager`、`code/dentalx-task-center` 启动类及 `shared/project/phy-web/3-接口页面映射表.md` 的“提交订单”；结合日志与源码进一步收敛到 `code/dentalx-backend/order-manage` 的 `VisitOrderController.addVisitBraceOrder` 和 `VisitOrderFacadeService.saveVisitBraceOrder`。

## 3. 关键证据

- 日志证据：
  - 2026-06-14 13:14:57.838 +0800，`lc-pms`，TID `f2bdc61786974f71b28917be05a854aa.67.17814140978305885`，接口/功能“新增阶段矫治器订单”，入参 `patientId=54748`，`baseInfo.makeMode=re_mold`，`baseInfo.clinicalSituation` 为一段超过 200 字的阶段临床情况。
  - 2026-06-14 13:14:57.950 +0800，同 TID，`VisitOrderController.addVisitBraceOrder` 记录 ERROR：`Data too long for column 'clinical_situation' at row 1`，SQL 为 `update ace_patients_visit SET clinical_situation = ? ... where id = ?`。
  - 2026-06-14 13:15:09.552 +0800，TID `ad113ed394e94150b394bd4ce33570c3.63.17814141093405829`，同样错误。
  - 2026-06-14 13:16:04.220 +0800，TID `ae67ff6892384005a2a1d1a10dc4005f.68.17814141641576047`，同样错误。
- SQL 证据：
  - `ace_patients`：患者“许欢”唯一有效记录为 `id=54748`、`visit_id=152638`、`order_status=26`、`product_type=linkedsmile4D_mr`。
  - `ace_patients_visit_order`：该患者已有历史主订单与售后/补发/阶段订单，未看到本次 2026-06-14 13:15 附近成功落库的新阶段订单。
  - `ace_patients_visit`：当前有效阶段包含 `id=152638`，表结构中 `clinical_situation varchar(200)`，当前查询该字段长度为 0；本次异常发生在更新阶段字段前。
- Graphify 证据：
  - 查询命中“提交订单”页面映射和候选服务，随后由日志中的 `lc-pms`、类名和方法名确认实际代码入口。
- 代码证据：
  - `code/dentalx-backend/order-manage/src/main/java/cn/linkedsmile/dentalx/ordermanage/controller/VisitOrderController.java:88` 调用 `saveVisitBraceOrder`，`line 95` 捕获异常并将 `e.getMessage()` 返回给前端。
  - `code/dentalx-backend/order-manage/src/main/java/cn/linkedsmile/dentalx/ordermanage/service/VisitOrderFacadeService.java:238` 直接把 `visitOrderReqDto.getBaseInfo().getClinicalSituation()` 设置到 `AcePatientsVisit.clinicalSituation`，`line 272` 调用 `visitService.updateVisit`。
  - `code/dentalx-backend/common/src/main/resources/mappers/AcePatientsVisitMapper.xml:319` 直接更新 `clinical_situation = #{clinicalSituation,jdbcType=VARCHAR}`。
  - `shared/services/ace_patients_visit.md` 表结构显示 `clinical_situation varchar(200)`。
  - `VisitOrderBaseInfo.clinicalSituation` 仅为普通 `String`，未看到长度校验注解或服务端显式校验。

## 4. 字段/状态时间线

- 关键字段语义：`ace_patients_visit.clinical_situation` 是“阶段临床情况”，数据库长度上限为 200 字符。
- 初始写入：本次接口提交前，患者当前阶段 `clinical_situation_len=0`；医生在提交时输入了一段较长阶段临床情况。
- 后续变化：三次提交均在更新 `ace_patients_visit.clinical_situation` 时被 MySQL 拒绝，未成功更新阶段字段。
- 当前状态：患者主记录仍指向 `visit_id=152638`，该阶段 `clinical_situation` 当前为空；订单列表未体现 2026-06-14 13:15 附近的新提交成功记录。
- 是否存在人工/接口/任务修改证据：日志只看到医生接口提交触发；未发现本次时间窗内后台人工修改该字段成功的证据。

## 5. 初步结论

- 根因：医生提交阶段/重启订单时，`baseInfo.clinicalSituation` 文本超过 `ace_patients_visit.clinical_situation varchar(200)` 的容量；后端未在入参或业务层做长度校验/友好提示，直接写库导致 MySQL `DataTruncation`。
- 已排除项：
  - 非地址字段超长：日志明确报错列为 `clinical_situation`。
  - 非患者不存在或订单重复：接口已进入保存阶段并执行阶段更新。
  - 非 Graphify 推断结论：最终根因由 ELK 错误栈、SQL 表结构和源码共同确认。
- 置信度：高。

## 6. 影响范围

- 影响对象：输入“阶段临床情况”超过 200 字符的阶段/重启矫治器订单提交。
- 影响时段：至少覆盖 2026-06-14 13:14:57 至 13:16:04 +0800 的三次失败提交。
- 影响数量：本次 Jira 关联患者 1 人，失败请求 3 次；未进一步扫描全量同类错误数量。

## 7. 下一步建议

- 临时处理：让医生将“阶段临床情况”压缩到 200 字符以内后重新提交；较长说明可拆到备注/其他支持长文本字段，具体字段需产品确认。
- 研发修复：在提交接口增加 `clinicalSituation` 长度校验并返回明确提示；如业务确需长文本，应评估将 `ace_patients_visit.clinical_situation` 调整为更大 varchar 或 text，并同步前端限制。
- 是否升级人工处理：不需要生产写操作；需要产品/研发确认字段容量与交互提示。
