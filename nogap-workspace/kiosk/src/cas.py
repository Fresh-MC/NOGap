"""
Content-Addressable Storage (CAS) Module

This module provides content-addressable storage for policy pack objects.
Objects are stored by their SHA-256 hash, ensuring integrity and deduplication.

CAS Structure:
--------------
Objects are stored in the following directory structure:
    data/policy_packs/<pack_id>/<version>/objects/<sha256>

This allows:
- Deduplication: Same content = same hash = stored once
- Integrity: Hash mismatch = corrupted/tampered content
- Versioning: Multiple versions of same pack can coexist
- Fast lookup: Hash -> file path is deterministic

Example:
    data/policy_packs/baseline-hardening/1.0.0/objects/
        a3f5b8c2... (object with hash a3f5b8c2...)
        d8e9f1a4... (object with hash d8e9f1a4...)
"""

import hashlib
import logging
import shutil
from pathlib import Path
from typing import Optional, List, Dict, Any
import json

logger = logging.getLogger(__name__)


class CASError(Exception):
    """Base exception for CAS operations"""
    pass


class CASIntegrityError(CASError):
    """Raised when object integrity check fails"""
    pass


class CASStore:
    """Content-Addressable Storage manager for policy packs"""
    
    def __init__(self, base_dir: str = "data/policy_packs"):
        """
        Initialize CAS store.
        
        Args:
            base_dir: Base directory for policy pack storage
        """
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        logger.debug(f"CAS store initialized at {self.base_dir}")
    
    def get_pack_dir(self, pack_id: str, version: str) -> Path:
        """
        Get directory path for a specific policy pack version.
        
        Args:
            pack_id: Policy pack identifier
            version: Version string
        
        Returns:
            Path to pack directory
        """
        return self.base_dir / pack_id / version
    
    def get_objects_dir(self, pack_id: str, version: str) -> Path:
        """
        Get objects directory for a specific policy pack version.
        
        Args:
            pack_id: Policy pack identifier
            version: Version string
        
        Returns:
            Path to objects directory
        """
        return self.get_pack_dir(pack_id, version) / "objects"
    
    def store_object(
        self,
        pack_id: str,
        version: str,
        content: bytes,
        expected_hash: Optional[str] = None
    ) -> str:
        """
        Store an object in CAS.
        
        The object is stored at: data/policy_packs/<pack_id>/<version>/objects/<sha256>
        
        Args:
            pack_id: Policy pack identifier
            version: Version string
            content: Object content as bytes
            expected_hash: Optional expected SHA-256 hash for validation
        
        Returns:
            SHA-256 hash of the stored object
        
        Raises:
            CASIntegrityError: If computed hash doesn't match expected_hash
        
        Example:
            >>> cas = CASStore()
            >>> content = b"policy data"
            >>> obj_hash = cas.store_object('baseline', '1.0.0', content)
            >>> print(f"Stored as {obj_hash}")
        """
        # Compute hash
        computed_hash = hashlib.sha256(content).hexdigest()
        
        # Validate against expected hash if provided
        if expected_hash and computed_hash != expected_hash:
            raise CASIntegrityError(
                f"Hash mismatch: expected {expected_hash}, got {computed_hash}"
            )
        
        # Get object path
        objects_dir = self.get_objects_dir(pack_id, version)
        objects_dir.mkdir(parents=True, exist_ok=True)
        
        object_path = objects_dir / computed_hash
        
        # Store object (skip if already exists with same hash)
        if object_path.exists():
            # Verify existing object has correct hash
            if not self.verify_object(pack_id, version, computed_hash):
                logger.warning(f"Existing object {computed_hash} failed verification, replacing")
                object_path.unlink()
            else:
                logger.debug(f"Object {computed_hash[:16]}... already exists (deduplicated)")
                return computed_hash
        
        # Write object
        object_path.write_bytes(content)
        logger.debug(f"✓ Stored object: {computed_hash[:16]}... ({len(content)} bytes)")
        
        return computed_hash
    
    def retrieve_object(
        self,
        pack_id: str,
        version: str,
        object_hash: str,
        verify: bool = True
    ) -> bytes:
        """
        Retrieve an object from CAS by its hash.
        
        Args:
            pack_id: Policy pack identifier
            version: Version string
            object_hash: SHA-256 hash of the object
            verify: If True, verify hash after retrieval
        
        Returns:
            Object content as bytes
        
        Raises:
            FileNotFoundError: If object doesn't exist
            CASIntegrityError: If hash verification fails
        
        Example:
            >>> cas = CASStore()
            >>> content = cas.retrieve_object('baseline', '1.0.0', obj_hash)
        """
        object_path = self.get_objects_dir(pack_id, version) / object_hash
        
        if not object_path.exists():
            raise FileNotFoundError(
                f"Object not found: {object_hash} in {pack_id}/{version}"
            )
        
        # Read object
        content = object_path.read_bytes()
        
        # Verify hash if requested
        if verify:
            computed_hash = hashlib.sha256(content).hexdigest()
            if computed_hash != object_hash:
                raise CASIntegrityError(
                    f"Object corrupted: {object_hash}\n"
                    f"Expected: {object_hash}\n"
                    f"Got:      {computed_hash}"
                )
        
        logger.debug(f"✓ Retrieved object: {object_hash[:16]}... ({len(content)} bytes)")
        return content
    
    def verify_object(
        self,
        pack_id: str,
        version: str,
        object_hash: str
    ) -> bool:
        """
        Verify an object's integrity by recomputing its hash.
        
        Args:
            pack_id: Policy pack identifier
            version: Version string
            object_hash: Expected SHA-256 hash
        
        Returns:
            True if object exists and hash matches, False otherwise
        
        Example:
            >>> cas = CASStore()
            >>> if cas.verify_object('baseline', '1.0.0', obj_hash):
            ...     print("Object integrity verified")
        """
        try:
            # Retrieve with verification enabled
            self.retrieve_object(pack_id, version, object_hash, verify=True)
            return True
        except (FileNotFoundError, CASIntegrityError) as e:
            logger.debug(f"Object verification failed: {e}")
            return False
    
    def object_exists(
        self,
        pack_id: str,
        version: str,
        object_hash: str
    ) -> bool:
        """
        Check if an object exists in CAS.
        
        Args:
            pack_id: Policy pack identifier
            version: Version string
            object_hash: SHA-256 hash of object
        
        Returns:
            True if object exists, False otherwise
        """
        object_path = self.get_objects_dir(pack_id, version) / object_hash
        return object_path.exists()
    
    def store_file(
        self,
        pack_id: str,
        version: str,
        file_path: str,
        expected_hash: Optional[str] = None
    ) -> str:
        """
        Store a file in CAS by reading its content.
        
        Args:
            pack_id: Policy pack identifier
            version: Version string
            file_path: Path to file to store
            expected_hash: Optional expected SHA-256 hash
        
        Returns:
            SHA-256 hash of the stored object
        
        Raises:
            FileNotFoundError: If file doesn't exist
            CASIntegrityError: If hash doesn't match expected_hash
        """
        file = Path(file_path)
        
        if not file.exists():
            raise FileNotFoundError(f"File not found: {file_path}")
        
        content = file.read_bytes()
        return self.store_object(pack_id, version, content, expected_hash)
    
    def retrieve_to_file(
        self,
        pack_id: str,
        version: str,
        object_hash: str,
        output_path: str,
        verify: bool = True
    ) -> None:
        """
        Retrieve an object from CAS and write to file.
        
        Args:
            pack_id: Policy pack identifier
            version: Version string
            object_hash: SHA-256 hash of object
            output_path: Path to write output file
            verify: If True, verify hash after retrieval
        
        Raises:
            FileNotFoundError: If object doesn't exist
            CASIntegrityError: If hash verification fails
        """
        content = self.retrieve_object(pack_id, version, object_hash, verify)
        
        output_file = Path(output_path)
        output_file.parent.mkdir(parents=True, exist_ok=True)
        output_file.write_bytes(content)
        
        logger.debug(f"✓ Retrieved to file: {output_path}")
    
    def list_objects(
        self,
        pack_id: str,
        version: str
    ) -> List[str]:
        """
        List all object hashes in a policy pack version.
        
        Args:
            pack_id: Policy pack identifier
            version: Version string
        
        Returns:
            List of SHA-256 hashes
        """
        objects_dir = self.get_objects_dir(pack_id, version)
        
        if not objects_dir.exists():
            return []
        
        return [f.name for f in objects_dir.iterdir() if f.is_file()]
    
    def verify_all_objects(
        self,
        pack_id: str,
        version: str
    ) -> Dict[str, bool]:
        """
        Verify integrity of all objects in a policy pack version.
        
        Args:
            pack_id: Policy pack identifier
            version: Version string
        
        Returns:
            Dictionary mapping object hash to verification result (True/False)
        """
        objects = self.list_objects(pack_id, version)
        results = {}
        
        for object_hash in objects:
            results[object_hash] = self.verify_object(pack_id, version, object_hash)
        
        verified_count = sum(1 for v in results.values() if v)
        logger.info(
            f"Verified {verified_count}/{len(results)} objects in "
            f"{pack_id}/{version}"
        )
        
        return results
    
    def get_object_size(
        self,
        pack_id: str,
        version: str,
        object_hash: str
    ) -> int:
        """
        Get size of an object in bytes.
        
        Args:
            pack_id: Policy pack identifier
            version: Version string
            object_hash: SHA-256 hash of object
        
        Returns:
            Size in bytes
        
        Raises:
            FileNotFoundError: If object doesn't exist
        """
        object_path = self.get_objects_dir(pack_id, version) / object_hash
        
        if not object_path.exists():
            raise FileNotFoundError(f"Object not found: {object_hash}")
        
        return object_path.stat().st_size
    
    def delete_object(
        self,
        pack_id: str,
        version: str,
        object_hash: str
    ) -> bool:
        """
        Delete an object from CAS.
        
        Args:
            pack_id: Policy pack identifier
            version: Version string
            object_hash: SHA-256 hash of object
        
        Returns:
            True if deleted, False if didn't exist
        """
        object_path = self.get_objects_dir(pack_id, version) / object_hash
        
        if object_path.exists():
            object_path.unlink()
            logger.debug(f"Deleted object: {object_hash[:16]}...")
            return True
        
        return False
    
    def delete_pack_version(
        self,
        pack_id: str,
        version: str
    ) -> int:
        """
        Delete an entire policy pack version (all objects).
        
        Args:
            pack_id: Policy pack identifier
            version: Version string
        
        Returns:
            Number of objects deleted
        """
        pack_dir = self.get_pack_dir(pack_id, version)
        
        if not pack_dir.exists():
            return 0
        
        # Count objects before deletion
        objects = self.list_objects(pack_id, version)
        count = len(objects)
        
        # Delete entire directory
        shutil.rmtree(pack_dir)
        logger.info(f"Deleted pack version: {pack_id}/{version} ({count} objects)")
        
        return count
    
    def get_pack_metadata(
        self,
        pack_id: str,
        version: str
    ) -> Dict[str, Any]:
        """
        Get metadata about a policy pack version.
        
        Args:
            pack_id: Policy pack identifier
            version: Version string
        
        Returns:
            Metadata dictionary with object counts, sizes, etc.
        """
        objects = self.list_objects(pack_id, version)
        total_size = 0
        
        for obj_hash in objects:
            try:
                total_size += self.get_object_size(pack_id, version, obj_hash)
            except FileNotFoundError:
                pass
        
        return {
            'pack_id': pack_id,
            'version': version,
            'object_count': len(objects),
            'total_size_bytes': total_size,
            'total_size_mb': round(total_size / (1024 * 1024), 2)
        }
    
    def list_pack_versions(self, pack_id: str) -> List[str]:
        """
        List all versions of a policy pack.
        
        Args:
            pack_id: Policy pack identifier
        
        Returns:
            List of version strings
        """
        pack_base = self.base_dir / pack_id
        
        if not pack_base.exists():
            return []
        
        return [d.name for d in pack_base.iterdir() if d.is_dir()]


def compute_object_hash(content: bytes) -> str:
    """
    Compute SHA-256 hash of content.
    
    Args:
        content: Bytes to hash
    
    Returns:
        64-character hexadecimal SHA-256 hash
    """
    return hashlib.sha256(content).hexdigest()


def compute_file_hash(file_path: str) -> str:
    """
    Compute SHA-256 hash of a file.
    
    Args:
        file_path: Path to file
    
    Returns:
        64-character hexadecimal SHA-256 hash
    
    Raises:
        FileNotFoundError: If file doesn't exist
    """
    file = Path(file_path)
    
    if not file.exists():
        raise FileNotFoundError(f"File not found: {file_path}")
    
    sha256 = hashlib.sha256()
    
    with open(file, 'rb') as f:
        for chunk in iter(lambda: f.read(8192), b''):
            sha256.update(chunk)
    
    return sha256.hexdigest()
