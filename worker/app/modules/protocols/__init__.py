"""ProtocolRegistry：默认预设 + 用户自定义模式 + 多供应商故障转移。"""

from .failover import (
    FailoverResolutionError,
    candidates_for_capability,
    resolve_failover_chain,
)

__all__ = [
    "FailoverResolutionError",
    "candidates_for_capability",
    "resolve_failover_chain",
]
