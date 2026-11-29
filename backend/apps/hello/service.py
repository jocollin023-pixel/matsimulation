"""Descriptor of the example "hello" service."""

from backend.engines.echo import ENGINE_ID, EchoEngine
from backend.services.base import Mount, NavEntry, ServiceDescriptor

SERVICE = ServiceDescriptor(
    id="hello",
    name="Hello",
    description="Example service: echoes a message through the echo engine.",
    mounts=(Mount("hello/", "backend.apps.hello.urls"),),
    nav=(NavEntry("Hello", "/hello", order=900),),
    engines={ENGINE_ID: EchoEngine},
)
