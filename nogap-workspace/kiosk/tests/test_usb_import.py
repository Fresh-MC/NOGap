"""
Unit tests for usb_import.py module
Tests atomic USB import flow, verification, and failure scenarios
"""

import pytest
import os
import tempfile
import shutil
import json
import sqlite3
import yaml
from pathlib import Path
from datetime import datetime
import nacl.signing
import nacl.encoding

# Import the usb_import module
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from usb_import import (
    USBImporter,
    USBImportError,
    USBMountError,
    USBManifestNotFoundError,
    USBHashMismatchError,
    USBSignatureVerificationError,
    USBAlreadyImportedError,
    USBRegistryError,
    import_usb_pack
)
from manifest import compute_root_hash


# Fixtures

@pytest.fixture
def temp_dir():
    """Create a temporary directory for test files"""
    tmpdir = tempfile.mkdtemp()
    yield tmpdir
    shutil.rmtree(tmpdir, ignore_errors=True)


@pytest.fixture
def ed25519_keypair():
    """Generate an Ed25519 keypair for testing"""
    signing_key = nacl.signing.SigningKey.generate()
    verify_key = signing_key.verify_key
    return {
        'signing_key': signing_key,
        'verify_key': verify_key,
        'key_id': 'test-key-2024',
        'verify_key_hex': verify_key.encode(encoder=nacl.encoding.HexEncoder).decode('ascii')
    }


@pytest.fixture
def trusted_keys_file(temp_dir, ed25519_keypair):
    """Create a trusted_keys.json file"""
    keys_path = Path(temp_dir) / "trusted_keys.json"
    
    keys_data = {
        'keys': [
            {
                'key_id': ed25519_keypair['key_id'],
                'public_key': ed25519_keypair['verify_key_hex'],
                'description': 'Test signing key'
            }
        ]
    }
    
    with open(keys_path, 'w') as f:
        json.dump(keys_data, f, indent=2)
    
    return str(keys_path)


@pytest.fixture
def valid_policy_pack(temp_dir, ed25519_keypair):
    """Create a valid policy pack on a simulated USB drive"""
    usb_root = Path(temp_dir) / "usb_drive"
    usb_root.mkdir()
    
    # Create policy files
    policies_dir = usb_root / "policies"
    policies_dir.mkdir()
    
    (policies_dir / "baseline.yaml").write_text("policy: baseline\nrules:\n  - rule1\n  - rule2")
    (policies_dir / "hardening.yaml").write_text("policy: hardening\nsettings:\n  enabled: true")
    
    # Create scripts
    scripts_dir = usb_root / "scripts"
    scripts_dir.mkdir()
    
    (scripts_dir / "apply.sh").write_text("#!/bin/bash\necho 'Applying policies'")
    
    # Compute root hash
    root_hash = compute_root_hash(str(usb_root))
    
    # Create manifest
    manifest_data = {
        'id': 'test-policy-pack',
        'version': '1.0.0',
        'root_hash': root_hash,
        'signer_key_id': ed25519_keypair['key_id'],
        'metadata': {
            'name': 'Test Policy Pack',
            'description': 'Policy pack for unit tests',
            'author': 'Test Suite'
        }
    }
    
    manifest_path = usb_root / "manifest.yaml"
    with open(manifest_path, 'w') as f:
        yaml.dump(manifest_data, f)
    
    # Sign manifest
    manifest_bytes = manifest_path.read_bytes()
    signed = ed25519_keypair['signing_key'].sign(manifest_bytes)
    
    sig_path = usb_root / "manifest.yaml.sig"
    sig_path.write_bytes(signed.signature)
    
    return {
        'usb_path': str(usb_root),
        'manifest': manifest_data,
        'keypair': ed25519_keypair
    }


@pytest.fixture
def usb_importer(temp_dir, trusted_keys_file):
    """Create a USBImporter instance"""
    data_dir = Path(temp_dir) / "data" / "policy_packs"
    db_path = Path(temp_dir) / "data" / "registry.db"
    
    return USBImporter(
        data_dir=str(data_dir),
        trusted_keys_path=trusted_keys_file,
        db_path=str(db_path),
        verbose=False
    )


# Test Cases

class TestUSBImporterInitialization:
    """Tests for USBImporter initialization"""
    
    def test_init_creates_directories(self, temp_dir, trusted_keys_file):
        """Test that initialization creates necessary directories"""
        data_dir = Path(temp_dir) / "new_data" / "policy_packs"
        db_path = Path(temp_dir) / "new_data" / "registry.db"
        
        importer = USBImporter(
            data_dir=str(data_dir),
            trusted_keys_path=trusted_keys_file,
            db_path=str(db_path)
        )
        
        assert data_dir.exists()
        assert db_path.parent.exists()
    
    def test_init_loads_trusted_keys(self, temp_dir, trusted_keys_file, ed25519_keypair):
        """Test that initialization loads trusted keys"""
        data_dir = Path(temp_dir) / "data"
        db_path = Path(temp_dir) / "registry.db"
        
        importer = USBImporter(
            data_dir=str(data_dir),
            trusted_keys_path=trusted_keys_file,
            db_path=str(db_path)
        )
        
        assert ed25519_keypair['key_id'] in importer.trusted_keys
        assert importer.trusted_keys[ed25519_keypair['key_id']] == ed25519_keypair['verify_key_hex']
    
    def test_init_creates_database(self, temp_dir, trusted_keys_file):
        """Test that initialization creates registry database"""
        data_dir = Path(temp_dir) / "data"
        db_path = Path(temp_dir) / "registry.db"
        
        importer = USBImporter(
            data_dir=str(data_dir),
            trusted_keys_path=trusted_keys_file,
            db_path=str(db_path)
        )
        
        # Check database exists
        assert Path(db_path).exists()
        
        # Check table exists
        conn = sqlite3.connect(str(db_path))
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='registry'")
        result = cursor.fetchone()
        conn.close()
        
        assert result is not None
    
    def test_init_missing_trusted_keys(self, temp_dir):
        """Test initialization fails with missing trusted keys file"""
        data_dir = Path(temp_dir) / "data"
        db_path = Path(temp_dir) / "registry.db"
        fake_keys_path = Path(temp_dir) / "nonexistent_keys.json"
        
        with pytest.raises(USBImportError) as exc_info:
            USBImporter(
                data_dir=str(data_dir),
                trusted_keys_path=str(fake_keys_path),
                db_path=str(db_path)
            )
        
        assert 'not found' in str(exc_info.value).lower()


class TestValidateUSBMount:
    """Tests for USB mount path validation"""
    
    def test_validate_existing_directory(self, usb_importer, temp_dir):
        """Test validation of existing directory"""
        test_dir = Path(temp_dir) / "test_mount"
        test_dir.mkdir()
        
        result = usb_importer._validate_usb_mount(str(test_dir))
        
        assert result == test_dir
    
    def test_validate_nonexistent_path(self, usb_importer, temp_dir):
        """Test validation fails for nonexistent path"""
        fake_path = Path(temp_dir) / "nonexistent"
        
        with pytest.raises(USBMountError) as exc_info:
            usb_importer._validate_usb_mount(str(fake_path))
        
        assert 'does not exist' in str(exc_info.value).lower()
    
    def test_validate_file_not_directory(self, usb_importer, temp_dir):
        """Test validation fails for file instead of directory"""
        test_file = Path(temp_dir) / "testfile.txt"
        test_file.write_text("test")
        
        with pytest.raises(USBMountError) as exc_info:
            usb_importer._validate_usb_mount(str(test_file))
        
        assert 'not a directory' in str(exc_info.value).lower()


class TestFindManifest:
    """Tests for manifest detection"""
    
    def test_find_valid_manifest(self, usb_importer, valid_policy_pack):
        """Test finding valid manifest and signature"""
        usb_path = Path(valid_policy_pack['usb_path'])
        
        manifest_path, sig_path = usb_importer._find_manifest(usb_path)
        
        assert manifest_path.exists()
        assert manifest_path.name == 'manifest.yaml'
        assert sig_path.exists()
        assert sig_path.name == 'manifest.yaml.sig'
    
    def test_find_missing_manifest(self, usb_importer, temp_dir):
        """Test error when manifest.yaml is missing"""
        usb_path = Path(temp_dir) / "usb_no_manifest"
        usb_path.mkdir()
        
        # Create signature but no manifest
        (usb_path / "manifest.yaml.sig").write_bytes(b"signature")
        
        with pytest.raises(USBManifestNotFoundError) as exc_info:
            usb_importer._find_manifest(usb_path)
        
        assert 'manifest.yaml not found' in str(exc_info.value).lower()
    
    def test_find_missing_signature(self, usb_importer, temp_dir):
        """Test error when manifest.yaml.sig is missing"""
        usb_path = Path(temp_dir) / "usb_no_sig"
        usb_path.mkdir()
        
        # Create manifest but no signature
        (usb_path / "manifest.yaml").write_text("id: test\nversion: 1.0.0")
        
        with pytest.raises(USBManifestNotFoundError) as exc_info:
            usb_importer._find_manifest(usb_path)
        
        assert 'manifest.yaml.sig not found' in str(exc_info.value).lower()


class TestCopyToTemp:
    """Tests for copying USB contents to temporary directory"""
    
    def test_copy_creates_temp_dir(self, usb_importer, valid_policy_pack):
        """Test that copy creates temporary directory"""
        usb_path = Path(valid_policy_pack['usb_path'])
        
        temp_dir = usb_importer._copy_to_temp(usb_path)
        
        try:
            assert temp_dir.exists()
            assert temp_dir.is_dir()
            assert 'nogap_usb_import_' in str(temp_dir)
        finally:
            if temp_dir.exists():
                shutil.rmtree(temp_dir, ignore_errors=True)
    
    def test_copy_preserves_structure(self, usb_importer, valid_policy_pack):
        """Test that copy preserves directory structure"""
        usb_path = Path(valid_policy_pack['usb_path'])
        
        temp_dir = usb_importer._copy_to_temp(usb_path)
        
        try:
            # Check files exist
            assert (temp_dir / "manifest.yaml").exists()
            assert (temp_dir / "manifest.yaml.sig").exists()
            assert (temp_dir / "policies").exists()
            assert (temp_dir / "policies" / "baseline.yaml").exists()
            assert (temp_dir / "scripts" / "apply.sh").exists()
        finally:
            if temp_dir.exists():
                shutil.rmtree(temp_dir, ignore_errors=True)


class TestVerifyHash:
    """Tests for SHA-256 hash verification"""
    
    def test_verify_valid_hash(self, usb_importer, valid_policy_pack):
        """Test hash verification with valid hash"""
        usb_path = Path(valid_policy_pack['usb_path'])
        manifest = valid_policy_pack['manifest']
        
        # Copy to temp
        temp_dir = usb_importer._copy_to_temp(usb_path)
        
        try:
            result = usb_importer._verify_hash(temp_dir, manifest)
            assert result is True
        finally:
            if temp_dir.exists():
                shutil.rmtree(temp_dir, ignore_errors=True)
    
    def test_verify_tampered_content(self, usb_importer, valid_policy_pack):
        """Test hash verification fails with tampered content"""
        usb_path = Path(valid_policy_pack['usb_path'])
        manifest = valid_policy_pack['manifest']
        
        # Copy to temp
        temp_dir = usb_importer._copy_to_temp(usb_path)
        
        try:
            # Tamper with a file
            (temp_dir / "policies" / "baseline.yaml").write_text("TAMPERED CONTENT")
            
            with pytest.raises(USBHashMismatchError) as exc_info:
                usb_importer._verify_hash(temp_dir, manifest)
            
            assert 'mismatch' in str(exc_info.value).lower()
        finally:
            if temp_dir.exists():
                shutil.rmtree(temp_dir, ignore_errors=True)
    
    def test_verify_wrong_hash_in_manifest(self, usb_importer, valid_policy_pack):
        """Test hash verification fails with wrong hash in manifest"""
        usb_path = Path(valid_policy_pack['usb_path'])
        manifest = valid_policy_pack['manifest'].copy()
        
        # Set wrong hash
        manifest['root_hash'] = 'a' * 64
        
        # Copy to temp
        temp_dir = usb_importer._copy_to_temp(usb_path)
        
        try:
            with pytest.raises(USBHashMismatchError):
                usb_importer._verify_hash(temp_dir, manifest)
        finally:
            if temp_dir.exists():
                shutil.rmtree(temp_dir, ignore_errors=True)


class TestVerifySignature:
    """Tests for Ed25519 signature verification"""
    
    def test_verify_valid_signature(self, usb_importer, valid_policy_pack):
        """Test signature verification with valid signature"""
        manifest_path = Path(valid_policy_pack['usb_path']) / "manifest.yaml"
        manifest = valid_policy_pack['manifest']
        
        result = usb_importer._verify_signature(manifest_path, manifest)
        
        assert result is True
    
    def test_verify_untrusted_signer(self, usb_importer, valid_policy_pack):
        """Test signature verification fails with untrusted signer"""
        manifest_path = Path(valid_policy_pack['usb_path']) / "manifest.yaml"
        manifest = valid_policy_pack['manifest'].copy()
        
        # Change signer key ID to unknown key
        manifest['signer_key_id'] = 'unknown-key-2024'
        
        with pytest.raises(USBSignatureVerificationError) as exc_info:
            usb_importer._verify_signature(manifest_path, manifest)
        
        assert 'not in trusted keys' in str(exc_info.value).lower()
    
    def test_verify_tampered_manifest(self, usb_importer, valid_policy_pack, temp_dir):
        """Test signature verification fails with tampered manifest"""
        # Create tampered manifest
        usb_path = Path(temp_dir) / "tampered_usb"
        usb_path.mkdir()
        
        # Copy original signature
        orig_sig = Path(valid_policy_pack['usb_path']) / "manifest.yaml.sig"
        shutil.copy(orig_sig, usb_path / "manifest.yaml.sig")
        
        # Create tampered manifest
        manifest = valid_policy_pack['manifest'].copy()
        manifest['version'] = '9.9.9'  # Tamper with version
        
        manifest_path = usb_path / "manifest.yaml"
        with open(manifest_path, 'w') as f:
            yaml.dump(manifest, f)
        
        with pytest.raises(USBSignatureVerificationError):
            usb_importer._verify_signature(manifest_path, manifest)
    
    def test_verify_tampered_signature(self, usb_importer, valid_policy_pack, temp_dir):
        """Test signature verification fails with tampered signature"""
        # Create USB with tampered signature
        usb_path = Path(temp_dir) / "tampered_sig_usb"
        usb_path.mkdir()
        
        # Copy original manifest
        orig_manifest = Path(valid_policy_pack['usb_path']) / "manifest.yaml"
        manifest_path = usb_path / "manifest.yaml"
        shutil.copy(orig_manifest, manifest_path)
        
        # Create tampered signature
        orig_sig = Path(valid_policy_pack['usb_path']) / "manifest.yaml.sig"
        sig_bytes = orig_sig.read_bytes()
        
        # Flip some bits
        tampered_sig = bytearray(sig_bytes)
        tampered_sig[0] ^= 0xFF
        
        sig_path = usb_path / "manifest.yaml.sig"
        sig_path.write_bytes(bytes(tampered_sig))
        
        manifest = valid_policy_pack['manifest']
        
        with pytest.raises(USBSignatureVerificationError):
            usb_importer._verify_signature(manifest_path, manifest)


class TestAtomicMove:
    """Tests for atomic move to final location"""
    
    def test_atomic_move_success(self, usb_importer, valid_policy_pack):
        """Test successful atomic move"""
        usb_path = Path(valid_policy_pack['usb_path'])
        temp_dir = usb_importer._copy_to_temp(usb_path)
        
        pack_id = valid_policy_pack['manifest']['id']
        version = valid_policy_pack['manifest']['version']
        
        try:
            final_path = usb_importer._atomic_move(temp_dir, pack_id, version)
            
            # Check final location exists
            assert final_path.exists()
            assert (final_path / "manifest.yaml").exists()
            assert (final_path / "policies").exists()
            
            # Check temp dir no longer exists (moved, not copied)
            assert not temp_dir.exists()
        finally:
            # Cleanup
            if final_path.exists():
                shutil.rmtree(final_path.parent.parent, ignore_errors=True)
    
    def test_atomic_move_already_exists(self, usb_importer, valid_policy_pack):
        """Test atomic move fails if destination already exists"""
        usb_path = Path(valid_policy_pack['usb_path'])
        temp_dir = usb_importer._copy_to_temp(usb_path)
        
        pack_id = valid_policy_pack['manifest']['id']
        version = valid_policy_pack['manifest']['version']
        
        try:
            # Create destination directory
            final_path = usb_importer.data_dir / pack_id / version
            final_path.mkdir(parents=True)
            
            with pytest.raises(USBAlreadyImportedError):
                usb_importer._atomic_move(temp_dir, pack_id, version)
        finally:
            # Cleanup
            if temp_dir.exists():
                shutil.rmtree(temp_dir, ignore_errors=True)
            if final_path.exists():
                shutil.rmtree(final_path.parent.parent, ignore_errors=True)


class TestUpdateRegistry:
    """Tests for registry database updates"""
    
    def test_update_registry_success(self, usb_importer):
        """Test successful registry update"""
        pack_id = 'test-pack'
        version = '1.0.0'
        path = '/path/to/pack'
        
        usb_importer._update_registry(pack_id, version, path, trusted=True)
        
        # Verify in database
        conn = sqlite3.connect(str(usb_importer.db_path))
        cursor = conn.cursor()
        
        cursor.execute(
            "SELECT id, version, path, trusted FROM registry WHERE id=? AND version=?",
            (pack_id, version)
        )
        
        row = cursor.fetchone()
        conn.close()
        
        assert row is not None
        assert row[0] == pack_id
        assert row[1] == version
        assert row[2] == path
        assert row[3] == 1
    
    def test_update_registry_duplicate(self, usb_importer):
        """Test registry update fails for duplicate entry"""
        pack_id = 'test-pack'
        version = '1.0.0'
        path = '/path/to/pack'
        
        # Insert once
        usb_importer._update_registry(pack_id, version, path, trusted=True)
        
        # Try to insert again
        with pytest.raises(USBAlreadyImportedError):
            usb_importer._update_registry(pack_id, version, path, trusted=True)
    
    def test_check_already_imported(self, usb_importer):
        """Test checking if pack is already imported"""
        pack_id = 'test-pack'
        version = '1.0.0'
        
        # Not imported yet
        assert usb_importer._check_already_imported(pack_id, version) is False
        
        # Import it
        usb_importer._update_registry(pack_id, version, '/path', trusted=True)
        
        # Now should be imported
        assert usb_importer._check_already_imported(pack_id, version) is True


class TestCompleteImportFlow:
    """Integration tests for complete import flow"""
    
    def test_successful_import(self, usb_importer, valid_policy_pack):
        """Test complete successful import flow"""
        usb_path = valid_policy_pack['usb_path']
        
        result = usb_importer.import_from_usb(usb_path)
        
        # Check result
        assert result['success'] is True
        assert result['pack_id'] == 'test-policy-pack'
        assert result['version'] == '1.0.0'
        assert Path(result['path']).exists()
        
        # Check files at final location
        final_path = Path(result['path'])
        assert (final_path / "manifest.yaml").exists()
        assert (final_path / "policies" / "baseline.yaml").exists()
        
        # Check registry
        packs = usb_importer.get_imported_packs()
        assert len(packs) == 1
        assert packs[0]['id'] == 'test-policy-pack'
        assert packs[0]['version'] == '1.0.0'
        assert packs[0]['trusted'] is True
    
    def test_import_duplicate_fails(self, usb_importer, valid_policy_pack):
        """Test that importing same pack twice fails"""
        usb_path = valid_policy_pack['usb_path']
        
        # First import succeeds
        result1 = usb_importer.import_from_usb(usb_path)
        assert result1['success'] is True
        
        # Second import fails
        with pytest.raises(USBAlreadyImportedError):
            usb_importer.import_from_usb(usb_path)
    
    def test_import_rollback_on_hash_failure(self, usb_importer, valid_policy_pack, temp_dir):
        """Test that import rolls back on hash verification failure"""
        # Create USB with wrong hash in manifest
        usb_path = Path(temp_dir) / "bad_hash_usb"
        shutil.copytree(valid_policy_pack['usb_path'], usb_path)
        
        # Modify manifest hash
        manifest_path = usb_path / "manifest.yaml"
        manifest = yaml.safe_load(manifest_path.read_text())
        manifest['root_hash'] = 'a' * 64  # Wrong hash
        
        with open(manifest_path, 'w') as f:
            yaml.dump(manifest, f)
        
        # Re-sign with wrong hash
        manifest_bytes = manifest_path.read_bytes()
        signed = valid_policy_pack['keypair']['signing_key'].sign(manifest_bytes)
        (usb_path / "manifest.yaml.sig").write_bytes(signed.signature)
        
        # Import should fail
        with pytest.raises(USBHashMismatchError):
            usb_importer.import_from_usb(str(usb_path))
        
        # Check no files in final location
        final_path = usb_importer.data_dir / manifest['id'] / manifest['version']
        assert not final_path.exists()
        
        # Check not in registry
        packs = usb_importer.get_imported_packs()
        assert len(packs) == 0


class TestGetImportedPacks:
    """Tests for querying imported packs"""
    
    def test_get_empty_registry(self, usb_importer):
        """Test getting packs from empty registry"""
        packs = usb_importer.get_imported_packs()
        
        assert packs == []
    
    def test_get_imported_packs(self, usb_importer):
        """Test getting list of imported packs"""
        # Import multiple packs (simulated by direct registry updates)
        usb_importer._update_registry('pack1', '1.0.0', '/path1', trusted=True)
        usb_importer._update_registry('pack2', '2.0.0', '/path2', trusted=True)
        usb_importer._update_registry('pack3', '1.5.0', '/path3', trusted=False)
        
        packs = usb_importer.get_imported_packs()
        
        assert len(packs) == 3
        
        # Check structure
        for pack in packs:
            assert 'id' in pack
            assert 'version' in pack
            assert 'path' in pack
            assert 'trusted' in pack
            assert 'imported_at' in pack


class TestConvenienceFunction:
    """Tests for convenience function"""
    
    def test_import_usb_pack_function(self, temp_dir, trusted_keys_file, valid_policy_pack):
        """Test convenience function for USB import"""
        data_dir = str(Path(temp_dir) / "data" / "policy_packs")
        db_path = str(Path(temp_dir) / "data" / "registry.db")
        
        result = import_usb_pack(
            usb_path=valid_policy_pack['usb_path'],
            data_dir=data_dir,
            trusted_keys_path=trusted_keys_file,
            db_path=db_path,
            verbose=False
        )
        
        assert result['success'] is True
        assert result['pack_id'] == 'test-policy-pack'


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
