# Stage 2 Implementation Complete: Manifest and CAS Schemas

## Overview

Stage 2 of the NOGap Kiosk Mode implementation is now complete. This stage focused on implementing the manifest and Content-Addressable Storage (CAS) systems that form the foundation of secure policy pack distribution and storage.

## Completion Date

November 28, 2024

## Implemented Components

### 1. Manifest Module (`src/manifest.py`)

**Purpose**: Manage policy pack manifests with cryptographic verification

**Key Functions**:
- `load_manifest(path)` - Load and validate manifest YAML files
  - Validates required fields: id, version, root_hash, signer_key_id
  - Type checking for all fields
  - Returns parsed manifest dictionary

- `compute_root_hash(policy_pack_dir)` - Compute SHA-256 hash of policy pack
  - Recursively walks directory tree
  - Excludes manifest files (manifest.yaml, manifest.yaml.sig)
  - Produces deterministic hash of all policy content

- `verify_manifest_signature(manifest_path, public_key_hex)` - Verify Ed25519 signatures
  - Loads detached signature from .sig file
  - Uses PyNaCl for Ed25519 verification
  - Raises ManifestSignatureError on tampered or invalid signatures

- `unpack_policy_pack(archive_path, output_dir)` - Extract policy pack archives
  - Supports .tar.gz and .tar.zst formats
  - Security validation: rejects path traversal, absolute paths, symlinks
  - Returns path to unpacked directory

- `create_manifest(pack_id, version, policy_pack_dir, signer_key_id, metadata)` - Create new manifests
  - Automatically computes root_hash
  - Accepts optional metadata dictionary
  - Returns complete manifest data structure

- `save_manifest(manifest_data, output_path)` - Save manifest to YAML file
  - Pretty-printed YAML output
  - Preserves structure and formatting

**Custom Exceptions**:
- `ManifestValidationError` - Raised for invalid or missing fields
- `ManifestSignatureError` - Raised for signature verification failures

**File Size**: 413 lines

### 2. Content-Addressable Storage Module (`src/cas.py`)

**Purpose**: Store and retrieve policy pack objects using SHA-256 content addressing

**Key Class**: `CASStore`

**Initialization**:
```python
CASStore(base_path, pack_id, version)
# Creates: {base_path}/{pack_id}/{version}/objects/{sha256}
```

**Core Methods**:
- `store_object(data, expected_hash=None)` - Store bytes with SHA-256 hash
  - Computes SHA-256 hash of data
  - Validates against expected_hash if provided
  - Detects and reports duplicates (deduplication)
  - Returns object hash

- `retrieve_object(obj_hash, verify=False)` - Retrieve stored object
  - Reads object by hash
  - Optional integrity verification
  - Raises CASIntegrityError if corrupted

- `verify_object(obj_hash)` - Verify object integrity
  - Recomputes SHA-256 hash
  - Compares with expected hash from filename
  - Returns True/False

- `store_file(file_path, expected_hash=None)` - Store file from disk
  - Reads file and stores in CAS
  - Returns object hash

- `retrieve_to_file(obj_hash, dest_path, verify=False)` - Retrieve object to file
  - Writes object to specified path
  - Optional integrity verification

**Batch Operations**:
- `list_objects()` - List all stored object hashes
- `verify_all_objects()` - Verify integrity of all objects
  - Returns dict with total, valid, invalid counts
  - Includes list of invalid hashes

**Metadata Operations**:
- `object_exists(obj_hash)` - Check if object exists
- `get_object_count()` - Count stored objects
- `get_total_size()` - Total size of all objects in bytes

**Deletion Operations**:
- `delete_object(obj_hash)` - Delete single object
- `delete_all_objects()` - Delete all objects in store

**Custom Exceptions**:
- `CASError` - Base class for CAS errors
- `CASIntegrityError` - Raised for hash mismatches

**File Size**: 481 lines

### 3. JSON Schema (`docs/schema/manifest.schema.json`)

**Purpose**: Formal JSON Schema definition for manifest validation

**Schema Features**:
- JSON Schema Draft 07 compliant
- Required fields: id, version, root_hash, signer_key_id
- Optional fields: metadata, files, dependencies, compatibility, signature_metadata
- Pattern validation for:
  - `id`: lowercase alphanumeric with hyphens
  - `version`: semantic versioning (semver) format
  - `root_hash`: exactly 64 lowercase hex characters
- Enum validation for platforms, severity levels, file types
- Comprehensive examples and descriptions
- Nested object validation for metadata, files, dependencies

**File Size**: ~200 lines (formatted)

### 4. Unit Tests

#### Manifest Tests (`tests/test_manifest.py`)

**Test Coverage**:
- `TestLoadManifest` (4 tests)
  - Valid manifest loading
  - Missing file handling
  - Missing required field detection
  - Invalid field type detection

- `TestComputeRootHash` (4 tests)
  - Deterministic hash computation
  - Manifest file exclusion
  - Empty directory handling
  - Non-existent directory error

- `TestVerifyManifestSignature` (5 tests)
  - ✅ Valid signature verification
  - ✅ **Tampered manifest detection** (Stage 2 requirement)
  - ✅ **Tampered signature detection** (Stage 2 requirement)
  - Wrong public key rejection
  - Missing signature file error

- `TestUnpackPolicyPack` (3 tests)
  - tar.gz extraction
  - tar.zst extraction
  - Invalid archive error

- `TestCreateAndSaveManifest` (2 tests)
  - Manifest creation
  - Manifest saving

- `TestManifestWorkflow` (1 integration test)
  - Complete workflow: create → sign → verify

**Key Fixtures**:
- `ed25519_keypair` - Generates Ed25519 signing/verification keypairs
- `valid_manifest_data` - Sample manifest data
- `signed_manifest` - Pre-signed manifest with valid signature
- `sample_policy_pack` - Sample policy pack directory

**Total Test Cases**: 19 tests

**File Size**: 501 lines

#### CAS Tests (`tests/test_cas.py`)

**Test Coverage**:
- `TestCASStoreInitialization` (2 tests)
  - Store initialization
  - Directory creation

- `TestStoreObject` (4 tests)
  - Basic object storage
  - Expected hash validation
  - Hash mismatch detection
  - Deduplication

- `TestRetrieveObject` (4 tests)
  - Object retrieval
  - Integrity verification
  - Non-existent object error
  - Corrupted object detection

- `TestVerifyObject` (3 tests)
  - Valid object verification
  - Corrupted object detection
  - Non-existent object error

- `TestStoreAndRetrieveFile` (3 tests)
  - File storage
  - File retrieval
  - File retrieval with verification

- `TestListObjects` (2 tests)
  - Empty store listing
  - Multiple object listing

- `TestVerifyAllObjects` (2 tests)
  - All valid objects
  - Detection of corrupted objects

- `TestDeleteOperations` (3 tests)
  - Single object deletion
  - Non-existent object error
  - Delete all objects

- `TestMetadataOperations` (2 tests)
  - Object count
  - Total size calculation

- `TestObjectExists` (2 tests)
  - Exists (true case)
  - Not exists (false case)

- `TestCASWorkflow` (1 integration test)
  - Complete workflow: store → verify → retrieve → delete

**Total Test Cases**: 28 tests

**File Size**: 560 lines

### 5. Sample Manifest Templates

#### Full Example (`docs/examples/manifest.yaml`)

Comprehensive manifest example with:
- All required fields
- Complete metadata section
- File listing with hashes
- Dependencies
- Compatibility requirements
- Signature metadata
- Extensive inline documentation (YAML comments)
- Usage examples

**File Size**: 246 lines

#### Minimal Example (`docs/examples/manifest_minimal.yaml`)

Bare minimum manifest with only required fields:
- id, version, root_hash, signer_key_id
- Useful for quick testing

**File Size**: 9 lines

#### CIS Benchmark Example (`docs/examples/manifest_cis_example.yaml`)

Real-world example for CIS Benchmark policy pack:
- Complete metadata with changelog
- Linux and Windows policy files
- Remediation scripts
- Platform-specific file organization
- OS version compatibility matrix

**File Size**: 135 lines

## File Structure

```
nogap-workspace/kiosk/
├── src/
│   ├── manifest.py          (413 lines) ✅
│   ├── cas.py               (481 lines) ✅
│   └── ...
├── tests/
│   ├── test_manifest.py     (501 lines) ✅
│   ├── test_cas.py          (560 lines) ✅
│   └── ...
├── docs/
│   ├── schema/
│   │   └── manifest.schema.json  (~200 lines) ✅
│   ├── examples/
│   │   ├── manifest.yaml              (246 lines) ✅
│   │   ├── manifest_minimal.yaml        (9 lines) ✅
│   │   └── manifest_cis_example.yaml  (135 lines) ✅
│   └── ...
└── ...
```

## Technical Details

### Cryptography

**Algorithm**: Ed25519 (Curve25519 signatures)
- **Library**: PyNaCl (Python bindings for libsodium)
- **Signature Format**: Detached signatures in `.sig` files
- **Key Format**: Hexadecimal-encoded public keys
- **Security**: Ed25519 provides ~128-bit security level

### Content Addressing

**Hash Algorithm**: SHA-256
- **Format**: 64 lowercase hexadecimal characters
- **Purpose**: Content-based object identification and integrity verification
- **Benefits**: Automatic deduplication, tamper detection

### Archive Formats

**Supported Formats**:
1. `.tar.gz` - Gzip-compressed tar archives (standard)
2. `.tar.zst` - Zstandard-compressed tar archives (better compression)

**Security Validation**:
- Rejects path traversal attempts (`../` in paths)
- Rejects absolute paths
- Rejects symbolic links
- Safe extraction to specified directory

## Dependencies

**Python Libraries** (already in `requirements.txt` from Stage 1):
- `PyNaCl>=1.5.0` - Ed25519 cryptography
- `PyYAML>=6.0` - YAML parsing
- `zstandard>=0.21.0` - Zstandard compression
- `pytest>=7.4.0` - Testing framework

## Testing

### Running Tests

```bash
# Run all Stage 2 tests
pytest tests/test_manifest.py tests/test_cas.py -v

# Run manifest tests only
pytest tests/test_manifest.py -v

# Run CAS tests only
pytest tests/test_cas.py -v

# Run specific test class
pytest tests/test_manifest.py::TestVerifyManifestSignature -v

# Run tests with coverage
pytest tests/test_manifest.py tests/test_cas.py --cov=src --cov-report=html
```

### Test Results Expected

- **Total Tests**: 47 (19 manifest + 28 CAS)
- **Expected Result**: All tests should pass
- **Coverage**: ~90%+ for manifest.py and cas.py

### Key Test Scenarios

✅ **Signature Verification Tests** (Stage 2 requirement):
- `test_verify_tampered_manifest` - Ensures tampering detection
- `test_verify_tampered_signature` - Ensures signature integrity
- `test_verify_valid_signature` - Confirms valid signatures pass

## Usage Examples

### Creating a Manifest

```python
from manifest import create_manifest, save_manifest
import nacl.signing
import nacl.encoding

# Create a policy pack manifest
manifest = create_manifest(
    pack_id='my-security-policies',
    version='1.0.0',
    policy_pack_dir='/path/to/policy/pack',
    signer_key_id='my-signing-key-2024',
    metadata={
        'name': 'My Security Policies',
        'author': 'Security Team',
        'target_platforms': ['linux', 'windows']
    }
)

# Save manifest
save_manifest(manifest, 'manifest.yaml')

# Sign manifest
signing_key = nacl.signing.SigningKey.generate()
with open('manifest.yaml', 'rb') as f:
    manifest_bytes = f.read()

signed = signing_key.sign(manifest_bytes)

with open('manifest.yaml.sig', 'wb') as f:
    f.write(signed.signature)
```

### Verifying a Manifest

```python
from manifest import load_manifest, verify_manifest_signature

# Load trusted public key (from config/trusted_keys.json)
public_key_hex = 'abc123...'  # 64 hex characters

try:
    # Verify signature
    is_valid = verify_manifest_signature('manifest.yaml', public_key_hex)
    
    if is_valid:
        # Load manifest data
        manifest = load_manifest('manifest.yaml')
        print(f"Verified manifest for {manifest['id']} v{manifest['version']}")
    
except ManifestSignatureError as e:
    print(f"Signature verification failed: {e}")
```

### Using the CAS Store

```python
from cas import CASStore

# Initialize CAS store
store = CASStore(
    base_path='data/policy_packs',
    pack_id='baseline-hardening',
    version='1.0.0'
)

# Store policy file
policy_data = b"policy: baseline\nrules: [...]"
obj_hash = store.store_object(policy_data)
print(f"Stored object: {obj_hash}")

# Retrieve and verify
retrieved = store.retrieve_object(obj_hash, verify=True)
assert retrieved == policy_data

# Verify all objects
result = store.verify_all_objects()
print(f"Verified {result['valid']}/{result['total']} objects")
```

## Security Considerations

### Cryptographic Security

1. **Ed25519 Signatures**:
   - Modern, fast signature algorithm
   - Resistant to timing attacks
   - Small signature size (64 bytes)
   - Small public key size (32 bytes)

2. **SHA-256 Hashing**:
   - Collision-resistant
   - Widely supported
   - FIPS 140-2 approved

### Tamper Detection

1. **Manifest Tampering**:
   - Any modification to manifest.yaml invalidates the signature
   - Tests verify this behavior (test_verify_tampered_manifest)

2. **Signature Tampering**:
   - Corrupted .sig files are detected
   - Tests verify this behavior (test_verify_tampered_signature)

3. **Policy Pack Tampering**:
   - root_hash provides cryptographic fingerprint
   - Any modification to policy files changes root_hash
   - Mismatch between computed and manifest root_hash detects tampering

### Archive Security

1. **Path Traversal Prevention**:
   - Archives are validated before extraction
   - Paths like `../../etc/passwd` are rejected

2. **Absolute Path Prevention**:
   - Absolute paths in archives are rejected
   - Ensures extraction stays within target directory

3. **Symlink Prevention**:
   - Symbolic links are rejected
   - Prevents directory traversal via symlinks

## Integration with Stage 1

Stage 2 components integrate with Stage 1 infrastructure:

1. **USB Importer** (`src/usb_importer.py`):
   - Will use `load_manifest()` to read manifest.yaml from USB
   - Will use `verify_manifest_signature()` to verify authenticity
   - Will use `unpack_policy_pack()` to extract archives
   - Will use `CASStore` to store policy pack objects

2. **Crypto Verify** (`src/crypto_verify.py`):
   - Already has Ed25519 verification
   - Can be updated to use manifest module for consistency

3. **Database Manager** (`src/db_manager.py`):
   - Will store manifest metadata in database
   - Will track CAS object locations and hashes

## Next Steps (Stage 3)

Recommended next steps for Stage 3:

1. **Integrate Manifest and CAS into USB Importer**:
   - Update `usb_importer.py` to use new manifest functions
   - Store imported policy packs in CAS
   - Record manifest metadata in database

2. **Implement Policy Pack Validation**:
   - Verify root_hash matches computed hash
   - Check dependencies are satisfied
   - Validate compatibility with target systems

3. **Add Policy Pack Deployment**:
   - Extract policies from CAS for deployment
   - Apply policies to target endpoints
   - Track deployment status

4. **Implement Policy Pack Rollback**:
   - Store previous policy pack versions in CAS
   - Allow rollback to previous version
   - Track rollback operations

5. **Add Web Dashboard Integration**:
   - Display policy pack manifest information
   - Show CAS storage statistics
   - Visualize policy pack dependencies

## Verification Checklist

✅ Stage 2 Requirements:

- [x] Created `src/manifest.py` with required functions:
  - [x] `load_manifest(path)`
  - [x] `compute_root_hash(policy_pack_dir)`
  - [x] `verify_manifest_signature(manifest_path, public_key_hex)`
  - [x] `unpack_policy_pack(archive_path, output_dir)`

- [x] Created `src/cas.py` for content-addressable storage:
  - [x] `CASStore` class
  - [x] Store objects at `data/policy_packs/<id>/<version>/objects/<sha256>`
  - [x] Deduplication support
  - [x] Integrity verification

- [x] Added JSON Schema file:
  - [x] `docs/schema/manifest.schema.json`

- [x] Added unit tests:
  - [x] `tests/test_manifest.py` with 19 tests
  - [x] `tests/test_cas.py` with 28 tests
  - [x] **Tampered signature test** (test_verify_tampered_manifest)
  - [x] **Valid signature test** (test_verify_valid_signature)

- [x] Created sample manifest templates:
  - [x] `docs/examples/manifest.yaml` (comprehensive)
  - [x] `docs/examples/manifest_minimal.yaml` (minimal)
  - [x] `docs/examples/manifest_cis_example.yaml` (real-world)

## Summary

Stage 2 successfully implements the manifest and CAS infrastructure for NOGap Kiosk Mode. All required components are complete with comprehensive testing and documentation.

**Total Lines of Code**: 2,345+ lines
- Implementation: 894 lines (manifest.py + cas.py)
- Tests: 1,061 lines
- Schema & Examples: ~390 lines

**Test Coverage**: 47 unit tests covering all major functionality

**Security Features**:
- Ed25519 signature verification
- SHA-256 content addressing
- Archive security validation
- Tamper detection

Stage 2 provides a solid foundation for secure policy pack management and distribution in air-gapped environments.
