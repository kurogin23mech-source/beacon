from __future__ import annotations

import io
import logging
import mimetypes
import os
import uuid
from dataclasses import dataclass
from typing import Optional

from google.cloud import storage as gcs_storage

logger = logging.getLogger(__name__)

_BUCKET_NAME = (
    os.environ.get("BEACON_DOC_IMAGES_BUCKET")
    or os.environ.get("TRAILNODE_BUCKET", "trailnode-artifacts")
)
_ENV = os.environ.get("BEACON_ENV", "dev")
_KEY_PREFIX = f"doc-images/{_ENV}/"

_ALLOWED_MIME_PREFIXES = ("image/",)
_ALLOWED_MIME_EXACT = {
    "image/png",
    "image/jpeg",
    "image/gif",
    "image/webp",
    "image/svg+xml",
}

_MAX_BYTES = 10 * 1024 * 1024

_gcs_client: Optional[gcs_storage.Client] = None


@dataclass
class UploadResult:
    url: str
    markdown: str
    bucket: str
    key: str
    size: int
    content_type: str


def _get_client() -> gcs_storage.Client:
    global _gcs_client
    if _gcs_client is None:
        _gcs_client = gcs_storage.Client()
    return _gcs_client


def _resolve_content_type(filename: str, declared: Optional[str]) -> str:
    guessed, _ = mimetypes.guess_type(filename)
    content_type = guessed or declared or "application/octet-stream"
    if not any(content_type.startswith(p) for p in _ALLOWED_MIME_PREFIXES):
        raise ValueError(
            f"Unsupported content type {content_type!r}: only image/* allowed"
        )
    if content_type not in _ALLOWED_MIME_EXACT:
        raise ValueError(
            f"Unsupported content type {content_type!r}: "
            f"supported = {sorted(_ALLOWED_MIME_EXACT)}"
        )
    return content_type


def _make_key(project_id: str, filename: str) -> str:
    _, ext = os.path.splitext(filename)
    ext = ext.lower() if ext else ""
    return f"{_KEY_PREFIX}{project_id}/{uuid.uuid4().hex}{ext}"


def upload_image(
    project_id: str,
    filename: str,
    data: bytes,
    declared_content_type: Optional[str] = None,
) -> UploadResult:
    if not data:
        raise ValueError("empty image data")
    if len(data) > _MAX_BYTES:
        raise ValueError(
            f"image too large: {len(data)} bytes > {_MAX_BYTES} (10 MiB cap)"
        )
    if not project_id or "/" in project_id:
        raise ValueError(f"invalid project_id {project_id!r}")

    content_type = _resolve_content_type(filename, declared_content_type)
    key = _make_key(project_id, filename)

    client = _get_client()
    bucket = client.bucket(_BUCKET_NAME)
    blob = bucket.blob(key)
    blob.metadata = {
        "original_filename": filename,
        "uploaded_by_project": project_id,
    }
    blob.upload_from_file(
        io.BytesIO(data),
        size=len(data),
        content_type=content_type,
        rewind=True,
    )
    try:
        blob.make_public()
    except Exception as e:
        logger.warning("blob.make_public failed (uniform bucket?): %s", e)

    public_url = f"https://storage.googleapis.com/{_BUCKET_NAME}/{key}"
    safe_alt = filename.replace("]", "").replace("[", "")
    markdown = f"![{safe_alt}]({public_url})"

    logger.info(
        "uploaded doc image: project=%s key=%s size=%d type=%s",
        project_id, key, len(data), content_type,
    )

    return UploadResult(
        url=public_url,
        markdown=markdown,
        bucket=_BUCKET_NAME,
        key=key,
        size=len(data),
        content_type=content_type,
    )
