# 对账检查口径说明

报告由 `InteractionRecordMapper.reconcile(batch_id, as_of=...)` 生成，结构：

- 顶层：`report_version`、`generated_at`、`as_of`、`org_id`、`site_id`、`batch_id`、`source_file`、`source_sha256`
- `check_count` / `check_codes` / `overall_status`
- `counts`：源行与各 outcome 计数
- `checks[]`：7 项，每项含 `order`、`code`、`title`、`status`、`summary`、`metrics`、`details`

`status` 取值：`pass`（通过）、`warn`（需关注）、`fail`（不通过）、`info`（信息项）。`overall_status` 优先级：任一项 `fail` → `fail`；否则任一项 `warn` → `warn`；否则 `pass`；`info` 不参与成败。

## 1. CONSERVATION（互动条数守恒）

- 目的：确认源文件没有在清洗、拆分、判重、报错环节丢失或凭空增加。
- 左值 = `source_rows` + `split_extra`；右值 = `created_records` + `updated_records` + `unchanged_records` + `error_rows` + `duplicate_rows`。
- `split_extra`：成功入库的源行中，多方法行（如「拜访+微信」）展开产生的额外记录数，等于 `max(0, len(methods) - 1)` 之和。
- `metrics`：上述各项 + `left_total`、`right_total`、`difference`、`result_total`（新增+更新+未变化）。
- 判定：`difference == 0` → `pass`，否则 `fail`。
- 注意：右值的计数单位是「源行 + 拆分条」，不是「入库记录数」；`result_total` 才是最终入库记录数。

## 2. FOLLOWUP_METHOD_MONTH_MATRIX（跟进方式 × 月份矩阵）

- 目的：逐格确认「某月某种跟进方式有多少条」在源文件与数据库之间一致。
- 源文件侧：仅统计成功入库（create/update/unchanged）且日期可解析的行；多方法行按方法展开；错误行、重复行不计入。
- 数据库侧：按本批次逐行结果登记的自然键（`natural_keys`）回查 `interaction_records`，排除 `deleted_at` 非空；按 `follow_up_method` 与 `occurred_month` 计数。
- `details.months`：出现过的月份升序；`details.methods[]`：每种方式的逐格 `{source, database}` 与合计；`details.drift[]`：不一致的格子及差额。
- 判定：无 drift → `pass`，否则 `fail`。
- 注意：数据库侧按「本批次涉及的自然键」回查，而不是按月份全表统计，避免把历史批次数据算进来；某条记录被改月份或改方式会被 drift 捕获。

## 3. ORPHAN_INTERACTIONS（孤儿互动）

- 目的：列出企业名在会员企业中找不到匹配的源行，避免线索静默丢失。
- 匹配：`CrmDirectory.resolve_enterprise(raw_name)`；本仓库的 `CrmStub` 用归一化名称（NFKC、去空白、忽略大小写）匹配 `member_enterprises.name` 与 `legal_name`。
- `details.items[]`：`row_no`（CSV 物理行号，表头为第 1 行）、`enterprise_name`（原始名）、`follow_up_date`（原始日期）、`method`（原始方式）、`follower_name`（原始姓名）、`reason`。
- 判定：有孤儿 → `warn`，否则 `pass`；孤儿行不写库。

## 4. UNMATCHED_FOLLOWERS（跟进人未匹配）

- 目的：按源文件原始姓名汇总无法匹配的跟进人，便于补录主数据。
- 分组：`details.items[]` 按 `count` 降序、同次数按姓名排序；每项含 `follower_name`、`count`、`row_nos`（升序）、`last_date`（该组最晚解析日期，可能为 null）。
- `metrics`：`unmatched_names`（人数）、`unmatched_rows`（行数）。
- 判定：有未匹配 → `warn`，否则 `pass`；未匹配行不写库。

## 5. PII_IN_NOTES（正文脱敏）

- 目的：确认备注中的个人信息在入库前已被替换，且报告本身不泄露原值。
- 识别四类：`MOBILE`（大陆手机号）、`EMAIL`、`ID_CARD`（18 位身份证）、`BANK_CARD`（19 位银行卡）。命中即替换为固定标记 `[手机号]`、`[邮箱]`、`[身份证号]`、`[银行卡号]`。
- `details.rows[]`：仅 `row_no` 与 `types`，不含原值。
- 入库复检：按本批次自然键回查 `interaction_records.notes`，再次识别；若仍命中，记入 `details.leak_rows`。
- 判定：有泄漏 → `fail`；有命中但均已脱敏 → `warn`；无命中 → `pass`。
- `metrics`：`rows_with_pii`、`detections`、`types`、`stored_rows_scanned`、`leak_count`。

## 6. MEMBER_COVERAGE（会员企业互动覆盖）

- 目的：找出 `status=active` 但最近 180 天没有任何互动记录的会员企业，供运营跟进。
- 基准日：`as_of`；截止日 = `as_of - 180 天`；`last_interaction_on` 取该企业所有未删除互动记录的最大 `occurred_on`。
- 仅统计 `status=active`；`inactive` 企业不参与（样例中的远山食品即用于验证此排除）。
- `details.items[]`：`enterprise_id`、`name`、`last_interaction_on`、`days_since`。
- 判定：始终 `info`，即使全部缺失也不判失败（需求明确为信息项）。

## 7. NATURAL_KEY_COLLISION（自然键碰撞）

- 目的：列出同批次内自然键相同的行，人工确认是重复登记还是业务上确实同日同方式多次触达。
- 自然键：`sha256(enterprise_id | follower_id | occurred_on | method)`，截断前 12 位用于展示（`natural_key`）；完整键入库。
- 同批次哈希表判重：首行写库，后续行 `outcome=duplicate`、`duplicate_of_row_no=首行行号`，不写库。
- `details.items[]`：`natural_key`（前 12 位）、`enterprise_name`、`follow_up_date`、`method`、`row_nos`（首行 + 重复行，升序）、`first_row_no`、`duplicate_row_nos`。
- 判定：有碰撞 → `warn`，否则 `pass`。

## PII 与虚构数据约定

- 样例中的手机号、邮箱、身份证号、银行卡号均为编造值，邮箱域名统一使用 `example.test`。
- 报告、xlsx、日志只允许出现行号与类型，不允许出现原值；`tests/test_ac3_pii.py` 会扫描报告 JSON、xlsx 全部单元格与数据库正文做反向断言。
- 真实环境中的密钥只从环境变量读取，仓库不落盘。

## SQLite / PostgreSQL 边界

- 自动化测试使用 SQLite（`StaticPool` 内存库）以保证零外部依赖；模型与迁移使用通用类型，生产 PostgreSQL 16 可直接 `alembic upgrade head`。
- 部分唯一索引同时声明 `sqlite_where` 与 `postgresql_where`，两边都只对 `deleted_at IS NULL` 生效。
- 未在本仓库内启动真实 PG16 做联调，属已知边界，已在交付正文与 README 声明。
