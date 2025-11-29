"""
Unit Tests for Key Management System (Stage 11)

This module contains comprehensive unit tests for the key management system,
including key generation, encryption/decryption, passphrase validation,
key rotation, permissions checks, and HMAC audit chain verification.

Author: NOGap Team
Stage: 11 - Security Hardening & Key Management

Test Coverage:
- Key generation and storage
- Passphrase-based encryption/decryption
- Key loading (valid/wrong passphrase)
- Key rotation with backup
- File permissions validation
- HMAC audit chain integrity
- Key metadata management
- Error handling and security failures

Requirements:
- pytest: Test framework
- cryptography: Cryptographic operations
"""

import os
import sys
import json
import yaml
import stat
import pytest
import tempfile
import shutil
from pathlib import Path
from unittest.mock import patch, MagicMock
from datetime import datetime

# Add src to path
sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))

from keys import (
    KeyManager,
    PassphraseManager,
    KeyEncryption,
    PermissionsValidator,
    AuditChain,
    AuditLogEntry,
    KeyMetadata,
    KeyOperation,
    KeyType,
    KeyManagementError,
    KeyLoadError,
    PassphraseError,
    PermissionsError,
    KeyRotationError,
    initialize_keystore,
    verify_keystore_permissions,
    REQUIRED_KEY_PERMISSIONS
)

from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives import serialization


# ============================================================================
# Fixtures
# ============================================================================

@pytest.fixture
def temp_keystore():
    """Create temporary keystore directory"""
    temp_dir = tempfile.mkdtemp()
    keystore_dir = Path(temp_dir) / "data" / "keystore"
    keystore_dir.mkdir(parents=True, exist_ok=True)
    
    backup_dir = keystore_dir / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    
    audit_dir = Path(temp_dir) / "data" / "logs"
    audit_dir.mkdir(parents=True, exist_ok=True)
    
    yield {
        'root': Path(temp_dir),
        'keystore': keystore_dir,
        'backup': backup_dir,
        'audit': audit_dir
    }
    
    # Cleanup
    shutil.rmtree(temp_dir, ignore_errors=True)


@pytest.fixture
def test_passphrase():
    """Test passphrase"""
    return "SecureTestPassphrase123!@#"


@pytest.fixture
def key_manager(temp_keystore):
    """Create KeyManager instance with temp keystore"""
    audit_chain_file = temp_keystore['audit'] / "audit_chain.json"
    audit_chain = AuditChain(audit_chain_file)
    
    return KeyManager(
        keystore_dir=temp_keystore['keystore'],
        audit_chain=audit_chain
    )


@pytest.fixture
def generated_key_pair(key_manager, test_passphrase):
    """Generate test key pair"""
    private_key, public_key = key_manager.generate_key_pair(test_passphrase)
    return private_key, public_key


# ============================================================================
# Test PassphraseManager
# ============================================================================

class TestPassphraseManager:
    """Test passphrase management"""
    
    def test_get_passphrase_from_env(self, test_passphrase, monkeypatch):
        """Test getting passphrase from environment variable"""
        monkeypatch.setenv('KIOSK_KEY_PASSPHRASE', test_passphrase)
        
        passphrase = PassphraseManager.get_passphrase()
        
        assert passphrase == test_passphrase
    
    def test_get_passphrase_no_source(self, monkeypatch):
        """Test passphrase error when no source available"""
        # Remove env var
        monkeypatch.delenv('KIOSK_KEY_PASSPHRASE', raising=False)
        
        # Mock stdin to be non-tty
        with patch('sys.stdin.isatty', return_value=False):
            with pytest.raises(PassphraseError, match="No passphrase available"):
                PassphraseManager.get_passphrase()
    
    def test_get_passphrase_interactive(self, test_passphrase, monkeypatch):
        """Test getting passphrase from interactive prompt"""
        # Remove env var
        monkeypatch.delenv('KIOSK_KEY_PASSPHRASE', raising=False)
        
        # Mock interactive input
        with patch('sys.stdin.isatty', return_value=True):
            with patch('getpass.getpass', return_value=test_passphrase):
                passphrase = PassphraseManager.get_passphrase()
                assert passphrase == test_passphrase
    
    def test_get_passphrase_empty(self, monkeypatch):
        """Test error on empty passphrase"""
        monkeypatch.delenv('KIOSK_KEY_PASSPHRASE', raising=False)
        
        with patch('sys.stdin.isatty', return_value=True):
            with patch('getpass.getpass', return_value=""):
                with pytest.raises(PassphraseError, match="Empty passphrase"):
                    PassphraseManager.get_passphrase()
    
    def test_derive_key(self, test_passphrase):
        """Test key derivation from passphrase"""
        salt = os.urandom(32)
        
        key1 = PassphraseManager.derive_key(test_passphrase, salt)
        key2 = PassphraseManager.derive_key(test_passphrase, salt)
        
        # Same passphrase + salt = same key
        assert key1 == key2
        
        # Key is 44 bytes (base64-encoded 32 bytes)
        assert len(key1) == 44
    
    def test_derive_key_different_salt(self, test_passphrase):
        """Test that different salts produce different keys"""
        salt1 = os.urandom(32)
        salt2 = os.urandom(32)
        
        key1 = PassphraseManager.derive_key(test_passphrase, salt1)
        key2 = PassphraseManager.derive_key(test_passphrase, salt2)
        
        # Different salts = different keys
        assert key1 != key2


# ============================================================================
# Test KeyEncryption
# ============================================================================

class TestKeyEncryption:
    """Test key encryption/decryption"""
    
    def test_encrypt_private_key(self, test_passphrase):
        """Test encrypting private key"""
        # Generate test key
        private_key = ed25519.Ed25519PrivateKey.generate()
        private_bytes = private_key.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption()
        )
        
        encrypted_data = KeyEncryption.encrypt_private_key(private_bytes, test_passphrase)
        
        # Check structure
        assert 'version' in encrypted_data
        assert 'salt' in encrypted_data
        assert 'iterations' in encrypted_data
        assert 'encrypted_key' in encrypted_data
        assert encrypted_data['version'] == '1'
        assert encrypted_data['iterations'] == 600000
    
    def test_decrypt_private_key(self, test_passphrase):
        """Test decrypting private key"""
        # Generate and encrypt test key
        private_key = ed25519.Ed25519PrivateKey.generate()
        private_bytes = private_key.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption()
        )
        
        encrypted_data = KeyEncryption.encrypt_private_key(private_bytes, test_passphrase)
        decrypted_bytes = KeyEncryption.decrypt_private_key(encrypted_data, test_passphrase)
        
        # Verify decryption
        assert decrypted_bytes == private_bytes
    
    def test_decrypt_wrong_passphrase(self, test_passphrase):
        """Test decryption fails with wrong passphrase"""
        # Generate and encrypt test key
        private_key = ed25519.Ed25519PrivateKey.generate()
        private_bytes = private_key.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption()
        )
        
        encrypted_data = KeyEncryption.encrypt_private_key(private_bytes, test_passphrase)
        
        # Try to decrypt with wrong passphrase
        with pytest.raises(PassphraseError, match="Decryption failed"):
            KeyEncryption.decrypt_private_key(encrypted_data, "WrongPassphrase123")
    
    def test_encrypt_decrypt_roundtrip(self, test_passphrase):
        """Test encrypt-decrypt roundtrip preserves data"""
        # Test data
        test_data = b"This is sensitive key data that must be encrypted"
        
        encrypted_data = KeyEncryption.encrypt_private_key(test_data, test_passphrase)
        decrypted_data = KeyEncryption.decrypt_private_key(encrypted_data, test_passphrase)
        
        assert decrypted_data == test_data


# ============================================================================
# Test PermissionsValidator
# ============================================================================

class TestPermissionsValidator:
    """Test file permissions validation"""
    
    def test_validate_permissions_correct(self, temp_keystore):
        """Test validating correct permissions (600)"""
        test_file = temp_keystore['keystore'] / "test_key.enc"
        test_file.write_text("test data")
        
        # Set correct permissions
        os.chmod(test_file, 0o600)
        
        valid, error = PermissionsValidator.validate_permissions(test_file)
        
        assert valid is True
        assert error is None
    
    def test_validate_permissions_wrong(self, temp_keystore):
        """Test detecting wrong permissions"""
        test_file = temp_keystore['keystore'] / "test_key.enc"
        test_file.write_text("test data")
        
        # Set wrong permissions (644 - readable by others)
        os.chmod(test_file, 0o644)
        
        valid, error = PermissionsValidator.validate_permissions(test_file)
        
        assert valid is False
        assert "Invalid permissions" in error
    
    def test_validate_permissions_missing_file(self, temp_keystore):
        """Test error on missing file"""
        test_file = temp_keystore['keystore'] / "missing.enc"
        
        valid, error = PermissionsValidator.validate_permissions(test_file)
        
        assert valid is False
        assert "File not found" in error
    
    def test_fix_permissions(self, temp_keystore):
        """Test fixing file permissions"""
        test_file = temp_keystore['keystore'] / "test_key.enc"
        test_file.write_text("test data")
        
        # Set wrong permissions
        os.chmod(test_file, 0o644)
        
        # Fix permissions
        success = PermissionsValidator.fix_permissions(test_file)
        
        assert success is True
        
        # Verify permissions fixed
        file_stat = test_file.stat()
        permissions = stat.S_IMODE(file_stat.st_mode)
        assert permissions == REQUIRED_KEY_PERMISSIONS


# ============================================================================
# Test AuditChain
# ============================================================================

class TestAuditChain:
    """Test HMAC audit chain"""
    
    def test_create_chain(self, temp_keystore):
        """Test creating new audit chain"""
        chain_file = temp_keystore['audit'] / "test_chain.json"
        chain = AuditChain(chain_file)
        
        assert len(chain.chain) == 0
        assert chain.chain_key is not None
    
    def test_append_entry(self, temp_keystore):
        """Test appending entry to chain"""
        chain_file = temp_keystore['audit'] / "test_chain.json"
        chain = AuditChain(chain_file)
        
        entry = AuditLogEntry(
            timestamp=datetime.utcnow().isoformat(),
            operation=KeyOperation.GENERATE.value,
            key_id="test-key-001",
            user="test_user",
            success=True
        )
        
        chain.append(entry)
        
        assert len(chain.chain) == 1
        assert chain.chain[0].hmac is not None
        assert len(chain.chain[0].hmac) == 64  # SHA256 hex
    
    def test_verify_valid_chain(self, temp_keystore):
        """Test verifying valid audit chain"""
        chain_file = temp_keystore['audit'] / "test_chain.json"
        chain = AuditChain(chain_file)
        
        # Append multiple entries
        for i in range(5):
            entry = AuditLogEntry(
                timestamp=datetime.utcnow().isoformat(),
                operation=KeyOperation.LOAD.value,
                key_id=f"test-key-{i:03d}",
                user="test_user",
                success=True
            )
            chain.append(entry)
        
        # Verify chain
        valid, errors = chain.verify_chain()
        
        assert valid is True
        assert len(errors) == 0
    
    def test_verify_tampered_chain(self, temp_keystore):
        """Test detecting tampered audit chain"""
        chain_file = temp_keystore['audit'] / "test_chain.json"
        chain = AuditChain(chain_file)
        
        # Append entries
        for i in range(3):
            entry = AuditLogEntry(
                timestamp=datetime.utcnow().isoformat(),
                operation=KeyOperation.LOAD.value,
                key_id=f"test-key-{i:03d}",
                user="test_user",
                success=True
            )
            chain.append(entry)
        
        # Tamper with middle entry
        chain.chain[1].operation = "TAMPERED"
        
        # Verify chain (should fail)
        valid, errors = chain.verify_chain()
        
        assert valid is False
        assert len(errors) > 0
        assert "HMAC mismatch" in errors[0]
    
    def test_chain_persistence(self, temp_keystore):
        """Test audit chain persists to file"""
        chain_file = temp_keystore['audit'] / "test_chain.json"
        
        # Create chain and append entry
        chain1 = AuditChain(chain_file)
        entry = AuditLogEntry(
            timestamp=datetime.utcnow().isoformat(),
            operation=KeyOperation.GENERATE.value,
            key_id="test-key-001",
            user="test_user",
            success=True
        )
        chain1.append(entry)
        
        # Load chain from file
        chain2 = AuditChain(chain_file)
        
        assert len(chain2.chain) == 1
        assert chain2.chain[0].key_id == "test-key-001"
    
    def test_get_entries(self, temp_keystore):
        """Test getting recent entries"""
        chain_file = temp_keystore['audit'] / "test_chain.json"
        chain = AuditChain(chain_file)
        
        # Append 10 entries
        for i in range(10):
            entry = AuditLogEntry(
                timestamp=datetime.utcnow().isoformat(),
                operation=KeyOperation.LOAD.value,
                key_id=f"test-key-{i:03d}",
                user="test_user",
                success=True
            )
            chain.append(entry)
        
        # Get last 5 entries
        entries = chain.get_entries(limit=5)
        
        assert len(entries) == 5
        assert entries[-1].key_id == "test-key-009"


# ============================================================================
# Test KeyManager
# ============================================================================

class TestKeyManager:
    """Test key manager operations"""
    
    def test_generate_key_pair(self, key_manager, test_passphrase):
        """Test generating new key pair"""
        private_key, public_key = key_manager.generate_key_pair(test_passphrase)
        
        assert private_key is not None
        assert public_key is not None
        assert key_manager.metadata is not None
        assert key_manager.metadata.key_type == KeyType.ED25519.value
        assert key_manager.metadata.encrypted is True
        
        # Check files created
        assert key_manager.private_key_file.exists()
        assert key_manager.public_key_file.exists()
        assert key_manager.metadata_file.exists()
    
    def test_generate_key_pair_audit(self, key_manager, test_passphrase):
        """Test key generation creates audit log"""
        key_manager.generate_key_pair(test_passphrase)
        
        entries = key_manager.get_audit_entries()
        
        assert len(entries) == 1
        assert entries[0].operation == KeyOperation.GENERATE.value
        assert entries[0].success is True
    
    def test_load_private_key_valid_passphrase(self, key_manager, test_passphrase, generated_key_pair):
        """Test loading private key with valid passphrase"""
        # Clear loaded keys
        key_manager.private_key = None
        key_manager.public_key = None
        
        # Load key
        loaded_key = key_manager.load_private_key(test_passphrase)
        
        assert loaded_key is not None
        assert key_manager.private_key is not None
        assert key_manager.public_key is not None
    
    def test_load_private_key_wrong_passphrase(self, key_manager, test_passphrase, generated_key_pair):
        """Test loading private key fails with wrong passphrase"""
        # Clear loaded keys
        key_manager.private_key = None
        key_manager.public_key = None
        
        # Try to load with wrong passphrase
        with pytest.raises(PassphraseError, match="Decryption failed"):
            key_manager.load_private_key("WrongPassphrase123")
    
    def test_load_private_key_audit(self, key_manager, test_passphrase, generated_key_pair):
        """Test key loading creates audit log"""
        # Clear audit entries from generation
        key_manager.audit_chain.chain = []
        
        # Load key
        key_manager.private_key = None
        key_manager.load_private_key(test_passphrase)
        
        entries = key_manager.get_audit_entries()
        
        assert len(entries) == 1
        assert entries[0].operation == KeyOperation.LOAD.value
        assert entries[0].success is True
    
    def test_load_private_key_wrong_passphrase_audit(self, key_manager, test_passphrase, generated_key_pair):
        """Test failed key loading creates audit log"""
        # Clear audit entries
        key_manager.audit_chain.chain = []
        
        # Try to load with wrong passphrase
        key_manager.private_key = None
        try:
            key_manager.load_private_key("WrongPassphrase123")
        except PassphraseError:
            pass
        
        entries = key_manager.get_audit_entries()
        
        assert len(entries) == 1
        assert entries[0].operation == KeyOperation.LOAD.value
        assert entries[0].success is False
        assert "Wrong passphrase" in entries[0].error
    
    def test_rotate_keys(self, key_manager, test_passphrase):
        """Test key rotation"""
        # Generate initial key
        key_manager.generate_key_pair(test_passphrase, key_id="kiosk-initial")
        old_key_id = key_manager.metadata.key_id
        
        # Rotate keys
        new_passphrase = "NewSecurePassphrase456!@#"
        key_manager.rotate_keys(test_passphrase, new_passphrase)
        
        new_key_id = key_manager.metadata.key_id
        
        # Verify rotation
        assert new_key_id != old_key_id
        assert key_manager.metadata.rotation_count == 1
        assert key_manager.metadata.last_rotated is not None
        
        # Check backup created
        backups = list(key_manager.backup_dir.iterdir())
        assert len(backups) >= 1
    
    def test_rotate_keys_audit(self, key_manager, test_passphrase):
        """Test key rotation creates audit logs"""
        # Generate initial key
        key_manager.generate_key_pair(test_passphrase, key_id="kiosk-initial")
        
        # Clear audit
        key_manager.audit_chain.chain = []
        
        # Rotate keys
        new_passphrase = "NewSecurePassphrase456!@#"
        key_manager.rotate_keys(test_passphrase, new_passphrase)
        
        entries = key_manager.get_audit_entries()
        
        # Should have backup + generate + rotate entries
        assert len(entries) >= 3
        
        operations = [e.operation for e in entries]
        assert KeyOperation.BACKUP.value in operations
        assert KeyOperation.GENERATE.value in operations
        assert KeyOperation.ROTATE.value in operations
    
    def test_get_public_key_hex(self, key_manager, test_passphrase, generated_key_pair):
        """Test getting public key as hex"""
        hex_key = key_manager.get_public_key_hex()
        
        assert len(hex_key) == 64  # 32 bytes = 64 hex chars
        assert all(c in '0123456789abcdef' for c in hex_key)
    
    def test_sign_data(self, key_manager, test_passphrase, generated_key_pair):
        """Test signing data"""
        test_data = b"This is test data to be signed"
        
        signature = key_manager.sign_data(test_data)
        
        assert signature is not None
        assert len(signature) == 64  # Ed25519 signature is 64 bytes
        
        # Verify signature
        key_manager.public_key.verify(signature, test_data)
    
    def test_sign_data_audit(self, key_manager, test_passphrase, generated_key_pair):
        """Test signing data creates audit log"""
        # Clear audit
        key_manager.audit_chain.chain = []
        
        test_data = b"Test data"
        key_manager.sign_data(test_data)
        
        entries = key_manager.get_audit_entries()
        
        assert len(entries) == 1
        assert entries[0].operation == KeyOperation.SIGN.value
        assert entries[0].success is True
    
    def test_verify_audit_chain(self, key_manager, test_passphrase, generated_key_pair):
        """Test verifying audit chain"""
        # Perform some operations
        key_manager.load_private_key(test_passphrase)
        key_manager.sign_data(b"test")
        
        # Verify chain
        valid, errors = key_manager.verify_audit_chain()
        
        assert valid is True
        assert len(errors) == 0


# ============================================================================
# Test Helper Functions
# ============================================================================

class TestHelperFunctions:
    """Test helper functions"""
    
    def test_initialize_keystore_new(self, temp_keystore, test_passphrase):
        """Test initializing new keystore"""
        # Create temporary KeyManager
        audit_chain = AuditChain(temp_keystore['audit'] / "audit_chain.json")
        
        with patch('keys.KeyManager', return_value=KeyManager(temp_keystore['keystore'], audit_chain)):
            with patch('keys.KEYSTORE_DIR', temp_keystore['keystore']):
                with patch('keys.AUDIT_CHAIN_FILE', temp_keystore['audit'] / "audit_chain.json"):
                    km = initialize_keystore(test_passphrase)
                    
                    assert km is not None
    
    def test_verify_keystore_permissions_valid(self, temp_keystore, test_passphrase):
        """Test verifying valid keystore permissions"""
        # Create key manager and generate keys
        audit_chain = AuditChain(temp_keystore['audit'] / "audit_chain.json")
        km = KeyManager(temp_keystore['keystore'], audit_chain)
        km.generate_key_pair(test_passphrase)
        
        # Verify permissions
        with patch('keys.PRIVATE_KEY_FILE', km.private_key_file):
            with patch('keys.KEY_METADATA_FILE', km.metadata_file):
                valid, errors = verify_keystore_permissions()
                
                assert valid is True
                assert len(errors) == 0
    
    def test_verify_keystore_permissions_invalid(self, temp_keystore, test_passphrase):
        """Test detecting invalid keystore permissions"""
        # Create key manager and generate keys
        audit_chain = AuditChain(temp_keystore['audit'] / "audit_chain.json")
        km = KeyManager(temp_keystore['keystore'], audit_chain)
        km.generate_key_pair(test_passphrase)
        
        # Set wrong permissions
        os.chmod(km.private_key_file, 0o644)
        
        # Verify permissions
        with patch('keys.PRIVATE_KEY_FILE', km.private_key_file):
            with patch('keys.KEY_METADATA_FILE', km.metadata_file):
                valid, errors = verify_keystore_permissions()
                
                assert valid is False
                assert len(errors) > 0


# ============================================================================
# Test WinRM TLS Enforcement (Stage 11)
# ============================================================================

class TestWinRMTLSEnforcement:
    """Test WinRM TLS enforcement"""
    
    def test_winrm_refuses_plain_http(self):
        """Test that WinRM runner refuses plain HTTP connections"""
        from src.runners.winrm_runner import WinRMRunner, RunnerError
        
        host = {
            'hostname': 'test-host',
            'ip': '192.168.1.100',
            'port': 5985,
            'username': 'administrator',
            'os_type': 'windows'
        }
        
        # Should raise error for plain HTTP (use_ssl=False)
        with pytest.raises(RunnerError, match="Plain HTTP WinRM connections are REFUSED"):
            WinRMRunner(host, password='P@ssw0rd', use_ssl=False)
    
    def test_winrm_allows_plain_http_with_env_var(self, monkeypatch):
        """Test that plain HTTP can be enabled with environment variable"""
        from src.runners.winrm_runner import WinRMRunner
        
        # Set environment variable to allow plain HTTP
        monkeypatch.setenv('KIOSK_ALLOW_PLAIN_HTTP', 'true')
        
        host = {
            'hostname': 'test-host',
            'ip': '192.168.1.100',
            'port': 5985,
            'username': 'administrator',
            'os_type': 'windows'
        }
        
        # Should NOT raise error (but log warning)
        runner = WinRMRunner(host, password='P@ssw0rd', use_ssl=False)
        assert runner.use_ssl is False
    
    def test_winrm_requires_tls(self):
        """Test that WinRM runner accepts HTTPS connections"""
        from src.runners.winrm_runner import WinRMRunner
        
        host = {
            'hostname': 'test-host',
            'ip': '192.168.1.100',
            'port': 5986,
            'username': 'administrator',
            'os_type': 'windows'
        }
        
        # Should work with TLS
        runner = WinRMRunner(host, password='P@ssw0rd', use_ssl=True)
        assert runner.use_ssl is True


# ============================================================================
# Run Tests
# ============================================================================

if __name__ == '__main__':
    pytest.main([__file__, '-v', '--tb=short'])
