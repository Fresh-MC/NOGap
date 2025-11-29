"""
USB Import Module - Atomic USB Policy Pack Import

This module implements an atomic import flow for policy packs from USB drives:
1. Detect and validate manifest.yaml and signature at mount path
2. Copy files to temporary directory
3. Compute and verify SHA-256 hash against manifest.root_hash
4. Verify Ed25519 signature using trusted_keys.json
5. Atomically move verified pack to data/policy_packs/<id>/<version>
6. Update registry in SQLite database

Provides atomic transactions: on any failure, no partial state is left behind.
"""

import os
import shutil
import tempfile
import json
import sqlite3
from pathlib import Path
from datetime import datetime
from typing import Dict, Tuple, Optional

# Import from existing modules
from manifest import (
    load_manifest,
    compute_root_hash,
    verify_manifest_signature,
    ManifestValidationError,
    ManifestSignatureError
)


class USBImportError(Exception):
    """Base exception for USB import errors"""
    pass


class USBMountError(USBImportError):
    """Raised when USB mount path is invalid or inaccessible"""
    pass


class USBManifestNotFoundError(USBImportError):
    """Raised when manifest.yaml is not found on USB"""
    pass


class USBHashMismatchError(USBImportError):
    """Raised when computed hash doesn't match manifest.root_hash"""
    pass


class USBSignatureVerificationError(USBImportError):
    """Raised when signature verification fails"""
    pass


class USBRegistryError(USBImportError):
    """Raised when database registry update fails"""
    pass


class USBAlreadyImportedError(USBImportError):
    """Raised when policy pack version is already imported"""
    pass


class USBImporter:
    """
    Handles atomic USB policy pack imports
    
    Ensures atomic operations: either complete success or complete rollback
    with no partial state left in the system.
    """
    
    def __init__(self, data_dir: str, trusted_keys_path: str, db_path: str, verbose: bool = False):
        """
        Initialize USB importer
        
        Args:
            data_dir: Base directory for policy packs (e.g., "data/policy_packs")
            trusted_keys_path: Path to trusted_keys.json
            db_path: Path to registry database (e.g., "data/registry.db")
            verbose: Enable verbose logging
        """
        self.data_dir = Path(data_dir)
        self.trusted_keys_path = Path(trusted_keys_path)
        self.db_path = Path(db_path)
        self.verbose = verbose
        
        # Ensure data directory exists
        self.data_dir.mkdir(parents=True, exist_ok=True)
        
        # Load trusted keys
        self.trusted_keys = self._load_trusted_keys()
        
        # Initialize database
        self._init_database()
    
    def _log(self, message: str, level: str = "INFO"):
        """Log message if verbose mode is enabled"""
        if self.verbose:
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            print(f"[{timestamp}] [{level}] {message}")
    
    def _load_trusted_keys(self) -> Dict[str, str]:
        """
        Load trusted Ed25519 public keys from JSON file
        
        Returns:
            Dictionary mapping key_id to public_key_hex
        
        Raises:
            USBImportError: If trusted keys file is missing or invalid
        """
        if not self.trusted_keys_path.exists():
            raise USBImportError(f"Trusted keys file not found: {self.trusted_keys_path}")
        
        try:
            with open(self.trusted_keys_path, 'r') as f:
                keys_data = json.load(f)
            
            # Validate structure
            if 'keys' not in keys_data:
                raise USBImportError("Invalid trusted_keys.json: missing 'keys' field")
            
            # Create key_id -> public_key mapping
            trusted_keys = {}
            for key_entry in keys_data['keys']:
                key_id = key_entry.get('key_id')
                public_key = key_entry.get('public_key')
                
                if not key_id or not public_key:
                    raise USBImportError("Invalid key entry: missing key_id or public_key")
                
                trusted_keys[key_id] = public_key
            
            self._log(f"Loaded {len(trusted_keys)} trusted keys")
            return trusted_keys
        
        except json.JSONDecodeError as e:
            raise USBImportError(f"Invalid JSON in trusted_keys.json: {e}")
        except Exception as e:
            raise USBImportError(f"Failed to load trusted keys: {e}")
    
    def _init_database(self):
        """
        Initialize SQLite database with registry table
        
        Creates table if it doesn't exist:
        - id: Policy pack ID
        - version: Policy pack version
        - path: Full path to policy pack directory
        - trusted: Whether pack is from trusted source (1=yes, 0=no)
        - imported_at: ISO 8601 timestamp of import
        """
        # Ensure database directory exists
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()
        
        # Create registry table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS registry (
                id TEXT NOT NULL,
                version TEXT NOT NULL,
                path TEXT NOT NULL,
                trusted INTEGER NOT NULL DEFAULT 1,
                imported_at TEXT NOT NULL,
                PRIMARY KEY (id, version)
            )
        """)
        
        conn.commit()
        conn.close()
        
        self._log(f"Database initialized: {self.db_path}")
    
    def _check_already_imported(self, pack_id: str, version: str) -> bool:
        """
        Check if policy pack version is already imported
        
        Args:
            pack_id: Policy pack ID
            version: Policy pack version
        
        Returns:
            True if already imported, False otherwise
        """
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()
        
        cursor.execute(
            "SELECT COUNT(*) FROM registry WHERE id = ? AND version = ?",
            (pack_id, version)
        )
        
        count = cursor.fetchone()[0]
        conn.close()
        
        return count > 0
    
    def _validate_usb_mount(self, usb_path: str) -> Path:
        """
        Validate USB mount path exists and is accessible
        
        Args:
            usb_path: Path to USB mount point
        
        Returns:
            Path object for validated USB path
        
        Raises:
            USBMountError: If path is invalid or inaccessible
        """
        path = Path(usb_path)
        
        if not path.exists():
            raise USBMountError(f"USB mount path does not exist: {usb_path}")
        
        if not path.is_dir():
            raise USBMountError(f"USB mount path is not a directory: {usb_path}")
        
        # Check read permissions
        if not os.access(path, os.R_OK):
            raise USBMountError(f"USB mount path is not readable: {usb_path}")
        
        return path
    
    def _find_manifest(self, usb_path: Path) -> Tuple[Path, Path]:
        """
        Find manifest.yaml and manifest.yaml.sig on USB
        
        Args:
            usb_path: Path to USB mount point
        
        Returns:
            Tuple of (manifest_path, signature_path)
        
        Raises:
            USBManifestNotFoundError: If manifest or signature not found
        """
        manifest_path = usb_path / "manifest.yaml"
        sig_path = usb_path / "manifest.yaml.sig"
        
        if not manifest_path.exists():
            raise USBManifestNotFoundError(
                f"manifest.yaml not found at {usb_path}. "
                "Ensure policy pack is properly prepared on USB."
            )
        
        if not sig_path.exists():
            raise USBManifestNotFoundError(
                f"manifest.yaml.sig not found at {usb_path}. "
                "Policy pack must be signed with a trusted key."
            )
        
        return manifest_path, sig_path
    
    def _copy_to_temp(self, usb_path: Path) -> Path:
        """
        Copy USB contents to temporary directory for verification
        
        Args:
            usb_path: Path to USB mount point
        
        Returns:
            Path to temporary directory containing copy
        
        Raises:
            USBImportError: If copy fails
        """
        try:
            temp_dir = Path(tempfile.mkdtemp(prefix="nogap_usb_import_"))
            self._log(f"Created temporary directory: {temp_dir}")
            
            # Copy all files from USB to temp directory
            for item in usb_path.iterdir():
                src = usb_path / item.name
                dst = temp_dir / item.name
                
                if src.is_file():
                    shutil.copy2(src, dst)
                    self._log(f"Copied file: {item.name}")
                elif src.is_dir():
                    shutil.copytree(src, dst)
                    self._log(f"Copied directory: {item.name}")
            
            return temp_dir
        
        except Exception as e:
            # Clean up temp directory on failure
            if 'temp_dir' in locals() and temp_dir.exists():
                shutil.rmtree(temp_dir, ignore_errors=True)
            raise USBImportError(f"Failed to copy USB contents to temp directory: {e}")
    
    def _verify_hash(self, temp_dir: Path, manifest: Dict) -> bool:
        """
        Compute hash of policy pack and compare with manifest.root_hash
        
        Args:
            temp_dir: Path to temporary directory with policy pack
            manifest: Loaded manifest dictionary
        
        Returns:
            True if hash matches
        
        Raises:
            USBHashMismatchError: If hash doesn't match
        """
        expected_hash = manifest['root_hash']
        self._log(f"Expected root_hash: {expected_hash}")
        
        # Compute hash of policy pack (excludes manifest files)
        computed_hash = compute_root_hash(str(temp_dir))
        self._log(f"Computed root_hash: {computed_hash}")
        
        if computed_hash != expected_hash:
            raise USBHashMismatchError(
                f"Hash mismatch! Computed: {computed_hash}, Expected: {expected_hash}. "
                "Policy pack may be corrupted or tampered with."
            )
        
        self._log("Hash verification PASSED")
        return True
    
    def _verify_signature(self, manifest_path: Path, manifest: Dict) -> bool:
        """
        Verify Ed25519 signature of manifest using trusted keys
        
        Args:
            manifest_path: Path to manifest.yaml file
            manifest: Loaded manifest dictionary
        
        Returns:
            True if signature is valid
        
        Raises:
            USBSignatureVerificationError: If signature verification fails
        """
        signer_key_id = manifest['signer_key_id']
        self._log(f"Signer key ID: {signer_key_id}")
        
        # Check if key is trusted
        if signer_key_id not in self.trusted_keys:
            raise USBSignatureVerificationError(
                f"Signer key '{signer_key_id}' is not in trusted keys. "
                f"Trusted keys: {list(self.trusted_keys.keys())}"
            )
        
        public_key_hex = self.trusted_keys[signer_key_id]
        self._log(f"Using trusted public key for verification")
        
        # Verify signature
        try:
            result = verify_manifest_signature(str(manifest_path), public_key_hex)
            
            if result:
                self._log("Signature verification PASSED")
                return True
            else:
                raise USBSignatureVerificationError("Signature verification failed")
        
        except ManifestSignatureError as e:
            raise USBSignatureVerificationError(f"Signature verification failed: {e}")
    
    def _atomic_move(self, temp_dir: Path, pack_id: str, version: str) -> Path:
        """
        Atomically move verified pack from temp to final location
        
        Uses atomic directory rename when possible, falls back to copy+delete.
        
        Args:
            temp_dir: Path to temporary directory with verified pack
            pack_id: Policy pack ID
            version: Policy pack version
        
        Returns:
            Path to final policy pack location
        
        Raises:
            USBImportError: If move fails
        """
        final_path = self.data_dir / pack_id / version
        
        # Check if destination already exists
        if final_path.exists():
            raise USBAlreadyImportedError(
                f"Policy pack {pack_id} v{version} already exists at {final_path}"
            )
        
        # Create parent directory
        final_path.parent.mkdir(parents=True, exist_ok=True)
        
        try:
            # Attempt atomic move (rename)
            # This is atomic on same filesystem
            shutil.move(str(temp_dir), str(final_path))
            self._log(f"Atomically moved to: {final_path}")
            
            return final_path
        
        except Exception as e:
            # If move failed, try copy then delete (less atomic but works cross-filesystem)
            try:
                shutil.copytree(temp_dir, final_path)
                shutil.rmtree(temp_dir, ignore_errors=True)
                self._log(f"Copied to final location: {final_path}")
                return final_path
            
            except Exception as copy_error:
                # Clean up partial copy if it exists
                if final_path.exists():
                    shutil.rmtree(final_path, ignore_errors=True)
                
                raise USBImportError(
                    f"Failed to move policy pack to final location: {e}, {copy_error}"
                )
    
    def _update_registry(self, pack_id: str, version: str, path: str, trusted: bool = True):
        """
        Update registry database with imported policy pack info
        
        Args:
            pack_id: Policy pack ID
            version: Policy pack version
            path: Full path to policy pack directory
            trusted: Whether pack is from trusted source
        
        Raises:
            USBRegistryError: If database update fails
        """
        try:
            conn = sqlite3.connect(str(self.db_path))
            cursor = conn.cursor()
            
            imported_at = datetime.now().isoformat()
            
            cursor.execute(
                """
                INSERT INTO registry (id, version, path, trusted, imported_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (pack_id, version, path, 1 if trusted else 0, imported_at)
            )
            
            conn.commit()
            conn.close()
            
            self._log(f"Registry updated: {pack_id} v{version}")
        
        except sqlite3.IntegrityError as e:
            raise USBAlreadyImportedError(
                f"Policy pack {pack_id} v{version} is already in registry"
            )
        except Exception as e:
            raise USBRegistryError(f"Failed to update registry: {e}")
    
    def import_from_usb(self, usb_path: str) -> Dict:
        """
        Perform atomic USB import with full verification
        
        Steps:
        1. Validate USB mount path
        2. Find and load manifest
        3. Copy to temporary directory
        4. Verify SHA-256 hash
        5. Verify Ed25519 signature
        6. Atomically move to final location
        7. Update database registry
        
        On any failure, rolls back all changes (atomic transaction).
        
        Args:
            usb_path: Path to USB mount point
        
        Returns:
            Dictionary with import result:
            {
                'success': bool,
                'pack_id': str,
                'version': str,
                'path': str,
                'message': str
            }
        
        Raises:
            USBImportError: On any import failure
        """
        temp_dir = None
        final_path = None
        
        try:
            # Step 1: Validate USB mount path
            self._log("Step 1: Validating USB mount path")
            usb_path_obj = self._validate_usb_mount(usb_path)
            
            # Step 2: Find and load manifest
            self._log("Step 2: Finding manifest files")
            manifest_path, sig_path = self._find_manifest(usb_path_obj)
            
            self._log("Step 3: Loading manifest")
            manifest = load_manifest(str(manifest_path))
            
            pack_id = manifest['id']
            version = manifest['version']
            
            self._log(f"Policy pack: {pack_id} v{version}")
            
            # Check if already imported
            if self._check_already_imported(pack_id, version):
                raise USBAlreadyImportedError(
                    f"Policy pack {pack_id} v{version} is already imported"
                )
            
            # Step 3: Copy to temporary directory
            self._log("Step 4: Copying to temporary directory")
            temp_dir = self._copy_to_temp(usb_path_obj)
            
            # Step 4: Verify hash
            self._log("Step 5: Verifying SHA-256 hash")
            manifest_temp_path = temp_dir / "manifest.yaml"
            self._verify_hash(temp_dir, manifest)
            
            # Step 5: Verify signature
            self._log("Step 6: Verifying Ed25519 signature")
            self._verify_signature(manifest_temp_path, manifest)
            
            # Step 6: Atomic move to final location
            self._log("Step 7: Moving to final location")
            final_path = self._atomic_move(temp_dir, pack_id, version)
            temp_dir = None  # Moved, so don't clean up
            
            # Step 7: Update registry
            self._log("Step 8: Updating registry database")
            self._update_registry(pack_id, version, str(final_path), trusted=True)
            
            result = {
                'success': True,
                'pack_id': pack_id,
                'version': version,
                'path': str(final_path),
                'message': f"Successfully imported {pack_id} v{version}"
            }
            
            self._log(f"Import completed successfully: {pack_id} v{version}")
            return result
        
        except (USBImportError, ManifestValidationError, ManifestSignatureError) as e:
            # Clean up on failure
            if temp_dir and Path(temp_dir).exists():
                shutil.rmtree(temp_dir, ignore_errors=True)
                self._log(f"Cleaned up temporary directory: {temp_dir}")
            
            if final_path and Path(final_path).exists():
                shutil.rmtree(final_path, ignore_errors=True)
                self._log(f"Cleaned up partial import: {final_path}")
            
            # Re-raise the error
            raise
    
    def get_imported_packs(self) -> list:
        """
        Get list of all imported policy packs from registry
        
        Returns:
            List of dictionaries with pack info:
            [{'id': str, 'version': str, 'path': str, 'trusted': bool, 'imported_at': str}]
        """
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()
        
        cursor.execute(
            "SELECT id, version, path, trusted, imported_at FROM registry ORDER BY imported_at DESC"
        )
        
        rows = cursor.fetchall()
        conn.close()
        
        packs = []
        for row in rows:
            packs.append({
                'id': row[0],
                'version': row[1],
                'path': row[2],
                'trusted': bool(row[3]),
                'imported_at': row[4]
            })
        
        return packs


def import_usb_pack(usb_path: str, data_dir: str, trusted_keys_path: str, 
                    db_path: str, verbose: bool = False) -> Dict:
    """
    Convenience function to import a policy pack from USB
    
    Args:
        usb_path: Path to USB mount point
        data_dir: Base directory for policy packs
        trusted_keys_path: Path to trusted_keys.json
        db_path: Path to registry database
        verbose: Enable verbose logging
    
    Returns:
        Dictionary with import result
    
    Raises:
        USBImportError: On any import failure
    """
    importer = USBImporter(data_dir, trusted_keys_path, db_path, verbose=verbose)
    return importer.import_from_usb(usb_path)


if __name__ == '__main__':
    # Example usage
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: python usb_import.py <usb_mount_path>")
        sys.exit(1)
    
    usb_path = sys.argv[1]
    
    try:
        result = import_usb_pack(
            usb_path=usb_path,
            data_dir="data/policy_packs",
            trusted_keys_path="config/trusted_keys.json",
            db_path="data/registry.db",
            verbose=True
        )
        
        print(f"\n✓ SUCCESS: {result['message']}")
        print(f"  Pack ID: {result['pack_id']}")
        print(f"  Version: {result['version']}")
        print(f"  Location: {result['path']}")
        sys.exit(0)
    
    except USBImportError as e:
        print(f"\n✗ IMPORT FAILED: {e}")
        sys.exit(1)
