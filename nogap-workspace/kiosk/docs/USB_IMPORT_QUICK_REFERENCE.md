# USB Import Quick Reference

## Quick Start

```bash
# Import from USB
python run_kiosk.py --import-usb <USB_PATH>

# Examples
python run_kiosk.py --import-usb D:\              # Windows
python run_kiosk.py --import-usb /media/usb0      # Linux
python run_kiosk.py --import-usb /Volumes/USB     # macOS

# Verbose mode (detailed logs)
python run_kiosk.py --import-usb /media/usb0 --verbose
```

## Exit Codes

- **0** = Success ✓
- **1** = Failure ✗

## Required Files on USB

```
USB_ROOT/
├── manifest.yaml         ← REQUIRED
├── manifest.yaml.sig     ← REQUIRED (Ed25519 signature)
├── policies/             ← Your policy files
├── scripts/              ← Optional scripts
└── configs/              ← Optional configs
```

## Success Output

```
✓ SUCCESS: Successfully imported baseline-hardening v1.0.0
  Pack ID:  baseline-hardening
  Version:  1.0.0
  Location: data/policy_packs/baseline-hardening/1.0.0
```

## Common Errors

### 1. USB Mount Error
**Symptom**: `USB mount path does not exist`

**Fix**:
- Check USB is inserted
- Verify mount path spelling
- Ensure read permissions

### 2. Manifest Not Found
**Symptom**: `manifest.yaml not found`

**Fix**:
- Ensure manifest.yaml is at USB root (not in subdirectory)
- Check filename is exactly `manifest.yaml`
- Verify manifest.yaml.sig also exists

### 3. Hash Mismatch ⚠️ CRITICAL
**Symptom**: `HASH VERIFICATION FAILED`

**Action**:
1. **STOP** - Do not deploy
2. **QUARANTINE** USB
3. **CONTACT** security team
4. USB may be corrupted or tampered

### 4. Signature Verification Failed ⚠️ CRITICAL
**Symptom**: `SIGNATURE VERIFICATION ERROR`

**Action**:
1. **STOP** - Do not deploy
2. Check if signer key is in `config/trusted_keys.json`
3. If key is unknown: **QUARANTINE** USB, **CONTACT** security team
4. If key should be trusted: Add to trusted_keys.json and retry

### 5. Already Imported
**Symptom**: `already imported`

**Fix**: This is not an error. Pack is already in system.
- To update: Increment version number in manifest
- To verify: Query registry (see below)

## Query Imported Packs

```bash
# List all imported packs
sqlite3 data/registry.db "SELECT id, version, imported_at FROM registry ORDER BY imported_at DESC;"

# Check specific pack
sqlite3 data/registry.db "SELECT * FROM registry WHERE id='baseline-hardening';"

# Count imported packs
sqlite3 data/registry.db "SELECT COUNT(*) FROM registry;"
```

## Verification Checklist

### Before Import
- [ ] USB from authorized source
- [ ] manifest.yaml exists
- [ ] manifest.yaml.sig exists
- [ ] Signer key in trusted_keys.json
- [ ] Sufficient disk space

### After Import
- [ ] Exit code is 0
- [ ] Success message displayed
- [ ] Pack in registry database
- [ ] Files at `data/policy_packs/<id>/<version>/`

## Security Warnings

⚠️ **NEVER bypass hash or signature verification failures**

⚠️ **ALWAYS quarantine USB drives that fail verification**

⚠️ **ALWAYS report security failures to security team**

## File Locations

| Item | Location |
|------|----------|
| Configuration | `config/kiosk.yaml` |
| Trusted Keys | `config/trusted_keys.json` |
| Registry DB | `data/registry.db` |
| Policy Packs | `data/policy_packs/<id>/<version>/` |
| Logs | `kiosk_reports/kiosk.log` |

## Troubleshooting Commands

```bash
# Check logs
tail -n 50 kiosk_reports/kiosk.log

# Check disk space
df -h

# Check USB permissions
ls -la /media/usb0

# Check database integrity
sqlite3 data/registry.db "PRAGMA integrity_check;"

# View trusted keys
cat config/trusted_keys.json
```

## Emergency Contacts

**Security Team**: [INSERT CONTACT INFO]

**System Administrator**: [INSERT CONTACT INFO]

## More Information

See full documentation: `docs/USB_IMPORT.md`
