"""
Unit tests for manifest.py module
Tests manifest loading, validation, hash computation, signature verification, and unpacking
"""

import pytest
import yaml
import os
import tempfile
import shutil
from pathlib import Path
import nacl.signing
import nacl.encoding

# Import the manifest module
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from manifest import (
    load_manifest,
    compute_root_hash,
    verify_manifest_signature,
    unpack_policy_pack,
    create_manifest,
    save_manifest,
    ManifestValidationError,
    ManifestSignatureError
)


# Fixtures

@pytest.fixture
def temp_dir():
    """Create a temporary directory for test files"""
    tmpdir = tempfile.mkdtemp()
    yield tmpdir
    shutil.rmtree(tmpdir)


@pytest.fixture
def ed25519_keypair():
    """Generate an Ed25519 keypair for testing"""
    signing_key = nacl.signing.SigningKey.generate()
    verify_key = signing_key.verify_key
    return {
        'signing_key': signing_key,
        'verify_key': verify_key,
        'signing_key_bytes': bytes(signing_key),
        'verify_key_bytes': bytes(verify_key),
        'verify_key_hex': verify_key.encode(encoder=nacl.encoding.HexEncoder).decode('ascii')
    }


@pytest.fixture
def valid_manifest_data():
    """Create valid manifest data"""
    return {
        'id': 'test-policy-pack',
        'version': '1.0.0',
        'root_hash': 'a' * 64,  # Valid SHA-256 hex string
        'signer_key_id': 'test-key-2024',
        'metadata': {
            'name': 'Test Policy Pack',
            'description': 'Test policy pack for unit tests',
            'author': 'Test Suite',
            'target_platforms': ['linux', 'windows']
        }
    }


@pytest.fixture
def sample_policy_pack(temp_dir, ed25519_keypair):
    """Create a sample policy pack directory with files"""
    pack_dir = Path(temp_dir) / "sample_pack"
    pack_dir.mkdir()
    
    # Create some sample policy files
    (pack_dir / "policy1.yaml").write_text("policy: test1\nrules: []")
    (pack_dir / "policy2.yaml").write_text("policy: test2\nrules: []")
    
    subdir = pack_dir / "configs"
    subdir.mkdir()
    (subdir / "config.json").write_text('{"setting": "value"}')
    
    return str(pack_dir)


@pytest.fixture
def signed_manifest(temp_dir, valid_manifest_data, ed25519_keypair):
    """Create a manifest file with a valid signature"""
    manifest_path = Path(temp_dir) / "manifest.yaml"
    sig_path = Path(temp_dir) / "manifest.yaml.sig"
    
    # Write manifest
    with open(manifest_path, 'w') as f:
        yaml.dump(valid_manifest_data, f)
    
    # Sign manifest
    manifest_bytes = manifest_path.read_bytes()
    signed = ed25519_keypair['signing_key'].sign(manifest_bytes)
    sig_path.write_bytes(signed.signature)
    
    return {
        'manifest_path': str(manifest_path),
        'sig_path': str(sig_path),
        'manifest_data': valid_manifest_data,
        'keypair': ed25519_keypair
    }


# Test Cases

class TestLoadManifest:
    """Tests for load_manifest() function"""
    
    def test_load_valid_manifest(self, temp_dir, valid_manifest_data):
        """Test loading a valid manifest file"""
        manifest_path = Path(temp_dir) / "manifest.yaml"
        with open(manifest_path, 'w') as f:
            yaml.dump(valid_manifest_data, f)
        
        result = load_manifest(str(manifest_path))
        
        assert result['id'] == 'test-policy-pack'
        assert result['version'] == '1.0.0'
        assert result['root_hash'] == 'a' * 64
        assert result['signer_key_id'] == 'test-key-2024'
    
    def test_load_manifest_missing_file(self, temp_dir):
        """Test loading a non-existent manifest file"""
        manifest_path = Path(temp_dir) / "nonexistent.yaml"
        
        with pytest.raises(FileNotFoundError):
            load_manifest(str(manifest_path))
    
    def test_load_manifest_missing_required_field(self, temp_dir):
        """Test manifest validation catches missing required fields"""
        manifest_path = Path(temp_dir) / "manifest.yaml"
        
        # Missing 'version' field
        invalid_data = {
            'id': 'test-pack',
            'root_hash': 'a' * 64,
            'signer_key_id': 'test-key'
        }
        
        with open(manifest_path, 'w') as f:
            yaml.dump(invalid_data, f)
        
        with pytest.raises(ManifestValidationError) as exc_info:
            load_manifest(str(manifest_path))
        
        assert 'version' in str(exc_info.value).lower()
    
    def test_load_manifest_invalid_type(self, temp_dir):
        """Test manifest validation catches invalid field types"""
        manifest_path = Path(temp_dir) / "manifest.yaml"
        
        # 'id' should be string, not int
        invalid_data = {
            'id': 12345,
            'version': '1.0.0',
            'root_hash': 'a' * 64,
            'signer_key_id': 'test-key'
        }
        
        with open(manifest_path, 'w') as f:
            yaml.dump(invalid_data, f)
        
        with pytest.raises(ManifestValidationError) as exc_info:
            load_manifest(str(manifest_path))
        
        assert 'id' in str(exc_info.value).lower()


class TestComputeRootHash:
    """Tests for compute_root_hash() function"""
    
    def test_compute_hash_deterministic(self, sample_policy_pack):
        """Test that hash computation is deterministic"""
        hash1 = compute_root_hash(sample_policy_pack)
        hash2 = compute_root_hash(sample_policy_pack)
        
        assert hash1 == hash2
        assert len(hash1) == 64  # SHA-256 hex is 64 chars
        assert all(c in '0123456789abcdef' for c in hash1)
    
    def test_compute_hash_excludes_manifest(self, temp_dir):
        """Test that manifest files are excluded from hash computation"""
        pack_dir = Path(temp_dir) / "pack"
        pack_dir.mkdir()
        
        # Create content files
        (pack_dir / "policy.yaml").write_text("content")
        
        # Create manifest files (should be excluded)
        (pack_dir / "manifest.yaml").write_text("manifest content")
        (pack_dir / "manifest.yaml.sig").write_bytes(b"signature")
        
        hash_result = compute_root_hash(str(pack_dir))
        
        # Hash should only include policy.yaml, not manifest files
        # Verify by creating a directory without manifest files
        pack_dir2 = Path(temp_dir) / "pack2"
        pack_dir2.mkdir()
        (pack_dir2 / "policy.yaml").write_text("content")
        
        hash_result2 = compute_root_hash(str(pack_dir2))
        
        assert hash_result == hash_result2
    
    def test_compute_hash_empty_directory(self, temp_dir):
        """Test hash computation on empty directory"""
        pack_dir = Path(temp_dir) / "empty"
        pack_dir.mkdir()
        
        hash_result = compute_root_hash(str(pack_dir))
        
        # Should still produce a valid hash
        assert len(hash_result) == 64
    
    def test_compute_hash_nonexistent_directory(self):
        """Test hash computation on non-existent directory"""
        with pytest.raises(Exception):  # Should raise some error
            compute_root_hash("/nonexistent/path")


class TestVerifyManifestSignature:
    """Tests for verify_manifest_signature() function"""
    
    def test_verify_valid_signature(self, signed_manifest):
        """Test verification of a valid signature"""
        result = verify_manifest_signature(
            signed_manifest['manifest_path'],
            signed_manifest['keypair']['verify_key_hex']
        )
        
        assert result is True
    
    def test_verify_tampered_manifest(self, signed_manifest, temp_dir):
        """Test that signature verification fails on tampered manifest"""
        # Tamper with the manifest content
        tampered_path = Path(temp_dir) / "tampered_manifest.yaml"
        
        # Copy original signature
        tampered_sig_path = Path(temp_dir) / "tampered_manifest.yaml.sig"
        shutil.copy(signed_manifest['sig_path'], tampered_sig_path)
        
        # Modify manifest data
        tampered_data = signed_manifest['manifest_data'].copy()
        tampered_data['version'] = '9.9.9'  # Change version
        
        with open(tampered_path, 'w') as f:
            yaml.dump(tampered_data, f)
        
        # Verification should fail
        with pytest.raises(ManifestSignatureError) as exc_info:
            verify_manifest_signature(
                str(tampered_path),
                signed_manifest['keypair']['verify_key_hex']
            )
        
        assert 'invalid' in str(exc_info.value).lower()
    
    def test_verify_tampered_signature(self, signed_manifest, temp_dir):
        """Test that signature verification fails on tampered signature file"""
        # Copy manifest
        tampered_manifest_path = Path(temp_dir) / "manifest2.yaml"
        shutil.copy(signed_manifest['manifest_path'], tampered_manifest_path)
        
        # Create tampered signature
        tampered_sig_path = Path(temp_dir) / "manifest2.yaml.sig"
        original_sig = Path(signed_manifest['sig_path']).read_bytes()
        
        # Flip some bits in the signature
        tampered_sig = bytearray(original_sig)
        tampered_sig[0] ^= 0xFF
        tampered_sig_path.write_bytes(bytes(tampered_sig))
        
        # Verification should fail
        with pytest.raises(ManifestSignatureError):
            verify_manifest_signature(
                str(tampered_manifest_path),
                signed_manifest['keypair']['verify_key_hex']
            )
    
    def test_verify_wrong_public_key(self, signed_manifest):
        """Test that signature verification fails with wrong public key"""
        # Generate a different keypair
        wrong_key = nacl.signing.SigningKey.generate()
        wrong_verify_key_hex = wrong_key.verify_key.encode(
            encoder=nacl.encoding.HexEncoder
        ).decode('ascii')
        
        # Verification should fail
        with pytest.raises(ManifestSignatureError):
            verify_manifest_signature(
                signed_manifest['manifest_path'],
                wrong_verify_key_hex
            )
    
    def test_verify_missing_signature_file(self, temp_dir, valid_manifest_data):
        """Test verification when signature file is missing"""
        manifest_path = Path(temp_dir) / "manifest.yaml"
        with open(manifest_path, 'w') as f:
            yaml.dump(valid_manifest_data, f)
        
        # No signature file created
        with pytest.raises(FileNotFoundError):
            verify_manifest_signature(str(manifest_path), 'a' * 64)


class TestUnpackPolicyPack:
    """Tests for unpack_policy_pack() function"""
    
    def test_unpack_tar_gz(self, temp_dir, sample_policy_pack):
        """Test unpacking a .tar.gz policy pack"""
        import tarfile
        
        # Create tar.gz archive
        archive_path = Path(temp_dir) / "pack.tar.gz"
        with tarfile.open(archive_path, 'w:gz') as tar:
            tar.add(sample_policy_pack, arcname='.')
        
        # Unpack
        output_dir = Path(temp_dir) / "unpacked"
        output_dir.mkdir()
        
        result_dir = unpack_policy_pack(str(archive_path), str(output_dir))
        
        # Verify files were unpacked
        assert Path(result_dir, "policy1.yaml").exists()
        assert Path(result_dir, "policy2.yaml").exists()
        assert Path(result_dir, "configs", "config.json").exists()
    
    def test_unpack_tar_zst(self, temp_dir, sample_policy_pack):
        """Test unpacking a .tar.zst policy pack"""
        import tarfile
        import zstandard as zstd
        
        # Create tar.zst archive
        archive_path = Path(temp_dir) / "pack.tar.zst"
        
        # First create tar
        tar_path = Path(temp_dir) / "pack.tar"
        with tarfile.open(tar_path, 'w') as tar:
            tar.add(sample_policy_pack, arcname='.')
        
        # Compress with zstandard
        with open(tar_path, 'rb') as f_in:
            with open(archive_path, 'wb') as f_out:
                compressor = zstd.ZstdCompressor()
                f_out.write(compressor.compress(f_in.read()))
        
        # Unpack
        output_dir = Path(temp_dir) / "unpacked"
        output_dir.mkdir()
        
        result_dir = unpack_policy_pack(str(archive_path), str(output_dir))
        
        # Verify files were unpacked
        assert Path(result_dir, "policy1.yaml").exists()
    
    def test_unpack_invalid_archive(self, temp_dir):
        """Test unpacking an invalid archive file"""
        invalid_archive = Path(temp_dir) / "invalid.tar.gz"
        invalid_archive.write_text("not a valid tar archive")
        
        output_dir = Path(temp_dir) / "unpacked"
        output_dir.mkdir()
        
        with pytest.raises(Exception):
            unpack_policy_pack(str(invalid_archive), str(output_dir))


class TestCreateAndSaveManifest:
    """Tests for create_manifest() and save_manifest() functions"""
    
    def test_create_manifest(self, sample_policy_pack, ed25519_keypair):
        """Test creating a new manifest"""
        manifest = create_manifest(
            pack_id='test-pack',
            version='2.0.0',
            policy_pack_dir=sample_policy_pack,
            signer_key_id='test-key-2024',
            metadata={'author': 'Test'}
        )
        
        assert manifest['id'] == 'test-pack'
        assert manifest['version'] == '2.0.0'
        assert manifest['signer_key_id'] == 'test-key-2024'
        assert 'root_hash' in manifest
        assert len(manifest['root_hash']) == 64
        assert manifest['metadata']['author'] == 'Test'
    
    def test_save_manifest(self, temp_dir, valid_manifest_data):
        """Test saving a manifest to disk"""
        output_path = Path(temp_dir) / "output_manifest.yaml"
        
        save_manifest(valid_manifest_data, str(output_path))
        
        assert output_path.exists()
        
        # Verify content
        loaded = load_manifest(str(output_path))
        assert loaded['id'] == valid_manifest_data['id']
        assert loaded['version'] == valid_manifest_data['version']


# Integration test combining multiple operations
class TestManifestWorkflow:
    """Integration tests for complete manifest workflows"""
    
    def test_create_sign_verify_workflow(self, temp_dir, sample_policy_pack, ed25519_keypair):
        """Test complete workflow: create manifest, sign it, verify signature"""
        # 1. Create manifest
        manifest = create_manifest(
            pack_id='workflow-test',
            version='1.0.0',
            policy_pack_dir=sample_policy_pack,
            signer_key_id='workflow-key-2024'
        )
        
        # 2. Save manifest
        manifest_path = Path(temp_dir) / "manifest.yaml"
        save_manifest(manifest, str(manifest_path))
        
        # 3. Sign manifest
        sig_path = Path(temp_dir) / "manifest.yaml.sig"
        manifest_bytes = manifest_path.read_bytes()
        signed = ed25519_keypair['signing_key'].sign(manifest_bytes)
        sig_path.write_bytes(signed.signature)
        
        # 4. Verify signature
        result = verify_manifest_signature(
            str(manifest_path),
            ed25519_keypair['verify_key_hex']
        )
        
        assert result is True
        
        # 5. Load and validate
        loaded = load_manifest(str(manifest_path))
        assert loaded['id'] == 'workflow-test'


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
