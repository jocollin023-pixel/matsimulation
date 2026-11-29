"""Who may start a conversation with whom (next.md B3). Stdlib only.

* user   -> expert, admin
* expert -> expert, admin
* admin  -> anyone (to answer or follow up)

User-to-user conversations are not allowed. Once a conversation exists, both participants
may always reply, whatever their roles are now.
"""

from __future__ import annotations

from shared.enums import UserRole

CAN_START: dict[str, frozenset[str]] = {
    UserRole.USER: frozenset({UserRole.EXPERT, UserRole.ADMIN}),
    UserRole.EXPERT: frozenset({UserRole.EXPERT, UserRole.ADMIN}),
    UserRole.ADMIN: frozenset({UserRole.USER, UserRole.EXPERT, UserRole.ADMIN}),
}


def can_start(sender_role: str, recipient_role: str) -> bool:
    return str(recipient_role) in CAN_START.get(str(sender_role), frozenset())


def contact_roles(sender_role: str) -> list[str]:
    return sorted(CAN_START.get(str(sender_role), frozenset()))
