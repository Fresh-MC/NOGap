# USB Import - Operator Guide

## Overview

The USB import feature provides an **atomic, cryptographically-verified** import flow for policy packs delivered via USB media in air-gapped environments. This guide describes the import process, operator checks, and failure modes.

## Security Architecture

### Verification Flow

The import process implements defense-in-depth with multiple verification layers:

```
USB Drive
    ↓
1. Mount Path Validation
    ↓
2. Manifest Detection (manifest.yaml + manifest.yaml.sig)
    ↓
3. Atomic Copy to Temporary Directory
    ↓
4. SHA-256 Hash Verification (content integrity)
    ↓
5. Ed25519 Signature Verification (authenticity)
    ↓
6. Atomic Move to Final Location
    ↓
7. Registry Database Update
    ↓
Policy Pack Ready for Deployment
```

### Atomic Transactions

The import process is **atomic**: either it completes successfully or rolls back completely. No partial imports are possible.

- **On Success**: Policy pack is verified, stored, and registered
- **On Failure**: All temporary files are cleaned up, no database changes

### Cryptographic Verification

1. **SHA-256 Hash Verification**
   - Ensures policy pack contents match the manifest
   - Detects corruption or tampering
   - Computed over all files except manifest files

2. **Ed25519 Signature Verification**
   - Ensures manifest is signed by a trusted authority
   - Uses detached signatures (manifest.yaml.sig)
   - Public keys stored in `config/trusted_keys.json`

## Usage

### Basic Import

```bash
python run_kiosk.py --import-usb <USB_MOUNT_PATH>
```

**Examples:**

Windows:
```powershell
python run_kiosk.py --import-usb D:\
python run_kiosk.py --import-usb E:\policy_pack\
```

Linux/macOS:
```bash
python run_kiosk.py --import-usb /media/usb0
python run_kiosk.py --import-usb /mnt/usbA
```

### Verbose Mode

For detailed verification logs:

```bash
python run_kiosk.py --import-usb /media/usb0 --verbose
```

Verbose mode shows:
- Step-by-step import progress
- Hash computation details
- Signature verification process
- File copy operations
- Database updates

## USB Preparation Requirements

### Required Files at USB Root

The USB drive must contain these files at the root level:

```
USB_ROOT/
├── manifest.yaml         # Policy pack manifest
├── manifest.yaml.sig     # Ed25519 detached signature
├── policies/             # Policy files directory
│   ├── baseline.yaml
│   ├── hardening.yaml
│   └── ...
├── scripts/              # Optional scripts
│   ├── apply.sh
│   └── ...
└── configs/              # Optional configuration templates
    └── ...
```

### Manifest Requirements

The `manifest.yaml` file must contain:

```yaml
# Required fields
id: policy-pack-id          # Unique identifier (lowercase, alphanumeric, hyphens)
version: "1.0.0"            # Semantic version
root_hash: "abc123..."      # SHA-256 hash (64 hex chars)
signer_key_id: "key-2024"   # Key ID from trusted_keys.json

# Optional but recommended
metadata:
  name: "Policy Pack Name"
  description: "Policy pack description"
  author: "Security Team"
  target_platforms: ["windows", "linux"]
```

### Signature Requirements

The `manifest.yaml.sig` file must:
- Contain Ed25519 detached signature (64 bytes)
- Be generated using a private key corresponding to a trusted public key
- Sign the exact bytes of `manifest.yaml`

**Creating a Signature:**

```python
import nacl.signing

# Load signing key
signing_key = nacl.signing.SigningKey(seed=<private_key_bytes>)

# Sign manifest
with open('manifest.yaml', 'rb') as f:
    manifest_bytes = f.read()

signed = signing_key.sign(manifest_bytes)

# Write signature
with open('manifest.yaml.sig', 'wb') as f:
    f.write(signed.signature)
```

## Import Process Details

### Step-by-Step Flow

#### 1. Mount Path Validation

**What it checks:**
- USB path exists
- USB path is a directory
- USB path is readable

**Failure Modes:**
- `USBMountError`: Path doesn't exist
- `USBMountError`: Path is not a directory
- `USBMountError`: No read permissions

**Operator Actions on Failure:**
- Verify USB drive is properly inserted and mounted
- Check path spelling and case sensitivity
- Ensure filesystem is mounted with read permissions
- Try remounting the USB drive

#### 2. Manifest Detection

**What it checks:**
- `manifest.yaml` exists at USB root
- `manifest.yaml.sig` exists at USB root

**Failure Modes:**
- `USBManifestNotFoundError`: manifest.yaml missing
- `USBManifestNotFoundError`: manifest.yaml.sig missing

**Operator Actions on Failure:**
- Verify USB contains a properly prepared policy pack
- Check file names are exactly `manifest.yaml` and `manifest.yaml.sig`
- Ensure files are at USB root, not in a subdirectory
- Request a properly prepared USB from authority

#### 3. Manifest Loading and Validation

**What it checks:**
- manifest.yaml is valid YAML
- Required fields present: id, version, root_hash, signer_key_id
- Field types are correct (strings, proper lengths)
- root_hash is 64 hex characters
- version follows semantic versioning

**Failure Modes:**
- `ManifestValidationError`: Invalid YAML syntax
- `ManifestValidationError`: Missing required field
- `ManifestValidationError`: Invalid field type or format

**Operator Actions on Failure:**
- Verify manifest.yaml is properly formatted
- Check all required fields are present
- Validate root_hash is 64 lowercase hex characters
- Request a corrected manifest from authority

#### 4. Duplicate Check

**What it checks:**
- Policy pack (id + version) not already imported

**Failure Modes:**
- `USBAlreadyImportedError`: Same id and version already in registry

**Operator Actions on Failure:**
- This is **not an error** - pack is already in system
- If update needed, increment version number in manifest
- Use `--status` command to see imported packs
- Query registry database to verify existing pack

#### 5. Temporary Copy

**What it does:**
- Creates temporary directory with unique name
- Copies all USB contents to temp directory
- Preserves file attributes and timestamps

**Failure Modes:**
- `USBImportError`: Insufficient disk space
- `USBImportError`: Permission errors
- `USBImportError`: I/O errors during copy

**Operator Actions on Failure:**
- Check available disk space in temp directory
- Verify file system permissions
- Check for disk errors
- Retry import after addressing issue

#### 6. SHA-256 Hash Verification

**What it checks:**
- Computes SHA-256 hash of all policy pack files
- Excludes manifest.yaml and manifest.yaml.sig from hash
- Compares computed hash with manifest.root_hash

**Failure Modes:**
- `USBHashMismatchError`: Computed hash ≠ manifest.root_hash

**CRITICAL SECURITY WARNING:**

**Hash mismatch indicates:**
- Policy pack contents have been **modified**
- Files may be **corrupted**
- Pack may be **tampered with**

**Operator Actions on Failure:**
1. **DO NOT PROCEED** with deployment
2. **DO NOT** bypass this check
3. Contact security team immediately
4. Report the incident
5. Quarantine the USB drive
6. Request a new policy pack from authority
7. If tampering suspected, initiate security investigation

**Example Output:**
```
✗ HASH VERIFICATION FAILED: Hash mismatch! 
   Computed: a1b2c3d4...
   Expected: x9y8z7w6...
   Policy pack may be corrupted or tampered with.

SECURITY WARNING:
  - Policy pack contents do NOT match manifest
  - Pack may be corrupted or tampered with
  - DO NOT deploy this policy pack
  - Contact security team immediately
```

#### 7. Ed25519 Signature Verification

**What it checks:**
- Signer key ID exists in trusted_keys.json
- Signature file contains valid Ed25519 signature (64 bytes)
- Signature verifies against manifest.yaml using public key

**Failure Modes:**
- `USBSignatureVerificationError`: Signer key not trusted
- `USBSignatureVerificationError`: Invalid signature format
- `USBSignatureVerificationError`: Signature verification failed

**CRITICAL SECURITY WARNING:**

**Signature verification failure indicates:**
- Manifest is **NOT from a trusted source**
- Manifest may be **forged**
- Pack may be from **unauthorized source**

**Operator Actions on Failure:**

1. **DO NOT PROCEED** with deployment
2. **DO NOT** bypass this check
3. Verify signer_key_id in manifest matches a trusted key:
   ```bash
   # Check trusted keys
   cat config/trusted_keys.json
   ```
4. If key should be trusted but isn't:
   - Add public key to trusted_keys.json
   - Document approval/authorization
   - Retry import
5. If key is unknown or unauthorized:
   - Contact security team
   - Report unauthorized policy pack
   - Quarantine USB drive
   - Initiate security investigation

**Example Output:**
```
✗ SIGNATURE VERIFICATION ERROR: 
   Signer key 'unknown-key-2024' is not in trusted keys.
   Trusted keys: ['auth-primary-2024', 'backup-key-2024']

SECURITY WARNING:
  - Manifest signature is INVALID
  - Policy pack is NOT from a trusted source
  - DO NOT deploy this policy pack
  - Verify signer key is in trusted_keys.json
```

#### 8. Atomic Move to Final Location

**What it does:**
- Moves verified pack from temp to `data/policy_packs/<id>/<version>/`
- Uses atomic rename when possible (same filesystem)
- Falls back to copy+delete if cross-filesystem
- Creates parent directories as needed

**Failure Modes:**
- `USBImportError`: Destination already exists (should be caught earlier)
- `USBImportError`: Insufficient disk space
- `USBImportError`: Permission errors
- `USBImportError`: I/O errors

**Operator Actions on Failure:**
- Check available disk space in data directory
- Verify permissions on data/policy_packs directory
- Check filesystem for errors
- Retry import after addressing issue

#### 9. Registry Database Update

**What it does:**
- Inserts record into registry database (data/registry.db)
- Records: id, version, path, trusted=1, imported_at (ISO 8601)
- Uses SQLite transaction for atomicity

**Failure Modes:**
- `USBRegistryError`: Database locked
- `USBRegistryError`: Database corruption
- `USBAlreadyImportedError`: Duplicate key (should be caught earlier)

**Operator Actions on Failure:**
- Check if another kiosk process is running
- Verify database file permissions
- Check database integrity:
  ```bash
  sqlite3 data/registry.db "PRAGMA integrity_check;"
  ```
- If corrupted, restore from backup or recreate
- Retry import after addressing issue

## Success Output

Successful import produces:

```
==============================================================
USB IMPORT: /media/usb0
==============================================================
[INFO] Step 1: Validating USB mount path
[INFO] Step 2: Finding manifest files
[INFO] Step 3: Loading manifest
[INFO] Policy pack: baseline-hardening v1.0.0
[INFO] Step 4: Copying to temporary directory
[INFO] Step 5: Verifying SHA-256 hash
[INFO] Expected root_hash: a3f5b8c2d1e6...
[INFO] Computed root_hash: a3f5b8c2d1e6...
[INFO] Hash verification PASSED
[INFO] Step 6: Verifying Ed25519 signature
[INFO] Signer key ID: auth-primary-2024
[INFO] Using trusted public key for verification
[INFO] Signature verification PASSED
[INFO] Step 7: Moving to final location
[INFO] Atomically moved to: data/policy_packs/baseline-hardening/1.0.0
[INFO] Step 8: Updating registry database
[INFO] Registry updated: baseline-hardening v1.0.0
==============================================================
✓ IMPORT SUCCESSFUL
==============================================================
  Pack ID:  baseline-hardening
  Version:  1.0.0
  Location: data/policy_packs/baseline-hardening/1.0.0
==============================================================

✓ SUCCESS: Successfully imported baseline-hardening v1.0.0
  Pack ID:  baseline-hardening
  Version:  1.0.0
  Location: data/policy_packs/baseline-hardening/1.0.0
```

**Exit Code**: 0

## Failure Output Examples

### USB Mount Error

```
✗ USB MOUNT ERROR: USB mount path does not exist: /media/usb999

Troubleshooting:
  - Verify USB drive is properly inserted
  - Check USB mount path is correct
  - Ensure you have read permissions
```

**Exit Code**: 1

### Manifest Not Found

```
✗ MANIFEST NOT FOUND: manifest.yaml not found at /media/usb0. 
   Ensure policy pack is properly prepared on USB.

Troubleshooting:
  - Ensure manifest.yaml exists at USB root
  - Ensure manifest.yaml.sig exists at USB root
  - Verify policy pack is properly prepared
```

**Exit Code**: 1

### Hash Mismatch (Security Critical)

```
✗ HASH VERIFICATION FAILED: Hash mismatch! 
   Computed: b4c5d6e7f8a9b0c1...
   Expected: a3f5b8c2d1e6f4a9...
   Policy pack may be corrupted or tampered with.

SECURITY WARNING:
  - Policy pack contents do NOT match manifest
  - Pack may be corrupted or tampered with
  - DO NOT deploy this policy pack
  - Contact security team immediately
```

**Exit Code**: 1

### Signature Verification Failed (Security Critical)

```
✗ SIGNATURE VERIFICATION ERROR: Signature verification failed: 
   Invalid signature

SECURITY WARNING:
  - Manifest signature is INVALID
  - Policy pack is NOT from a trusted source
  - DO NOT deploy this policy pack
  - Verify signer key is in trusted_keys.json
```

**Exit Code**: 1

### Already Imported

```
✗ ALREADY IMPORTED ERROR: Policy pack baseline-hardening v1.0.0 
   is already imported

Note: This policy pack version is already in the system.
```

**Exit Code**: 1

## Exit Codes

| Code | Meaning | Description |
|------|---------|-------------|
| 0 | Success | Import completed successfully |
| 1 | Failure | Import failed (see error message) |

## Querying Imported Packs

### View Registry

Query the SQLite database to see all imported packs:

```bash
# List all imported packs
sqlite3 data/registry.db "SELECT id, version, imported_at FROM registry ORDER BY imported_at DESC;"

# Check specific pack
sqlite3 data/registry.db "SELECT * FROM registry WHERE id='baseline-hardening';"

# Count imported packs
sqlite3 data/registry.db "SELECT COUNT(*) FROM registry;"
```

### Using Python

```python
from src.usb_import import USBImporter

importer = USBImporter(
    data_dir="data/policy_packs",
    trusted_keys_path="config/trusted_keys.json",
    db_path="data/registry.db"
)

# Get all imported packs
packs = importer.get_imported_packs()

for pack in packs:
    print(f"{pack['id']} v{pack['version']} - {pack['imported_at']}")
```

## Troubleshooting

### Common Issues

#### Issue: "Permission denied" errors

**Symptoms:**
- Cannot read USB drive
- Cannot write to data directory
- Cannot create temp directory

**Solutions:**
```bash
# Check USB permissions
ls -la /media/usb0

# Check data directory permissions
ls -la data/

# Fix data directory permissions (Unix-like)
chmod 700 data/
chmod 755 data/policy_packs/

# Run with appropriate privileges (Windows)
# Right-click Python, "Run as Administrator"
```

#### Issue: Database locked

**Symptoms:**
- `USBRegistryError`: Database locked
- Multiple kiosk processes running

**Solutions:**
```bash
# Check for running kiosk processes
ps aux | grep run_kiosk.py

# Kill hung processes
kill <PID>

# Check database locks (if using NFS/network filesystem)
lsof data/registry.db

# Retry import
```

#### Issue: Insufficient disk space

**Symptoms:**
- Import fails during copy
- "No space left on device" errors

**Solutions:**
```bash
# Check available space
df -h

# Clean up old temp directories
rm -rf /tmp/nogap_usb_import_*

# Free space by removing old policy packs (if appropriate)
# Check old packs first
sqlite3 data/registry.db "SELECT id, version, imported_at FROM registry ORDER BY imported_at ASC;"

# Remove old pack (after confirming not in use)
rm -rf data/policy_packs/<id>/<old_version>
sqlite3 data/registry.db "DELETE FROM registry WHERE id='<id>' AND version='<old_version>';"
```

#### Issue: Manifest validation errors

**Symptoms:**
- `ManifestValidationError`: Missing field
- `ManifestValidationError`: Invalid type

**Solutions:**
1. Validate manifest format:
   ```bash
   # Check YAML syntax
   python -c "import yaml; yaml.safe_load(open('manifest.yaml'))"
   
   # Validate against schema
   # (requires jsonschema library)
   ```

2. Check required fields:
   - id: string, lowercase, alphanumeric with hyphens
   - version: string, semantic version format
   - root_hash: string, exactly 64 hex characters
   - signer_key_id: string, matches trusted key

3. Request corrected manifest from authority

## Security Best Practices

### Trust Boundary

The USB import process establishes a **trust boundary**:

- **Untrusted Zone**: USB drive contents
- **Verification Zone**: Temporary directory (hash & signature checks)
- **Trusted Zone**: data/policy_packs/ (verified packs only)

### Key Management

1. **Protect trusted_keys.json**
   - Set permissions to 600 (owner read/write only)
   - Backup in secure location
   - Document key lifecycle (creation, rotation, revocation)

2. **Key Rotation**
   - Add new keys to trusted_keys.json
   - Phase out old keys gradually
   - Keep old keys during transition period
   - Remove old keys after all packs re-signed

3. **Key Compromise Response**
   - Immediately remove compromised key from trusted_keys.json
   - Generate new signing key pair
   - Re-sign all active policy packs
   - Distribute new packs via trusted channel

### Audit Trail

The registry database provides an audit trail:

```sql
-- View complete audit trail
SELECT 
    id,
    version,
    path,
    trusted,
    imported_at
FROM registry
ORDER BY imported_at DESC;

-- Export audit log
.mode csv
.output audit_log.csv
SELECT * FROM registry ORDER BY imported_at DESC;
.quit
```

### Defense in Depth

The import process implements multiple security layers:

1. **Authentication**: Ed25519 signature verification
2. **Integrity**: SHA-256 hash verification
3. **Atomicity**: All-or-nothing transactions
4. **Audit**: Complete logging and registry
5. **Access Control**: File permissions on data directory

**All layers must pass for import to succeed.**

## Operational Procedures

### Standard Import Procedure

1. **Receive USB** from authorized authority
2. **Document** USB receipt (date, source, pack ID)
3. **Insert USB** into kiosk machine
4. **Identify mount path** (e.g., D:\ or /media/usb0)
5. **Run import**:
   ```bash
   python run_kiosk.py --import-usb <USB_PATH> --verbose
   ```
6. **Verify success** (exit code 0, success message)
7. **Document** successful import (date, time, pack ID, version)
8. **Safely eject USB**
9. **Return or securely store USB**

### Emergency Response Procedure

If import fails with **security warnings** (hash mismatch or signature verification failure):

1. **STOP** - Do not retry import
2. **QUARANTINE** the USB drive
3. **DOCUMENT** the failure:
   - Date and time
   - USB source
   - Error messages
   - Pack ID and version
4. **NOTIFY** security team immediately
5. **PRESERVE** logs:
   ```bash
   cp kiosk_reports/kiosk.log incident_<date>.log
   ```
6. **INVESTIGATE**:
   - Was USB tampered with?
   - Was manifest corrupted in transit?
   - Was wrong signing key used?
7. **REMEDIATE**:
   - Request new policy pack from authority
   - Verify authority's signing process
   - Re-verify all recently imported packs

### Verification Checklist

Before importing a USB pack, verify:

- [ ] USB is from authorized source
- [ ] USB has proper label/documentation
- [ ] manifest.yaml exists at USB root
- [ ] manifest.yaml.sig exists at USB root  
- [ ] Signer key ID is in trusted_keys.json
- [ ] Pack ID and version are expected/documented
- [ ] Kiosk system has sufficient disk space
- [ ] No other kiosk operations are running
- [ ] Operator has proper authorization

After successful import, verify:

- [ ] Exit code is 0
- [ ] Success message displayed
- [ ] Registry updated:
  ```bash
  sqlite3 data/registry.db "SELECT * FROM registry WHERE id='<pack_id>' AND version='<version>';"
  ```
- [ ] Files present at final location:
  ```bash
  ls -la data/policy_packs/<pack_id>/<version>/
  ```
- [ ] Import logged in kiosk.log
- [ ] Import documented in operational log

## File Locations

| Item | Location | Description |
|------|----------|-------------|
| Configuration | `config/kiosk.yaml` | Kiosk configuration |
| Trusted Keys | `config/trusted_keys.json` | Ed25519 public keys |
| Registry DB | `data/registry.db` | SQLite import registry |
| Policy Packs | `data/policy_packs/<id>/<version>/` | Verified packs |
| Logs | `kiosk_reports/kiosk.log` | Import logs |
| Temp Directory | `/tmp/nogap_usb_import_*` | Temporary import workspace |

## References

- Stage 2 Documentation: `STAGE2_COMPLETE.md`
- Manifest Schema: `docs/schema/manifest.schema.json`
- Manifest Examples: `docs/examples/manifest.yaml`
- Source Code: `src/usb_import.py`
- CLI Entry Point: `run_kiosk.py`
