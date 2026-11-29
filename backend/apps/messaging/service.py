"""Descriptor of the messaging service (next.md B3)."""

from backend.services.base import Mount, NavEntry, ServiceDescriptor

SERVICE = ServiceDescriptor(
    id="messaging",
    name="Messages",
    description="Conversations between users, experts and administrators.",
    mounts=(Mount("messaging/", "backend.apps.messaging.urls"),),
    nav=(NavEntry("Messages", "/messages", order=70),),
)
