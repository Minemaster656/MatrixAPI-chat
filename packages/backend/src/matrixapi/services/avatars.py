"""Аватары: кроп в квадрат, ресайз, WebP lossless, хранение в data/avatars."""

import asyncio
import io
from uuid import uuid4

from fastapi import UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError

from matrixapi.core.config import Settings


class AvatarError(ValueError):
    """Проблема с загруженным аватаром; текст показывается пользователю."""


def process_avatar(data: bytes, size: int) -> bytes:
    """Центральный кроп в квадрат → ресайз → WebP без потерь.

    Выполняется синхронно и CPU-bound: вызывать через asyncio.to_thread.
    """
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            image = ImageOps.exif_transpose(image)
            has_alpha = image.mode in ("RGBA", "LA") or (
                image.mode == "P" and "transparency" in image.info
            )
            converted = image.convert("RGBA" if has_alpha else "RGB")
            fitted = ImageOps.fit(
                converted,
                (size, size),
                method=Image.Resampling.LANCZOS,
                centering=(0.5, 0.5),
            )
            output = io.BytesIO()
            fitted.save(output, format="WEBP", lossless=True, method=6)
            return output.getvalue()
    except (
        UnidentifiedImageError,
        Image.DecompressionBombError,
        OSError,
        ValueError,
    ) as exc:
        raise AvatarError("Не удалось прочитать изображение") from exc


async def save_avatar(settings: Settings, upload: UploadFile) -> str:
    """Проверяет загрузку, конвертирует и кладёт в data/avatars. Возвращает имя файла."""
    data = await upload.read(settings.avatar_max_bytes + 1)
    if not data:
        raise AvatarError("Пустой файл")
    if len(data) > settings.avatar_max_bytes:
        raise AvatarError(
            f"Аватар больше {settings.avatar_max_bytes // (1024 * 1024)} МБ"
        )

    webp = await asyncio.to_thread(process_avatar, data, settings.avatar_size)
    filename = f"{uuid4().hex}.webp"
    settings.ensure_dirs()
    await asyncio.to_thread((settings.avatars_dir / filename).write_bytes, webp)
    return filename


async def delete_avatar(settings: Settings, filename: str | None) -> None:
    if not filename:
        return
    path = settings.avatars_dir / filename
    await asyncio.to_thread(path.unlink, missing_ok=True)
