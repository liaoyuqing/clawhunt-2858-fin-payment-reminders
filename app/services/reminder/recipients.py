"""收件人解析：业务角色 → 企业微信 userid，数据范围按站点。

S2-IAM 真实工单未就绪，这里读 S2-IAM 接口桩三张表（org_users / user_role_bindings / employee_seats）。
"""
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.models.payment import Contract, EmployeeSeat, OrgUser, UserRoleBinding

ROLE_LABELS = {
    "leasing_advisor": "招商顾问",
    "member_manager": "会员经理",
    "finance": "财务",
    "ops_supervisor": "运营主管",
}

CONTRACT_FIELDS = {
    "leasing_advisor": "leasing_advisor_user_id",
    "member_manager": "member_manager_user_id",
    "finance": "finance_user_id",
    "ops_supervisor": "ops_supervisor_user_id",
}


def _wecom_of(session: Session, user_id) -> str | None:
    if user_id is None:
        return None
    user = session.get(OrgUser, user_id)
    if user is None:
        return None
    return user.wecom_userid or None


def _role_users(session: Session, org_id, role_code: str, site_id) -> list[str]:
    rows = session.execute(
        select(OrgUser.wecom_userid)
        .join(UserRoleBinding, UserRoleBinding.user_id == OrgUser.id)
        .where(
            UserRoleBinding.org_id == org_id,
            UserRoleBinding.role_code == role_code,
            OrgUser.wecom_userid.is_not(None),
            or_(UserRoleBinding.site_id.is_(None), UserRoleBinding.site_id == site_id),
        )
        .order_by(OrgUser.account)
    )
    return [r[0] for r in rows if r[0]]


def _site_seat_users(session: Session, org_id, seat_type: str, site_id) -> list[str]:
    rows = session.execute(
        select(OrgUser.wecom_userid)
        .join(EmployeeSeat, and_(EmployeeSeat.user_id == OrgUser.id, EmployeeSeat.site_id == site_id))
        .where(
            EmployeeSeat.org_id == org_id,
            EmployeeSeat.seat_type == seat_type,
            OrgUser.wecom_userid.is_not(None),
        )
        .order_by(OrgUser.account)
    )
    return [r[0] for r in rows if r[0]]


def resolve_role_userids(session: Session, contract: Contract, role_codes) -> list[str]:
    """按角色取企业微信 userid：合同指定人优先，缺失时按站点兜底（招商顾问走工位）。"""
    out: list[str] = []
    for role in role_codes:
        field = CONTRACT_FIELDS.get(role)
        got = None
        if field:
            got = _wecom_of(session, getattr(contract, field))
        if got is None:
            if role == "leasing_advisor":
                got_list = _site_seat_users(session, contract.org_id, "leasing_advisor", contract.site_id)
            else:
                got_list = _role_users(session, contract.org_id, role, contract.site_id)
            for w in got_list:
                if w not in out:
                    out.append(w)
            continue
        if got not in out:
            out.append(got)
    return out