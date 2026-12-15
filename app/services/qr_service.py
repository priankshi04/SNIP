import io

import qrcode

from app.core.config import settings
from app.services.minio_service import (
    upload_qr_image,
    download_qr_image
)


def get_or_create_qr_image(link):

    object_name = (
        f"{link.tenant_id}/{link.id}.png"
    )

    # Check whether the QR image already exists.
    existing_image = download_qr_image(object_name)

    if existing_image is not None:
        return existing_image

    # Construct the public SNIP short URL.
    short_url = (
        f"{settings.SNIP_BASE_URL.rstrip('/')}/"
        f"{link.short_code}"
    )

    # Generate QR code.
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=4
    )

    qr.add_data(short_url)
    qr.make(fit=True)

    image = qr.make_image(
        fill_color="black",
        back_color="white"
    )

    buffer = io.BytesIO()

    image.save(buffer, format="PNG")

    image_data = buffer.getvalue()

    # Store the generated image in MinIO.
    upload_qr_image(
        object_name=object_name,
        image_data=image_data
    )

    return image_data
