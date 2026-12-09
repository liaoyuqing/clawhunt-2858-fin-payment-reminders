"""AC2：同一节点重复运行任务不重复发送（唯一索引兜底 + 多连接并发）。"""
import os
import threading
import uuid

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.jobs.payment_reminders import run
from app.models import OutboxNotification, ReminderLog
from tests.conftest import TODAY


def test_concurrent_claims_on_committed_ledger(schema, org_id):
    from sqlalchemy import create_engine

    # 独立卡池：线程里各取一条连接，避免与 engine 夹具的池化连接互相串用
    engine = create_engine(os.environ["DATABASE_URL"], future=True)
    """两个独立连接并发抢同一 (item_id, rule_code)：唯一索引让重复的那条插不进去。"""
    item_id = uuid.uuid4()
    insert_sql = text(
        f'INSERT INTO "{schema}".reminder_logs '
        "(org_id, site_id, item_id, rule_code, installment_id, reminder_date, recipients) "
        "VALUES (:org, :site, :item, :code, :inst, CURRENT_DATE, '{}')"
    )
    base = {"org": org_id, "site": item_id, "item": item_id, "inst": uuid.uuid4()}

    first = engine.connect()
    second = engine.connect()
    try:
        first.exec_driver_sql(f'SET search_path TO "{schema}", public')
        second.exec_driver_sql(f'SET search_path TO "{schema}", public')
        first.execute(insert_sql, {**base, "code": "overdue_D1"})
        first.commit()  # 台账提交后，第二个连接才看得见这条节点

        barrier = threading.Barrier(3, timeout=30)
        outcome: dict[str, str] = {}

        def attempt(code: str, key: str) -> None:
            # 每个线程用自己的连接：SQLAlchemy Connection 不是线程安全的
            conn = engine.connect()
            try:
                conn.exec_driver_sql(f'SET search_path TO "{schema}", public')
                barrier.wait()
                conn.execute(text("SET LOCAL lock_timeout = '10s'"))
                conn.execute(insert_sql, {**base, "code": code})
                conn.commit()
                outcome[key] = "inserted"
            except IntegrityError:
                conn.rollback()
                outcome[key] = "blocked"
            except OperationalError:  # 锁等待超时同样是被占位挡住
                conn.rollback()
                outcome[key] = "lock_timeout"
            finally:
                conn.close()

        threads = [
            threading.Thread(target=attempt, args=("overdue_D1", "same_node")),
            threading.Thread(target=attempt, args=("due_D7", "other_node")),
        ]
        for t in threads:
            t.start()
        barrier.wait()
        for t in threads:
            t.join(timeout=60)

        rows = second.execute(
            text(f'SELECT rule_code FROM "{schema}".reminder_logs WHERE item_id = :i'),
            {"i": item_id},
        ).scalars().all()
        print(f"[concurrent] outcomes={outcome} ledger={sorted(rows)}")
        assert outcome["same_node"] in ("blocked", "lock_timeout")
        assert rows.count("overdue_D1") == 1
    finally:
        first.close()
        second.close()
        engine.dispose()


def test_rerun_after_log_deletion_resends(session, org_id, six_installments, stub_client):
    """运维手段：删掉台账并清掉对应 outbox 记录后重跑会重发（README 已说明该限制）。"""
    run(session, org_id=org_id, today=TODAY, client=stub_client)
    for log in session.scalars(
        select(ReminderLog).where(ReminderLog.org_id == org_id)
    ).all():
        session.delete(log)
    for row in session.scalars(
        select(OutboxNotification).where(OutboxNotification.audience == "internal")
    ).all():
        session.delete(row)
    session.flush()
    again = run(session, org_id=org_id, today=TODAY, client=stub_client)
    print(f"[rerun] sent={again.sent} skipped={again.skipped}")
    assert again.sent == 6
    assert session.scalar(
        select(func.count()).select_from(ReminderLog).where(ReminderLog.org_id == org_id)
    ) == 6


def test_same_node_rerun_is_noop(session, org_id, six_installments, stub_client):
    """同一天连跑两次：第二次 0 发送、6 次跳过，应用消息调用次数不增加。"""
    first = run(session, org_id=org_id, today=TODAY, client=stub_client)
    calls_after_first = len(stub_client.calls)
    second = run(session, org_id=org_id, today=TODAY, client=stub_client)
    print(f"[idempotent] first sent={first.sent} skipped={first.skipped} "
          f"second sent={second.sent} skipped={second.skipped} "
          f"stub_calls={calls_after_first}->{len(stub_client.calls)}")
    assert first.sent == 6
    assert first.skipped == 0
    assert second.sent == 0
    assert second.skipped == 6
    assert len(stub_client.calls) == calls_after_first
    mine = session.scalar(
        select(func.count()).select_from(ReminderLog).where(ReminderLog.org_id == org_id)
    )
    assert mine == 6  # 本租户台账恰好 6 条（并发用例的临时行另有归属）


def test_forced_duplicate_insert_raises_unique_violation(session, org_id, six_installments, stub_client):
    """唯一索引 (item_id, rule_code) 是真约束：绕过台账查询直接插第二条必须报 IntegrityError。"""
    run(session, org_id=org_id, today=TODAY, client=stub_client)
    log = session.scalars(
        select(ReminderLog).where(ReminderLog.org_id == org_id)
    ).first()
    dup = ReminderLog(
        org_id=log.org_id, site_id=log.site_id, item_id=log.item_id, rule_code=log.rule_code,
        installment_id=log.installment_id, reminder_date=TODAY, channel="wecom",
        recipients=list(log.recipients),
    )
    with pytest.raises(IntegrityError):
        with session.begin_nested():
            session.add(dup)


def test_outbox_unique_blocks_duplicate_internal_row(session, org_id, six_installments, stub_client):
    """outbox 唯一键 (source_type, source_id, rule_code, audience) 同样兜底。"""
    run(session, org_id=org_id, today=TODAY, client=stub_client)
    row = session.scalars(
        select(OutboxNotification).where(OutboxNotification.audience == "internal")
    ).first()
    with pytest.raises(IntegrityError):
        with session.begin_nested():
            session.add(OutboxNotification(
                org_id=row.org_id, site_id=row.site_id, source_type=row.source_type,
                source_id=row.source_id, rule_code=row.rule_code, audience=row.audience,
                status="pending_confirm", recipients=list(row.recipients),
            ))