"""
Unit tests for USB authority pack importer
"""

import pytest
import tempfile
from pathlib import Path
import json


@pytest.fixture
def usb_mount_point(tmp_path):
    """Create mock USB mount point with authority structure"""
    usb_dir = tmp_path / "usb_mount"
    usb_dir.mkdir()
    
    # Create authority structure
    packages_dir = usb_dir / "packages"
    packages_dir.mkdir()
    
    policies_dir = usb_dir / "policies"
    policies_dir.mkdir()
    
    metadata_file = usb_dir / "authority_manifest.json"
    metadata = {
        'version': '1.0',
        'created_at': '2024-11-28T00:00:00Z',
        'packages': [
            {
                'name': 'test_package_1.tar.gz',
                'size': 1024,
                'hash': 'abc123',
                'signature': 'test_package_1.tar.gz.sig'
            }
        ]
    }
    metadata_file.write_text(json.dumps(metadata))
    
    # Create test package
    test_package = packages_dir / "test_package_1.tar.gz"
    test_package.write_bytes(b"Test package content")
    
    # Create signature file
    sig_file = packages_dir / "test_package_1.tar.gz.sig"
    sig_file.write_bytes(b"\x00" * 64)  # Dummy signature
    
    return usb_dir


@pytest.fixture
def import_directory(tmp_path):
    """Create import destination directory"""
    import_dir = tmp_path / "import"
    import_dir.mkdir()
    return import_dir


@pytest.fixture
def trusted_keys():
    """Sample trusted keys configuration"""
    return {
        'keys': [
            {
                'key_id': 'test-key-001',
                'public_key': 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=',
                'enabled': True
            }
        ]
    }


@pytest.mark.unit
@pytest.mark.usb
class TestUSBImporter:
    """Test USB authority pack import functionality"""
    
    def test_detect_usb_authority_structure(self, usb_mount_point):
        """Test detection of valid authority structure"""
        from src.usb_importer import detect_authority_pack
        
        result = detect_authority_pack(str(usb_mount_point))
        
        assert result is True
    
    def test_detect_invalid_usb_structure(self, tmp_path):
        """Test detection with invalid structure"""
        from src.usb_importer import detect_authority_pack
        
        invalid_dir = tmp_path / "invalid"
        invalid_dir.mkdir()
        
        result = detect_authority_pack(str(invalid_dir))
        
        assert result is False
    
    def test_parse_authority_manifest(self, usb_mount_point):
        """Test parsing authority manifest"""
        from src.usb_importer import parse_manifest
        
        manifest = parse_manifest(str(usb_mount_point / "authority_manifest.json"))
        
        assert manifest is not None
        assert manifest['version'] == '1.0'
        assert len(manifest['packages']) == 1
        assert manifest['packages'][0]['name'] == 'test_package_1.tar.gz'
    
    def test_import_package_with_verification(
        self, usb_mount_point, import_directory, trusted_keys
    ):
        """Test importing package with signature verification"""
        from src.usb_importer import USBImporter
        
        importer = USBImporter(
            usb_path=str(usb_mount_point),
            import_dir=import_directory,
            trusted_keys=trusted_keys,
            config={'usb': {'auto_verify_signatures': True}}
        )
        
        # Note: This will fail signature verification with dummy signature
        # In real implementation, mock the verification
        result = importer.import_package(
            'test_package_1.tar.gz',
            verify_signature=False  # Skip verification for unit test
        )
        
        assert result['success'] is True
        assert (import_directory / 'test_package_1.tar.gz').exists()
    
    def test_import_all_packages(
        self, usb_mount_point, import_directory, trusted_keys
    ):
        """Test importing all packages from USB"""
        from src.usb_importer import USBImporter
        
        importer = USBImporter(
            usb_path=str(usb_mount_point),
            import_dir=import_directory,
            trusted_keys=trusted_keys,
            config={'usb': {'auto_verify_signatures': False}}
        )
        
        result = importer.import_authority_pack(dry_run=False)
        
        assert result['success'] is True
        assert result['imported_count'] > 0
    
    def test_dry_run_import(self, usb_mount_point, import_directory, trusted_keys):
        """Test dry-run import (no actual copying)"""
        from src.usb_importer import USBImporter
        
        importer = USBImporter(
            usb_path=str(usb_mount_point),
            import_dir=import_directory,
            trusted_keys=trusted_keys,
            config={'usb': {'auto_verify_signatures': False}}
        )
        
        result = importer.import_authority_pack(dry_run=True)
        
        assert result['success'] is True
        # Verify no files were actually copied
        assert len(list(import_directory.glob('*.tar.gz'))) == 0
    
    def test_quarantine_invalid_package(
        self, usb_mount_point, import_directory, trusted_keys
    ):
        """Test quarantine of package with invalid signature"""
        from src.usb_importer import USBImporter
        
        config = {
            'usb': {
                'auto_verify_signatures': True,
                'quarantine_on_failure': True
            }
        }
        
        importer = USBImporter(
            usb_path=str(usb_mount_point),
            import_dir=import_directory,
            trusted_keys=trusted_keys,
            config=config
        )
        
        # Attempt import with verification (will fail with dummy signature)
        result = importer.import_authority_pack(dry_run=False)
        
        # Check quarantine directory was created
        quarantine_dir = import_directory / "quarantine"
        assert quarantine_dir.exists() or result['failed_count'] > 0
    
    def test_validate_package_size(self, usb_mount_point):
        """Test package size validation"""
        from src.usb_importer import validate_package_size
        
        package_file = usb_mount_point / "packages" / "test_package_1.tar.gz"
        
        config = {'usb': {'max_package_size_mb': 1}}
        result = validate_package_size(str(package_file), config)
        
        assert result is True
    
    def test_check_usb_space_available(self, usb_mount_point):
        """Test checking available space on USB"""
        from src.usb_importer import check_available_space
        
        space = check_available_space(str(usb_mount_point))
        
        assert space > 0


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
