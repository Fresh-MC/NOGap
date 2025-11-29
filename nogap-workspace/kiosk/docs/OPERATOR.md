# NOGap Kiosk Operator Manual

**Version:** 1.0  
**Last Updated:** November 29, 2025  
**Audience:** Kiosk Operators, System Administrators

---

## Table of Contents

1. [Introduction](#introduction)
2. [Pre-Run Checklist](#pre-run-checklist)
3. [Physical Security](#physical-security)
4. [Key Management](#key-management)
5. [Operational Procedures](#operational-procedures)
6. [Emergency Rollback](#emergency-rollback)
7. [Troubleshooting](#troubleshooting)
8. [Audit and Compliance](#audit-and-compliance)
9. [Maintenance](#maintenance)
10. [Appendix](#appendix)

---

## Introduction

The NOGap kiosk is an air-gapped deployment system designed to securely deploy packages to isolated network segments. This manual provides comprehensive guidance for operators responsible for:

- Preparing and validating USB drives
- Executing deployments
- Handling security incidents
- Maintaining system integrity

### System Overview

```
┌─────────────┐      ┌──────────────┐      ┌───────────────┐
│   USB-A     │─────▶│  Kiosk       │─────▶│  Target Hosts │
│  (Import)   │      │  (Deploy)    │      │  (Linux/Win)  │
└─────────────┘      └──────────────┘      └───────────────┘
                            │
                            ▼
                     ┌──────────────┐
                     │   USB-B      │
                     │  (Export)    │
                     └──────────────┘
                            │
                            ▼
                     ┌──────────────┐
                     │  Dashboard   │
                     │  (Review)    │
                     └──────────────┘
```

### Roles and Responsibilities

- **Operator**: Executes deployments, manages USB drives, monitors progress
- **Security Officer**: Reviews audit logs, validates signatures, handles incidents
- **System Administrator**: Maintains kiosk, manages keys, performs troubleshooting

---

## Pre-Run Checklist

### Before Starting Deployment

Complete this checklist **before every deployment operation**:

#### Environment Verification

- [ ] **Secure Area**: Kiosk is in a physically secure location
- [ ] **Clean Desk**: No unauthorized materials on operator desk
- [ ] **Privacy**: No unauthorized personnel can observe the screen
- [ ] **Surveillance**: Security cameras are operational
- [ ] **Logging**: Audit logging is enabled and functioning

#### Hardware Status

- [ ] **Kiosk Power**: System powered on and displays normal status
- [ ] **Network Status**: Verify target network connectivity
- [ ] **USB Ports**: USB ports are accessible and functional
- [ ] **Storage Space**: Sufficient disk space available (check `/var/nogap/`)
- [ ] **Time Sync**: System clock is accurate (critical for timestamps)

#### USB Drive Preparation

**USB-A (Import Drive):**
- [ ] Drive label: "USB-A - DEPLOYMENT"
- [ ] Contains `manifest.yaml` with valid signature
- [ ] Contains `packages/` directory with all required packages
- [ ] Contains `signature.asc` file
- [ ] Drive is read-only (physical write-protect switch enabled)
- [ ] Drive integrity verified (no physical damage)

**USB-B (Export Drive):**
- [ ] Drive label: "USB-B - REPORTS"
- [ ] Drive is empty or contains only previous reports
- [ ] Drive is writable (write-protect switch disabled)
- [ ] Sufficient free space (at least 500 MB recommended)

#### Key Management

- [ ] Kiosk private key is loaded and accessible
- [ ] Passphrase is available (in secure password manager or sealed envelope)
- [ ] Public key of authority is available for manifest verification
- [ ] Key expiration dates verified (keys not expired)
- [ ] HSM is online (if using hardware security module)

#### Target Hosts

- [ ] Target host list verified against deployment manifest
- [ ] Host credentials are current and valid
- [ ] Hosts are powered on and accessible
- [ ] No conflicting deployments are in progress
- [ ] Maintenance windows are scheduled (if required)

#### Documentation

- [ ] Deployment authorization form signed
- [ ] Change control ticket number recorded
- [ ] Emergency contact list updated
- [ ] Rollback procedures reviewed

---

## Physical Security

### Facility Requirements

#### Secure Room

The kiosk must be operated in a **secure room** with:

- **Access Control**: Badge/biometric access with audit logging
- **Surveillance**: Video recording with 90-day retention
- **Alarms**: Intrusion detection with immediate notification
- **Fire Suppression**: Appropriate fire suppression system
- **Environmental Monitoring**: Temperature, humidity, water detection

#### Operator Station

- **Clean Desk Policy**: No personal devices, notes, or unauthorized materials
- **Privacy Screen**: Monitor privacy filter to prevent shoulder surfing
- **Cable Management**: USB cables secured to prevent tampering
- **Logging**: All operator actions logged with timestamps

### USB Drive Handling

#### Chain of Custody

**For USB-A (Import):**
1. Receive drive from authorized courier in sealed envelope
2. Verify seal integrity before opening
3. Log receipt in custody log with:
   - Date/time received
   - Courier name and signature
   - Seal number
   - Drive serial number
4. Perform virus scan before insertion
5. Insert into kiosk and verify signature
6. After import, remove and return to secure storage
7. Log return to custody

**For USB-B (Export):**
1. Use fresh, factory-sealed drive when possible
2. Label with deployment ID and timestamp
3. After export, remove and place in sealed envelope
4. Log transfer in custody log
5. Hand to authorized courier with signature acknowledgment
6. Retain copy of custody log with deployment records

#### Storage Security

**When Not in Use:**
- Store USB drives in locked safe or HSM-controlled cage
- Maintain separate storage for USB-A and USB-B
- Restrict access to authorized operators only
- Log all safe access with timestamps

**Drive Retirement:**
- Physically destroy drives after expiration (typically 90 days)
- Use certified data destruction service
- Retain destruction certificates for audit
- Update asset inventory

### Tamper Detection

**Before Each Use:**
- Inspect USB drives for physical damage or modifications
- Check for unauthorized stickers or labels
- Verify drive serial numbers against custody log
- Scan for malware using approved anti-virus software

**If Tampering Suspected:**
1. **DO NOT INSERT** the drive into the kiosk
2. Isolate the drive in anti-static bag
3. Notify security officer immediately
4. Complete incident report
5. Initiate chain-of-custody investigation

---

## Key Management

### Key Types and Purposes

The NOGap system uses the following keys:

| Key Type | Purpose | Storage Location | Rotation Period |
|----------|---------|------------------|-----------------|
| Kiosk Private Key | Sign evidence and reports | `/data/keystore/kiosk_private_key.enc` | 90 days |
| Kiosk Public Key | Verify kiosk signatures | `/data/keystore/kiosk_public_key.pem` | 90 days |
| Authority Public Key | Verify manifest signatures | `/config/trusted_keys.json` | 365 days |
| TLS Certificate | Secure WinRM connections | `/data/keystore/tls_cert.pem` | 365 days |

### Key Loading Procedure

**At Shift Start:**

1. **Verify Identity**:
   ```bash
   # Authenticate to the kiosk
   sudo -u kiosk bash
   ```

2. **Load Kiosk Private Key**:
   ```bash
   cd /opt/nogap/kiosk
   
   # Option 1: Use environment variable (preferred for automation)
   export KIOSK_KEY_PASSPHRASE="<passphrase>"
   python src/keys.py load
   
   # Option 2: Interactive prompt (preferred for manual operation)
   python src/keys.py load --interactive
   ```

3. **Verify Key Loaded**:
   ```bash
   python src/keys.py info
   ```
   
   Expected output:
   ```
   ✓ Key loaded successfully
   Key ID: kiosk-key-2025-11-29
   Fingerprint: ed25519:abc123...
   Loaded at: 2025-11-29 09:00:00 UTC
   Expires at: 2026-02-27 09:00:00 UTC
   ```

4. **Verify Audit Chain**:
   ```bash
   python src/keys.py verify
   ```
   
   Expected output:
   ```
   ✓ Audit chain valid
   ✓ No tampering detected
   Last event: key_loaded at 2025-11-29 09:00:00 UTC
   ```

### Passphrase Management

#### Storage Options

**Option 1: Sealed Envelope (High Security)**
- Passphrase printed on paper
- Sealed in tamper-evident envelope
- Stored in safe with dual-custody
- Operator retrieves at shift start, returns at shift end

**Option 2: Password Manager (Medium Security)**
- Passphrase stored in enterprise password manager (e.g., HashiCorp Vault)
- Retrieved via authenticated API call
- MFA required for retrieval
- Access logged and monitored

**Option 3: HSM (Highest Security)**
- Passphrase derived from HSM
- HSM requires operator PIN + security officer PIN
- Passphrase never leaves HSM
- All operations logged

#### Passphrase Rotation

**Rotate passphrase every 90 days or immediately if compromised:**

1. Generate new key pair:
   ```bash
   python src/keys.py rotate --backup
   ```

2. Update passphrase in secure storage (safe, password manager, or HSM)

3. Notify all operators of new passphrase

4. Verify old key backed up:
   ```bash
   ls /data/keystore/backups/
   ```

5. Update deployment documentation

### Key Verification

**Before Every Deployment:**

1. Verify kiosk public key fingerprint:
   ```bash
   python src/keys.py info | grep Fingerprint
   ```

2. Compare against authorized fingerprint list (printed on laminated card)

3. Verify authority public key:
   ```bash
   cat /config/trusted_keys.json | jq '.keys[] | select(.enabled==true)'
   ```

4. Ensure no expired keys in trusted list

---

## Operational Procedures

### Standard Deployment Workflow

#### Step 1: Preparation (15 minutes)

1. Complete [Pre-Run Checklist](#pre-run-checklist)
2. Load kiosk private key with passphrase
3. Review deployment manifest:
   ```bash
   cd /opt/nogap/kiosk
   python src/cli.py manifest show /media/usb-a/manifest.yaml
   ```
4. Verify target hosts are accessible:
   ```bash
   python src/cli.py hosts check
   ```

#### Step 2: Import from USB-A (5 minutes)

1. Insert USB-A into kiosk USB port

2. Verify drive mounted:
   ```bash
   lsblk | grep sda1
   mount | grep /media/usb-a
   ```

3. Import and verify manifest:
   ```bash
   python src/cli.py import --usb /media/usb-a --verify-signature
   ```
   
   Expected output:
   ```
   ✓ Manifest imported: deployment-2025-11-29
   ✓ Signature valid
   ✓ 3 target hosts
   ✓ 5 packages (total size: 250 MB)
   ```

4. Review imported packages:
   ```bash
   python src/cli.py packages list
   ```

5. Safely remove USB-A:
   ```bash
   umount /media/usb-a
   ```
   
   **Return USB-A to secure storage immediately**

#### Step 3: Execute Deployment (30-60 minutes)

1. Start deployment:
   ```bash
   python src/cli.py deploy --manifest deployment-2025-11-29 --parallel
   ```

2. Monitor progress:
   ```bash
   # In another terminal
   python src/cli.py status --watch
   ```
   
   Output shows real-time progress:
   ```
   Deployment: deployment-2025-11-29
   Status: IN_PROGRESS
   Progress: 2/3 hosts (66%)
   
   linux-host-01: SUCCESS (nginx installed)
   linux-host-02: IN_PROGRESS (installing apache...)
   windows-host-01: PENDING
   ```

3. Handle errors (if any):
   - Review error messages in real-time output
   - Consult [Troubleshooting](#troubleshooting) section
   - Decide to continue or abort:
     ```bash
     # Continue with remaining hosts
     python src/cli.py deploy --continue
     
     # Abort and rollback
     python src/cli.py deploy --abort --rollback
     ```

4. Wait for completion:
   - All hosts deployed, or
   - Deployment aborted due to error

#### Step 4: Collect Evidence (5 minutes)

1. Collect deployment evidence:
   ```bash
   python src/cli.py evidence collect --deployment deployment-2025-11-29
   ```

2. Verify evidence integrity:
   ```bash
   python src/cli.py evidence verify
   ```
   
   Expected output:
   ```
   ✓ Evidence collected from 3 hosts
   ✓ All signatures valid
   ✓ Chain of custody intact
   ✓ Timestamps valid
   ```

3. Sign evidence with kiosk key:
   ```bash
   python src/cli.py evidence sign
   ```

#### Step 5: Generate Report (5 minutes)

1. Generate deployment report:
   ```bash
   python src/cli.py report generate --deployment deployment-2025-11-29
   ```

2. Review report summary:
   ```bash
   python src/cli.py report show
   ```
   
   Output:
   ```
   Deployment Report: deployment-2025-11-29
   Status: SUCCESS
   Start: 2025-11-29 10:00:00 UTC
   End: 2025-11-29 10:45:00 UTC
   Duration: 45 minutes
   
   Hosts:
   ✓ linux-host-01: SUCCESS (5 packages)
   ✓ linux-host-02: SUCCESS (5 packages)
   ✓ windows-host-01: SUCCESS (3 packages)
   
   Evidence:
   ✓ 3 signed evidence files
   ✓ Chain of custody complete
   ```

3. Sign report with kiosk key:
   ```bash
   python src/cli.py report sign
   ```

#### Step 6: Export to USB-B (5 minutes)

1. Insert USB-B into kiosk

2. Verify drive mounted:
   ```bash
   lsblk | grep sdb1
   mount | grep /media/usb-b
   ```

3. Export report and evidence:
   ```bash
   python src/cli.py export --usb /media/usb-b --deployment deployment-2025-11-29
   ```
   
   Expected output:
   ```
   ✓ Exported report.json
   ✓ Exported evidence.json
   ✓ Exported audit_chain.json
   ✓ All files signed and verified
   ```

4. Verify exported files:
   ```bash
   ls -lh /media/usb-b/
   ```
   
   Expected files:
   ```
   -rw-r--r-- 1 kiosk kiosk  125K Nov 29 10:50 report.json
   -rw-r--r-- 1 kiosk kiosk  250K Nov 29 10:50 evidence.json
   -rw-r--r-- 1 kiosk kiosk   10K Nov 29 10:50 audit_chain.json
   -rw-r--r-- 1 kiosk kiosk   512 Nov 29 10:50 signature.asc
   ```

5. Safely remove USB-B:
   ```bash
   umount /media/usb-b
   ```
   
   **Transfer USB-B to authorized courier immediately**

#### Step 7: Cleanup (5 minutes)

1. Clear temporary files:
   ```bash
   python src/cli.py cleanup --deployment deployment-2025-11-29
   ```

2. Unload kiosk private key:
   ```bash
   python src/keys.py unload
   ```

3. Log completion in operational log

4. Update deployment tracking system

### Deployment Timing

**Expected Duration:**
- Preparation: 15 minutes
- Import: 5 minutes
- Deployment: 30-60 minutes (depends on host count and package size)
- Evidence Collection: 5 minutes
- Report Generation: 5 minutes
- Export: 5 minutes
- Cleanup: 5 minutes

**Total: 70-105 minutes per deployment**

---

## Emergency Rollback

### When to Perform Rollback

Initiate emergency rollback if:

- Deployment caused system instability or failures
- Wrong packages deployed to production hosts
- Security vulnerability discovered in deployed packages
- Regulatory compliance requires immediate reversal
- Operator error detected during deployment

### Rollback Procedure

#### Immediate Rollback (During Deployment)

If deployment is still in progress:

1. **Abort deployment**:
   ```bash
   python src/cli.py deploy --abort
   ```

2. **Confirm abort**:
   ```
   WARNING: This will stop all in-progress deployments.
   Hosts that have not started will not be affected.
   Hosts currently deploying will be rolled back.
   
   Continue? [y/N]: y
   ```

3. **Monitor rollback**:
   ```bash
   python src/cli.py status --watch
   ```

4. **Verify rollback complete**:
   ```bash
   python src/cli.py rollback verify
   ```

#### Post-Deployment Rollback

If deployment has completed:

1. **Identify deployment ID**:
   ```bash
   python src/cli.py deployments list
   ```

2. **Initiate rollback**:
   ```bash
   python src/cli.py rollback --deployment <deployment-id>
   ```
   
   Example:
   ```bash
   python src/cli.py rollback --deployment deployment-2025-11-29
   ```

3. **Confirm rollback**:
   ```
   WARNING: This will rollback deployment-2025-11-29 on 3 hosts:
   - linux-host-01
   - linux-host-02
   - windows-host-01
   
   Original state will be restored from snapshot.
   
   Continue? [y/N]: y
   ```

4. **Monitor rollback progress**:
   ```bash
   Rollback: deployment-2025-11-29
   Status: IN_PROGRESS
   Progress: 1/3 hosts (33%)
   
   linux-host-01: SUCCESS (restored to snapshot-2025-11-28)
   linux-host-02: IN_PROGRESS (restoring packages...)
   windows-host-01: PENDING
   ```

5. **Verify rollback**:
   ```bash
   python src/cli.py rollback verify --deployment deployment-2025-11-29
   ```
   
   Expected output:
   ```
   ✓ Rollback completed successfully
   ✓ All hosts restored to previous state
   ✓ Packages verified against snapshot
   ✓ System stability confirmed
   ```

### Partial Rollback

To rollback specific hosts only:

```bash
python src/cli.py rollback --deployment deployment-2025-11-29 --hosts linux-host-01,windows-host-01
```

### Rollback Verification

**After rollback, verify:**

1. **Package State**:
   ```bash
   python src/cli.py verify packages --hosts linux-host-01
   ```

2. **System Services**:
   ```bash
   python src/cli.py verify services --hosts linux-host-01
   ```

3. **Configuration Files**:
   ```bash
   python src/cli.py verify config --hosts linux-host-01
   ```

4. **Connectivity**:
   ```bash
   python src/cli.py hosts check --hosts linux-host-01
   ```

### Rollback Documentation

**After rollback, document:**
- Rollback initiation time
- Reason for rollback
- Affected hosts
- Rollback completion time
- Verification results
- Incident report number
- Follow-up actions required

---

## Troubleshooting

### Common Failures and Solutions

#### 1. Connectivity Issues

**Symptom:** Cannot connect to target host

**Possible Causes:**
- Network connectivity failure
- Firewall blocking connection
- Host powered off or unreachable
- Invalid credentials

**Troubleshooting Steps:**

1. **Verify network connectivity**:
   ```bash
   ping <host-ip>
   ```
   
   If ping fails:
   - Check physical network cables
   - Verify switch/router configuration
   - Confirm host is powered on

2. **Test SSH/WinRM connectivity**:
   
   For Linux hosts (SSH):
   ```bash
   ssh <username>@<host-ip> -p 22
   ```
   
   For Windows hosts (WinRM):
   ```bash
   python -c "import winrm; s = winrm.Session('<host-ip>', auth=('<username>', '<password>')); print(s.run_cmd('ipconfig'))"
   ```

3. **Verify credentials**:
   ```bash
   python src/cli.py hosts test-auth --host <hostname>
   ```

4. **Check firewall rules**:
   
   Linux (iptables):
   ```bash
   ssh <host> "sudo iptables -L -n | grep 22"
   ```
   
   Windows (PowerShell):
   ```powershell
   Get-NetFirewallRule -DisplayName "*WinRM*" | Select-Object DisplayName,Enabled,Direction
   ```

5. **Verify host configuration**:
   ```bash
   python src/cli.py hosts diagnose --host <hostname>
   ```

**Resolution:**
- Fix network connectivity
- Update firewall rules
- Verify credentials in `/config/hosts.yaml`
- Retry deployment with `--retry` flag

---

#### 2. Permission Denied

**Symptom:** "Permission denied" error during package installation

**Possible Causes:**
- Insufficient user privileges
- SELinux/AppArmor blocking operation
- File permissions incorrect
- Sudo access not configured

**Troubleshooting Steps:**

1. **Verify sudo access**:
   ```bash
   ssh <host> "sudo -n whoami"
   ```
   
   Expected output: `root`
   
   If fails, configure sudo:
   ```bash
   echo "<username> ALL=(ALL) NOPASSWD:ALL" | sudo tee /etc/sudoers.d/kiosk-deploy
   ```

2. **Check SELinux status** (Linux):
   ```bash
   ssh <host> "getenforce"
   ```
   
   If enforcing, temporarily set to permissive:
   ```bash
   ssh <host> "sudo setenforce 0"
   ```
   
   **Note:** Consult security policy before disabling SELinux

3. **Verify file permissions**:
   ```bash
   ssh <host> "ls -lZ /opt/packages/"
   ```
   
   Fix permissions:
   ```bash
   ssh <host> "sudo chmod 755 /opt/packages && sudo chown -R root:root /opt/packages"
   ```

4. **Check AppArmor** (Ubuntu/Debian):
   ```bash
   ssh <host> "sudo aa-status"
   ```

**Resolution:**
- Grant sudo access to deployment user
- Update SELinux/AppArmor policies
- Fix file permissions
- Use elevated privileges during deployment

---

#### 3. Signature Mismatch

**Symptom:** "Invalid signature" or "Signature verification failed"

**Possible Causes:**
- Manifest tampered with
- Wrong public key used for verification
- Expired key
- Corrupted manifest file

**Troubleshooting Steps:**

1. **Verify public key fingerprint**:
   ```bash
   python src/keys.py info --key /config/trusted_keys/authority_public_key.pem
   ```
   
   Compare fingerprint against authorized list

2. **Re-verify manifest signature**:
   ```bash
   python src/cli.py manifest verify --manifest /media/usb-a/manifest.yaml --key /config/trusted_keys/authority_public_key.pem
   ```

3. **Check key expiration**:
   ```bash
   python src/keys.py info --key /config/trusted_keys/authority_public_key.pem | grep Expires
   ```

4. **Verify manifest integrity**:
   ```bash
   sha256sum /media/usb-a/manifest.yaml
   ```
   
   Compare hash against known-good manifest hash

5. **Inspect manifest contents**:
   ```bash
   cat /media/usb-a/manifest.yaml
   ```
   
   Look for:
   - Missing signature field
   - Malformed YAML
   - Unexpected content

**Resolution:**
- **If key expired:** Obtain new public key from authority
- **If manifest tampered:** Reject USB-A, notify security officer, initiate investigation
- **If wrong key:** Use correct public key from `/config/trusted_keys/`
- **If corrupted:** Request new USB-A from authority

**CRITICAL:** Never bypass signature verification. If manifest cannot be verified, abort deployment and escalate to security officer.

---

#### 4. Package Checksum Mismatch

**Symptom:** "Package checksum does not match manifest"

**Possible Causes:**
- Package file corrupted during transfer
- Package tampered with
- Manifest contains incorrect hash
- Disk read error

**Troubleshooting Steps:**

1. **Verify package integrity**:
   ```bash
   sha256sum /media/usb-a/packages/<package-name>.tar.gz
   ```
   
   Compare against manifest hash

2. **Re-read package from USB**:
   ```bash
   umount /media/usb-a
   # Remove and reinsert USB-A
   mount /media/usb-a
   sha256sum /media/usb-a/packages/<package-name>.tar.gz
   ```

3. **Check USB drive health**:
   ```bash
   sudo smartctl -a /dev/sda
   ```

4. **Inspect package file**:
   ```bash
   file /media/usb-a/packages/<package-name>.tar.gz
   tar tzf /media/usb-a/packages/<package-name>.tar.gz | head
   ```

**Resolution:**
- **If USB corrupted:** Request new USB-A from authority
- **If package corrupted:** Do not deploy, notify security officer
- **If manifest incorrect:** Contact authority to verify correct hash
- **Never deploy packages with checksum mismatches**

---

#### 5. Deployment Timeout

**Symptom:** Deployment hangs or times out

**Possible Causes:**
- Large package taking too long to transfer
- Slow network connection
- Host overloaded
- Deployment timeout set too low

**Troubleshooting Steps:**

1. **Check deployment progress**:
   ```bash
   python src/cli.py status --detailed
   ```

2. **Increase timeout**:
   ```bash
   python src/cli.py deploy --timeout 3600  # 1 hour
   ```

3. **Monitor network bandwidth**:
   ```bash
   iftop -i <interface>
   ```

4. **Check host load**:
   ```bash
   ssh <host> "uptime && free -h && df -h"
   ```

**Resolution:**
- Increase deployment timeout in `/config/deployment.yaml`
- Transfer large packages during off-peak hours
- Reduce concurrent deployments
- Split large packages into smaller chunks

---

#### 6. TLS Certificate Errors (WinRM)

**Symptom:** "Certificate verification failed" or "SSL handshake error"

**Possible Causes:**
- Self-signed certificate not trusted
- Certificate expired
- Hostname mismatch
- Certificate chain incomplete

**Troubleshooting Steps:**

1. **Verify certificate**:
   ```bash
   openssl s_client -connect <host-ip>:5986 -showcerts
   ```

2. **Check certificate expiration**:
   ```bash
   openssl s_client -connect <host-ip>:5986 2>/dev/null | openssl x509 -noout -dates
   ```

3. **Trust self-signed certificate**:
   ```bash
   python src/cli.py winrm trust-cert --host <hostname>
   ```

4. **Disable certificate validation** (NOT RECOMMENDED):
   ```bash
   export KIOSK_WINRM_VERIFY_CERT=false
   python src/cli.py deploy
   ```
   
   **WARNING:** Only use for testing. Production deployments must verify certificates.

**Resolution:**
- Install valid certificate on Windows host
- Add CA certificate to kiosk trust store
- Update hostname in certificate to match actual hostname
- Renew expired certificates

---

#### 7. Insufficient Disk Space

**Symptom:** "No space left on device" during deployment

**Possible Causes:**
- Target host disk full
- Kiosk disk full
- Temporary files not cleaned up

**Troubleshooting Steps:**

1. **Check kiosk disk space**:
   ```bash
   df -h /var/nogap
   ```

2. **Check target host disk space**:
   ```bash
   ssh <host> "df -h"
   ```

3. **Clean up temporary files**:
   ```bash
   python src/cli.py cleanup --all
   ```

4. **Remove old deployments**:
   ```bash
   python src/cli.py deployments prune --older-than 90d
   ```

**Resolution:**
- Free up disk space on kiosk or target host
- Clean up old deployment artifacts
- Increase disk allocation
- Archive old logs and reports

---

### Escalation Procedures

#### Level 1: Operator

**Scope:** Common operational issues
- Connectivity problems
- Permission errors (resolvable with sudo)
- Deployment timeouts
- Log review

**Actions:**
- Follow troubleshooting steps in this manual
- Retry deployment with corrective actions
- Document issue and resolution

#### Level 2: System Administrator

**Scope:** System configuration issues
- Certificate management
- Key rotation
- Network configuration
- Host configuration changes

**Escalation Criteria:**
- Operator unable to resolve after 30 minutes
- Multiple hosts affected
- Requires system configuration changes

#### Level 3: Security Officer

**Scope:** Security-related issues
- Signature verification failures
- Tampered USB drives or packages
- Unauthorized access attempts
- Audit chain integrity issues

**Escalation Criteria:**
- Any security-related failure
- Suspected compromise
- Audit log anomalies

**Immediate Actions:**
1. Stop all deployments
2. Secure USB drives
3. Collect forensic evidence
4. Notify incident response team

---

## Audit and Compliance

### Audit Logging

All kiosk operations are logged to `/var/log/nogap/audit.log` with:
- Timestamp (UTC)
- Operator username
- Operation performed
- Target hosts
- Result (success/failure)
- HMAC signature for tamper detection

**View audit log**:
```bash
python src/cli.py audit show --last 100
```

**Verify audit chain integrity**:
```bash
python src/cli.py audit verify
```

Expected output:
```
✓ Audit chain valid
✓ No tampering detected
✓ HMAC chain intact
Last verified: 2025-11-29 10:00:00 UTC
```

### Compliance Reports

Generate compliance reports for auditors:

```bash
# Generate monthly report
python src/cli.py report compliance --month 2025-11

# Generate report for specific deployment
python src/cli.py report compliance --deployment deployment-2025-11-29

# Export to PDF
python src/cli.py report compliance --month 2025-11 --format pdf --output /tmp/compliance-report.pdf
```

### Data Retention

**Retention Periods:**
- Audit logs: 7 years
- Deployment reports: 3 years
- Evidence files: 3 years
- USB custody logs: 3 years
- Video surveillance: 90 days

**Backup Procedures:**
- Daily incremental backup to air-gapped storage
- Weekly full backup to encrypted archive
- Monthly offsite backup to secure facility

---

## Maintenance

### Daily Maintenance

- [ ] Review audit logs for anomalies
- [ ] Verify disk space availability
- [ ] Check system health:
  ```bash
  python src/cli.py health check
  ```
- [ ] Test host connectivity:
  ```bash
  python src/cli.py hosts check --all
  ```

### Weekly Maintenance

- [ ] Review and archive old deployment reports
- [ ] Verify backup integrity
- [ ] Update virus definitions
- [ ] Review custody logs
- [ ] Test emergency rollback procedures (drill)

### Monthly Maintenance

- [ ] Rotate kiosk keys (if due)
- [ ] Update trusted authority keys
- [ ] Review and update host credentials
- [ ] Audit user access lists
- [ ] Generate compliance reports
- [ ] Test disaster recovery procedures

### Quarterly Maintenance

- [ ] Security vulnerability scan
- [ ] Penetration testing
- [ ] Update system software
- [ ] Review and update documentation
- [ ] Conduct operator training refresher

---

## Appendix

### A. Command Quick Reference

```bash
# Key Management
python src/keys.py load                    # Load private key
python src/keys.py info                    # Show key info
python src/keys.py verify                  # Verify audit chain
python src/keys.py rotate                  # Rotate keys

# Deployment
python src/cli.py import --usb /media/usb-a  # Import from USB-A
python src/cli.py deploy                   # Start deployment
python src/cli.py status --watch           # Monitor progress
python src/cli.py export --usb /media/usb-b  # Export to USB-B

# Rollback
python src/cli.py rollback --deployment <id>  # Rollback deployment

# Troubleshooting
python src/cli.py hosts check              # Check host connectivity
python src/cli.py diagnose                 # Run diagnostics
python src/cli.py audit show               # View audit log
```

### B. Emergency Contacts

| Role | Name | Phone | Email |
|------|------|-------|-------|
| Security Officer | [Name] | [Phone] | [Email] |
| System Administrator | [Name] | [Phone] | [Email] |
| Incident Response | [Team] | [Phone] | [Email] |
| Management | [Name] | [Phone] | [Email] |

### C. Glossary

- **Air-gapped**: Physically isolated network with no internet connectivity
- **Chain of Custody**: Documented chronological record of evidence handling
- **CAS**: Content-Addressed Storage - file storage indexed by content hash
- **Evidence**: Tamper-proof record of deployment operations
- **HSM**: Hardware Security Module - secure cryptographic key storage device
- **Manifest**: Signed document describing packages and deployment targets
- **TLS**: Transport Layer Security - cryptographic protocol for secure communication
- **WinRM**: Windows Remote Management - Microsoft's implementation of WS-Management

### D. Revision History

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 2025-11-29 | [Author] | Initial release |

---

**END OF OPERATOR MANUAL**
