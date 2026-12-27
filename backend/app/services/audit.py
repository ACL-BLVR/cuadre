from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthContext
from app.models.entities import AuditEvent


async def record_audit(
    session: AsyncSession,
    *,
    org_id: UUID,
    actor: AuthContext | None,
    entity_type: str,
    entity_id: str | UUID,
    action: str,
    before_state: dict[str, Any] | None = None,
    after_state: dict[str, Any] | None = None,
    note: str | None = None,
) -> AuditEvent:
    event = AuditEvent(
        org_id=org_id,
        actor_user_id=actor.user_id if actor else None,
        actor_email=actor.email if actor else "system",
        entity_type=entity_type,
        entity_id=str(entity_id),
        action=action,
        before_state=before_state,
        after_state=after_state,
        note=note,
    )
    session.add(event)
    return event
