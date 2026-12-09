"""S2-IAM 接口桩：登录态与数据范围。

真实环境由 IAM 中间件把已认证用户与站点范围注入 request.state；本单提供同等语义的最小实现：
X-User-Id 头（或显式注入）→ org_users；数据范围取 user_role_bindings.site_id（空=全站）。
"""
import uuid
from dataclasses import dataclass

from fastapi import Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.payment import OrgUser, UserRoleBinding


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    org_id: uuid.UUID
    account: str
    display_name: str
    roles: tuple[str, ...]
    site_ids: tuple[uuid.UUID, ...]
    all_sites: bool


def load_principal(session: Session, user_id: uuid.UUID) -> Principal:
    user = session.get(OrgUser, user_id)
    if user is None:
        raise HTTPException(status_code=401, detail={"code": "UNAUTHENTICATED"})
    rows = list(
        session.scalars(
            select(UserRoleBinding).where(UserRoleBinding.user_id == user.id)
        )
    )
    site_ids = tuple(b.site_id for b in rows if b.site_id is not None)
    return Principal(
        user_id=user.id,
        org_id=user.org_id,
        account=user.account,
        display_name=user.display_name,
        roles=tuple(sorted({b.role_code for b in rows})),
        site_ids=site_ids,
        all_sites=any(b.site_id is None for b in rows),
    )


def principal_dep(
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
) -> Principal:
    injected = getattr(request.state, "principal", None)
    if injected is not None:
        return injected
    if not x_user_id:
        raise HTTPException(status_code=401, detail={"code": "UNAUTHENTICATED"})
    try:
        uid = uuid.UUID(x_user_id)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail={"code": "UNAUTHENTICATED"}) from exc
    session = _session_of(request)
    return load_principal(session, uid)


def _session_of(request: Request) -> Session:
    session = getattr(request.state, "session", None)
    if session is not None:
        return session
    from app.db.session import make_engine, make_session_factory

    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        factory = make_session_factory(make_engine())
        request.app.state.session_factory = factory
    session = factory()
    request.state.owned_session = session
    return session


def session_dep(request: Request):
    session = _session_of(request)
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        if getattr(request.state, "owned_session", None) is session:
            session.close()


def scope_of(principal: Principal) -> list:
    return [] if principal.all_sites else list(principal.site_ids)