from minio import Minio
from minio.error import S3Error

from app.core.config import settings


def get_minio_client():

    return Minio(
        endpoint=settings.MINIO_ENDPOINT,
        access_key=settings.MINIO_ACCESS_KEY,
        secret_key=settings.MINIO_SECRET_KEY,
        secure=settings.MINIO_SECURE
    )


def ensure_bucket_exists(client):

    bucket = settings.MINIO_BUCKET

    if not client.bucket_exists(bucket):
        client.make_bucket(bucket)


def upload_qr_image(object_name: str, image_data: bytes, content_type: str = "image/png"):

    client = get_minio_client()

    ensure_bucket_exists(client)

    from io import BytesIO

    image_stream = BytesIO(image_data)

    client.put_object(
        bucket_name=settings.MINIO_BUCKET,
        object_name=object_name,
        data=image_stream,
        length=len(image_data),
        content_type=content_type
    )


def download_qr_image(object_name: str):

    client = get_minio_client()

    try:
        response = client.get_object(
            bucket_name=settings.MINIO_BUCKET,
            object_name=object_name
        )

        try:
            return response.read()

        finally:
            response.close()
            response.release_conn()

    except S3Error as error:

        if error.code in ("NoSuchKey", "NoSuchObject"):
            return None

        raise


# ---------------------------------------------------------------------------
# Report files (FR-RP2): PDF / CSV built by the report worker, kept in their own bucket
# ---------------------------------------------------------------------------
def _ensure_report_bucket(client) -> str:
    bucket = settings.MINIO_REPORT_BUCKET
    if not client.bucket_exists(bucket):
        client.make_bucket(bucket)
    return bucket


def upload_report_file(object_name: str, data: bytes, content_type: str) -> None:
    from io import BytesIO

    client = get_minio_client()
    bucket = _ensure_report_bucket(client)
    client.put_object(bucket, object_name, BytesIO(data), length=len(data), content_type=content_type)


def download_report_file(object_name: str) -> bytes | None:
    client = get_minio_client()
    try:
        response = client.get_object(settings.MINIO_REPORT_BUCKET, object_name)
        try:
            return response.read()
        finally:
            response.close()
            response.release_conn()
    except S3Error as error:
        if error.code in ("NoSuchKey", "NoSuchObject", "NoSuchBucket"):
            return None
        raise


def delete_report_file(object_name: str) -> None:
    client = get_minio_client()
    try:
        client.remove_object(settings.MINIO_REPORT_BUCKET, object_name)
    except S3Error as error:
        if error.code not in ("NoSuchKey", "NoSuchObject", "NoSuchBucket"):
            raise
