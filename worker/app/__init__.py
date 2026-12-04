"""VideoProductionStudio Python AI worker.

职责（ADR-8）：唯一业务数据所有者；LangGraph 编排与 provider adapter 所在运行时。
TS 网关只通过 localhost HTTP 访问本服务，本服务不反向调用 TS。
"""
