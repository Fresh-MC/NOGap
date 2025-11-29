# Key Management Guide (Stage 11)

**NOGap Kiosk - Security Hardening & Key Management**

---

## Table of Contents

1. [Overview](#overview)
2. [Security Architecture](#security-architecture)
3. [Passphrase Management](#passphrase-management)
4. [Key Generation](#key-generation)
5. [Key Loading and Unlock](#key-loading-and-unlock)
6. [Key Rotation](#key-rotation)
7. [File Permissions](#file-permissions)
8. [Audit Logging](#audit-logging)
9. [HSM Integration](#hsm-integration)
10. [Least Privilege Configuration](#least-privilege-configuration)
11. [TLS Enforcement](#tls-enforcement)
12. [Troubleshooting](#troubleshooting)
13. [Best Practices](#best-practices)
14. [Security Considerations](#security-considerations)

---

## Overview

Stage 11 introduces comprehensive security hardening and key management for the NOGap kiosk system. This includes encrypted key storage, passphrase-based unlock, automated key rotation, strict file permissions enforcement, HMAC-chained audit logging, and TLS enforcement for remote connections.

### Key Features

- **Encrypted Private Key Storage**: Private keys encrypted at rest using Fernet (AES-128-CBC + HMAC-SHA256)
- **Passphrase-Based Unlock**: PBKDF2 key derivation with 600,000 iterations (OWASP 2023 recommendation)
- **Automated Key Rotation**: Generate new keys, backup old keys, re-encrypt with new passphrase
- **File Permissions Enforcement**: Automated checks for chmod 600 and owner validation
- **HMAC Audit Chain**: Tamper-evident logging with cryptographic chaining
- **TLS Enforcement**: WinRM connections require HTTPS (plain HTTP refused)
- **HSM Integration Ready**: Notes for PKCS#11, AWS KMS, Azure Key Vault
- **Least Privilege**: Run as dedicated kiosk user with minimal permissions

### Security Guarantees

1. **Confidentiality**: Private keys encrypted at rest (Fernet symmetric encryption)
2. **Integrity**: HMAC audit chain detects log tampering (HMAC-SHA256)
3. **Authentication**: Passphrase required to unlock keys (PBKDF2 derivation)
4. **Non-Repudiation**: All key operations logged with user, timestamp, operation
5. **Transport Security**: TLS enforced for WinRM (certificate validation)
6. **Access Control**: File permissions enforced (chmod 600, owner checks)

---

## Security Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                       Key Management System                      │
├─────────────────────────────────────────────────────────────────┤
│                                                                   │
│  ┌──────────────────────────────────────────────────────────┐  │
│  │              Passphrase Input (Unlock)                    │  │
│  │  ┌────────────────────┐  ┌────────────────────────────┐ │  │
│  │  │ Environment Var    │  │ Interactive Prompt (stdin) │ │  │
│  │  │ KIOSK_KEY_PASSPHRASE│ │ getpass (hidden input)     │ │  │
│  │  └──────────┬─────────┘  └───────────┬────────────────┘ │  │
│  │             └─────────────────┬──────┘                   │  │
│  └───────────────────────────────┼──────────────────────────┘  │
│                                  │                              │
│                                  ▼                              │
│  ┌──────────────────────────────────────────────────────────┐  │
│  │           Key Derivation Function (KDF)                   │  │
│  │  PBKDF2-HMAC-SHA256 (600,000 iterations, 32-byte salt)   │  │
│  │  passphrase + salt → 32-byte encryption key (Fernet)     │  │
│  └───────────────────────────┬──────────────────────────────┘  │
│                               │                                 │
│                               ▼                                 │
│  ┌──────────────────────────────────────────────────────────┐  │
│  │          Encrypted Key Storage (data/keystore/)           │  │
│  │  ┌────────────────────────────────────────────────────┐  │  │
│  │  │ kiosk_private_key.enc (Fernet encrypted)           │  │  │
│  │  │  {                                                  │  │  │
│  │  │    "version": "1",                                  │  │  │
│  │  │    "salt": "<base64>",                              │  │  │
│  │  │    "iterations": 600000,                            │  │  │
│  │  │    "encrypted_key": "<base64-ciphertext>"          │  │  │
│  │  │  }                                                  │  │  │
│  │  │  Permissions: 0600 (owner read/write only)         │  │  │
│  │  └────────────────────────────────────────────────────┘  │  │
│  │  ┌────────────────────────────────────────────────────┐  │  │
│  │  │ kiosk_public_key.pem (Ed25519, plaintext)          │  │  │
│  │  └────────────────────────────────────────────────────┘  │  │
│  │  ┌────────────────────────────────────────────────────┐  │  │
│  │  │ key_metadata.yaml (key ID, fingerprint, rotation)  │  │  │
│  │  │  Permissions: 0600                                  │  │  │
│  │  └────────────────────────────────────────────────────┘  │  │
│  └──────────────────────────────────────────────────────────┘  │
│                                                                 │
│  ┌──────────────────────────────────────────────────────────┐  │
│  │        HMAC Audit Chain (data/logs/audit_chain.json)     │  │
│  │  Entry 1: HMAC(entry_1 + "")                             │  │
│  │  Entry 2: HMAC(entry_2 + HMAC_1)                         │  │
│  │  Entry 3: HMAC(entry_3 + HMAC_2)  ← Chained             │  │
│  │  ...                                                      │  │
│  │  Tamper Detection: Any modification breaks chain         │  │
│  └──────────────────────────────────────────────────────────┘  │
│                                                                 │
│  ┌──────────────────────────────────────────────────────────┐  │
│  │               TLS Enforcement (WinRM)                     │  │
│  │  ✓ HTTPS (port 5986) REQUIRED                            │  │
│  │  ✗ Plain HTTP (port 5985) REFUSED                        │  │
│  │  ✓ Certificate validation (system CA store)              │  │
│  │  ✓ Custom CA certificate support (ca_trust_path)         │  │
│  └──────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────┘
```

### Cryptographic Primitives

| Component | Algorithm | Key Size | Purpose |
|-----------|-----------|----------|---------|
| Private Key | Ed25519 | 256 bits | Signing evidence, authenticity |
| Key Encryption | Fernet (AES-128-CBC) | 128 bits | Encrypt private key at rest |
| HMAC Authentication | HMAC-SHA256 | 256 bits | Fernet integrity check |
| KDF | PBKDF2-HMAC-SHA256 | 600,000 iterations | Derive encryption key from passphrase |
| Audit Chain | HMAC-SHA256 | 256 bits | Tamper-evident audit logging |

---

## Passphrase Management

### Passphrase Sources (Priority Order)

1. **Environment Variable** (recommended for automation):
   ```bash
   export KIOSK_KEY_PASSPHRASE="YourSecurePassphrase"
   python src/keys.py load
   ```

2. **Interactive Prompt** (recommended for manual operations):
   ```bash
   python src/keys.py load
   # Enter kiosk key passphrase: [hidden input]
   ```

### Passphrase Requirements

- **Minimum Length**: 12 characters (20+ recommended)
- **Complexity**: Mix of uppercase, lowercase, digits, symbols
- **Uniqueness**: Do NOT reuse passwords from other systems
- **Storage**: Use secrets manager (HashiCorp Vault, AWS Secrets Manager, Azure Key Vault)
- **Rotation**: Change passphrase during key rotation (every 90 days recommended)

### Passphrase Storage (Production)

**DO NOT**:
- ❌ Store passphrase in code or configuration files
- ❌ Store passphrase in shell history (`.bash_history`)
- ❌ Store passphrase in logs or audit trails
- ❌ Share passphrase via email or chat

**DO**:
- ✅ Use secrets manager (Vault, AWS Secrets Manager, Azure Key Vault)
- ✅ Use environment variables (loaded from secrets manager at runtime)
- ✅ Use hardware tokens (YubiKey, HSM) for passphrase-free unlock
- ✅ Document passphrase recovery procedures for disaster recovery
- ✅ Rotate passphrase every 90 days (with key rotation)

### Example: Loading Passphrase from AWS Secrets Manager

```python
import boto3
import os
from keys import KeyManager

# Load passphrase from AWS Secrets Manager
client = boto3.client('secretsmanager', region_name='us-west-2')
response = client.get_secret_value(SecretId='kiosk/key-passphrase')
passphrase = response['SecretString']

# Set environment variable
os.environ['KIOSK_KEY_PASSPHRASE'] = passphrase

# Now key manager can load keys automatically
km = KeyManager()
km.load_private_key()  # Uses env var automatically
```

---

## Key Generation

### Generate New Key Pair

**First-time setup**:

```bash
# Interactive (prompts for passphrase)
python src/keys.py generate

# Automated (passphrase from environment)
export KIOSK_KEY_PASSPHRASE="YourSecurePassphrase"
python src/keys.py generate
```

**Output**:
```
✓ Generated new key pair: kiosk-20250129-123045
  Public key fingerprint: a3f2d9e8b1c4f6e7...
```

### Files Created

```
data/keystore/
├── kiosk_private_key.enc      # Encrypted private key (Fernet)
│   Permissions: 0600 (owner read/write only)
│   Owner: kiosk user
│
├── kiosk_public_key.pem       # Public key (Ed25519, PEM format)
│   Permissions: 0644 (world-readable)
│
└── key_metadata.yaml          # Key metadata
    Permissions: 0600
    Contents:
      key_id: kiosk-20250129-123045
      key_type: ed25519
      created_at: 2025-01-29T12:30:45.123456Z
      public_key_fingerprint: a3f2d9e8b1c4f6e7...
      encrypted: true
      kdf_algorithm: PBKDF2-HMAC-SHA256
      kdf_iterations: 600000
      rotation_count: 0
      last_rotated: null
```

### Programmatic Key Generation

```python
from keys import KeyManager

km = KeyManager()

# Generate with passphrase
passphrase = "YourSecurePassphrase"
private_key, public_key = km.generate_key_pair(passphrase, key_id="kiosk-prod-001")

print(f"Generated key: {km.metadata.key_id}")
print(f"Fingerprint: {km.metadata.public_key_fingerprint}")

# Get public key hex (for registry)
public_key_hex = km.get_public_key_hex()
print(f"Public key (hex): {public_key_hex}")
```

---

## Key Loading and Unlock

### Load Private Key

**Interactive unlock**:

```bash
python src/keys.py load
# Enter kiosk key passphrase: [hidden input]
```

**Automated unlock** (passphrase from environment):

```bash
export KIOSK_KEY_PASSPHRASE="YourSecurePassphrase"
python src/keys.py load
```

**Output**:
```
✓ Loaded key: kiosk-20250129-123045
```

### Programmatic Key Loading

```python
from keys import KeyManager

km = KeyManager()

# Load with explicit passphrase
private_key = km.load_private_key(passphrase="YourSecurePassphrase")

# Load with environment variable
import os
os.environ['KIOSK_KEY_PASSPHRASE'] = "YourSecurePassphrase"
private_key = km.load_private_key()  # Uses env var

# Sign data after loading
data = b"Evidence data to sign"
signature = km.sign_data(data)
print(f"Signature: {signature.hex()}")
```

### Key Loading Errors

| Error | Cause | Solution |
|-------|-------|----------|
| `PassphraseError: No passphrase available` | No env var and not running interactively | Set `KIOSK_KEY_PASSPHRASE` or run interactively |
| `PassphraseError: Decryption failed (wrong passphrase?)` | Incorrect passphrase | Verify passphrase, check caps lock |
| `PermissionsError: Invalid permissions: 0o644 (expected 0o600)` | Key file has wrong permissions | Run `chmod 600 data/keystore/*.enc` |
| `PermissionsError: File not owned by current user` | Key file owned by wrong user | Run `chown kiosk:kiosk data/keystore/*.enc` |
| `KeyLoadError: Key loading failed: [Errno 2] No such file` | Key file missing | Generate new key pair with `python src/keys.py generate` |

---

## Key Rotation

Key rotation generates a new key pair, backs up the old key, and re-encrypts with a new passphrase.

### When to Rotate Keys

- **Scheduled**: Every 90 days (recommended)
- **Compromised**: Immediately if passphrase or key suspected compromised
- **Personnel Change**: When operator with passphrase knowledge leaves
- **Incident Response**: After security incident or audit finding

### Rotate Keys

**Interactive rotation**:

```bash
python src/keys.py rotate
# Enter current passphrase: [hidden]
# Enter new passphrase: [hidden]
# Confirm new passphrase: [hidden]
```

**Automated rotation**:

```python
from keys import KeyManager

km = KeyManager()

old_passphrase = "CurrentPassphrase"
new_passphrase = "NewSecurePassphrase456"

km.rotate_keys(old_passphrase, new_passphrase)

print(f"✓ Key rotation complete: {km.metadata.key_id}")
print(f"  Rotation count: {km.metadata.rotation_count}")
print(f"  Last rotated: {km.metadata.last_rotated}")
```

### Key Rotation Workflow

1. **Load Old Key**: Verify current passphrase and load old private key
2. **Backup Old Key**: Copy old key files to `data/keystore/backups/<key_id>_<timestamp>/`
3. **Generate New Key**: Generate new Ed25519 key pair
4. **Encrypt with New Passphrase**: Encrypt new private key with new passphrase
5. **Update Metadata**: Increment rotation count, set `last_rotated` timestamp
6. **Log Audit**: Record backup, generate, and rotate operations in audit chain

### Backup Location

```
data/keystore/backups/
├── kiosk-20250129-123045_20250401_083015/
│   ├── kiosk_private_key.enc      # Old encrypted key
│   ├── kiosk_public_key.pem       # Old public key
│   └── key_metadata.yaml          # Old metadata
│
└── kiosk-20250401-083015_20250701_140230/
    ├── kiosk_private_key.enc
    ├── kiosk_public_key.pem
    └── key_metadata.yaml
```

**Backup Retention**: Retain backups for compliance period (typically 7 years for audit trails).

---

## File Permissions

### Required Permissions

| File | Permissions | Owner | Description |
|------|-------------|-------|-------------|
| `data/keystore/kiosk_private_key.enc` | `0600` | kiosk | Encrypted private key (sensitive) |
| `data/keystore/key_metadata.yaml` | `0600` | kiosk | Key metadata (contains key ID) |
| `data/keystore/` | `0700` | kiosk | Keystore directory |
| `data/keystore/backups/` | `0700` | kiosk | Backup directory |
| `data/logs/audit_chain.json` | `0600` | kiosk | Audit chain (tamper protection) |
| `data/kiosk_private_key.pem` | `0644` | kiosk | Public key (world-readable OK) |

### Validate Permissions

**Check permissions**:

```bash
# Check all key files
ls -la data/keystore/
# Should show: -rw------- (600) for *.enc and *.yaml

# Automated check
python -c "from keys import verify_keystore_permissions; print(verify_keystore_permissions())"
# Output: (True, [])  # Valid
```

**Fix permissions**:

```bash
# Fix ownership
sudo chown -R kiosk:kiosk data/keystore/ data/logs/

# Fix permissions
chmod 700 data/keystore/ data/keystore/backups/
chmod 600 data/keystore/kiosk_private_key.enc
chmod 600 data/keystore/key_metadata.yaml
chmod 600 data/logs/audit_chain.json
chmod 644 data/keystore/kiosk_public_key.pem  # Public key can be world-readable
```

### Automated Permissions Enforcement

The `KeyManager` automatically enforces permissions:

```python
from keys import KeyManager

km = KeyManager()

# Generate key (automatically sets 0600 permissions)
km.generate_key_pair(passphrase="SecurePass")

# Load key (validates permissions before loading)
try:
    km.load_private_key(passphrase="SecurePass")
except PermissionsError as e:
    print(f"Permission error: {e}")
    # Fix permissions automatically
    from keys import PermissionsValidator
    PermissionsValidator.fix_permissions(km.private_key_file)
```

---

## Audit Logging

### HMAC Audit Chain

All key operations are logged with HMAC chaining to detect tampering:

```
Entry 1: {timestamp, operation, key_id, user, success, hmac: HMAC(entry_1 + "")}
Entry 2: {timestamp, operation, key_id, user, success, hmac: HMAC(entry_2 + hmac_1)}
Entry 3: {timestamp, operation, key_id, user, success, hmac: HMAC(entry_3 + hmac_2)}
...
```

**Properties**:
- **Tamper Detection**: Any modification to an entry breaks the HMAC chain
- **Insertion Detection**: Cannot insert entries without recomputing all subsequent HMACs
- **Deletion Detection**: Missing entry breaks the chain
- **Append-Only**: New entries chained to previous entry

### Logged Operations

| Operation | Trigger | Logged Data |
|-----------|---------|-------------|
| `GENERATE` | Key generation | key_id, fingerprint |
| `LOAD` | Key loading | key_id, success/failure |
| `ROTATE` | Key rotation | old_key_id, new_key_id, backup_dir |
| `BACKUP` | Key backup | key_id, backup_dir |
| `DECRYPT` | Key decryption | key_id (not decrypted data) |
| `SIGN` | Data signing | key_id, data_hash (first 16 chars) |
| `EXPORT` | Key export | key_id, export_format |

### View Audit Log

```bash
# View recent 20 entries
python src/keys.py audit --limit 20

# Output:
# Recent audit entries (20):
#
# ✓ 2025-01-29T12:30:45.123456Z - generate by kiosk_admin
# ✓ 2025-01-29T12:31:10.789012Z - load by kiosk_admin
# ✗ 2025-01-29T12:31:15.234567Z - load by kiosk_admin
#   Error: Wrong passphrase
# ✓ 2025-01-29T12:31:20.890123Z - sign by kiosk_admin
# ...
```

### Verify Audit Chain Integrity

```bash
# Verify HMAC chain
python src/keys.py verify

# Output (valid):
# ✓ Audit chain valid (127 entries)

# Output (tampered):
# ✗ Audit chain invalid:
#   - Entry 45 HMAC mismatch (expected: a3f2d9e8..., got: b1c4f6e7...)
#   - Entry 46 HMAC mismatch (expected: c5d8e9f1..., got: d2e5f8a3...)
```

### Programmatic Audit Access

```python
from keys import KeyManager

km = KeyManager()

# Get recent entries
entries = km.get_audit_entries(limit=50)

for entry in entries:
    status = "✓" if entry.success else "✗"
    print(f"{status} {entry.timestamp} - {entry.operation} by {entry.user}")
    if entry.error:
        print(f"  Error: {entry.error}")

# Verify chain integrity
valid, errors = km.verify_audit_chain()
if not valid:
    print("⚠️  AUDIT CHAIN TAMPERED!")
    for error in errors:
        print(f"  - {error}")
```

### Audit Log Storage

```
data/logs/audit_chain.json
{
  "version": "1",
  "entries": [
    {
      "timestamp": "2025-01-29T12:30:45.123456Z",
      "operation": "generate",
      "key_id": "kiosk-20250129-123045",
      "user": "kiosk_admin",
      "success": true,
      "error": null,
      "metadata": {"fingerprint": "a3f2d9e8b1c4f6e7..."},
      "hmac": "f4e8d2a1c6b9e3f7d5a2c8e1b4f6a9d3c7e2f8b1a5d9c3e7f2a6b8d1c4e9f3a7"
    },
    ...
  ]
}
```

---

## HSM Integration

For production deployments requiring hardware security, integrate with Hardware Security Modules (HSMs) or cloud key management services.

### Supported HSM Options

1. **PKCS#11 HSMs** (YubiKey, Nitrokey, Luna HSM)
2. **AWS CloudHSM / AWS KMS**
3. **Azure Key Vault**
4. **Google Cloud KMS**
5. **HashiCorp Vault with Transit Secrets Engine**

### Option 1: PKCS#11 HSM (YubiKey, Luna HSM)

**Requirements**:
- `python-pkcs11` library
- HSM device (YubiKey 5, Luna SA, etc.)
- PKCS#11 module library (`.so` file from HSM vendor)

**Implementation** (extend `KeyManager`):

```python
import pkcs11
from pkcs11 import Mechanism, Attribute

class HSMKeyManager(KeyManager):
    """Key manager with PKCS#11 HSM support"""
    
    def __init__(self, pkcs11_module_path: str, pin: str, slot: int = 0):
        super().__init__()
        
        # Load PKCS#11 module
        self.lib = pkcs11.lib(pkcs11_module_path)
        self.token = self.lib.get_token(token_label='kiosk-hsm')
        
        # Open session with PIN
        self.session = self.token.open(user_pin=pin)
    
    def load_private_key_from_hsm(self, key_label: str):
        """Load private key from HSM"""
        # Find key by label
        private_key = self.session.get_key(
            key_type=pkcs11.KeyType.EC,
            label=key_label
        )
        
        self.private_key = private_key
        self.logger.info(f"Loaded key from HSM: {key_label}")
    
    def sign_data_with_hsm(self, data: bytes) -> bytes:
        """Sign data using HSM private key"""
        signature = self.private_key.sign(data, mechanism=Mechanism.ECDSA)
        
        # Log signing
        self._log_audit(KeyOperation.SIGN, success=True, key_id="hsm-key")
        
        return signature

# Usage
hsm_km = HSMKeyManager(
    pkcs11_module_path='/usr/lib/libykcs11.so',  # YubiKey
    pin='123456',  # HSM PIN
    slot=0
)

hsm_km.load_private_key_from_hsm(key_label='kiosk-prod-001')
signature = hsm_km.sign_data_with_hsm(b"Evidence data")
```

### Option 2: AWS KMS

**Requirements**:
- `boto3` library
- AWS credentials configured (`~/.aws/credentials` or IAM role)
- KMS key ARN

**Implementation**:

```python
import boto3
import base64

class AWSKMSKeyManager(KeyManager):
    """Key manager with AWS KMS support"""
    
    def __init__(self, kms_key_id: str, region: str = 'us-west-2'):
        super().__init__()
        
        self.kms = boto3.client('kms', region_name=region)
        self.kms_key_id = kms_key_id
    
    def load_private_key_from_kms(self):
        """Load private key from KMS (actually just store key ID)"""
        # KMS doesn't expose private key, stores it internally
        self.kms_key_id_loaded = self.kms_key_id
        self.logger.info(f"Loaded KMS key: {self.kms_key_id}")
    
    def sign_data_with_kms(self, data: bytes) -> bytes:
        """Sign data using KMS"""
        response = self.kms.sign(
            KeyId=self.kms_key_id,
            Message=data,
            MessageType='RAW',
            SigningAlgorithm='ECDSA_SHA_256'
        )
        
        signature = base64.b64decode(response['Signature'])
        
        # Log signing
        self._log_audit(KeyOperation.SIGN, success=True, key_id=self.kms_key_id)
        
        return signature

# Usage
aws_km = AWSKMSKeyManager(
    kms_key_id='arn:aws:kms:us-west-2:123456789012:key/abcd-1234-efgh-5678',
    region='us-west-2'
)

aws_km.load_private_key_from_kms()
signature = aws_km.sign_data_with_kms(b"Evidence data")
```

### Option 3: Azure Key Vault

**Requirements**:
- `azure-identity` and `azure-keyvault-keys` libraries
- Azure credentials configured (Managed Identity or Service Principal)
- Key Vault URL and key name

**Implementation**:

```python
from azure.identity import DefaultAzureCredential
from azure.keyvault.keys.crypto import CryptographyClient, SignatureAlgorithm

class AzureKeyVaultKeyManager(KeyManager):
    """Key manager with Azure Key Vault support"""
    
    def __init__(self, vault_url: str, key_name: str):
        super().__init__()
        
        credential = DefaultAzureCredential()
        key_client = KeysClient(vault_url, credential)
        
        # Get key
        key = key_client.get_key(key_name)
        self.crypto_client = CryptographyClient(key, credential)
        self.key_name = key_name
    
    def sign_data_with_akv(self, data: bytes) -> bytes:
        """Sign data using Azure Key Vault"""
        import hashlib
        digest = hashlib.sha256(data).digest()
        
        result = self.crypto_client.sign(SignatureAlgorithm.es256, digest)
        
        # Log signing
        self._log_audit(KeyOperation.SIGN, success=True, key_id=self.key_name)
        
        return result.signature

# Usage
akv_km = AzureKeyVaultKeyManager(
    vault_url='https://kiosk-vault.vault.azure.net/',
    key_name='kiosk-prod-001'
)

signature = akv_km.sign_data_with_akv(b"Evidence data")
```

### HSM Integration Checklist

- [ ] Obtain HSM device or provision cloud KMS key
- [ ] Install HSM drivers/libraries (PKCS#11 module, SDKs)
- [ ] Generate key in HSM (or import existing key securely)
- [ ] Configure HSM access credentials (PIN, IAM role, service principal)
- [ ] Extend `KeyManager` class with HSM-specific methods
- [ ] Update `run_kiosk.py` to use HSM key manager
- [ ] Test signing operations with HSM
- [ ] Verify audit logging captures HSM operations
- [ ] Document HSM configuration in deployment guide
- [ ] Configure backup/recovery procedures for HSM keys

---

## Least Privilege Configuration

### Dedicated Kiosk User

Run kiosk as dedicated user with minimal permissions:

```bash
# Create kiosk user (no login shell, no home directory)
sudo useradd -r -s /bin/false -M kiosk

# Set ownership
sudo chown -R kiosk:kiosk /opt/nogap/kiosk/

# Set directory permissions
sudo chmod 750 /opt/nogap/kiosk/
sudo chmod 700 /opt/nogap/kiosk/data/keystore/
sudo chmod 700 /opt/nogap/kiosk/data/logs/

# Set file permissions
sudo chmod 600 /opt/nogap/kiosk/data/keystore/*.enc
sudo chmod 600 /opt/nogap/kiosk/data/keystore/*.yaml
sudo chmod 644 /opt/nogap/kiosk/data/keystore/*.pem  # Public key
```

### SELinux/AppArmor Policy

**SELinux policy** (Red Hat, CentOS):

```bash
# Create SELinux policy for kiosk
sudo semanage fcontext -a -t kiosk_exec_t /opt/nogap/kiosk/run_kiosk.py
sudo semanage fcontext -a -t kiosk_data_t '/opt/nogap/kiosk/data(/.*)?'

# Apply policy
sudo restorecon -Rv /opt/nogap/kiosk/
```

**AppArmor profile** (Ubuntu, Debian):

```bash
# /etc/apparmor.d/opt.nogap.kiosk
/opt/nogap/kiosk/run_kiosk.py {
  # Allow read access to code
  /opt/nogap/kiosk/** r,
  
  # Allow read/write to data directory
  /opt/nogap/kiosk/data/** rw,
  
  # Allow read to system libraries
  /usr/lib/** r,
  /lib/** r,
  
  # Deny network access (except localhost for monitoring)
  deny network inet,
  deny network inet6,
  
  # Deny write to /tmp
  deny /tmp/** w,
}

# Load profile
sudo apparmor_parser -r /etc/apparmor.d/opt.nogap.kiosk
```

### Filesystem Permissions Summary

| Path | Owner | Group | Permissions | Purpose |
|------|-------|-------|-------------|---------|
| `/opt/nogap/kiosk/` | kiosk | kiosk | `750` (rwxr-x---) | Kiosk root directory |
| `/opt/nogap/kiosk/src/` | kiosk | kiosk | `750` | Source code |
| `/opt/nogap/kiosk/data/` | kiosk | kiosk | `700` (rwx------) | Data directory |
| `/opt/nogap/kiosk/data/keystore/` | kiosk | kiosk | `700` | Keystore directory |
| `/opt/nogap/kiosk/data/keystore/*.enc` | kiosk | kiosk | `600` (rw-------) | Encrypted keys |
| `/opt/nogap/kiosk/data/logs/` | kiosk | kiosk | `700` | Logs directory |
| `/opt/nogap/kiosk/data/logs/audit_chain.json` | kiosk | kiosk | `600` | Audit chain |

---

## TLS Enforcement

### WinRM TLS Enforcement

Stage 11 enforces TLS for all WinRM connections to Windows hosts.

**Changes**:
- ✅ **HTTPS (port 5986) REQUIRED** for production
- ❌ **Plain HTTP (port 5985) REFUSED** by default
- ✅ **Certificate validation** enabled by default
- ✅ **Custom CA certificate** support for self-signed certs

### WinRM Configuration

**Secure WinRM configuration** (HTTPS with certificate validation):

```python
from src.runners import WinRMRunner

host = {
    'hostname': 'win-server-01',
    'ip': '192.168.1.100',
    'port': 5986,  # HTTPS
    'username': 'administrator',
    'os_type': 'windows'
}

# Production: HTTPS with certificate validation
runner = WinRMRunner(
    host,
    password=os.environ['WIN_PASSWORD'],
    use_ssl=True,              # Enforce HTTPS
    cert_validation=True,      # Validate certificate (recommended)
    ca_trust_path=None         # Use system CA store
)

runner.connect()
```

**Self-signed certificate** (development only):

```python
# Development: HTTPS with self-signed certificate
runner = WinRMRunner(
    host,
    password=os.environ['WIN_PASSWORD'],
    use_ssl=True,
    cert_validation=False,  # Skip validation (dev only - logs warning)
)
```

**Custom CA certificate**:

```python
# Production with custom CA
runner = WinRMRunner(
    host,
    password=os.environ['WIN_PASSWORD'],
    use_ssl=True,
    cert_validation=True,
    ca_trust_path='/etc/ssl/certs/company-ca.pem'  # Custom CA
)
```

### Plain HTTP (Development Only)

Plain HTTP is **REFUSED** by default. To enable for testing:

```bash
# Set environment variable (development only)
export KIOSK_ALLOW_PLAIN_HTTP=true

# Now plain HTTP works (with warning)
python run_kiosk.py scan --target win-server-01
```

⚠️ **WARNING**: Plain HTTP transmits credentials and data in cleartext. **NEVER** use in production!

### Configure WinRM on Windows Hosts

**Enable HTTPS listener on Windows hosts**:

```powershell
# On Windows host (as Administrator)

# Create self-signed certificate (development)
$cert = New-SelfSignedCertificate -DnsName "$env:COMPUTERNAME" -CertStoreLocation Cert:\LocalMachine\My

# Enable WinRM HTTPS listener
winrm create winrm/config/Listener?Address=*+Transport=HTTPS "@{Hostname=`"$env:COMPUTERNAME`"; CertificateThumbprint=`"$($cert.Thumbprint)`"}"

# Allow WinRM HTTPS in firewall
netsh advfirewall firewall add rule name="WinRM HTTPS" dir=in action=allow protocol=TCP localport=5986

# Verify listener
winrm enumerate winrm/config/listener
```

**Production certificate** (use CA-signed certificate):

```powershell
# Import CA-signed certificate
Import-Certificate -FilePath "C:\certs\win-server-01.cer" -CertStoreLocation Cert:\LocalMachine\My

# Get certificate thumbprint
$cert = Get-ChildItem -Path Cert:\LocalMachine\My | Where-Object {$_.Subject -like "*win-server-01*"}

# Configure WinRM with CA-signed cert
winrm create winrm/config/Listener?Address=*+Transport=HTTPS "@{Hostname=`"win-server-01.example.com`"; CertificateThumbprint=`"$($cert.Thumbprint)`"}"
```

---

## Troubleshooting

### Issue: Passphrase Not Found

**Error**:
```
PassphraseError: No passphrase available. Set KIOSK_KEY_PASSPHRASE environment variable or run interactively.
```

**Causes**:
- No `KIOSK_KEY_PASSPHRASE` environment variable set
- Running in non-interactive mode (cron, systemd service) without env var

**Solutions**:
```bash
# Set environment variable
export KIOSK_KEY_PASSPHRASE="YourPassphrase"

# Or run interactively
python src/keys.py load
# (prompts for passphrase)

# For systemd service, use EnvironmentFile
# /etc/systemd/system/kiosk.service
[Service]
EnvironmentFile=/etc/kiosk/secrets.env
```

### Issue: Wrong Passphrase

**Error**:
```
PassphraseError: Decryption failed (wrong passphrase?): ...
```

**Causes**:
- Incorrect passphrase provided
- Passphrase changed but old key still encrypted with old passphrase

**Solutions**:
```bash
# Verify passphrase (check caps lock, typos)
# If passphrase forgotten, restore from backup or re-generate keys

# Check key metadata for clues
cat data/keystore/key_metadata.yaml

# View audit log for failed attempts
python src/keys.py audit --limit 50 | grep "load.*false"
```

### Issue: Permission Denied

**Error**:
```
PermissionsError: Invalid permissions: 0o644 (expected 0o600)
```

**Causes**:
- Key file has wrong permissions (readable by group/others)
- Key file owned by wrong user

**Solutions**:
```bash
# Fix permissions
chmod 600 data/keystore/kiosk_private_key.enc
chmod 600 data/keystore/key_metadata.yaml

# Fix ownership
sudo chown kiosk:kiosk data/keystore/*.enc data/keystore/*.yaml

# Automated fix
python -c "from keys import PermissionsValidator; PermissionsValidator.fix_permissions('data/keystore/kiosk_private_key.enc')"
```

### Issue: Audit Chain Tampered

**Error**:
```
✗ Audit chain invalid:
  - Entry 45 HMAC mismatch (expected: a3f2d9e8..., got: b1c4f6e7...)
```

**Causes**:
- Audit log file manually edited
- File corruption
- Attacker attempted to hide operations

**Solutions**:
```bash
# Investigate tampering
python src/keys.py verify
# Review entries around mismatch
python src/keys.py audit --limit 100

# If corruption, restore from backup
cp data/logs/audit_chain.json.backup data/logs/audit_chain.json

# If intentional tampering, investigate security incident
# Check file timestamps: stat data/logs/audit_chain.json
# Check file access logs: ausearch -f audit_chain.json (Linux audit)
```

### Issue: WinRM Plain HTTP Refused

**Error**:
```
RunnerError: Plain HTTP WinRM connections are REFUSED for security reasons. Use use_ssl=True to enable HTTPS (port 5986).
```

**Causes**:
- Attempting to use plain HTTP (`use_ssl=False`) in production

**Solutions**:
```bash
# Enable HTTPS on Windows host (see "TLS Enforcement" section)
# Or for testing only, set environment variable
export KIOSK_ALLOW_PLAIN_HTTP=true
```

### Issue: Certificate Validation Failed

**Error**:
```
WinRMTransportError: certificate verify failed: self signed certificate
```

**Causes**:
- Windows host using self-signed certificate
- Custom CA not in system trust store

**Solutions**:
```python
# Option 1: Use custom CA certificate
runner = WinRMRunner(host, password=pwd, use_ssl=True, cert_validation=True, ca_trust_path='/path/to/ca.pem')

# Option 2: Disable validation (development only)
runner = WinRMRunner(host, password=pwd, use_ssl=True, cert_validation=False)

# Option 3: Add CA to system trust store
sudo cp company-ca.pem /usr/local/share/ca-certificates/
sudo update-ca-certificates
```

---

## Best Practices

### Passphrase Management

1. ✅ Use secrets manager (Vault, AWS Secrets Manager, Azure Key Vault)
2. ✅ Rotate passphrases every 90 days (with key rotation)
3. ✅ Use strong passphrases (20+ characters, mixed complexity)
4. ✅ Store passphrase recovery procedures securely
5. ❌ Never store passphrase in code, config files, or logs

### Key Rotation

1. ✅ Rotate keys every 90 days (scheduled)
2. ✅ Rotate immediately if compromise suspected
3. ✅ Backup old keys before rotation
4. ✅ Verify new key works before deleting old key
5. ✅ Update key registry with new public key

### File Permissions

1. ✅ Run kiosk as dedicated user (not root)
2. ✅ Enforce chmod 600 on private keys
3. ✅ Enforce chmod 700 on keystore directory
4. ✅ Validate permissions before loading keys
5. ✅ Use SELinux/AppArmor for additional isolation

### Audit Logging

1. ✅ Verify audit chain integrity daily (automated check)
2. ✅ Monitor for failed key load attempts (wrong passphrase)
3. ✅ Review audit logs weekly for anomalies
4. ✅ Retain audit logs for compliance period (7 years)
5. ✅ Alert on audit chain tampering (incident response)

### TLS Enforcement

1. ✅ Always use HTTPS for WinRM (port 5986)
2. ✅ Enable certificate validation in production
3. ✅ Use CA-signed certificates (not self-signed)
4. ❌ Never use plain HTTP in production
5. ✅ Configure certificate pinning for additional security

### HSM Integration

1. ✅ Use HSM for production deployments
2. ✅ Test HSM failover and recovery procedures
3. ✅ Document HSM backup/restore procedures
4. ✅ Monitor HSM health and availability
5. ✅ Plan for HSM replacement/upgrade lifecycle

---

## Security Considerations

### Threat Model

| Threat | Mitigation | Residual Risk |
|--------|------------|---------------|
| **Passphrase Guessing** | PBKDF2 600K iterations, strong passphrase policy | Weak passphrases still vulnerable |
| **Key File Theft** | Encrypted at rest (Fernet), chmod 600 | Attacker with passphrase can decrypt |
| **Audit Log Tampering** | HMAC chain, chmod 600 | Root user can modify files |
| **Man-in-the-Middle** | TLS enforcement, certificate validation | Self-signed certs vulnerable |
| **Insider Threat** | Least privilege, audit logging | Root user has full access |
| **Memory Dump** | Keys cleared after use (best effort) | Memory forensics may recover keys |
| **Physical Access** | Encrypted storage, HSM integration | Attacker with physical access to HSM |

### Threats Mitigated

✅ **Confidentiality**: Private keys encrypted at rest (Fernet AES-128-CBC)  
✅ **Integrity**: HMAC audit chain detects log tampering  
✅ **Authentication**: Passphrase required to decrypt keys  
✅ **Non-Repudiation**: All operations logged with user, timestamp  
✅ **Transport Security**: TLS enforced for WinRM (HTTPS only)  
✅ **Access Control**: File permissions enforced (chmod 600)  

### Threats NOT Fully Mitigated

⚠️ **Root Compromise**: Root user can bypass all protections (read encrypted keys, modify audit logs, kill processes)  
⚠️ **Memory Forensics**: Private keys in memory during operations (use HSM to avoid this)  
⚠️ **Weak Passphrases**: PBKDF2 delays brute-force but doesn't prevent it (enforce strong passphrases)  
⚠️ **Physical Access**: Attacker with physical access can extract encrypted keys (use full-disk encryption, HSM)  
⚠️ **Side-Channel Attacks**: Timing attacks, power analysis (use HSM for resistance)  

### Compliance

- **NIST SP 800-53**: Key management (SC-12, SC-13), audit logging (AU-2, AU-3, AU-6), access control (AC-3, AC-6)
- **ISO 27001**: A.9.4.1 (Information access restriction), A.10.1.1 (Cryptographic controls), A.12.4.1 (Event logging)
- **PCI DSS**: Requirement 3 (Protect stored cardholder data), Requirement 8 (Assign unique ID), Requirement 10 (Log and monitor access)
- **HIPAA**: 164.312(a)(2)(i) (Unique user identification), 164.312(a)(2)(iv) (Encryption and decryption), 164.312(b) (Audit controls)

---

## Summary

Stage 11 provides comprehensive security hardening for the NOGap kiosk system:

1. **Encrypted Key Storage**: Private keys encrypted at rest with Fernet (AES-128-CBC + HMAC-SHA256)
2. **Passphrase-Based Unlock**: PBKDF2 key derivation (600K iterations) with environment variable or interactive prompt
3. **Automated Key Rotation**: Generate new keys, backup old keys, re-encrypt with new passphrase
4. **File Permissions Enforcement**: Automated chmod 600 validation and owner checks
5. **HMAC Audit Chain**: Tamper-evident logging with cryptographic chaining (HMAC-SHA256)
6. **TLS Enforcement**: WinRM requires HTTPS (plain HTTP refused), certificate validation
7. **HSM Integration**: Notes for PKCS#11, AWS KMS, Azure Key Vault integration
8. **Least Privilege**: Run as dedicated kiosk user with minimal permissions

### Security Checklist

- [ ] Generate kiosk key pair with strong passphrase
- [ ] Store passphrase in secrets manager (not in code)
- [ ] Validate file permissions (chmod 600 for private keys)
- [ ] Run kiosk as dedicated user (not root)
- [ ] Enable TLS for WinRM (HTTPS with certificate validation)
- [ ] Verify audit chain integrity daily
- [ ] Schedule key rotation every 90 days
- [ ] Configure HSM for production (optional but recommended)
- [ ] Document key recovery procedures
- [ ] Test disaster recovery (restore from backup)

### Next Steps

1. **Stage 12 (Optional)**: Web dashboard for monitoring kiosk operations, viewing audit logs, managing keys
2. **Production Deployment**: Deploy kiosk with HSM integration, configure monitoring and alerting
3. **Compliance Audit**: Engage third-party auditor to verify security controls
4. **Penetration Testing**: Conduct security assessment to identify vulnerabilities
5. **Incident Response Plan**: Document procedures for key compromise, audit tampering, system breach

---

**End of Key Management Guide (Stage 11)**
