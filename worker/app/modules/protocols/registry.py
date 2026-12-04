"""ProtocolRegistry：默认预设 + 用户自定义模式（Python 侧持有）。"""

from __future__ import annotations

from ...contracts.protocols import ProtocolDescriptor
from .builtin import BUILTIN_PROTOCOLS


class ProtocolRegistry:
    def __init__(self, builtin: list[ProtocolDescriptor] | None = None) -> None:
        self._descriptors: dict[str, ProtocolDescriptor] = {}
        for descriptor in builtin if builtin is not None else BUILTIN_PROTOCOLS:
            self._descriptors[descriptor.id] = descriptor

    def register(self, descriptor: ProtocolDescriptor) -> None:
        self._descriptors[descriptor.id] = descriptor

    def get(self, descriptor_id: str) -> ProtocolDescriptor | None:
        return self._descriptors.get(descriptor_id)

    def list(self) -> list[ProtocolDescriptor]:
        return list(self._descriptors.values())

    def unregister(self, descriptor_id: str) -> bool:
        descriptor = self._descriptors.get(descriptor_id)
        if descriptor is not None and descriptor.mode == "builtin":  # use_enum_values=True → str
            return False
        return self._descriptors.pop(descriptor_id, None) is not None


protocol_registry = ProtocolRegistry()
