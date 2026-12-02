import os
import logging
from pathlib import Path

logger = logging.getLogger(__name__)


class LocalStorageProvider:
    """StorageProvider implementation targeting local filesystem storage."""

    def __init__(self, storage_dir: str = "data/storage") -> None:
        self.storage_dir = storage_dir

    def _safe_resolve(self, rel_path: str) -> tuple[str, Path]:
        cleaned = str(rel_path or "").replace("\\", "/").lstrip("/")
        if ".." in cleaned.split("/"):
            raise ValueError(f"Path traversal detected in storage path: {rel_path!r}")
        base_dir = Path(self.storage_dir).resolve()
        target = (base_dir / cleaned).resolve()
        if not target.is_relative_to(base_dir):
            raise ValueError(f"Resolved storage path escapes storage root: {rel_path!r}")
        return cleaned, target

    def upload_file(
        self,
        user_id: str,
        doc_id: str,
        filename: str,
        content: bytes,
        content_type: str,
    ) -> str:
        storage_path, full_path = self._safe_resolve(f"{user_id}/{doc_id}/{filename}")
        try:
            full_path.parent.mkdir(parents=True, exist_ok=True)
            with open(full_path, "wb") as f:
                f.write(content)
            logger.info("Uploaded file to local storage: %s", storage_path)
            return storage_path
        except Exception as e:
            logger.error("Failed to save file to local filesystem: %s", e)
            raise

    def delete_file(self, storage_path: str) -> None:
        try:
            _, full_path = self._safe_resolve(storage_path)
            if full_path.exists():
                full_path.unlink()
                logger.info("Deleted file from local storage: %s", storage_path)
                # Clean up empty parent directories
                parent_dir = full_path.parent
                if parent_dir.exists() and not os.listdir(parent_dir):
                    parent_dir.rmdir()
                    grandparent_dir = parent_dir.parent
                    if grandparent_dir.exists() and not os.listdir(grandparent_dir):
                        grandparent_dir.rmdir()
        except Exception as e:
            logger.error("Failed to delete local file from storage: %s", e)

    def download_file(self, storage_path: str) -> bytes:
        _, full_path = self._safe_resolve(storage_path)
        try:
            with open(full_path, "rb") as f:
                return f.read()
        except Exception as e:
            logger.error("Failed to download local file: %s", e)
            raise
