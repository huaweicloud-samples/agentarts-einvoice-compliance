"""Huawei Cloud OBS client with seamless local filesystem fallback."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from app.config import settings

logger = logging.getLogger(__name__)


class StorageService:
    """Stores invoice originals and compliance reports in OBS or local storage/."""

    def __init__(self) -> None:
        self.local_root = Path(settings.STORAGE_DIR)
        self.local_root.mkdir(parents=True, exist_ok=True)
        self.obs_enabled = bool(
            settings.OBS_BUCKET and settings.OBS_AK and settings.OBS_SK
        )
        self._obs_client = None

    def _get_obs_client(self):
        if not self.obs_enabled:
            return None
        if self._obs_client is None:
            try:
                from obs import ObsClient

                self._obs_client = ObsClient(
                    access_key_id=settings.OBS_AK,
                    secret_access_key=settings.OBS_SK,
                    server=settings.OBS_ENDPOINT,
                )
            except Exception as exc:
                logger.warning("Failed to initialize OBS client: %s", exc)
                self.obs_enabled = False
                return None
        return self._obs_client

    def save_local(self, key: str, content: bytes) -> str:
        target = self.local_root / key.lstrip("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        return str(target)

    def upload_bytes(
        self, key: str, content: bytes, content_type: str = "application/octet-stream"
    ) -> tuple[str, str]:
        """Save locally and mirror to OBS when configured. Returns (local_path, obs_key)."""
        local_path = self.save_local(key, content)
        obs_key = ""
        client = self._get_obs_client()
        if client is not None:
            try:
                resp = client.putContent(
                    bucketName=settings.OBS_BUCKET,
                    objectKey=key.lstrip("/"),
                    content=content,
                    headers={"contentType": content_type},
                )
                if resp.status < 300:
                    obs_key = f"obs://{settings.OBS_BUCKET}/{key.lstrip('/')}"
                    logger.info("Uploaded to OBS: %s", obs_key)
                else:
                    logger.warning(
                        "OBS upload returned status %s: %s",
                        resp.status,
                        getattr(resp, "errorMessage", ""),
                    )
            except Exception as exc:
                logger.warning("OBS upload failed, using local copy only: %s", exc)
        return local_path, obs_key

    def read_local(self, local_path: str) -> bytes:
        if not local_path or not os.path.exists(local_path):
            raise FileNotFoundError(f"Invoice file not found: {local_path}")
        return Path(local_path).read_bytes()

    def read_obs(self, obs_key: str) -> bytes:
        """Read an object from OBS using an ``obs://bucket/key`` reference."""
        if not obs_key or not obs_key.startswith("obs://"):
            raise FileNotFoundError(f"Invalid OBS key: {obs_key}")
        client = self._get_obs_client()
        if client is None:
            raise FileNotFoundError("OBS is not configured")
        bucket, _, object_key = obs_key[6:].partition("/")
        if not bucket or not object_key:
            raise FileNotFoundError(f"Invalid OBS key: {obs_key}")
        resp = client.getObject(
            bucketName=bucket,
            objectKey=object_key,
            loadStreamInMemory=True,
        )
        if resp.status >= 300:
            raise FileNotFoundError(f"OBS read failed ({resp.status}): {obs_key}")
        body = getattr(resp, "body", None)
        data = getattr(body, "buffer", None)
        if data is None:
            raise FileNotFoundError(f"OBS returned empty body: {obs_key}")
        return data


storage_service = StorageService()
