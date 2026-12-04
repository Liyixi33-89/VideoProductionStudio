"""多供应商故障转移（FR-11.4）：纯函数解析主协议不可用时的备用链。

设计：ProtocolDescriptor.fallbackProtocolIds 声明备用协议顺序；本模块从注册表
解析出「主协议 → 备用1 → 备用2 → …」的候选链。调用方（工作流节点）逐个尝试，
首个 submit 成功即停；全部失败才发 provider.failover 事件并终止该作业。

不引入重型「能力组」实体——备链是主协议上的有序 id 列表，简单、可编辑、可回放。
"""

from __future__ import annotations

from collections.abc import Iterable

from ...contracts.protocols import ProtocolDescriptor


class FailoverResolutionError(ValueError):
    """故障转移链解析失败：主协议或备用协议不存在于注册表。"""


def resolve_failover_chain(
    primary: ProtocolDescriptor,
    registry: dict[str, ProtocolDescriptor],
) -> list[ProtocolDescriptor]:
    """解析主协议 + 备用协议的候选链（主协议在前）。

    返回顺序即尝试顺序；去重且排除主协议自身。若备用 id 不存在则抛错，
    避免静默跳过导致「声明了备用却无声失败」。
    """
    chain: list[ProtocolDescriptor] = [primary]
    seen: set[str] = {primary.id}

    for fallback_id in primary.fallback_protocol_ids:
        if fallback_id == primary.id:
            continue
        if fallback_id in seen:
            continue
        candidate = registry.get(fallback_id)
        if candidate is None:
            raise FailoverResolutionError(
                f"fallback protocol '{fallback_id}' not registered (primary='{primary.id}')"
            )
        chain.append(candidate)
        seen.add(candidate.id)

    return chain


def candidates_for_capability(
    chain: Iterable[ProtocolDescriptor],
    capability: str,
) -> list[ProtocolDescriptor]:
    """从候选链中筛出具备某能力声明的协议（用于按能力选协议）。"""
    result: list[ProtocolDescriptor] = []
    for descriptor in chain:
        caps = descriptor.capabilities
        value = getattr(caps, capability, None)
        # 能力字段为 bool | None；None 视为「未声明」即不支持，True 才通过
        if value is True:
            result.append(descriptor)
    return result
