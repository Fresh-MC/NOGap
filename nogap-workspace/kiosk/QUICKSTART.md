# NOGap Kiosk - Quick Start Guide

**Date:** November 29, 2025  
**System:** Air-Gapped Policy Distribution

---

## 🚀 Quick Setup (5 Minutes)

### Step 1: Install Python Dependencies

```powershell
# Navigate to kiosk directory
cd "c:\Users\Rajesh\Documents\hardening_tool(Nogap)\NOGap\nogap-workspace\kiosk"

# Install all dependencies
pip install -r requirements.txt
```

**Key Dependencies:**
- `PyNaCl` - Ed25519 signature verification
- `paramiko` - SSH for Linux/macOS
- `pywinrm` - WinRM for Windows
- `pytest` - Testing framework
- `PyYAML` - Configuration parsing

---

### Step 2: Initialize Configuration

```powershell
# The kiosk comes with default configuration files:
# - config/kiosk.yaml (main configuration)
# - config/trusted_keys.json (Ed25519 public keys)

# Verify configuration exists
ls config/
```

**Default Configuration:**
- Database: `data/kiosk.db`
- Reports: `kiosk_reports/`
- USB Import: `usb/`
- Logs: `data/logs/`

---

### Step 3: Generate Kiosk Keys (First Time Only)

```powershell
# Generate Ed25519 key pair for kiosk
python run_kiosk.py --generate-keypair

# You'll be prompted to set a passphrase
# Keys will be stored in: data/keystore/
```

**Security Notes:**
- Private key is encrypted with Fernet (AES-128-CBC + HMAC)
- Passphrase uses PBKDF2 (600,000 iterations)
- File permissions set to 0600 automatically

---

## 📋 Basic Operations

### Import Policy Pack from USB

```powershell
# Mount your USB drive (e.g., D:\, E:\)
# Import policy pack with verification
python run_kiosk.py --import-usb D:\

# Or specify USB path explicitly
python run_kiosk.py --import-usb "E:\policy-pack-v1.0"
```

**What Happens:**
1. ✅ Validates USB mount path
2. ✅ Finds manifest.yaml and signature
3. ✅ Verifies SHA-256 hash
4. ✅ Verifies Ed25519 signature
5. ✅ Atomically imports to `usb/` directory
6. ✅ Updates registry database

**Output:**
```
✓ USB import successful!
  Pack ID: policy-v1.0.0
  Version: 1.0.0
  Imported to: usb/policy-v1.0.0_1.0.0
  Registry ID: 123
```

---

### Import Host Inventory

```powershell
# Import hosts from CSV file
python run_kiosk.py --import-hosts example_hosts.csv

# View imported hosts
python run_kiosk.py --list-hosts

# Test connectivity to all hosts
python run_kiosk.py --test-connectivity
```

**CSV Format (example_hosts.csv):**
```csv
hostname,ip,os,connection_type,port,username,auth_method
web01,192.168.1.10,linux,ssh,22,admin,key
web02,192.168.1.11,linux,ssh,22,admin,key
win01,192.168.1.20,windows,winrm,5986,Administrator,password
```

---

### Deploy Policy Pack

```powershell
# Deploy to all hosts (parallel)
python run_kiosk.py --push policy-v1.0.0 1.0.0

# Deploy to specific host
python run_kiosk.py --push-to web01 policy-v1.0.0 1.0.0

# Deploy with custom concurrency (default: 10)
python run_kiosk.py --push policy-v1.0.0 1.0.0 --workers 5
```

**Deployment Process:**
1. Test connectivity to each host
2. Transfer nogap-cli binary and manifest
3. Execute `nogap-cli apply --auto --manifest`
4. Collect evidence (report.json, report.sig)
5. Generate summary report

**Duration:** ~30 minutes for 100 hosts (10 concurrent)

---

### Collect and Verify Evidence

```powershell
# Verify evidence for specific host
python run_kiosk.py --verify-evidence web01

# Generate summary of all evidence
python run_kiosk.py --generate-summary

# Export evidence to JSON
python run_kiosk.py --export-evidence evidence_report.json
```

---

### Export Evidence to USB-B

```powershell
# Export all evidence to USB-B (for dashboard import)
python run_kiosk.py --export-usb-b E:\

# Exports:
# - manifest.yaml (deployment metadata)
# - evidence/ (all host reports and signatures)
# - summary.json (compliance summary)
# - audit_chain.json (tamper-proof audit log)
```

---

## 🧪 Testing

### Run Unit Tests

```powershell
# Run all unit tests
pytest tests/unit -v

# Run specific test file
pytest tests/unit/test_manifest.py -v

# Run with coverage
pytest tests/unit --cov=src --cov-report=html
```

### Run Integration Tests

```powershell
# Start Docker containers (if Docker installed)
cd tests/integration
docker-compose -f docker-compose.test.yml up -d

# Run integration tests
cd ..\..
pytest tests/integration --run-integration -v

# Stop containers
cd tests/integration
docker-compose -f docker-compose.test.yml down
```

### Run E2E Tests

```powershell
# Run end-to-end workflow tests
pytest tests/e2e --run-e2e --run-slow -v
```

---

## 📊 Common Commands

### Host Management

```powershell
# Add single host
python run_kiosk.py --add-host web03 192.168.1.12 linux ssh 22 admin key

# Update host
python run_kiosk.py --update-host web03 --ip 192.168.1.13

# Delete host
python run_kiosk.py --delete-host web03

# List all hosts
python run_kiosk.py --list-hosts

# List only Linux hosts
python run_kiosk.py --list-hosts --filter-os linux

# List only reachable hosts
python run_kiosk.py --list-hosts --filter-reachable

# Test connectivity (parallel)
python run_kiosk.py --test-connectivity --batch
```

---

### Policy Pack Management

```powershell
# List imported policy packs
python run_kiosk.py --list-packs

# Query specific pack
python run_kiosk.py --query-pack policy-v1.0.0 1.0.0

# Export pack manifest
python run_kiosk.py --export-manifest policy-v1.0.0 1.0.0 manifest_export.yaml
```

---

### Key Management

```powershell
# Generate new key pair
python run_kiosk.py --generate-keypair

# Rotate keys (requires passphrase)
python run_kiosk.py --rotate-key

# Export public key
python run_kiosk.py --export-pubkey kiosk_public_key.txt

# Verify key permissions
python run_kiosk.py --check-permissions

# Fix incorrect permissions
python run_kiosk.py --fix-permissions
```

---

### Audit and Compliance

```powershell
# Verify audit chain integrity
python run_kiosk.py --verify-audit-chain

# Export audit chain
python run_kiosk.py --export-audit-chain audit_export.json

# Generate compliance report
python run_kiosk.py --compliance-report compliance.json

# View deployment history
python run_kiosk.py --deployment-history
```

---

## 🔍 Troubleshooting

### Issue: "Module not found" errors

**Solution:**
```powershell
# Ensure you're in the kiosk directory
cd "c:\Users\Rajesh\Documents\hardening_tool(Nogap)\NOGap\nogap-workspace\kiosk"

# Reinstall dependencies
pip install -r requirements.txt
```

---

### Issue: "Permission denied" on key files

**Solution:**
```powershell
# Fix file permissions
python run_kiosk.py --fix-permissions

# Or manually (PowerShell):
icacls "data\keystore\private_key.enc" /inheritance:r /grant:r "$($env:USERNAME):(R,W)"
```

---

### Issue: SSH connection failures

**Solution:**
```powershell
# Test connectivity
python run_kiosk.py --test-connectivity

# Check SSH key (Linux)
ls ~/.ssh/id_rsa

# Verify SSH config
python run_kiosk.py --test-ssh web01
```

---

### Issue: WinRM connection failures

**Solution:**
```powershell
# Verify WinRM is enabled on target
# On target Windows machine:
winrm quickconfig

# Test WinRM connectivity
python run_kiosk.py --test-winrm win01

# Check TLS certificate (required for HTTPS)
python run_kiosk.py --test-tls-winrm win01
```

---

### Issue: Signature verification failures

**Solution:**
```powershell
# Verify trusted keys are loaded
cat config/trusted_keys.json

# Re-verify USB manually
python -c "from src.usb_import import USBImporter; importer = USBImporter('data', 'config/trusted_keys.json', 'data/kiosk.db'); print(importer.import_from_usb('D:/'))"

# Check manifest signature file exists
ls D:\manifest.yaml.sig
```

---

## 📖 Detailed Documentation

For comprehensive documentation, see:

- **README.md** - Project overview
- **PROJECT_SUMMARY.md** - Complete implementation summary
- **OPERATOR.md** - Operator manual (1,350 lines)
- **docs/ARCHITECTURE.md** - System architecture
- **docs/RUNNERS.md** - Runner interface guide
- **docs/EVIDENCE.md** - Evidence collection guide
- **docs/KEY_MANAGEMENT.md** - Key management guide
- **STAGE*_COMPLETE.md** - Stage-by-stage implementation details

---

## 🎯 Complete Workflow Example

Here's a complete end-to-end workflow:

```powershell
# 1. Setup (first time only)
pip install -r requirements.txt
python run_kiosk.py --generate-keypair

# 2. Import host inventory
python run_kiosk.py --import-hosts example_hosts.csv
python run_kiosk.py --test-connectivity

# 3. Import policy pack from USB-A
python run_kiosk.py --import-usb D:\

# 4. Deploy to all hosts
python run_kiosk.py --push policy-v1.0.0 1.0.0

# 5. Verify evidence
python run_kiosk.py --generate-summary
python run_kiosk.py --verify-audit-chain

# 6. Export to USB-B for dashboard
python run_kiosk.py --export-usb-b E:\

# 7. View compliance report
python run_kiosk.py --compliance-report compliance.json
cat compliance.json
```

**Total Time:** ~45 minutes (for 100 hosts)

---

## 🔐 Security Checklist

Before deploying to production:

- [ ] Generate unique kiosk key pair
- [ ] Set strong passphrase (12+ characters)
- [ ] Verify file permissions (0600 on sensitive files)
- [ ] Load authority public keys in `config/trusted_keys.json`
- [ ] Test USB import with test policy pack
- [ ] Test connectivity to all target hosts
- [ ] Enable TLS for WinRM (port 5986)
- [ ] Verify audit chain after each deployment
- [ ] Backup encryption keys to secure location
- [ ] Document key rotation schedule (90 days)

---

## 🆘 Getting Help

**Documentation:**
- `docs/` directory - Technical documentation
- `OPERATOR.md` - Operator procedures
- `PROJECT_SUMMARY.md` - Complete project overview

**Troubleshooting:**
- See OPERATOR.md Section 7 (7 common failure scenarios)
- Check logs: `data/logs/kiosk.log`
- Verify audit chain: `python run_kiosk.py --verify-audit-chain`

**Testing:**
- Run tests: `pytest tests/ -v`
- Check coverage: `pytest tests/ --cov=src --cov-report=html`

---

## 🎉 You're Ready!

The NOGap Kiosk is now configured and ready to use. Start with:

```powershell
# Quick test
python run_kiosk.py --help
python run_kiosk.py --list-hosts
```

For production deployment, follow the **Complete Workflow Example** above and refer to **OPERATOR.md** for detailed procedures.

---

**END OF QUICK START GUIDE**
