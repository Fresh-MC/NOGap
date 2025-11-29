# Dashboard Ingestion & USB-B Import

**Stage 10 - Dashboard Ingestion & Minimal Ingest API**

This document describes the dashboard evidence ingestion system for importing compliance data from USB-B devices.

---

## Table of Contents

1. [Overview](#overview)
2. [Architecture](#architecture)
3. [Security Model](#security-model)
4. [Kiosk Registry Management](#kiosk-registry-management)
5. [Import Workflow](#import-workflow)
6. [Verification Steps](#verification-steps)
7. [CLI Usage](#cli-usage)
8. [Database Schema](#database-schema)
9. [Troubleshooting](#troubleshooting)
10. [Security Considerations](#security-considerations)

---

## Overview

The dashboard importer (`import_usb_b.py`) provides **read-only** ingestion of evidence packs from USB-B devices into the dashboard's SQLite database. It performs cryptographic verification to ensure evidence integrity and authenticity.

### Key Features

- **Read-only operations**: No network access, no modifications to USB-B
- **Cryptographic verification**: Ed25519 signature verification
- **Tamper detection**: SHA256 hash verification
- **Kiosk registry**: Trusted public key management
- **Audit trail**: Complete import logging
- **JSON output**: Machine-readable results

### Design Principles

1. **Zero Trust**: Verify everything, trust nothing
2. **Immutable Evidence**: USB-B is read-only
3. **Cryptographic Proof**: Ed25519 signatures required
4. **Audit Trail**: All operations logged
5. **Offline First**: No network dependencies

---

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                        USB-B Device                          │
│  ┌────────────────────────────────────────────────────────┐ │
│  │  evidence_pack.tar.zst (compressed reports)            │ │
│  │  evidence_pack.sig (Ed25519 signature)                 │ │
│  │  usb-b-manifest.yaml (metadata + hash)                 │ │
│  └────────────────────────────────────────────────────────┘ │
└────────────────────────┬────────────────────────────────────┘
                         │
                         │ Read-only
                         ▼
┌─────────────────────────────────────────────────────────────┐
│              import_usb_b.py (Dashboard Importer)            │
│  ┌─────────────────┐  ┌─────────────────┐  ┌─────────────┐ │
│  │ Manifest        │  │ Signature       │  │ Evidence    │ │
│  │ Validator       │→ │ Verifier        │→ │ Unpacker    │ │
│  └─────────────────┘  └─────────────────┘  └─────────────┘ │
│           │                    │                    │        │
│           ▼                    ▼                    ▼        │
│  ┌─────────────────────────────────────────────────────┐   │
│  │            Kiosk Registry (Trusted Keys)            │   │
│  │  config/kiosk_registry.yaml                         │   │
│  └─────────────────────────────────────────────────────┘   │
│                              │                              │
│                              ▼                              │
│  ┌─────────────────────────────────────────────────────┐   │
│  │         Dashboard Database (SQLite)                  │   │
│  │  data/dashboard.db                                   │   │
│  │    - imports (metadata)                              │   │
│  │    - hosts (compliance data)                         │   │
│  │    - findings (issues)                               │   │
│  └─────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────┘
```

---

## Security Model

### Chain of Trust

1. **Kiosk Private Key** (on kiosk)
   - Signs evidence pack with Ed25519
   - Stored securely on kiosk device
   - Never leaves kiosk

2. **Kiosk Public Key** (in registry)
   - Added to dashboard registry by admin
   - Used to verify evidence signatures
   - Protected by registry access controls

3. **Evidence Pack**
   - Compressed tar.zst archive
   - Contains compliance reports
   - Signed by kiosk private key

4. **Manifest**
   - Contains pack hash (SHA256)
   - Contains kiosk ID and timestamp
   - Enables tamper detection

### Verification Chain

```
USB-B → Manifest Validation → Kiosk Registry Lookup → 
Hash Verification → Signature Verification → Import
```

**All steps must pass for import to succeed.**

### Security Properties

- **Authenticity**: Ed25519 signature proves kiosk identity
- **Integrity**: SHA256 hash detects tampering
- **Non-repudiation**: Signature cannot be forged
- **Audit Trail**: All operations logged with timestamps
- **Isolation**: No network access, read-only operations

---

## Kiosk Registry Management

### Registry Structure

File: `config/kiosk_registry.yaml`

```yaml
version: '1.0'
updated: '2025-11-29T12:00:00Z'

kiosks:
  kiosk-001:
    public_key: "a1b2c3d4e5f6..."  # 64-char hex
    added_date: "2025-11-29T12:00:00Z"
    description: "Production kiosk - Building A"
    enabled: true
  
  kiosk-002:
    public_key: "f6e5d4c3b2a1..."
    added_date: "2025-11-29T13:00:00Z"
    description: "Production kiosk - Building B"
    enabled: false  # Disabled (compromised key)
```

### Adding Kiosks

**CLI Method:**
```bash
python import_usb_b.py --add-kiosk kiosk-001 \
  --public-key a1b2c3d4e5f6... \
  --description "Production kiosk - Building A"
```

**Manual Method:**
1. Open `config/kiosk_registry.yaml`
2. Add kiosk entry under `kiosks:`
3. Set `enabled: true`
4. Update `updated` timestamp

### Public Key Format

Ed25519 public keys must be:
- 32 bytes (256 bits)
- Encoded as 64-character hexadecimal string
- Derived from kiosk's Ed25519 private key

**Extracting Public Key from Private Key:**
```python
from cryptography.hazmat.primitives.asymmetric import ed25519

# Load private key
with open('kiosk_key.priv', 'rb') as f:
    private_key = ed25519.Ed25519PrivateKey.from_private_bytes(f.read())

# Get public key
public_key = private_key.public_key()
public_bytes = public_key.public_bytes(
    encoding=serialization.Encoding.Raw,
    format=serialization.PublicFormat.Raw
)

print(public_bytes.hex())  # 64-char hex string
```

### Disabling Kiosks

**Never remove kiosks from registry** (breaks audit trail). Instead:

```yaml
kiosk-002:
  public_key: "f6e5d4c3b2a1..."
  added_date: "2025-11-29T13:00:00Z"
  description: "Production kiosk - Building B [COMPROMISED]"
  enabled: false  # Disabled on 2025-12-01
```

---

## Import Workflow

### Step-by-Step Process

1. **USB-B Detection**
   - Insert USB-B device
   - Mount at known path (e.g., `/mnt/usbB`)
   - Verify mount successful

2. **Manifest Validation**
   - Read `usb-b-manifest.yaml`
   - Validate YAML structure
   - Check required fields (kiosk_id, pack_hash, signature_type)
   - Verify field types

3. **Kiosk Registry Lookup**
   - Search registry for kiosk_id
   - Verify kiosk is registered
   - Check kiosk is enabled
   - Load public key

4. **Hash Verification**
   - Compute SHA256 of `evidence_pack.tar.zst`
   - Compare with manifest's `pack_hash`
   - Reject if mismatch

5. **Signature Verification**
   - Read `evidence_pack.sig`
   - Verify Ed25519 signature using kiosk public key
   - Reject if invalid

6. **Evidence Unpacking**
   - Create ingestion directory
   - Decompress tar.zst (zstandard)
   - Extract files safely
   - Validate summary.json

7. **Database Import**
   - Store import metadata
   - Import host compliance data
   - Import findings
   - Generate import ID

8. **Result Output**
   - Log import success/failure
   - Print JSON summary
   - Return exit code

### Example Import

```bash
# Insert USB-B and mount
sudo mount /dev/sdb1 /mnt/usbB

# Import evidence
python import_usb_b.py --import /mnt/usbB

# Output (JSON)
{
  "success": true,
  "import_id": 42,
  "kiosk_id": "kiosk-001",
  "timestamp": "2025-11-29T12:34:56Z",
  "total_hosts": 15,
  "compliant_hosts": 12,
  "warning_hosts": 2,
  "failed_hosts": 1,
  "error_message": null,
  "hosts": [
    {"hostname": "server-01", "score": 95, "status": "compliant", "findings_count": 2},
    {"hostname": "server-02", "score": 78, "status": "warning", "findings_count": 8},
    ...
  ]
}

# Unmount USB-B
sudo umount /mnt/usbB
```

---

## Verification Steps

### For Auditors

Auditors can verify evidence integrity independently:

#### 1. Verify Manifest Structure

```bash
# Parse manifest
cat /mnt/usbB/usb-b-manifest.yaml

# Expected fields:
# - kiosk_id
# - created
# - pack_hash (64-char hex)
# - signature_type (Ed25519)
# - kiosk_pubkey_id
```

#### 2. Verify Pack Hash

```bash
# Compute SHA256
sha256sum /mnt/usbB/evidence_pack.tar.zst

# Compare with manifest's pack_hash
# Must match exactly
```

#### 3. Verify Signature

```python
from cryptography.hazmat.primitives.asymmetric import ed25519
import yaml

# Load manifest
with open('/mnt/usbB/usb-b-manifest.yaml', 'r') as f:
    manifest = yaml.safe_load(f)

# Load kiosk public key from registry
with open('config/kiosk_registry.yaml', 'r') as f:
    registry = yaml.safe_load(f)
    
kiosk_id = manifest['kiosk_id']
public_key_hex = registry['kiosks'][kiosk_id]['public_key']
public_key_bytes = bytes.fromhex(public_key_hex)

# Verify signature
public_key = ed25519.Ed25519PublicKey.from_public_bytes(public_key_bytes)

with open('/mnt/usbB/evidence_pack.tar.zst', 'rb') as f:
    data = f.read()

with open('/mnt/usbB/evidence_pack.sig', 'rb') as f:
    signature = f.read()

try:
    public_key.verify(signature, data)
    print("✓ Signature valid")
except:
    print("✗ Signature invalid")
```

#### 4. Inspect Evidence

```bash
# Unpack evidence
mkdir evidence_temp
cd evidence_temp
tar --zstd -xf /mnt/usbB/evidence_pack.tar.zst

# Review summary
cat summary.json | jq .

# Review individual reports
ls -la */
cat server-01/report.json | jq .
```

---

## CLI Usage

### Import Evidence

```bash
python import_usb_b.py --import /mnt/usbB
```

**Output:**
```json
{
  "success": true,
  "import_id": 42,
  "kiosk_id": "kiosk-001",
  "total_hosts": 15,
  "compliant_hosts": 12,
  "warning_hosts": 2,
  "failed_hosts": 1
}
```

### List Imports

```bash
python import_usb_b.py --list-imports

# With limit
python import_usb_b.py --list-imports --limit 10
```

**Output:**
```json
{
  "imports": [
    {
      "import_id": 42,
      "kiosk_id": "kiosk-001",
      "timestamp": "2025-11-29T12:34:56Z",
      "total_hosts": 15,
      "compliant_hosts": 12,
      "status": "success"
    }
  ],
  "count": 1
}
```

### Query Hosts

```bash
# All failed hosts
python import_usb_b.py --query-hosts --status failed

# Hosts by kiosk
python import_usb_b.py --query-hosts --kiosk kiosk-001

# Score range
python import_usb_b.py --query-hosts --min-score 70 --max-score 89

# Combined filters
python import_usb_b.py --query-hosts --status warning --kiosk kiosk-001
```

**Output:**
```json
{
  "hosts": [
    {
      "host_id": 123,
      "hostname": "server-02",
      "kiosk_id": "kiosk-001",
      "score": 78,
      "status": "warning",
      "findings_count": 8,
      "last_seen": "2025-11-29T12:34:56Z"
    }
  ],
  "count": 1,
  "filters": {"status": "warning", "kiosk_id": "kiosk-001"}
}
```

### Export JSON

```bash
python import_usb_b.py --export-json report.json

# Review export
cat report.json | jq .
```

### Registry Management

```bash
# Add kiosk
python import_usb_b.py --add-kiosk kiosk-003 \
  --public-key a1b2c3d4e5f6... \
  --description "Test kiosk"

# List kiosks
python import_usb_b.py --list-kiosks
```

**Output:**
```json
{
  "kiosks": [
    {
      "kiosk_id": "kiosk-001",
      "public_key": "a1b2c3d4e5f6...",
      "added_date": "2025-11-29T12:00:00Z",
      "description": "Production kiosk - Building A",
      "enabled": true
    }
  ],
  "count": 1
}
```

---

## Database Schema

### Tables

#### `imports` - Import Metadata

| Column | Type | Description |
|--------|------|-------------|
| import_id | INTEGER PRIMARY KEY | Unique import ID |
| kiosk_id | TEXT NOT NULL | Kiosk identifier |
| timestamp | TEXT NOT NULL | Import timestamp (ISO 8601) |
| pack_hash | TEXT NOT NULL | SHA256 of evidence pack |
| signature_verified | BOOLEAN | Whether signature was verified |
| total_hosts | INTEGER | Total hosts in evidence |
| compliant_hosts | INTEGER | Hosts with score ≥ 90 |
| warning_hosts | INTEGER | Hosts with score 70-89 |
| failed_hosts | INTEGER | Hosts with score < 70 |
| status | TEXT | Import status (success/failed) |
| error_message | TEXT | Error message if failed |
| created_at | TEXT | Import creation time |

**Indexes:** kiosk_id, timestamp

**Unique:** (kiosk_id, timestamp)

#### `hosts` - Host Compliance Data

| Column | Type | Description |
|--------|------|-------------|
| host_id | INTEGER PRIMARY KEY | Unique host ID |
| import_id | INTEGER FK | Reference to imports |
| hostname | TEXT NOT NULL | Host name |
| kiosk_id | TEXT NOT NULL | Kiosk identifier |
| timestamp | TEXT | Report timestamp |
| score | INTEGER | Compliance score (0-100) |
| status | TEXT | Status (compliant/warning/failed) |
| findings_count | INTEGER | Number of findings |
| policy_id | TEXT | Applied policy ID |
| report_hash | TEXT | SHA256 of report.json |
| last_seen | TEXT | Last seen timestamp |
| created_at | TEXT | Record creation time |

**Indexes:** hostname, status, kiosk_id

**Unique:** (hostname, kiosk_id, timestamp)

#### `findings` - Compliance Findings

| Column | Type | Description |
|--------|------|-------------|
| finding_id | INTEGER PRIMARY KEY | Unique finding ID |
| host_id | INTEGER FK | Reference to hosts |
| severity | TEXT | Severity (critical/high/medium/low) |
| category | TEXT | Finding category |
| message | TEXT | Finding description |
| remediation | TEXT | Remediation steps |
| created_at | TEXT | Record creation time |

**Indexes:** severity

**Foreign Keys:** host_id → hosts(host_id)

### Query Examples

```sql
-- Recent imports
SELECT * FROM imports 
ORDER BY created_at DESC 
LIMIT 10;

-- Failed hosts
SELECT hostname, score, findings_count 
FROM hosts 
WHERE status = 'failed'
ORDER BY score ASC;

-- Compliance summary by kiosk
SELECT 
  kiosk_id,
  COUNT(*) as total_imports,
  SUM(compliant_hosts) as total_compliant,
  SUM(failed_hosts) as total_failed,
  AVG(compliant_hosts * 100.0 / total_hosts) as avg_compliance_rate
FROM imports
GROUP BY kiosk_id;

-- Critical findings
SELECT 
  h.hostname,
  f.message,
  f.remediation
FROM findings f
JOIN hosts h ON f.host_id = h.host_id
WHERE f.severity = 'critical'
ORDER BY h.last_seen DESC;
```

---

## Troubleshooting

### Import Failures

#### "Manifest file not found"

**Cause:** USB-B missing `usb-b-manifest.yaml`

**Solution:**
1. Verify USB-B was created by Stage 9 exporter
2. Check USB-B mount path
3. Verify manifest file exists: `ls /mnt/usbB/usb-b-manifest.yaml`

#### "Invalid manifest: Missing required field"

**Cause:** Manifest structure invalid

**Solution:**
1. Check manifest format: `cat /mnt/usbB/usb-b-manifest.yaml`
2. Verify required fields present: kiosk_id, pack_hash, signature_type
3. Re-export from kiosk if corrupted

#### "Unknown kiosk: kiosk-001 (not in registry)"

**Cause:** Kiosk not registered in dashboard

**Solution:**
```bash
# Add kiosk to registry
python import_usb_b.py --add-kiosk kiosk-001 \
  --public-key <hex> \
  --description "Production kiosk"
```

#### "Kiosk disabled: kiosk-002"

**Cause:** Kiosk disabled in registry

**Solution:**
1. Open `config/kiosk_registry.yaml`
2. Set `enabled: true` for kiosk-002
3. Investigate why kiosk was disabled

#### "Hash mismatch"

**Cause:** Evidence pack tampered or corrupted

**Solution:**
1. **DO NOT IMPORT** - Evidence integrity compromised
2. Verify pack hash: `sha256sum /mnt/usbB/evidence_pack.tar.zst`
3. Compare with manifest's pack_hash
4. Investigate tampering (physical access, USB corruption)
5. Re-export from kiosk if possible

#### "Signature verification failed: Invalid signature"

**Cause:** Signature invalid or wrong public key

**Solution:**
1. **DO NOT IMPORT** - Evidence authenticity compromised
2. Verify public key in registry matches kiosk
3. Check signature file: `ls -la /mnt/usbB/evidence_pack.sig`
4. Investigate potential key compromise
5. Re-export from kiosk with correct key

#### "Evidence pack not found"

**Cause:** Missing `evidence_pack.tar.zst`

**Solution:**
1. Check USB-B contents: `ls -la /mnt/usbB/`
2. Verify export completed successfully on kiosk
3. Re-export from kiosk

#### "zstandard module not installed"

**Cause:** Missing Python dependency

**Solution:**
```bash
pip install zstandard
```

### Database Issues

#### "Database locked"

**Cause:** Another process accessing database

**Solution:**
1. Close other dashboard processes
2. Wait for lock to release
3. Check for crashed processes: `ps aux | grep import_usb_b.py`

#### "Duplicate entry"

**Cause:** Import already exists with same kiosk_id + timestamp

**Solution:**
1. List imports: `python import_usb_b.py --list-imports`
2. Verify import not already completed
3. If re-import needed, delete old import manually or adjust timestamp

---

## Security Considerations

### Threat Model

#### Threats Mitigated

1. **Evidence Tampering**
   - Mitigated by: SHA256 hash verification
   - Detection: Hash mismatch → import rejected

2. **Evidence Forgery**
   - Mitigated by: Ed25519 signature verification
   - Detection: Invalid signature → import rejected

3. **Kiosk Impersonation**
   - Mitigated by: Kiosk registry with trusted public keys
   - Detection: Unknown kiosk → import rejected

4. **Replay Attacks**
   - Mitigated by: Timestamp in manifest
   - Detection: Duplicate (kiosk_id, timestamp) → rejected

5. **Man-in-the-Middle**
   - Mitigated by: Air-gapped USB-B transport
   - Note: No network communication

#### Threats NOT Mitigated

1. **Kiosk Compromise**
   - If kiosk private key stolen, attacker can sign fake evidence
   - Mitigation: Physical security, key rotation, HSM storage

2. **USB-B Physical Tampering**
   - Advanced attackers may modify USB controller firmware
   - Mitigation: Tamper-evident USB devices, multiple verification steps

3. **Dashboard System Compromise**
   - Attacker with dashboard access can modify database
   - Mitigation: OS-level security, file permissions, audit logging

4. **Insider Threats**
   - Authorized users can disable kiosks or modify registry
   - Mitigation: Access controls, audit logging, multi-party approval

### Best Practices

1. **Registry Security**
   - Protect `config/kiosk_registry.yaml` with file permissions (0600)
   - Version control registry changes
   - Require approval for registry modifications
   - Regular key rotation

2. **Import Verification**
   - Always verify signature before import
   - Never skip verification steps
   - Log all import attempts (success + failure)
   - Review failed imports immediately

3. **Key Management**
   - Generate kiosk keys securely (cryptographic RNG)
   - Store private keys in HSM if possible
   - Never transmit private keys over network
   - Rotate keys periodically (e.g., annually)

4. **Operational Security**
   - Disable network on import workstation
   - Air-gap dashboard from production networks
   - Require two-person rule for sensitive operations
   - Regular security audits

5. **Incident Response**
   - Document kiosk compromise procedure
   - Prepare key revocation process
   - Test recovery procedures
   - Maintain offline backups

### Compliance

This system supports compliance with:
- **NIST SP 800-53**: CM-3 (Configuration Change Control), SI-7 (Software Integrity)
- **ISO 27001**: A.12.5 (Control of operational software)
- **PCI DSS**: Requirement 10 (Track and monitor all access)
- **HIPAA**: Audit controls (§164.312(b))

---

## Summary

The dashboard importer provides secure, read-only ingestion of evidence from USB-B devices with:

✅ **Cryptographic Verification**: Ed25519 signatures  
✅ **Tamper Detection**: SHA256 hashing  
✅ **Kiosk Registry**: Trusted public keys  
✅ **Audit Trail**: Complete logging  
✅ **Offline Operation**: No network access  
✅ **JSON Output**: Machine-readable results  

**Security Guarantee:** Evidence cannot be imported unless:
1. Kiosk is registered in dashboard
2. Manifest is valid
3. Pack hash matches SHA256
4. Signature verifies with kiosk public key

All verification steps are **required** and **cannot be bypassed**.
