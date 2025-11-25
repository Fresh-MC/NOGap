# Local Repository Template

This is the template structure for NoGap's local OSTree-lite repository.

## Structure

```
local_repo/
├── objects/     # Content-addressable storage (SHA256-sharded)
└── refs/        # Manifest references
```

## Usage

During installation, this template is copied to:
- **Windows**: `C:\Program Files\NoGap\local_repo\`
- **Linux**: `/opt/nogap/local_repo/`

The local repository serves as:
1. **Cache** for pulled objects from USB AegisPacks
2. **Staging area** for policy updates before application
3. **Rollback storage** for previous configurations

## Object Storage

Objects are stored in a content-addressable fashion:
- Hash: SHA256 of file contents
- Path: `objects/XX/YYYYYY...` (first 2 chars as directory)
- Verification: Hash checked during pull operations

## Manifest References

Manifests track available policy versions:
- Format: Canonical JSON with sorted keys
- Signature: Ed25519 digital signature (verified with trusted keys)
- Location: `refs/heads/<version>.manifest` and `<version>.sig`
