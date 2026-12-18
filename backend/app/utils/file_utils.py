"""
File handling utilities for document upload and validation.
Handles file operations, validation, and hash generation.
"""
import hashlib
import mimetypes
import os
import uuid
from pathlib import Path
from typing import Optional, Tuple
from fastapi import UploadFile, HTTPException
from loguru import logger

from app.core.config import settings
from app.services import storage


class FileValidator:
    """Validates uploaded files against security and size constraints."""
    
    ALLOWED_MIME_TYPES = {
        'application/pdf': ['.pdf'],
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document': ['.docx'],
        'application/msword': ['.doc'],
        'text/plain': ['.txt'],
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': ['.xlsx'],
        'application/vnd.ms-excel': ['.xls'],
    }
    
    DANGEROUS_EXTENSIONS = {'.exe', '.bat', '.sh', '.cmd', '.com', '.scr'}
    
    @classmethod
    def validate_file(cls, file: UploadFile) -> Tuple[bool, Optional[str]]:
        """
        Validate uploaded file for security and compliance.
        
        Args:
            file: FastAPI UploadFile object
            
        Returns:
            Tuple of (is_valid, error_message)
        """
        # Check filename
        if not file.filename:
            return False, "Filename is required"
        
        # Get file extension (with dot)
        file_ext = Path(file.filename).suffix.lower()
        
        # Check against dangerous extensions
        if file_ext in cls.DANGEROUS_EXTENSIONS:
            return False, f"File type {file_ext} is not allowed for security reasons"
        
        # Remove the dot for comparison with settings.allowed_extensions_list
        file_ext_without_dot = file_ext.lstrip('.')
        
        # Check against allowed extensions
        if file_ext_without_dot not in settings.allowed_extensions_list:
            return False, f"File type {file_ext} not supported. Allowed: {', '.join(settings.allowed_extensions_list)}"
        
        # Validate file size (if we can get it)
        if hasattr(file, 'size') and file.size:
            if file.size > settings.max_upload_size_bytes:
                return False, f"File size exceeds maximum allowed size of {settings.max_upload_size_mb}MB"
        
        return True, None
    
    @classmethod
    def get_mime_type(cls, filename: str) -> Optional[str]:
        """Get MIME type from filename."""
        mime_type, _ = mimetypes.guess_type(filename)
        return mime_type


class FileHandler:
    """Stores uploaded documents in their organization's folder (``app.services.storage``)."""

    @staticmethod
    def calculate_file_hash(file_path: Path) -> str:
        """SHA-256 of a file, read in chunks, for deduplication and integrity checks."""
        sha256_hash = hashlib.sha256()
        with open(file_path, "rb") as f:
            for byte_block in iter(lambda: f.read(65536), b""):
                sha256_hash.update(byte_block)
        return sha256_hash.hexdigest()

    async def save_upload_file(self, file: UploadFile, organization_id) -> Tuple[Path, str, int]:
        """Write an upload into the organization's incoming folder and hash it.

        The document's id comes from that hash, so the file is moved to its
        own folder with ``place`` once the id is known.

        Returns:
            Tuple of (incoming path, sha256 hex, size in bytes)
        """
        incoming = storage.incoming_dir(organization_id)
        file_path = incoming / f"{uuid.uuid4().hex}{Path(file.filename or '').suffix.lower()[:11]}"
        try:
            incoming.mkdir(parents=True, exist_ok=True)
            file_size = 0
            with open(file_path, "wb") as buffer:
                while chunk := await file.read(65536):
                    buffer.write(chunk)
                    file_size += len(chunk)
            file_hash = self.calculate_file_hash(file_path)
        except Exception as e:
            storage.remove_file(file_path)
            logger.error(f"Error saving upload for organization {organization_id}: {type(e).__name__}")
            raise HTTPException(status_code=500, detail="Failed to save file")
        logger.info(f"Upload stored for organization {organization_id} (hash {file_hash[:16]}..., {file_size} bytes)")
        return file_path, file_hash, file_size

    @staticmethod
    def place(incoming: Path, organization_id, document_id, filename: str) -> Path:
        """Move an incoming upload into its document's own folder."""
        target = storage.document_file(organization_id, document_id, filename)
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(incoming, target)
        return target

    @staticmethod
    def _sanitize_filename(filename: str) -> str:
        """A bare file name that cannot climb out of a folder."""
        filename = os.path.basename(filename or "")
        for char in ['/', '\\', '..', '\x00']:
            filename = filename.replace(char, '_')
        if len(filename) > 255:
            name, ext = os.path.splitext(filename)
            filename = name[:250] + ext
        return filename or "file"

    @staticmethod
    def delete_file(file_path: Path) -> bool:
        """Delete a stored document file and any folders it leaves empty."""
        removed = storage.remove_file(file_path)
        if not removed:
            logger.warning(f"File not found for deletion: {Path(file_path).name}")
        return removed

    @staticmethod
    def get_file_size_mb(file_path: Path) -> float:
        if file_path.exists():
            return file_path.stat().st_size / (1024 * 1024)
        return 0.0


# Global instance
file_handler = FileHandler()

__all__ = ['FileValidator', 'FileHandler', 'file_handler']