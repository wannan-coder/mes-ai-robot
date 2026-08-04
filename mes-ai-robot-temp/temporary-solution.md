# 临时解决方案

## 1. 方案结论

- Jira：DEN-26993
- 是否存在可行临时方案：存在。
- 推荐临时方案：医生将“阶段临床情况”内容缩短到 200 字符以内后重新提交。
- 适用边界：仅适用于本次报错列为 `ace_patients_visit.clinical_situation` 且输入文本超长的提交失败。
- 不适用场景：若后续日志报错列不是 `clinical_situation`，或提交失败原因变为订单状态、患者供货状态、地址缺失、材料文件缺失等，应重新排查。

## 2. SQL 验证语句

> 本节用于人工交叉验证。Codex 只提供 SQL，不执行任何生产写操作。

### SQL 1：确认患者与当前阶段

```sql
-- 参数替换：
-- :patient_name = '许欢'
SELECT
  id,
  no,
  name,
  visit_id,
  order_status,
  status,
  product_type,
  updated_at
FROM ace_patients
WHERE name = :patient_name
  AND deleted_at = 0
ORDER BY updated_at DESC, id DESC
LIMIT 20;
```

- 目的：确认患者 ID 和当前阶段 ID。
- 预期结果：本次问题患者为 `id=54748`、`visit_id=152638`。
- 异常结果判断：如同名患者多条，需要结合诊所、医生、病历号进一步确认。
- 关联证据：后羿 SELECT 已返回患者“许欢”的有效记录。

### SQL 2：确认阶段字段容量与当前值长度

```sql
-- 参数替换：
-- :patient_id = 54748
SELECT
  v.id,
  v.patients_id,
  v.stage,
  v.status,
  CHAR_LENGTH(v.clinical_situation) AS clinical_situation_len,
  CHAR_LENGTH(v.brace_prescription) AS brace_prescription_len,
  v.created_at,
  v.updated_at
FROM ace_patients_visit v
WHERE v.patients_id = :patient_id
  AND v.deleted_at = 0
ORDER BY v.created_at DESC, v.id DESC
LIMIT 20;
```

- 目的：确认患者阶段记录及 `clinical_situation` 当前长度。
- 预期结果：当前阶段字段没有成功写入超长内容。
- 异常结果判断：如已存在长度接近 200 的历史值，需确认是否前端回填后再次追加导致超长。
- 关联证据：后羿 SELECT 已返回当前阶段 `clinical_situation_len=0`。

### SQL 3：确认提交是否生成新订单

```sql
-- 参数替换：
-- :patient_id = 54748
SELECT
  id,
  no,
  patients_id,
  visit_id,
  parent_order_id,
  associate_order_id,
  order_type,
  order_status,
  submit_date,
  created_at,
  updated_at,
  source_domain
FROM ace_patients_visit_order
WHERE patients_id = :patient_id
  AND deleted_at = 0
ORDER BY created_at DESC, id DESC
LIMIT 50;
```

- 目的：确认本次 2026-06-14 13:15 左右提交是否成功落单。
- 预期结果：没有本次失败提交对应的新订单成功记录。
- 异常结果判断：如出现新订单但页面仍报错，需要继续排查后续同步链路或事务边界。
- 关联证据：后羿 SELECT 显示最近历史订单均非本次 13:15 成功提交。

## 3. SQL 优先的临时处置建议

- 建议动作：先用上述 SELECT 确认患者与阶段；再由医生在页面把“阶段临床情况”缩短到 200 字符以内重新提交。
- 人工审核点：确认医生删减后不丢失关键医疗/生产信息；如必须保留完整长文本，需产品确认应放入哪个长文本字段。
- 需要二次确认的数据：患者 ID、当前阶段 ID、医生准备重新提交的 `clinicalSituation` 字符长度。
- 禁止动作：不要直接修改生产库字段、不要手工插入订单、不要跳过业务流程造单。

## 4. SQL 临时处理方案（仅供人工审核执行）

本次不建议提供写 SQL 临时处理方案。原因是问题发生在医生提交接口入参超长，正确临时处理是调整页面输入后重新走业务提交流程；直接写库无法安全补齐订单、阶段、产系、时间线、同步 SaaS 等关联动作。

## 5. 风险与回滚

- 误判风险：如果医生重新提交时修改了其他字段，后续失败原因可能变化，需要重新按日志 traceId 排查。
- 影响范围：仅当前患者本次提交；同类长文本输入仍可能触发同样问题。
- 回滚或恢复思路：无生产写操作，无需数据库回滚；如人工误执行写 SQL，应按审批记录和备份恢复。
- 审批要求：任何生产写操作都必须走人工审批，Codex 不执行。

## 6. 操作前检查清单

- [ ] 已确认 Jira 中的问题现象与当前数据一致
- [ ] 已使用本文 SELECT SQL 交叉验证
- [ ] 已确认患者为 `54748`，当前阶段为 `152638`
- [ ] 已确认重新提交的“阶段临床情况”不超过 200 字符
- [ ] 未执行任何未经审核的生产写操作
