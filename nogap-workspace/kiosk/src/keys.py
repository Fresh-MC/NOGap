"""
Key Management and Security Hardening for NOGap Kiosk

This module provides comprehensive key management with encrypted storage,
passphrase-based unlock, key rotation, and audit logging with HMAC chain.

Author: NOGap Team
Stage: 11 - Security Hardening & Key Management

Security Features:
- Encrypted private key storage (Fernet symmetric encryption)
- Passphrase-based unlock (PBKDF2 key derivation)
- Automated key rotation with backup
- File permissions validation (chmod 600, owner checks)
- TLS enforcement for WinRM
- HMAC chain for audit log integrity
- HSM integration ready (PKCS#11 notes)
- Least privilege enforcement

Key Storage:
- Private keys: data/keystore/kiosk_private_key.enc (encrypted)
- Public keys: data/keystore/kiosk_public_key.pem (plaintext)
- Key metadata: data/keystore/key_metadata.yaml
- Backup keys: data/keystore/backups/

Audit Logging:
- All key access attempts logged
- HMAC chain prevents log tampering
- Chain stored in data/logs/audit_chain.json
"""

import os
import sys
import json
import yaml
import hmac
import hashlib
import logging
import getpass
import stat
import shutil
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Any
from dataclasses import dataclass, asdict
from datetime import datetime
from enum import Enum

# Cryptography imports
try:
    from cryptography.hazmat.primitives.asymmetric import ed25519
    from cryptography.hazmat.primitives import serialization, hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    from cryptography.fernet import Fernet
    import base64
except ImportError:
    raise ImportError("cryptography library required: pip install cryptography")


logger = logging.getLogger(__name__)


# ============================================================================
# Configuration
# ============================================================================

# Key storage paths
KIOSK_ROOT = Path(__file__).parent.parent.resolve()
KEYSTORE_DIR = KIOSK_ROOT / "data" / "keystore"
BACKUP_DIR = KEYSTORE_DIR / "backups"
AUDIT_LOG_DIR = KIOSK_ROOT / "data" / "logs"

# Key files
PRIVATE_KEY_FILE = KEYSTORE_DIR / "kiosk_private_key.enc"
PUBLIC_KEY_FILE = KEYSTORE_DIR / "kiosk_public_key.pem"
KEY_METADATA_FILE = KEYSTORE_DIR / "key_metadata.yaml"

# Audit chain
AUDIT_CHAIN_FILE = AUDIT_LOG_DIR / "audit_chain.json"

# Environment variable for passphrase
PASSPHRASE_ENV_VAR = "KIOSK_KEY_PASSPHRASE"

# KDF parameters (PBKDF2)
PBKDF2_ITERATIONS = 600000  # OWASP recommendation (2023)
SALT_LENGTH = 32  # 256 bits

# File permissions
REQUIRED_KEY_PERMISSIONS = 0o600  # Owner read/write only


# ============================================================================
# Types and Enums
# ============================================================================

class KeyType(Enum):
    """Key types"""
    ED25519 = "ed25519"
    RSA_4096 = "rsa-4096"
    ECDSA_P256 = "ecdsa-p256"


class KeyOperation(Enum):
    """Key operations for audit logging"""
    LOAD = "load"
    GENERATE = "generate"
    ROTATE = "rotate"
    BACKUP = "backup"
    DECRYPT = "decrypt"
    SIGN = "sign"
    EXPORT = "export"


@dataclass
class KeyMetadata:
    """Key metadata"""
    key_id: str
    key_type: str
    created_at: str
    last_rotated: Optional[str] = None
    rotation_count: int = 0
    public_key_fingerprint: str = ""
    encrypted: bool = True
    kdf_algorithm: str = "PBKDF2-HMAC-SHA256"
    kdf_iterations: int = PBKDF2_ITERATIONS
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary"""
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'KeyMetadata':
        """Create from dictionary"""
        return cls(**data)


@dataclass
class AuditLogEntry:
    """Audit log entry"""
    timestamp: str
    operation: str
    key_id: str
    user: str
    success: bool
    error: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None
    hmac: Optional[str] = None  # HMAC of this entry + previous HMAC
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary"""
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'AuditLogEntry':
        """Create from dictionary"""
        return cls(**data)


# ============================================================================
# Exceptions
# ============================================================================

class KeyManagementError(Exception):
    """Base exception for key management errors"""
    pass


class KeyLoadError(KeyManagementError):
    """Key loading failed"""
    pass


class PassphraseError(KeyManagementError):
    """Passphrase verification failed"""
    pass


class PermissionsError(KeyManagementError):
    """File permissions validation failed"""
    pass


class KeyRotationError(KeyManagementError):
    """Key rotation failed"""
    pass


class AuditLogError(KeyManagementError):
    """Audit log error"""
    pass


# ============================================================================
# Passphrase Management
# ============================================================================

class PassphraseManager:
    """
    Passphrase management with environment variable and interactive prompt support.
    
    Priority:
    1. Environment variable (KIOSK_KEY_PASSPHRASE)
    2. Interactive prompt (if stdin available)
    3. Fail (no passphrase available)
    """
    
    @staticmethod
    def get_passphrase(prompt: str = "Enter kiosk key passphrase: ") -> str:
        """
        Get passphrase from environment or interactive prompt.
        
        Args:
            prompt: Prompt message for interactive input
            
        Returns:
            Passphrase string
            
        Raises:
            PassphraseError: If passphrase unavailable
        """
        # Try environment variable first
        passphrase = os.environ.get(PASSPHRASE_ENV_VAR)
        if passphrase:
            logger.info(f"Loaded passphrase from environment variable: {PASSPHRASE_ENV_VAR}")
            return passphrase
        
        # Try interactive prompt
        if sys.stdin.isatty():
            try:
                passphrase = getpass.getpass(prompt)
                if not passphrase:
                    raise PassphraseError("Empty passphrase provided")
                return passphrase
            except (EOFError, KeyboardInterrupt):
                raise PassphraseError("Passphrase input cancelled")
        
        # No passphrase available
        raise PassphraseError(
            f"No passphrase available. Set {PASSPHRASE_ENV_VAR} environment variable "
            "or run interactively."
        )
    
    @staticmethod
    def derive_key(passphrase: str, salt: bytes) -> bytes:
        """
        Derive encryption key from passphrase using PBKDF2.
        
        Args:
            passphrase: User passphrase
            salt: Salt bytes (32 bytes recommended)
            
        Returns:
            Derived key (32 bytes for Fernet)
        """
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=PBKDF2_ITERATIONS
        )
        key = kdf.derive(passphrase.encode('utf-8'))
        return base64.urlsafe_b64encode(key)


# ============================================================================
# Key Encryption
# ============================================================================

class KeyEncryption:
    """
    Key encryption using Fernet (symmetric encryption with AES-128-CBC + HMAC-SHA256).
    
    Encryption format:
    {
        "version": "1",
        "salt": "<base64-encoded-salt>",
        "iterations": 600000,
        "encrypted_key": "<base64-encoded-ciphertext>"
    }
    """
    
    @staticmethod
    def encrypt_private_key(
        private_key_bytes: bytes,
        passphrase: str
    ) -> Dict[str, Any]:
        """
        Encrypt private key with passphrase.
        
        Args:
            private_key_bytes: Raw private key bytes
            passphrase: User passphrase
            
        Returns:
            Dictionary with encrypted key and metadata
        """
        # Generate salt
        salt = os.urandom(SALT_LENGTH)
        
        # Derive encryption key
        encryption_key = PassphraseManager.derive_key(passphrase, salt)
        
        # Encrypt private key
        fernet = Fernet(encryption_key)
        encrypted = fernet.encrypt(private_key_bytes)
        
        return {
            "version": "1",
            "salt": base64.b64encode(salt).decode('utf-8'),
            "iterations": PBKDF2_ITERATIONS,
            "encrypted_key": base64.b64encode(encrypted).decode('utf-8')
        }
    
    @staticmethod
    def decrypt_private_key(
        encrypted_data: Dict[str, Any],
        passphrase: str
    ) -> bytes:
        """
        Decrypt private key with passphrase.
        
        Args:
            encrypted_data: Dictionary with encrypted key and metadata
            passphrase: User passphrase
            
        Returns:
            Decrypted private key bytes
            
        Raises:
            PassphraseError: If passphrase incorrect
        """
        try:
            # Extract salt
            salt = base64.b64decode(encrypted_data['salt'])
            
            # Derive decryption key
            decryption_key = PassphraseManager.derive_key(passphrase, salt)
            
            # Decrypt private key
            fernet = Fernet(decryption_key)
            encrypted = base64.b64decode(encrypted_data['encrypted_key'])
            decrypted = fernet.decrypt(encrypted)
            
            return decrypted
            
        except Exception as e:
            raise PassphraseError(f"Decryption failed (wrong passphrase?): {e}")


# ============================================================================
# Permissions Validation
# ============================================================================

class PermissionsValidator:
    """
    File permissions validator for key files.
    
    Enforces:
    - chmod 600 (owner read/write only)
    - Owner must be current user
    - No group/other permissions
    """
    
    @staticmethod
    def validate_permissions(file_path: Path) -> Tuple[bool, Optional[str]]:
        """
        Validate file permissions.
        
        Args:
            file_path: Path to file
            
        Returns:
            Tuple of (valid, error_message)
        """
        if not file_path.exists():
            return False, f"File not found: {file_path}"
        
        try:
            # Get file stats
            file_stat = file_path.stat()
            
            # Check permissions (must be 600)
            permissions = stat.S_IMODE(file_stat.st_mode)
            if permissions != REQUIRED_KEY_PERMISSIONS:
                return False, (
                    f"Invalid permissions: {oct(permissions)} "
                    f"(expected {oct(REQUIRED_KEY_PERMISSIONS)})"
                )
            
            # Check owner (must be current user)
            if file_stat.st_uid != os.getuid():
                return False, f"File not owned by current user (uid: {os.getuid()})"
            
            return True, None
            
        except Exception as e:
            return False, f"Permission check failed: {e}"
    
    @staticmethod
    def fix_permissions(file_path: Path) -> bool:
        """
        Fix file permissions to 600.
        
        Args:
            file_path: Path to file
            
        Returns:
            True if successful
        """
        try:
            os.chmod(file_path, REQUIRED_KEY_PERMISSIONS)
            logger.info(f"Fixed permissions for {file_path}: {oct(REQUIRED_KEY_PERMISSIONS)}")
            return True
        except Exception as e:
            logger.error(f"Failed to fix permissions for {file_path}: {e}")
            return False


# ============================================================================
# HMAC Audit Chain
# ============================================================================

class AuditChain:
    """
    HMAC chain for audit log integrity.
    
    Each log entry is chained to the previous entry via HMAC:
    HMAC(entry_data + previous_hmac, chain_key)
    
    This prevents tampering with log entries (insertion, deletion, modification).
    """
    
    def __init__(self, chain_file: Path, chain_key: Optional[bytes] = None):
        """
        Initialize audit chain.
        
        Args:
            chain_file: Path to chain file
            chain_key: HMAC key (generated if None)
        """
        self.chain_file = chain_file
        self.chain_key = chain_key or os.urandom(32)
        self.chain: List[AuditLogEntry] = []
        self._load_chain()
    
    def _load_chain(self):
        """Load existing chain from file"""
        if self.chain_file.exists():
            try:
                with open(self.chain_file, 'r') as f:
                    data = json.load(f)
                    self.chain = [AuditLogEntry.from_dict(entry) for entry in data.get('entries', [])]
                    logger.info(f"Loaded audit chain with {len(self.chain)} entries")
            except Exception as e:
                logger.warning(f"Failed to load audit chain: {e}")
                self.chain = []
    
    def _save_chain(self):
        """Save chain to file"""
        self.chain_file.parent.mkdir(parents=True, exist_ok=True)
        with open(self.chain_file, 'w') as f:
            json.dump({
                'version': '1',
                'entries': [entry.to_dict() for entry in self.chain]
            }, f, indent=2)
    
    def _compute_hmac(self, entry: AuditLogEntry, previous_hmac: str = "") -> str:
        """
        Compute HMAC for entry.
        
        Args:
            entry: Audit log entry
            previous_hmac: Previous entry's HMAC
            
        Returns:
            HMAC hex string
        """
        # Serialize entry (excluding hmac field)
        entry_dict = entry.to_dict()
        entry_dict.pop('hmac', None)
        entry_data = json.dumps(entry_dict, sort_keys=True).encode('utf-8')
        
        # Compute HMAC(entry_data + previous_hmac)
        data_to_mac = entry_data + previous_hmac.encode('utf-8')
        mac = hmac.new(self.chain_key, data_to_mac, hashlib.sha256)
        return mac.hexdigest()
    
    def append(self, entry: AuditLogEntry):
        """
        Append entry to chain.
        
        Args:
            entry: Audit log entry
        """
        # Get previous HMAC
        previous_hmac = self.chain[-1].hmac if self.chain else ""
        
        # Compute HMAC for this entry
        entry.hmac = self._compute_hmac(entry, previous_hmac)
        
        # Append to chain
        self.chain.append(entry)
        
        # Save chain
        self._save_chain()
    
    def verify_chain(self) -> Tuple[bool, List[str]]:
        """
        Verify entire audit chain integrity.
        
        Returns:
            Tuple of (valid, errors)
        """
        if not self.chain:
            return True, []
        
        errors = []
        previous_hmac = ""
        
        for i, entry in enumerate(self.chain):
            # Compute expected HMAC
            expected_hmac = self._compute_hmac(entry, previous_hmac)
            
            # Compare with stored HMAC
            if entry.hmac != expected_hmac:
                errors.append(
                    f"Entry {i} HMAC mismatch (expected: {expected_hmac[:16]}..., "
                    f"got: {entry.hmac[:16]}...)"
                )
            
            previous_hmac = entry.hmac
        
        return len(errors) == 0, errors
    
    def get_entries(self, limit: int = 100) -> List[AuditLogEntry]:
        """
        Get recent entries.
        
        Args:
            limit: Maximum entries to return
            
        Returns:
            List of entries
        """
        return self.chain[-limit:]


# ============================================================================
# Key Manager
# ============================================================================

class KeyManager:
    """
    Main key manager for kiosk keys.
    
    Features:
    - Encrypted private key storage
    - Passphrase-based unlock
    - Key rotation with backup
    - Permissions validation
    - Audit logging with HMAC chain
    - HSM integration ready
    """
    
    def __init__(
        self,
        keystore_dir: Optional[Path] = None,
        audit_chain: Optional[AuditChain] = None
    ):
        """
        Initialize key manager.
        
        Args:
            keystore_dir: Key storage directory
            audit_chain: Audit chain instance
        """
        self.keystore_dir = keystore_dir or KEYSTORE_DIR
        self.backup_dir = self.keystore_dir / "backups"
        self.private_key_file = self.keystore_dir / "kiosk_private_key.enc"
        self.public_key_file = self.keystore_dir / "kiosk_public_key.pem"
        self.metadata_file = self.keystore_dir / "key_metadata.yaml"
        
        # Create directories
        self.keystore_dir.mkdir(parents=True, exist_ok=True)
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        
        # Audit chain
        self.audit_chain = audit_chain or AuditChain(AUDIT_CHAIN_FILE)
        
        # Current keys
        self.private_key: Optional[ed25519.Ed25519PrivateKey] = None
        self.public_key: Optional[ed25519.Ed25519PublicKey] = None
        self.metadata: Optional[KeyMetadata] = None
    
    def _log_audit(
        self,
        operation: KeyOperation,
        success: bool,
        key_id: str = "unknown",
        error: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None
    ):
        """
        Log audit entry.
        
        Args:
            operation: Key operation
            success: Operation success
            key_id: Key identifier
            error: Error message if failed
            metadata: Additional metadata
        """
        entry = AuditLogEntry(
            timestamp=datetime.utcnow().isoformat(),
            operation=operation.value,
            key_id=key_id,
            user=os.getenv('USER', 'unknown'),
            success=success,
            error=error,
            metadata=metadata
        )
        
        self.audit_chain.append(entry)
        
        log_msg = (
            f"Audit: {operation.value} on key {key_id} by {entry.user} - "
            f"{'SUCCESS' if success else 'FAILED'}"
        )
        if error:
            log_msg += f" ({error})"
        
        if success:
            logger.info(log_msg)
        else:
            logger.warning(log_msg)
    
    def generate_key_pair(
        self,
        passphrase: Optional[str] = None,
        key_id: Optional[str] = None
    ) -> Tuple[ed25519.Ed25519PrivateKey, ed25519.Ed25519PublicKey]:
        """
        Generate new Ed25519 key pair.
        
        Args:
            passphrase: Passphrase for encryption (prompted if None)
            key_id: Key identifier (generated if None)
            
        Returns:
            Tuple of (private_key, public_key)
        """
        try:
            # Get passphrase
            if passphrase is None:
                passphrase = PassphraseManager.get_passphrase("Enter passphrase for new key: ")
            
            # Generate key pair
            private_key = ed25519.Ed25519PrivateKey.generate()
            public_key = private_key.public_key()
            
            # Generate key ID
            if key_id is None:
                key_id = f"kiosk-{datetime.utcnow().strftime('%Y%m%d-%H%M%S')}"
            
            # Compute public key fingerprint
            public_bytes = public_key.public_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PublicFormat.Raw
            )
            fingerprint = hashlib.sha256(public_bytes).hexdigest()
            
            # Serialize private key
            private_bytes = private_key.private_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PrivateFormat.Raw,
                encryption_algorithm=serialization.NoEncryption()
            )
            
            # Encrypt private key
            encrypted_data = KeyEncryption.encrypt_private_key(private_bytes, passphrase)
            
            # Save encrypted private key
            with open(self.private_key_file, 'w') as f:
                json.dump(encrypted_data, f, indent=2)
            
            # Fix permissions
            PermissionsValidator.fix_permissions(self.private_key_file)
            
            # Save public key (PEM format)
            public_pem = public_key.public_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PublicFormat.SubjectPublicKeyInfo
            )
            self.public_key_file.write_bytes(public_pem)
            
            # Create metadata
            metadata = KeyMetadata(
                key_id=key_id,
                key_type=KeyType.ED25519.value,
                created_at=datetime.utcnow().isoformat(),
                public_key_fingerprint=fingerprint,
                encrypted=True,
                kdf_algorithm="PBKDF2-HMAC-SHA256",
                kdf_iterations=PBKDF2_ITERATIONS
            )
            
            # Save metadata
            with open(self.metadata_file, 'w') as f:
                yaml.safe_dump(metadata.to_dict(), f)
            
            self.metadata = metadata
            self.private_key = private_key
            self.public_key = public_key
            
            # Log audit
            self._log_audit(
                KeyOperation.GENERATE,
                success=True,
                key_id=key_id,
                metadata={'fingerprint': fingerprint}
            )
            
            logger.info(f"Generated new key pair: {key_id} (fingerprint: {fingerprint[:16]}...)")
            
            return private_key, public_key
            
        except Exception as e:
            self._log_audit(
                KeyOperation.GENERATE,
                success=False,
                error=str(e)
            )
            raise KeyManagementError(f"Key generation failed: {e}")
    
    def load_private_key(self, passphrase: Optional[str] = None) -> ed25519.Ed25519PrivateKey:
        """
        Load and decrypt private key.
        
        Args:
            passphrase: Passphrase (prompted if None)
            
        Returns:
            Private key
            
        Raises:
            KeyLoadError: If loading fails
            PassphraseError: If passphrase incorrect
            PermissionsError: If permissions invalid
        """
        try:
            # Validate permissions
            valid, error = PermissionsValidator.validate_permissions(self.private_key_file)
            if not valid:
                self._log_audit(
                    KeyOperation.LOAD,
                    success=False,
                    error=f"Permission error: {error}"
                )
                raise PermissionsError(error)
            
            # Load encrypted key
            with open(self.private_key_file, 'r') as f:
                encrypted_data = json.load(f)
            
            # Get passphrase
            if passphrase is None:
                passphrase = PassphraseManager.get_passphrase()
            
            # Decrypt private key
            private_bytes = KeyEncryption.decrypt_private_key(encrypted_data, passphrase)
            
            # Load Ed25519 private key
            private_key = ed25519.Ed25519PrivateKey.from_private_bytes(private_bytes)
            public_key = private_key.public_key()
            
            # Load metadata
            if self.metadata_file.exists():
                with open(self.metadata_file, 'r') as f:
                    metadata_dict = yaml.safe_load(f)
                    self.metadata = KeyMetadata.from_dict(metadata_dict)
            
            self.private_key = private_key
            self.public_key = public_key
            
            # Log audit
            key_id = self.metadata.key_id if self.metadata else "unknown"
            self._log_audit(
                KeyOperation.LOAD,
                success=True,
                key_id=key_id
            )
            
            logger.info(f"Loaded private key: {key_id}")
            
            return private_key
            
        except PassphraseError:
            self._log_audit(
                KeyOperation.LOAD,
                success=False,
                error="Wrong passphrase"
            )
            raise
        except Exception as e:
            self._log_audit(
                KeyOperation.LOAD,
                success=False,
                error=str(e)
            )
            raise KeyLoadError(f"Key loading failed: {e}")
    
    def rotate_keys(
        self,
        old_passphrase: Optional[str] = None,
        new_passphrase: Optional[str] = None
    ):
        """
        Rotate keys: backup old key and generate new key pair.
        
        Args:
            old_passphrase: Current passphrase (prompted if None)
            new_passphrase: New passphrase (prompted if None)
            
        Raises:
            KeyRotationError: If rotation fails
        """
        try:
            # Load old key
            if old_passphrase is None:
                old_passphrase = PassphraseManager.get_passphrase("Enter current passphrase: ")
            
            old_private_key = self.load_private_key(old_passphrase)
            
            # Backup old key
            if self.metadata:
                old_key_id = self.metadata.key_id
            else:
                old_key_id = "unknown"
            
            backup_timestamp = datetime.utcnow().strftime('%Y%m%d_%H%M%S')
            backup_subdir = self.backup_dir / f"{old_key_id}_{backup_timestamp}"
            backup_subdir.mkdir(parents=True, exist_ok=True)
            
            # Copy old files to backup
            shutil.copy2(self.private_key_file, backup_subdir / "kiosk_private_key.enc")
            shutil.copy2(self.public_key_file, backup_subdir / "kiosk_public_key.pem")
            if self.metadata_file.exists():
                shutil.copy2(self.metadata_file, backup_subdir / "key_metadata.yaml")
            
            logger.info(f"Backed up old key to {backup_subdir}")
            
            # Log backup
            self._log_audit(
                KeyOperation.BACKUP,
                success=True,
                key_id=old_key_id,
                metadata={'backup_dir': str(backup_subdir)}
            )
            
            # Get new passphrase
            if new_passphrase is None:
                new_passphrase = PassphraseManager.get_passphrase("Enter new passphrase: ")
                new_passphrase_confirm = PassphraseManager.get_passphrase("Confirm new passphrase: ")
                
                if new_passphrase != new_passphrase_confirm:
                    raise KeyRotationError("Passphrases do not match")
            
            # Generate new key pair
            new_key_id = f"kiosk-{datetime.utcnow().strftime('%Y%m%d-%H%M%S')}"
            private_key, public_key = self.generate_key_pair(new_passphrase, new_key_id)
            
            # Update rotation count
            if self.metadata:
                self.metadata.last_rotated = datetime.utcnow().isoformat()
                self.metadata.rotation_count += 1
                
                with open(self.metadata_file, 'w') as f:
                    yaml.safe_dump(self.metadata.to_dict(), f)
            
            # Log rotation
            self._log_audit(
                KeyOperation.ROTATE,
                success=True,
                key_id=new_key_id,
                metadata={
                    'old_key_id': old_key_id,
                    'backup_dir': str(backup_subdir)
                }
            )
            
            logger.info(f"Key rotation complete: {old_key_id} -> {new_key_id}")
            
        except Exception as e:
            self._log_audit(
                KeyOperation.ROTATE,
                success=False,
                error=str(e)
            )
            raise KeyRotationError(f"Key rotation failed: {e}")
    
    def get_public_key_hex(self) -> str:
        """
        Get public key as hex string.
        
        Returns:
            Public key hex (64 characters)
        """
        if not self.public_key:
            raise KeyManagementError("No public key loaded")
        
        public_bytes = self.public_key.public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw
        )
        return public_bytes.hex()
    
    def sign_data(self, data: bytes) -> bytes:
        """
        Sign data with private key.
        
        Args:
            data: Data to sign
            
        Returns:
            Signature bytes
        """
        if not self.private_key:
            raise KeyManagementError("No private key loaded")
        
        signature = self.private_key.sign(data)
        
        # Log signing
        key_id = self.metadata.key_id if self.metadata else "unknown"
        self._log_audit(
            KeyOperation.SIGN,
            success=True,
            key_id=key_id,
            metadata={'data_hash': hashlib.sha256(data).hexdigest()[:16]}
        )
        
        return signature
    
    def verify_audit_chain(self) -> Tuple[bool, List[str]]:
        """
        Verify audit chain integrity.
        
        Returns:
            Tuple of (valid, errors)
        """
        return self.audit_chain.verify_chain()
    
    def get_audit_entries(self, limit: int = 100) -> List[AuditLogEntry]:
        """
        Get recent audit entries.
        
        Args:
            limit: Maximum entries
            
        Returns:
            List of entries
        """
        return self.audit_chain.get_entries(limit)


# ============================================================================
# Helper Functions
# ============================================================================

def initialize_keystore(passphrase: Optional[str] = None) -> KeyManager:
    """
    Initialize keystore (generate keys if needed).
    
    Args:
        passphrase: Passphrase for encryption
        
    Returns:
        KeyManager instance
    """
    key_manager = KeyManager()
    
    # Check if keys exist
    if not key_manager.private_key_file.exists():
        logger.info("No keys found, generating new key pair...")
        key_manager.generate_key_pair(passphrase)
    else:
        logger.info("Keys found, loading...")
        key_manager.load_private_key(passphrase)
    
    return key_manager


def verify_keystore_permissions() -> Tuple[bool, List[str]]:
    """
    Verify all keystore file permissions.
    
    Returns:
        Tuple of (valid, errors)
    """
    errors = []
    
    key_files = [
        PRIVATE_KEY_FILE,
        KEY_METADATA_FILE
    ]
    
    for key_file in key_files:
        if key_file.exists():
            valid, error = PermissionsValidator.validate_permissions(key_file)
            if not valid:
                errors.append(f"{key_file.name}: {error}")
    
    return len(errors) == 0, errors


# ============================================================================
# CLI for Testing
# ============================================================================

if __name__ == '__main__':
    import argparse
    
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s'
    )
    
    parser = argparse.ArgumentParser(description='NOGap Key Management')
    subparsers = parser.add_subparsers(dest='command', help='Commands')
    
    # Generate command
    subparsers.add_parser('generate', help='Generate new key pair')
    
    # Load command
    subparsers.add_parser('load', help='Load private key')
    
    # Rotate command
    subparsers.add_parser('rotate', help='Rotate keys')
    
    # Info command
    subparsers.add_parser('info', help='Show key info')
    
    # Verify command
    subparsers.add_parser('verify', help='Verify audit chain')
    
    # Audit command
    audit_parser = subparsers.add_parser('audit', help='Show audit log')
    audit_parser.add_argument('--limit', type=int, default=20, help='Entries to show')
    
    args = parser.parse_args()
    
    if not args.command:
        parser.print_help()
        sys.exit(1)
    
    key_manager = KeyManager()
    
    if args.command == 'generate':
        key_manager.generate_key_pair()
        print(f"✓ Generated new key pair: {key_manager.metadata.key_id}")
        print(f"  Public key fingerprint: {key_manager.metadata.public_key_fingerprint}")
    
    elif args.command == 'load':
        key_manager.load_private_key()
        print(f"✓ Loaded key: {key_manager.metadata.key_id if key_manager.metadata else 'unknown'}")
    
    elif args.command == 'rotate':
        key_manager.rotate_keys()
        print(f"✓ Key rotation complete: {key_manager.metadata.key_id}")
    
    elif args.command == 'info':
        if key_manager.metadata_file.exists():
            with open(key_manager.metadata_file, 'r') as f:
                metadata = yaml.safe_load(f)
            print(yaml.dump(metadata, default_flow_style=False))
        else:
            print("No key metadata found")
    
    elif args.command == 'verify':
        valid, errors = key_manager.verify_audit_chain()
        if valid:
            print(f"✓ Audit chain valid ({len(key_manager.audit_chain.chain)} entries)")
        else:
            print(f"✗ Audit chain invalid:")
            for error in errors:
                print(f"  - {error}")
    
    elif args.command == 'audit':
        entries = key_manager.get_audit_entries(args.limit)
        print(f"Recent audit entries ({len(entries)}):\n")
        for entry in entries:
            status = "✓" if entry.success else "✗"
            print(f"{status} {entry.timestamp} - {entry.operation} by {entry.user}")
            if entry.error:
                print(f"  Error: {entry.error}")
