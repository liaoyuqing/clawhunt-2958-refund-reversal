# 渠道与转介绍结算 · 退款冲回与人工奖励调整单

协会/渠道奖励结算子系统：**奖励计提 → 退款冲回 → 负数人工调整单 → 结算单汇总**。
覆盖本单范围：冲回处理逻辑、reward_adjustments 表与迁移、人工调整接口与审批、测试、README。

- 技术栈：Python 3.11 / FastAPI / SQLAlchemy 2 / Alembic / pytest；数据库语义按 **PostgreSQL 16** 写，同一套代码在 **SQLite** 上可直接跑通（本机取证全部走 SQLite，见「两种运行模式」）。
- 金额：全部以「分」整数存储与计算，无浮点。
- 样例数据：全部虚构（渠道会员编号 CH-MEMBER-000x、附件路径 attachment://mock/...），不含任何真实企业、姓名或内网地址。

---

## 1. 快速开始（SQLite，零外部依赖）

```bash
python -m venv .venv
.venv\Scripts\activate            # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

# 1) 单元 + 集成测试（20 个用例，全部走 SQLite 内存库）
python -m pytest

# 2) 一键生成验收证据（reports/ac1..ac4-*.log + reports/summary.json）
python scripts/run_evidence.py
```

证据脚本会把每条 AC 的场景重放一遍，逐行输出一个 JSON case（含 expected / actual / pass），退出码 0 表示全部通过。
表结构可用 Alembic 迁移建出（不依赖 REF_AUTO_CREATE_TABLES）：

```bash
set REF_DATABASE_URL=sqlite+pysqlite:///./ref_dev.db     # PowerShell: $env:REF_DATABASE_URL='sqlite+pysqlite:///./ref_dev.db'
python -m alembic upgrade head
python -m uvicorn app.main:app --port 8000
```

## 2. 两种运行模式（SQLite / PostgreSQL 16）

| 关心点 | SQLite（测试/本地） | PostgreSQL 16（部署） |
| --- | --- | --- |
| UUID 主键 | 存 CHAR(36) 文本 | 原生 `uuid` 类型 |
| JSON 列（calc_trace） | 存 TEXT 的 JSON | 原生 `jsonb` |
| 部分唯一索引 | 支持，含 `WHERE deleted_at IS NULL` | 同语义（`postgresql_where`） |
| 时间列 | 统一 naive UTC | 统一 naive UTC（见「已知边界」） |
| 建表 | `alembic upgrade head` 或 `REF_AUTO_CREATE_TABLES=1` | `alembic upgrade head` |

切换只改一个环境变量：

```bash
set REF_DATABASE_URL=postgresql+psycopg://USER:PASSWORD@DB_HOST:5432/ref_reward
python -m alembic upgrade head
```

> 说明：`psycopg` 只在 PostgreSQL 模式下需要；SQLite 模式不连接任何网络服务。库内类型差异由 `app/db.py` 的 `GUID` / `JsonType` 承载，业务代码不写后端分支。

## 3. 环境变量

配置与密钥只从环境变量读取，代码里没有任何 DSN、口令或密钥。

| 变量 | 说明 | 默认 |
| --- | --- | --- |
| `REF_DATABASE_URL` | 数据库 DSN（优先） | 回落到 `DATABASE_URL`，再回落到 SQLite 内存库 |
| `DATABASE_URL` | 平台统一 DSN 兜底 | — |
| `REF_DEFAULT_CLAWBACK_DAYS` | 冲回窗口天数（锁定规则版本用） | `90` |
| `REF_ACCRUAL_RATE_BPS` | 奖励计提比例（万分比，10000 = 100%） | `10000` |
| `REF_AUTO_CREATE_TABLES` | 启动时自动建表（仅开发环境） | `0` |
| `REF_DEFAULT_ORG_ID` / `REF_DEFAULT_SITE_ID` | 请求未带 `X-Org-Id`/`X-Site-Id` 时的默认租户 | 固定 UUID 常量 |
| `REF_APP_ENV` | 环境标记 | `dev` |

样例见 `.env.example`（只有变量名与占位符，无真实值）。

## 4. 业务规则（实现口径）

### 4.1 奖励计提

- 「首笔回款」= 同一 `org_id + site_id + payee_id` 下第一条未删除回款记录；只有首笔回款计提奖励，后续回款不再计提（用例 `test_second_payment_does_not_accrue_a_second_reward`）。
- `gross_fen = paid_fen * accrual_rate_bps // 10000`，向下取整。
- 计提时锁定规则版本（`ref_rule_versions`，含 `clawback_days` 与 `accrual_rate_bps`）；奖励行引用该版本，之后改配置不会反向改动已计提奖励的窗口。
- 奖励行记录 `source_paid_at`、`accrual_window_start / accrual_window_end`、`status`、`calc_trace`。

### 4.2 退款冲回

- 窗口：`refunded_at.date() - payment.paid_at.date()` 的天数 `d` 满足 `0 <= d <= clawback_days`（默认 90，**第 90 天含在窗口内**；第 89 天冲回、第 91 天不冲回）。
- 比例冲回（整数下取整）：`reverse_fen = gross_fen * refund_fen // paid_fen`；全额退款时 `reverse_fen = gross_fen`，全冲回后奖励置 `REVERSED`。
- 兜底上限：累计冲回不得超过 `gross_fen`，累计退款不得超过 `paid_fen`（超出直接 409 拒绝，见 4.4）。
- 窗口外退款：落库但不冲回（`in_clawback_window=false`，`reversal_fen=0`），保留 calc_trace 说明原因。

### 4.3 已结算奖励 → 负数人工调整单

- 奖励**尚未进入结算单**：直接调减 `ref_rewards.reversed_fen`（`ref_reversals.kind=DIRECT`）。
- 奖励**已进入结算单**（`settlement_id` 非空，含已付款）：不改原奖励行，生成 `ref_reward_adjustments` 一行：
  - `amount_fen = -reverse_fen`（负数）
  - `reason_code = REFUND_CLAWBACK`（规范值；`TIMES_REVERSAL` 仅作为兼容入参别名，输入时归一为 `REFUND_CLAWBACK`，见 `app/enums.py`）
  - `status = APPROVED`、`kind = AUTO_CLAWBACK`、`approved_by = system:refund_clawback`（系统冲回是对既成退款的复述，自动通过；人工调整仍走审批）
  - `source_reward_id` / `source_refund_id` / `calc_trace` 全量留痕
- 该调整单在**下一期**结算单生成时被抵扣（`ref_reward_adjustments.settlement_id` 回填为该期）。

### 4.4 边界与拒绝

| 场景 | 结果 |
| --- | --- |
| 同笔回款多次部分退款，累计 ≤ 原额 | 每笔按比例冲回，累计冲回 ≤ 奖励总额 |
| 累计退款 > 原额 | `409 REFUND_EXCEEDS_PAYMENT`，退款不落库 |
| 单笔退款 > 原额 | 同上 |
| 退款日期早于回款日期 | `422 REFUND_BEFORE_PAYMENT` |
| 金额 ≤ 0 | `422 PAYMENT_AMOUNT_INVALID` / `REFUND_AMOUNT_INVALID` |

### 4.5 人工调整单与审批

- `POST /api/admin/ref/adjustments`：**finance** 角色创建；金额可正可负但不得为 0；`reason_text` 与 `evidence_ref`（依据附件引用）必填，缺失 422。
- `POST /api/admin/ref/adjustments/{id}/approve | reject`：**channel_manager** 角色；角色不符 403 `ROLE_FORBIDDEN`。
- 只有 `status=APPROVED` 且 `settlement_id IS NULL` 的调整单会进入结算；`PENDING` / `REJECTED` 一律不进入。
- 审批发生在某一期结算之后时，该调整单仍是「未结算」，自然落到下一期。

### 4.6 结算单

- `POST /api/v1/ref/settlements` 按期生成，明细两类：
  - `ACCRUAL`：本期（按 `source_paid_at` 落在 `[period_start, period_end)`）内所有未结算奖励的**净额** `gross_fen - reversed_fen`（净额为 0 的全额冲回奖励只挂接、不出明细行）；
  - `ADJUSTMENT`：所有已审批且未结算的调整单（正负皆可）。
- `total_amount_fen = Σ 明细金额`；`line_count` 为明细行数。
- `POST /api/v1/ref/settlements/{id}/pay` 将结算单置 `PAID`，其 `ACCRUAL` 明细对应的奖励置 `PAID`。
- 同一 `(org, site, period_no)` 同时只允许一张有效结算单（部分唯一索引 + 应用层再校验）。

## 5. 数据模型

| 表 | 作用 | 关键列 |
| --- | --- | --- |
| `ref_rule_versions` | 锁定的规则版本 | `clawback_days`、`accrual_rate_bps`、`locked_at` |
| `ref_payments` | 回款 | `payee_id`、`amount_fen`、`paid_at`、`is_first_payment` |
| `ref_rewards` | 奖励计提行 | `gross_fen`、`reversed_fen`、`status`、`settlement_id`、`accrual_window_*`、`calc_trace` |
| `ref_refunds` | 退款记录 + 冲回判定 | `in_clawback_window`、`days_after_payment`、`reversal_fen`、`calc_trace` |
| `ref_reversals` | 每笔冲回的落点 | `kind`(DIRECT/ADJUSTMENT)、`amount_fen`、`adjustment_id` |
| `ref_reward_adjustments` | 调整单（正/负） | `amount_fen`、`reason_code`、`status`、`kind`、`source_reward_id`、`settlement_id` |
| `ref_settlements` | 结算单 | `period_no`、`total_amount_fen`、`status`、`line_count` |
| `ref_settlement_lines` | 结算明细 | `kind`(ACCRUAL/ADJUSTMENT)、`ref_id`、`amount_fen` |

所有业务表含平台审计列：`id(UUID) / org_id / site_id / created_at / created_by / updated_at / deleted_at`（软删除）。
迁移：`alembic/versions/b8500eb10206_initial_schema.py`（8 张业务表 + 30 个索引，含 `ix_ref_settlements_period_active` 部分唯一索引）。

## 6. 接口一览

```text
POST /api/v1/ref/payments                        回款登记（首笔 -> 自动计提奖励）
POST /api/v1/ref/refunds                         退款登记（窗口内 -> 冲回 / 负数调整单）
GET  /api/v1/ref/rewards?payee_id=               查询奖励计提行
POST /api/v1/ref/settlements                     按期生成结算单
GET  /api/v1/ref/settlements/{id}                结算单详情（含明细）
POST /api/v1/ref/settlements/{id}/pay            结算单置为已付款
POST /api/admin/ref/adjustments                  创建人工调整单（finance）
POST /api/admin/ref/adjustments/{id}/approve     审批通过（channel_manager）
POST /api/admin/ref/adjustments/{id}/reject      审批驳回（channel_manager）
GET  /api/admin/ref/adjustments?status=          调整单列表
GET  /healthz                                    健康检查
```

身份来自平台网关透传的请求头（本单用桩实现，见 `app/api/deps.py`）：`X-Actor-Id`、`X-Actor-Role`、`X-Org-Id`、`X-Site-Id`。

```bash
curl -X POST http://127.0.0.1:8000/api/v1/ref/payments ^
  -H "Content-Type: application/json" -H "X-Actor-Id: ops.demo" -H "X-Actor-Role: operator" ^
  -d "{\"payee_id\":\"CH-MEMBER-0001\",\"amount_fen\":1000,\"paid_at\":\"2026-01-10T09:00:00\"}"

curl -X POST http://127.0.0.1:8000/api/v1/ref/refunds ^
  -H "Content-Type: application/json" -H "X-Actor-Id: ops.demo" -H "X-Actor-Role: operator" ^
  -d "{\"payment_id\":\"<payment uuid>\",\"amount_fen\":500,\"refunded_at\":\"2026-04-09T09:00:00\"}"
```

## 7. 验收标准对照（AC -> 用例 -> 证据）

| AC | 要求 | 测试用例 | 证据文件 |
| --- | --- | --- | --- |
| AC1 | 第 89 天半额退款冲回一半；第 91 天不冲回 | `tests/test_ac1_clawback_window.py`（5 例） | `reports/ac1-clawback-window.log` |
| AC2 | 已付款奖励被冲回 -> 负数调整单 -> 进下一期结算 | `tests/test_ac2_paid_reversal_adjustment.py` + `tests/test_api.py::test_end_to_end_paid_reward_reversal_via_api` | `reports/ac2-paid-reversal-adjustment.log` |
| AC3 | 未审批的人工调整不进结算 | `tests/test_ac3_adjustment_approval.py` + `tests/test_api.py`（角色与校验） | `reports/ac3-adjustment-approval.log` |
| AC4 | 边界：累计部分退款不超原额、超额退款拒绝 | `tests/test_ac4_edges.py`（5 例） | `reports/ac4-refund-edges.log` |

机器行样例（`reports/ac1-clawback-window.log` 第 2 行，原文一行一个 JSON）：

```json
{"case": "ac1.2.day89_half_refund", "ac": "AC1", "title": "day 89 half refund (2026-04-09) reverses exactly 500 fen", "expected": {"days_after_payment": 89, "in_window": true, "applied_fen": 500, "reversed_fen": 500, "reward_status": "PARTIALLY_REVERSED"}, "actual": {"days_after_payment": 89, "in_window": true, "applied_fen": 500, "reversed_fen": 500, "reward_status": "PARTIALLY_REVERSED"}, "pass": true, "detail": {"refund_id": "...", "calc_trace": {"stage": "refund_clawback_decision", "days_after_payment": 89, "clawback_days": 90, "in_clawback_window": true, "requested_fen": 500, "applied_fen": 500}}}
```

`reports/summary.json` 汇总每个 case 与 pytest 结果（`totals`：15 个证据 case / 20 个 pytest 用例）。日期全部由 `paid_at` 计算，不硬编码天数：`2026-01-10 + 89 天 = 2026-04-09`，`+ 91 天 = 2026-04-11`。

## 8. 证据与复现

```bash
python -m pytest                                                 # 20 passed
python scripts/run_evidence.py                                   # 15/15 case passed, summary.json
python -m pytest tests/test_ac2_paid_reversal_adjustment.py -v    # 单条 AC 复跑
```

- 证据目录：`reports/`（`ac1-clawback-window.log`、`ac2-paid-reversal-adjustment.log`、`ac3-adjustment-approval.log`、`ac4-refund-edges.log`、`summary.json`）。
- 每行一个 JSON：`case / ac / title / expected / actual / pass / detail`，`pass` 为布尔。
- 证据脚本与 pytest 用同一批 service 函数，不是另写一份「演示代码」。

## 9. 已知边界与 mock 点

| 项 | 现状 |
| --- | --- |
| 身份/RBAC | 由平台网关透传请求头的**桩**：`X-Actor-Id`/`X-Actor-Role`，角色取 `finance`/`channel_manager`/`operator`；未接统一认证中心（依赖工单未到）。 |
| 租户上下文 | `X-Org-Id`/`X-Site-Id` 请求头 + 环境变量兜底；未接门户会话。 |
| 附件 | 只存 `evidence_ref` 字符串（`attachment://mock/...`），未接对象存储上传、未做病毒扫描。 |
| 规则版本 | 由本服务首次使用时按参数生成并锁定；未接「规则中心」的下发与审批流。 |
| 回款/退款来源 | 只做登记接口（人工或上游推送均可调用）；未接支付网关回调与对账文件。 |
| 时间 | 全链路统一 **naive UTC**（两种后端一致）；对外 ISO 字符串不含时区后缀。若需要 `timestamptz` 语义，替换 `app/db.py` 的列类型并重跑迁移即可，业务逻辑不依赖时区。 |
| 结算锁定 | 提供 `OPEN -> PAID`；`LOCKED` 状态已建模但未实现独立的「锁定」动作（下一步可加）。 |
| 通知/导出 | 未做结算单 PDF / 邮件；未做多币种（`currency` 列已留）。 |
| PG 实机验证 | 生产侧按 PG16 语义写（`JSONB`/`UUID`/部分索引），但本机只有 SQLite，未连接真实 PG 实例跑迁移与用例。 |

## 10. 目录结构

```text
app/
  api/            deps（会话/身份桩/角色守卫）、payments、adjustments、settlements 路由
  services/       accrual（计提）、reversal（冲回）、adjustments（调整单审批）、settlements（结算）
  models.py       8 张业务表 + 审计列
  db.py           GUID / JSONB-兼容 JSON / UTC 时间 / 引擎与会话
  enums.py        状态与原因码（TIMES_REVERSAL -> REFUND_CLAWBACK 归一，规范值为 REFUND_CLAWBACK）
  schemas.py      pydantic v2 请求响应模型
alembic/          迁移环境与版本（0001 初始 schema）
scripts/          run_evidence.py（AC 证据生成）
tests/            AC1..AC4 + API 测试（20 例）
reports/          验收证据（可重复生成，随仓库提交）
```
