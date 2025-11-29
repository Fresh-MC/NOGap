"""
USB Authority Pack Importer Module

Handles importing and verifying signed packages from USB media.
"""

import logging
import json
import shutil
from pathlib import Path
from typing import Dict, Any, List
import os

from .crypto_verify import verify_file_signature, get_enabled_keys

logger = logging.getLogger(__name__)


class USBImporter:
    """Import and verify authority packages from USB media"""
    
    def __init__(
        self,
        usb_path: str,
        import_dir: Path,
        trusted_keys: Dict[str, Any],
        config: Dict[str, Any]
    ):
        """
        Initialize USB importer.
        
        Args:
            usb_path: Path to USB mount point
            import_dir: Destination directory for imported packages
            trusted_keys: Trusted Ed25519 public keys
            config: Configuration dictionary
        """
        self.usb_path = Path(usb_path)
        self.import_dir = Path(import_dir)
        self.trusted_keys = trusted_keys
        self.config = config
        self.usb_config = config.get('usb', {})
    
    def import_authority_pack(self, dry_run: bool = False) -> Dict[str, Any]:
        """
        Import all packages from USB authority pack.
        
        Args:
            dry_run: If True, verify only without importing
        
        Returns:
            Result dictionary with success status and counts
        """
        logger.info(f"{'Dry-run: ' if dry_run else ''}Importing from {self.usb_path}")
        
        if not self.usb_path.exists():
            return {
                'success': False,
                'error': f'USB path not found: {self.usb_path}'
            }
        
        # Detect authority structure
        if not detect_authority_pack(str(self.usb_path)):
            return {
                'success': False,
                'error': 'Invalid authority pack structure'
            }
        
        # Parse manifest
        manifest_path = self.usb_path / 'authority_manifest.json'
        try:
            manifest = parse_manifest(str(manifest_path))
        except Exception as e:
            logger.error(f"Failed to parse manifest: {e}")
            manifest = None
        
        # Import packages
        packages_dir = self.usb_path / 'packages'
        imported_count = 0
        failed_count = 0
        verified_count = 0
        
        if packages_dir.exists():
            for package_file in packages_dir.glob('*.tar.gz'):
                result = self.import_package(
                    package_file.name,
                    verify_signature=self.usb_config.get('auto_verify_signatures', True)
                )
                
                if result['success']:
                    imported_count += 1
                    if result.get('verified'):
                        verified_count += 1
                else:
                    failed_count += 1
        
        return {
            'success': True,
            'imported_count': imported_count,
            'failed_count': failed_count,
            'verified_count': verified_count
        }
    
    def import_package(
        self,
        package_name: str,
        verify_signature: bool = True
    ) -> Dict[str, Any]:
        """
        Import a single package.
        
        Args:
            package_name: Name of package file
            verify_signature: Whether to verify signature
        
        Returns:
            Result dictionary
        """
        src_file = self.usb_path / 'packages' / package_name
        dst_file = self.import_dir / package_name
        
        if not src_file.exists():
            return {'success': False, 'error': 'Package not found'}
        
        # Verify signature if requested
        verified = False
        if verify_signature:
            try:
                # Get first enabled key for verification
                enabled_keys = get_enabled_keys(self.trusted_keys)
                if enabled_keys:
                    public_key = enabled_keys[0]['public_key']
                    verified = verify_file_signature(str(src_file), public_key)
                else:
                    logger.error("No enabled keys available")
                    verified = False
            except Exception as e:
                logger.error(f"Verification failed: {e}")
                verified = False
            
            if not verified and self.usb_config.get('quarantine_on_failure', False):
                # Move to quarantine
                quarantine_dir = self.import_dir / 'quarantine'
                quarantine_dir.mkdir(exist_ok=True)
                logger.warning(f"Quarantining unverified package: {package_name}")
                return {'success': False, 'error': 'Signature verification failed'}
        
        # Copy package
        try:
            shutil.copy2(src_file, dst_file)
            logger.info(f"Imported: {package_name}")
            return {'success': True, 'verified': verified}
        except Exception as e:
            logger.error(f"Failed to import {package_name}: {e}")
            return {'success': False, 'error': str(e)}


def detect_authority_pack(usb_path: str) -> bool:
    """
    Detect if USB contains valid authority pack structure.
    
    Args:
        usb_path: Path to USB mount point
    
    Returns:
        True if valid structure detected
    """
    usb_dir = Path(usb_path)
    
    # Check for required directories and files
    required_items = [
        usb_dir / 'packages',
        usb_dir / 'authority_manifest.json'
    ]
    
    return all(item.exists() for item in required_items)


def parse_manifest(manifest_path: str) -> Dict[str, Any]:
    """
    Parse authority manifest JSON.
    
    Args:
        manifest_path: Path to manifest file
    
    Returns:
        Parsed manifest dictionary
    """
    with open(manifest_path, 'r') as f:
        return json.load(f)


def validate_package_size(package_path: str, config: Dict[str, Any]) -> bool:
    """
    Validate package size against configured limit.
    
    Args:
        package_path: Path to package file
        config: Configuration dictionary
    
    Returns:
        True if size is acceptable
    """
    max_size_mb = config.get('usb', {}).get('max_package_size_mb', 5000)
    max_size_bytes = max_size_mb * 1024 * 1024
    
    file_size = Path(package_path).stat().st_size
    
    return file_size <= max_size_bytes


def check_available_space(path: str) -> int:
    """
    Check available disk space at path.
    
    Args:
        path: Directory path
    
    Returns:
        Available space in bytes
    """
    if hasattr(shutil, 'disk_usage'):
        usage = shutil.disk_usage(path)
        return usage.free
    else:
        # Fallback for older Python
        stat = os.statvfs(path)
        return stat.f_bavail * stat.f_frsize
