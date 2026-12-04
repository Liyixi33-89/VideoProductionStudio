"""内置协议预设：一次内置多家，均为可编辑模板（非硬编码白名单）。"""

from __future__ import annotations

from ...contracts.protocols import Capabilities, Pricing, ProtocolDescriptor

BUILTIN_PROTOCOLS: list[ProtocolDescriptor] = [
    ProtocolDescriptor(
        id="openai-compatible",
        name="OpenAI 兼容协议",
        mode="builtin",
        baseUrl="https://api.openai.com/v1",
        authScheme="bearer",
        requestMapping={"images": "/images/generations", "chat": "/chat/completions"},
        responseMapping={"images": "data[0].url"},
        capabilities=Capabilities(
            supportsRefImages=False,
            maxRefImages=0,
            supportsImageToVideo=False,
            nativeAudio=False,
            supportsVoiceCloning=False,
        ),
        pricing=Pricing(costPerImage=0.04, costPer1kChars=0.015, currency="USD"),
    ),
    ProtocolDescriptor(
        id="anthropic-compatible",
        name="Anthropic 兼容协议",
        mode="builtin",
        baseUrl="https://api.anthropic.com/v1",
        authScheme="header",
        requestMapping={"messages": "/messages"},
        responseMapping={"text": "content[0].text"},
        capabilities=Capabilities(
            supportsRefImages=True,
            maxRefImages=4,
            supportsImageToVideo=False,
            nativeAudio=False,
            supportsVoiceCloning=False,
        ),
    ),
    ProtocolDescriptor(
        id="gemini-compatible",
        name="Gemini 兼容协议",
        mode="builtin",
        baseUrl="https://generativelanguage.googleapis.com/v1beta",
        authScheme="header",
        requestMapping={"generateContent": "/models/{model}:generateContent"},
        responseMapping={"text": "candidates[0].content.parts[0].text"},
        capabilities=Capabilities(
            supportsRefImages=True,
            maxRefImages=14,
            supportsFirstLastFrame=True,
            supportsImageToVideo=True,
            nativeAudio=True,
            supportsVoiceCloning=False,
            supportsInpainting=True,  # FR-13：局部重绘能力声明
            supportsControlnet=True,  # P2：草图/骨架/深度控制能力声明
        ),
        pricing=Pricing(costPerSecond=0.1, currency="USD"),
    ),
]
