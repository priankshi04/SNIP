"""
QR codes (PRD FRQ1/FRQ2). A QR always encodes the *short link*, never the
destination, so the destination can change after printing.

Images are stored in MinIO (bucket MINIO_BUCKET). The object name contains a
short hash of the short URL, so if the public base URL (for example the ngrok
address) changes, a fresh QR is generated instead of serving a stale one.
If MinIO is unreachable the image is still generated and returned: storage is
a cache, never a reason for the QR page to fail.
"""
import hashlib
import io
import logging

import qrcode
import qrcode.constants
import qrcode.image.svg

from app.core.config import settings
from app.services.minio_service import download_qr_image, upload_qr_image

logger = logging.getLogger("SNIP.qr")


def build_short_url(link) -> str:
    return f"{settings.SNIP_BASE_URL.rstrip('/')}/{link.short_code}"


def _qr(data: str) -> qrcode.QRCode:
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=12,        # print size: ~500 px for a typical short link
        border=4,
    )
    qr.add_data(data)
    qr.make(fit=True)
    return qr


def _object_name(link, ext: str) -> str:
    digest = hashlib.sha256(build_short_url(link).encode()).hexdigest()[:10]
    return f"{link.tenant_id}/{link.id}-{digest}.{ext}"


def _stored_or_new(link, ext: str, content_type: str, render) -> bytes:
    name = _object_name(link, ext)
    try:
        cached = download_qr_image(name)
        if cached:
            return cached
    except Exception:
        logger.warning("MinIO read failed for %s; generating instead", name)

    data = render()

    try:
        upload_qr_image(name, data, content_type)
    except Exception:
        logger.warning("MinIO write failed for %s; serving without storing", name)
    return data


def make_qr_png(link) -> bytes:
    def render() -> bytes:
        image = _qr(build_short_url(link)).make_image(fill_color="black", back_color="white")
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()

    return _stored_or_new(link, "png", "image/png", render)


def make_qr_svg(link) -> bytes:
    def render() -> bytes:
        image = _qr(build_short_url(link)).make_image(image_factory=qrcode.image.svg.SvgPathImage)
        buffer = io.BytesIO()
        image.save(buffer)
        return buffer.getvalue()

    return _stored_or_new(link, "svg", "image/svg+xml", render)


# Backwards-compatible name used by the links router.
def get_or_create_qr_image(link) -> bytes:
    return make_qr_png(link)
