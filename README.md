# clawhunt-2858-fin-payment-reminders

应收（分期）到期/逾期提醒与企业微信应用消息投递，对应需求 S4-FIN-005。

## 能力

- 六个提醒节点：`due_D7` / `due_D3` / `due_D0` / `overdue_D1` / `overdue_D7` / `overdue_D15`。
- `payment_reminder_rules` 配置表：按站点（site）覆写收件人/节点参数，未覆写回落全局默认行。
- 收件人：到期前 7/3/当天 → 招商顾问 + 会员经理；逾期第 1/7 天 → 招商顾问 + 会员经理 + 财务；
  逾期第 15 天 → 再抄送运营主管（CC）。合同上的对接人字段优先，缺失时按站点角色绑定兜底。
- `reminder_logs` 以 `(item_id, rule_code)` 唯一索引去重：同一节点重复运行不会重复发送（跨进程并发也成立）。
- 会员付款通知不自动发送：先生成 `pending_confirm` 记录，会员经理在工作台确认后才发送一条并留痕。
- 已结清（未收金额 ≤ 0）/ 减免 / 取消 的分期与费用项不再提醒。
- 金额一律“分 → 元”两位小数（`Decimal`，`1.00 元` 而不是 `1.0 元`）。

## 目录

```
app/core/         配置、时钟、日志
app/db/           Base / 会话 / 模型注册
app/models/       分期、提醒规则、台账、待发通知
app/services/reminder/  money / nodes / rules / recipients / templates / outbox
app/services/notify/    企业微信客户端（未就绪时为 Stub）
app/jobs/payment_reminders.py  每日任务入口
app/api/crm/payment_notices.py 会员经理确认接口
migrations/       Alembic（0001_payment_reminder）
tests/            AC1~AC4 四个模块
```

## 运行

```bash
pip install -r requirements.txt

export DATABASE_URL='postgresql+psycopg://<db_user>:<db_password>@<db_host>:5432/<db_name>'
export PAYMENT_REMINDER_SCHEMA='payrem'          # 业务表所在 schema（默认 payrem_test）

alembic -c alembic.ini upgrade head               # 建 schema 与表
python -m app.jobs.payment_reminders --org-id <uuid> [--today 2026-12-09] [--site-id <uuid>]

python -m pytest -q                               # 需要真实 PostgreSQL 16；未设置 DATABASE_URL 时跳过
```

企业微信：`WECOM_CORP_ID` / `WECOM_AGENT_ID` / `WECOM_SECRET` 未配置时自动使用 Stub（不外发、只记账），配置后走真实接口。

## 环境变量

| 变量 | 必填 | 说明 |
| --- | --- | --- |
| `DATABASE_URL` | 是 | PostgreSQL 16 连接串；测试与运行都从这里读，不落盘。 |
| `PAYMENT_REMINDER_SCHEMA` | 否 | 业务表所在 schema，默认 `payrem_test`。同一库上并发跑多份测试时各用不同值即可互不干扰。 |
| `ORG_ID` | 视部署 | 单租户部署时填集团 UUID，迁移会把 6 条全局默认规则落到该集团下。**多租户库请留空**：`payment_reminder_rules.org_id` 是 NOT NULL，留空时迁移跳过全局种子，由各租户自行调 `seed_default_rules` 建规则。 |
| `WECOM_CORP_ID` / `WECOM_AGENT_ID` / `WECOM_SECRET` | 否 | 企业微信应用消息凭据；不填则走桩。 |

注意：若在本机复跑时库里有同名的残留 schema（例如上次运行中断），先执行 `DROP SCHEMA <schema> CASCADE` 再用，否则迁移会报 relation already exists；测试结束后 `[leak-check]` 会打印残留表清单，正常应为空。

## 已知限制

- 去重闸门是 `reminder_logs` 唯一索引。运维若手工删除台账行，下一轮会重发；删除台账时应同步清理 `outbox_notifications` 对应行（`tests/test_idempotent_send.py::test_rerun_after_log_deletion_resends` 覆盖了这一行为）。
- 一个节点一条应用消息、多收件人一次下发；CC（运营主管）单独一条，因此每节点台账 1 条、企业微信调用 1~2 次。
- 会员付款通知有效期默认 7 天（`OUTBOX_EXPIRE_DAYS`），过期后状态置 `expired`，需重新生成。



## 离线自检（不需要数据库）

```
python test_selfcheck.py
```

逐条打印 PASS/FAIL，覆盖 13 个提醒节点命中判定 + 8 组金额格式 + 1..1999 分无浮点漂移，共 22 项；不读 `DATABASE_URL`、不连 PostgreSQL、不发网络。
