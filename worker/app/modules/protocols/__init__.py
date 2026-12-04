"""ProtocolRegistry：默认预设 + 用户自定义模式 + 多供应商故障转移 + 连接测试 + 统一 Port 协议。"""

from .connection import ConnectionTestError, test_connection
from .failover import (
    FailoverResolutionError,
    candidates_for_capability,
    resolve_failover_chain,
)
from .http_adapter import HttpAdapterError, HttpImageAdapter
from .port import GenerationPort

__all__ = [
    "ConnectionTestError",
    "FailoverResolutionError",
    "GenerationPort",
    "HttpAdapterError",
    "HttpImageAdapter",
    "candidates_for_capability",
    "resolve_failover_chain",
    "test_connection",
]
