# S2-IMP-026 会员空间平台 · 互动记录对账

历史互动记录从 Excel/CSV 清洗入库时，源文件行数与入库结果是否守恒、跟进方式 × 月份矩阵是否逐格一致、哪些互动成了孤儿、哪些跟进人对不上、正文里有没有未脱敏的个人信息、哪些会员企业长期没有互动、哪些行撞了自然键——本项目把这些核对固化成 **7 项检查**，并提供可直接归档的《互动记录对账单》xlsx。

> 本仓库内所有企业、人员、日期、正文均为虚构样例数据，不对应任何真实客户。

## 交付内容

| 交付物 | 位置 |
| --- | --- |
| reconcile() 对账钩子 | `app/mappers/interaction_record_mapper.py` |
| 7 项检查实现 | `app/reconcile/checks.py` |
| 对账单 xlsx 生成 | `app/reconcile/workbook.py` |
| 含预埋差异的虚构样例 | `samples/*.csv`、`scripts/gen_samples.py` |
| FastAPI 接口 | `app/api.py` |
| Alembic 迁移 | `alembic/versions/0001_interaction_reconcile.py` |
| pytest 测试 | `tests/`（66 条，65 passed / 1 skipped，含 PG16 端到端） |
| 样例对账单与截图 | `evidence/` |
| 验收证据 | `docs/checks/ac-states.log`、`docs/checks/pytest.log` |

## 技术栈

- Python 3.11+
- FastAPI + Pydantic v2
- SQLAlchemy 2.x（Declarative 2.0 风格，`Mapped` / `mapped_column`）
- Alembic 迁移
- PostgreSQL 16（生产）；本仓库的自动化测试与演示默认使用 SQLite，见「边界声明」
- openpyxl 生成 xlsx；LibreOffice 仅用于把对账单渲染成截图，不是运行依赖

## 目录结构

```text
app/
  config.py                 环境变量配置（密钥只从环境变量读取）
  db.py                     Engine / Session 工厂
  models.py                 5 张业务表，统一 id/org_id/site_id/created_at/created_by/updated_at/deleted_at
  normalize.py              企业名/人名归一化、日期解析、跟进方式别名与多方法拆分
  natural_key.py            自然键 = sha256(企业 + 跟进人 + 日期 + 跟进方式)
  pii.py                    4 类个人信息的识别与固定掩码
  crm_stub.py               S2-CRM 只读目录接口桩（Protocol + 本库投影实现）
  mappers/
    source_rows.py          CSV 表头校验与物理行号（表头为第 1 行）
    interaction_record_mapper.py  导入映射 + reconcile() 钩子
  reconcile/
    checks.py               7 项检查与报告组装
    workbook.py             5 页签对账单
  services/pipeline.py      演示流水线（主数据 → 上一批 → 本批 → 对账）
  api.py                    FastAPI 工厂与对账端点
alembic/                    迁移脚本
scripts/
  gen_samples.py            生成虚构样例 CSV
  demo_reconcile.py         端到端演示：建库、导入、对账、输出 JSON/xlsx
  render_screenshot.py      xlsx → PDF → PNG（可选，需要 LibreOffice）
  collect_ac_evidence.py    跑演示并落地 AC1–AC4 证据
  pg16_e2e.py               真实 PostgreSQL 16 端到端（迁移 + 导入 + 对账）
samples/                    虚构样例：会员企业、跟进人、上一批、本批
tests/                      pytest 测试
evidence/                   样例报告、对账单、截图
docs/CHECKS.md              7 项检查的口径与字段说明
```

## 快速开始

```bash
python -m venv .venv && . .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python scripts/gen_samples.py                   # 可选：重新生成虚构样例
python scripts/demo_reconcile.py                # 建库 → 导入两批 → 对账 → evidence/
python -m pytest -q                             # 全量测试
```

演示默认使用 `sqlite:///./build/demo.sqlite3`。输出：

- `evidence/reconcile-report.json`：完整报告（含 7 项检查的 metrics 与 details）
- `evidence/reconciliation-report.xlsx`：5 页签对账单
- `evidence/reconciliation-{summary,matrix}.png`：汇总页、矩阵页截图

生产（PostgreSQL 16）：

```bash
export DATABASE_URL='postgresql+psycopg://<user>:<password>@<db-host>:5432/interaction_reconcile'
alembic upgrade head
uvicorn app.api:build_app --factory
```

真实 PG16 端到端（新建一次性 schema `clawhunt_e2e_<时间戳>` → 迁移 → 导入两批 → 对账 → 只清理本次自建 schema，末行打印 `RESULT: PG16 END-TO-END OK`）：

```bash
python scripts/pg16_e2e.py
python -m pytest -q tests/test_pg16_e2e.py    # 未设 DATABASE_URL 时自动 skip
```

## 7 项检查

| # | 代码 | 口径 | 状态规则 |
| --- | --- | --- | --- |
| 1 | `CONSERVATION` | 源文件行数 + 多方法拆分新增 = 数据库实际存在的记录 + 错误 + 重复；右侧逐行回查 `interaction_ids`（含软删过滤），与 mapper 计数器交叉校验 | 逐行两路各自相等且计数器与落库一致才通过 |
| 2 | `FOLLOWUP_METHOD_MONTH_MATRIX` | 「跟进方式 × 月份」逐格比对源文件计数与入库计数 | 全部一致为通过，任一格不一致为失败 |
| 3 | `ORPHAN_INTERACTIONS` | 企业名在会员企业中无匹配的源行：行号、企业名（保留首字脱敏显示）、日期、方式、跟进人（同规则） | 有孤儿为需关注 |
| 4 | `UNMATCHED_FOLLOWERS` | 跟进人无法匹配的源行，按原始姓名汇总次数、行号、最近日期 | 有未匹配为需关注 |
| 5 | `PII_IN_NOTES` | 正文命中手机号/邮箱/身份证号/银行卡（16–19 位）的条数与行号；只输出类型，不输出原值 | 已脱敏为需关注；入库正文仍有原值为失败 |
| 6 | `MEMBER_COVERAGE` | `status=active` 且最近 180 天无互动记录的会员企业 | **信息项，不判失败** |
| 7 | `NATURAL_KEY_COLLISION` | 同批次自然键相同的行：首行、重复行、企业、日期、方式 | 有碰撞为需关注 |

完整字段与边界见 [docs/CHECKS.md](docs/CHECKS.md)。

### 自然键与拆分

- 自然键：`sha256(企业ID | 跟进人ID | 跟进日期 | 跟进方式)`，同一组织内唯一（`deleted_at IS NULL` 的部分唯一索引）。
- 一个源行可写多种方式，例如「拜访+微信」「电话+邮件」，按方式拆成多条互动记录；逐行结果仍只有一行，`split_extra` 记录拆分新增的条数。
- 同批次内自然键重复的行判为 `duplicate`，只保留首行，重复行不写库。
- 逐行结果 `outcome` 五选一：`create` / `update` / `unchanged` / `error` / `duplicate`；错误码：`MISSING_FIELD`、`INVALID_DATE`、`UNKNOWN_METHOD`、`PII_VARIANT`、`PII_RESIDUAL`（白名单外的长数字串/邮箱/座机，纯日期与时间戳除外）、`ORPHAN_ENTERPRISE`、`UNMATCHED_FOLLOWER`。

## 数据模型

5 张表，全部带统一字段 `id(UUID) / org_id / site_id / created_at / created_by / updated_at / deleted_at`：

- `member_enterprises`：会员企业只读投影（名称、别名、归一化名、状态）
- `followers`：跟进人只读投影
- `interaction_import_batches`：导入批次（源文件名、sha256、行数、状态、起止时间）
- `interaction_import_rows`：源文件逐行结果（原始值、解析日期、方法、outcome、错误码、自然键、PII 类型、记录计数）
- `interaction_records`：入库互动记录（企业、跟进人、方式、日期、月份、脱敏正文、自然键、来源批次/行号）

金额字段如后续扩展一律用「分」的整数；本模块当前无金额字段。

## S2-CRM 对接点

`app/crm_stub.py` 定义了只读目录协议：

```python
class CrmDirectory(Protocol):
    def resolve_enterprise(self, raw_name: str) -> UUID | None: ...
    def resolve_follower(self, raw_name: str) -> UUID | None: ...
```

- 当前 `CrmStub` 从本库的 `member_enterprises` / `followers` 投影表解析，不发起任何外部调用。
- 接入真实 S2-CRM 时，实现同一个 Protocol 并注入 `InteractionRecordMapper(..., crm=你的实现)` 即可；导入与对账代码无需改动。
- 会员企业与跟进人投影由 S2-CRM / S2-IAM 同步任务维护，本模块只读；`external_ref` 保留对端主键，便于回溯。

## API

`POST /api/v1/interaction-imports/reconcile`

这是**内部批处理端点**，不是面向终端用户的接口：必须带 `X-Internal-Token` 请求头，且其值必须等于服务端从环境变量读取的凭据。未配置凭据返回 503，缺失或不匹配返回 401；凭据不写入仓库，也不出现在任何日志或报告里。

```json
{
  "csv_text": "企业名称,跟进人,跟进方式,跟进日期,备注\n瀚川精工,陈立,拜访,2025-09-09,首次到访\n",
  "source_file": "interactions.csv",
  "as_of": "2026-03-01",
  "write_xlsx": false
}
```

返回批次号、7 项检查的 `code/title/status/summary`、计数与可选 xlsx 路径；表头不符合约定返回 422。`GET /health` 用于探活。

## 配置（全部来自环境变量）

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./build/demo.sqlite3` | 生产用 `postgresql+psycopg://...` |
| `INTERACTION_ORG_ID` | 虚构固定 UUID | 组织标识 |
| `INTERACTION_SITE_ID` | 虚构固定 UUID | 站点标识 |
| `INTERACTION_REPORT_DIR` | `./build/reports` | API 生成 xlsx 的目录 |
| `INTERACTION_INTERNAL_TOKEN` | 空（端点默认 503） | 内部批处理端点的凭据，只从环境变量读 |

仓库不包含任何密钥；`.env` 已被忽略，示例见 `.env.example`。

## 测试与证据

- `tests/` 共 66 条（未设 `DATABASE_URL` 时 65 passed / 1 skipped；设置后 66 passed）：AC1 矩阵（含独立重算与漂移反向用例）、AC2 4 条孤儿（行号/日期/企业名）、AC3 报告/xlsx/数据库无原值（含泄漏反向用例、变体与残留兜底、15 位旧身份证识别；紧凑日期与时间戳不误拒）、报告/对账单名称展示（默认 raw 输出清洗后的名称；`enterprise_name_display=masked` 时保留首字、长度不变，名称内 PII 始终清洗）、AC4 7 项齐全、守恒精确数字（error/重复行右值取自库内 import_rows 统计，删行即失败）、未匹配汇总、覆盖信息项、碰撞清单、5 页签、API、Alembic 升降级。
- `python scripts/collect_ac_evidence.py` 会重跑端到端演示并生成 `docs/checks/ac-states.log`。
- `docs/checks/pytest.log` 为最近一次全量测试输出，由 `python scripts/write_pytest_log.py` 生成（`sys.executable -m pytest` + junit 汇总行，UTF-8 换行）。

## 边界声明

- 仓库内自动化测试与演示使用 SQLite（内存/文件），目的是零外部依赖即可复现；生产目标是 PostgreSQL 16，模型与迁移使用 SQLAlchemy 通用类型（`Uuid`、`DateTime(timezone=True)`、部分唯一索引同时声明 `sqlite_where` 与 `postgresql_where`），可直接在 PG16 上执行 `alembic upgrade head`。
- PostgreSQL 16 端到端已实测通过（`scripts/pg16_e2e.py`，PostgreSQL 16.16）：`alembic upgrade head` 成功，导入与对账计数与 SQLite 逐字一致（48/6/31/4/6/10/3），7 项检查状态一致。脚本不做破坏性清理：每轮新建带时间戳的一次性 schema（非 `clawhunt_` 前缀直接拒跑），结束只 DROP 自己建的那个，不影响库内既有 schema 与数据。CI 仍以 SQLite 为准，避免把外部数据库设为必需前置。
- 样例对账单截图由 LibreOffice 渲染，仅用于人工核对版式，不参与自动化断言。

- 写入与对账在同一事务内：`map_batch()` 只 `session.add`，`reconcile()` 纯只读（`build_report` 只做 SELECT，不写库、不发外部请求），端点最后统一 `session.commit()`；对账抛错则整批回滚，不留半成品批次与孤儿记录（`tests/test_api.py::test_reconcile_rolls_back_when_report_raises` 断言回滚后批次数为 0）。

## 安全与合规

- 仅使用虚构数据；仓库与对账单中不出现客户名称、真实个人信息、密钥。
- 正文 PII 在入库前替换为 `[手机号]`、`[邮箱]`、`[身份证号]`、`[银行卡号]`（身份证 18 位、卡号 16–19 位）；白名单外的长数字串、邮箱、座机由 `PII_RESIDUAL` 整行拒收。报告与对账单只保留行号与类型。
- 配置与凭据只从环境变量读取，不落盘、不进日志。

## License

MIT
