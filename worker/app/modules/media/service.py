"""媒体处理引擎（无 API Key）：图片拼接、真实 FFmpeg 视频合成。

分层原则：图片合成视频 ≠ 图片生成视频。本模块处理前者——排序、转场素材、
字幕与配音对齐、编码；不需要视频生成模型。真实视频生成由视频 Provider
负责，两者可独立接入。

ffmpeg 二进制优先取 WORKER_FFMPEG_PATH，否则自动探测随包分发的
node_modules/ffmpeg-static（pnpm add -Dw ffmpeg-static）。
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

from PIL import Image, ImageDraw

from ...contracts.production import MediaEngineConfig
from ...paths import file_uri_to_path, local_path

__all__ = [
    "MediaEngineError",
    "build_ffmpeg_slideshow_command",
    "compose_slideshow",
    "resolve_media_path",
    "run_ffmpeg",
    "stitch_images",
]


class MediaEngineError(ValueError):
    """媒体引擎不可用：ffmpeg 未安装或素材非法。"""


def _load_image(url_or_path: str) -> Image.Image:
    """读取图片：file:// 用本地文件，mock:// 用确定性占位图。"""
    if url_or_path.startswith("file://"):
        path = file_uri_to_path(url_or_path)
        if not path.is_file():
            raise MediaEngineError(f"image file not found: {path}")
        return Image.open(path).convert("RGB")
    if url_or_path.startswith(("http://", "https://")):
        raise MediaEngineError("remote image download is not wired; provider integration required")
    img = Image.new("RGB", (780, 440), (36, 42, 58))
    draw = ImageDraw.Draw(img)
    draw.rectangle((2, 2, 777, 437), outline=(118, 138, 178), width=3)
    draw.text((16, 16), url_or_path[:64], fill=(206, 216, 234))
    return img


def resolve_media_path(value: str | None) -> Path | None:
    """把 file:// / 绝对路径 / 相对路径统一成存在的本地文件。"""
    return local_path(value)


def stitch_images(
    image_urls: list[str],
    output_dir: str | Path,
    idem_key: str,
    format: str = "png",
) -> dict:
    """把多张图片纵向拼接成长图（条漫/分镜图集），不需要任何 AI API。"""
    if not image_urls:
        raise MediaEngineError("no images to stitch")

    images = [_load_image(url) for url in image_urls]
    width = max(img.width for img in images)
    height = sum(img.height for img in images)
    canvas = Image.new("RGB", (width, height), (255, 255, 255))
    y = 0
    for img in images:
        canvas.paste(img, ((width - img.width) // 2, y))
        y += img.height

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_key = re.sub(r"[^A-Za-z0-9_.-]", "_", idem_key)
    ext = "pdf" if format == "pdf" else "png"
    out_path = out_dir / f"{safe_key}.{ext}"
    if ext == "pdf":
        canvas.save(out_path, "PDF", resolution=100.0)
    else:
        canvas.save(out_path, "PNG")
    return {
        "outputUrl": out_path.resolve().as_uri(),
        "format": ext,
        "imageCount": len(images),
        "size": {"width": width, "height": height},
    }


def build_slideshow_manifest(
    image_paths: list[Path],
    durations: list[float],
    output_dir: str | Path,
    idem_key: str,
) -> Path:
    """生成 ffmpeg concat demuxer manifest（file + duration 交替）。"""
    if len(image_paths) != len(durations):
        raise MediaEngineError("image_paths and durations length mismatch")
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_key = re.sub(r"[^A-Za-z0-9_.-]", "_", idem_key)
    manifest = out_dir / f"{safe_key}.concat.txt"
    lines: list[str] = []
    for path, duration in zip(image_paths, durations):
        # 必须写绝对路径：concat demuxer 以 manifest 所在目录解析相对路径
        lines.append(f"file '{path.resolve().as_posix()}'")
        lines.append(f"duration {duration}")
    lines.append(f"file '{image_paths[-1].resolve().as_posix()}'")  # concat 要求末帧重复
    manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return manifest


def build_ffmpeg_slideshow_command(
    manifest: Path,
    output: Path,
    ffmpeg_path: str = "ffmpeg",
    audio: Path | None = None,
    srt: Path | None = None,
) -> list[str]:
    """构造真实可执行的 ffmpeg 命令：图片序列 + 字幕 + 配音 → MP4。

    字幕用 sidecar 输入 + mov_text 编码，避开 Windows 上 subtitles filter
    的路径转义问题（C:\\ 冒号在过滤器里会被误解析）。
    """
    cmd = [ffmpeg_path, "-y", "-f", "concat", "-safe", "0", "-i", str(manifest)]
    if audio is not None:
        cmd += ["-i", str(audio)]
    if srt is not None:
        cmd += ["-i", str(srt)]
    cmd += ["-map", "0:v:0"]
    if audio is not None:
        cmd += ["-map", "1:a:0"]
    if srt is not None:
        cmd += ["-map", f"{2 if audio is not None else 1}:s:0"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "24"]
    if audio is not None:
        cmd += ["-c:a", "aac", "-shortest"]
    if srt is not None:
        cmd += ["-c:s", "mov_text"]
    cmd.append(str(output))
    return cmd


async def run_ffmpeg(command: list[str]) -> tuple[str, str]:
    """真正执行 ffmpeg；失败时带 stderr 摘要抛 MediaEngineError。

    stdout/stderr 重定向到临时文件而不是管道：长视频输出量大，避免整段驻留内存；
    同时规避 Windows 受限环境下命名管道不可用的问题。返回契约不变。
    """
    import tempfile

    with (
        tempfile.TemporaryFile(mode="w+b") as stdout_buf,
        tempfile.TemporaryFile(mode="w+b") as stderr_buf,
    ):
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                stdout=stdout_buf,
                stderr=stderr_buf,
            )
            await process.communicate()
        except (OSError, ValueError) as exc:
            raise MediaEngineError(f"ffmpeg 启动失败: {exc}") from exc

        stdout_buf.seek(0)
        stderr_buf.seek(0)
        stdout = stdout_buf.read()
        stderr = stderr_buf.read()

    if process.returncode != 0:
        detail = stderr.decode("utf-8", errors="replace").strip()[-800:]
        raise MediaEngineError(f"ffmpeg 退出码 {process.returncode}: {detail}")
    return stdout.decode("utf-8", errors="replace"), stderr.decode("utf-8", errors="replace")


async def compose_slideshow(
    image_urls: list[str],
    durations: list[float],
    media: MediaEngineConfig,
    idem_key: str,
    audio_path: str | None = None,
    srt_path: str | None = None,
    srt_text: str | None = None,
    execute: bool = True,
) -> dict:
    """图片合成视频：落地素材 + manifest，并真实调用 ffmpeg 产出 MP4。

    execute=False 只生成命令（供 dry-run / 单元测试使用）。
    """
    from ..production.service import media_engine_available

    out_dir = Path(media.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if not image_urls:
        raise MediaEngineError("no images to compose")
    if len(image_urls) != len(durations):
        raise MediaEngineError("imageUrls and durations length mismatch")

    images = [_load_image(url) for url in image_urls]
    safe_key = re.sub(r"[^A-Za-z0-9_.-]", "_", idem_key)
    image_paths: list[Path] = []
    for index, img in enumerate(images):
        path = out_dir / f"{safe_key}_{index}.png"
        img.save(path, "PNG")
        image_paths.append(path)

    manifest = build_slideshow_manifest(image_paths, durations, out_dir, safe_key)
    output = out_dir / f"{safe_key}.mp4"
    degrades: list[str] = []

    srt_file = resolve_media_path(srt_path)
    if srt_text and srt_file is None:
        srt_file = out_dir / f"{safe_key}.srt"
        srt_file.write_text(srt_text, encoding="utf-8")
    if srt_path and srt_file is None:
        degrades.append(f"字幕文件不可用：{srt_path[:64]}；已跳过字幕")

    audio_file = resolve_media_path(audio_path)
    if audio_path and audio_file is None:
        degrades.append(f"配音文件不可用：{audio_path[:64]}；已跳过配音")

    command = build_ffmpeg_slideshow_command(
        manifest,
        output,
        ffmpeg_path=media.ffmpeg_path,
        audio=audio_file,
        srt=srt_file,
    )

    if not media_engine_available(media):
        if not media.allow_mock_fallback:
            raise MediaEngineError(
                f"ffmpeg '{media.ffmpeg_path}' unavailable; "
                "set WORKER_FFMPEG_PATH or enable allowMockFallback"
            )
        return {
            "outputUrl": f"mock://slideshow/{idem_key}.mp4",
            "command": command,
            "manifest": str(manifest),
            "degradeReason": "; ".join(degrades + ["media engine unavailable; mock fallback"]),
        }

    if execute:
        await run_ffmpeg(command)
        if not output.is_file() or output.stat().st_size == 0:
            raise MediaEngineError(f"ffmpeg did not produce output: {output}")

    return {
        "outputUrl": output.resolve().as_uri(),
        "command": command,
        "manifest": str(manifest),
        "degradeReason": "; ".join(degrades) if degrades else None,
    }
