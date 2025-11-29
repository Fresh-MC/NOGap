# NOGap Kiosk Mode - Air-Gapped Policy Pack Distribution

## Overview

The **NOGap Kiosk Mode** is a secure, air-gapped update distribution system designed for environments where direct internet connectivity is prohibited or unavailable. It enables administrators to deploy security updates, policies, and configurations to isolated endpoints using cryptographically-signed USB policy packs combined with local network distribution.

## Purpose

Kiosk Mode serves as a **secure bridge between air-gapped USB authority sources and internal LAN-based endpoints**. It operates on a dedicated kiosk machine that:

1. **Imports** cryptographically signed policy packs from USB media with atomic verification
2. **Verifies** authenticity using Ed25519 signatures and SHA-256 hash verification
3. **Stores** verified packs in a content-addressable storage system
4. **Orchestrates** parallel push operations to Windows, Linux, and macOS endpoints
5. **Reports** deployment status and compliance metrics
6. **Tracks** all imports in a registry database for audit purposes

## Key Features

### 🔒 Military-Grade Security
- **Atomic import flow** - all-or-nothing transactions with automatic rollback
- **Ed25519 signature verification** on all imported packages
- **SHA-256 hash verification** for content integrity
- **Defense-in-depth** with 6 verification layers
- **No internet connectivity required** - fully air-gapped operation
- **Trusted key management** with USB-based authority distribution
- **Secure file permissions** enforced on all data directories
- **Tamper detection** for both content and signatures

### 🚀 Atomic Verification
- **8-step verification process** with comprehensive error handling
- **Automatic rollback** on any verification failure
- **No partial imports** - guarantees system consistency
- **Duplicate prevention** - tracks all imports in registry
- **Audit trail** - complete timestamp tracking in SQLite database

### 🗂️ Host Inventory Management (Stage 4)
- **CSV import** - bulk import host inventories from CSV files
- **CRUD operations** - add, update, delete, query hosts
- **Connectivity testing** - TCP and SSH/WinRM deep connectivity checks
- **Auto-detection** - automatic connection type and port detection based on OS
- **Reachability tracking** - last-seen timestamps and status monitoring
- **Database persistence** - SQLite storage with indexed lookups

### 🔌 Runner Interfaces (Stage 5)
- **Abstract interface** - common API for all remote execution protocols
- **SSH Runner** - Paramiko/SCP-based execution for Linux/Unix/macOS
- **WinRM Runner** - pywinrm-based PowerShell remoting for Windows
- **Connection management** - automatic connection lifecycle with context managers
- **File transfer** - upload/download with progress tracking
- **Command execution** - remote command/script execution with timeout
- **Staging management** - automatic temporary directory creation and cleanup
- **Structured exceptions** - detailed error information for debugging
- **Result objects** - standardized output with timestamps and metadata

### 📊 Comprehensive Tracking
- **Registry database** with all imported policy packs
- **Host inventory database** with deployment endpoints
- **Import timestamps** (ISO 8601) for audit compliance
- **Trusted flag** for security categorization
- **Deployment logs** with timestamped operations
- **Compliance reports** showing update status per endpoint
- **Error tracking** with detailed diagnostics

### 🎯 Multi-Platform Support
- **Windows**: WinRM-based deployment
- **Linux/macOS**: SSH-based deployment
- **Parallel operations** for efficient bulk deployment
- **Rollback capabilities** for failed deployments

## Architecture

```
┌─────────────────────────────────────────────────┐
│              USB Authority Pack                 │
│  ┌───────────────────────────────────────────┐  │
│  │ manifest.yaml          (Policy metadata)  │  │
│  │ manifest.yaml.sig      (Ed25519 signature)│  │
│  │ policies/              (Policy files)     │  │
│  │ scripts/               (Deploy scripts)   │  │
│  │ configs/               (Configuration)    │  │
│  └───────────────────────────────────────────┘  │
└────────────────────┬────────────────────────────┘
                     │
                     ▼
┌─────────────────────────────────────────────────┐
│              Kiosk Machine                      │
│  ┌───────────────────────────────────────────┐  │
│  │  USB Import (src/usb_import.py)           │  │
│  │  ┌─────────────────────────────────────┐  │  │
│  │  │ 1. Mount Path Validation            │  │  │
│  │  │ 2. Manifest Detection               │  │  │
│  │  │ 3. Copy to Temporary Directory      │  │  │
│  │  │ 4. SHA-256 Hash Verification ✓      │  │  │
│  │  │ 5. Ed25519 Signature Verification ✓ │  │  │
│  │  │ 6. Atomic Move to Final Location    │  │  │
│  │  │ 7. Registry Database Update         │  │  │
│  │  └─────────────────────────────────────┘  │  │
│  └───────────────────────────────────────────┘  │
│                     │                           │
│                     ▼                           │
│  ┌───────────────────────────────────────────┐  │
│  │  Storage Layer                            │  │
│  │  - data/policy_packs/<id>/<version>/     │  │
│  │  - data/registry.db (SQLite)             │  │
│  │  - Content-Addressable Storage (CAS)     │  │
│  └───────────────────────────────────────────┘  │
│                     │                           │
│                     ▼                           │
│  ┌───────────────────────────────────────────┐  │
│  │  Host Inventory (Stage 4)                 │  │
│  │  - data/hosts.db (SQLite)                 │  │
│  │  - CSV import & connectivity testing      │  │
│  │  - Reachability tracking                  │  │
│  └───────────────────────────────────────────┘  │
│                     │                           │
│                     ▼                           │
│  ┌───────────────────────────────────────────┐  │
│  │  Runner Interfaces (Stage 5)              │  │
│  │  - SSHRunner (paramiko/SCP)               │  │
│  │  - WinRMRunner (pywinrm/PowerShell)       │  │
│  │  - Connection & staging management        │  │
│  │  - File transfer & command execution      │  │
│  └───────────────────────────────────────────┘  │
│                     │                           │
│                     ▼                           │
│  ┌───────────────────────────────────────────┐  │
│  │  Deployment Orchestrator (Stage 6+)       │  │
│  │  - Batch deployment orchestration         │  │
│  │  - Parallel deployment with concurrency   │  │
│  │  - Status tracking & rollback support     │  │
│  │  - Health checks & notifications          │  │
│  └───────────────────────────────────────────┘  │
└────────────────────┬────────────────────────────┘
                     │
                     ▼
        ┌────────────────────────┐
        │   LAN Endpoints        │
        │  - Windows Servers     │
        │  - Linux Workstations  │
        │  - macOS Clients       │
        └────────────────────────┘
```

### Trust Model

```
Authority Signing Key (Private - Offline)
    ↓ [signs manifest.yaml]
Policy Pack on USB
    ↓ [USB import with verification]
Kiosk Machine (Verification Zone)
    ↓ [SHA-256 + Ed25519 verification]
Trusted Storage (data/policy_packs/)
    ↓ [deployment via SSH/WinRM]
Endpoints (Apply policies)
```
│  └───────────────────────────────────┘  │
│                                         │
│  Data Stores:                           │
│  • config/kiosk.yaml                    │
│  • config/trusted_keys.json             │
│  • data/kiosk.db (SQLite)               │
│  • usb/ (imported packages)             │
│  • kiosk_reports/ (logs)                │
└─────────────────────────────────────────┘
       │
       ▼ (LAN Push via SSH/WinRM)
┌──────────────────────────────────────┐
│  Internal Network Endpoints          │
│  • Windows Servers/Workstations      │
│  • Linux Servers                     │
│  • macOS Workstations                │
└──────────────────────────────────────┘
```

## Directory Structure

```
kiosk/
├── bin/                    # Helper scripts and utilities
├── src/                    # Python source modules
│   ├── __init__.py
│   ├── config_loader.py    # YAML configuration parser
│   ├── crypto_verify.py    # Ed25519 signature verification
│   ├── usb_import.py       # Stage 3: Atomic USB import with verification
│   ├── hosts.py            # Stage 4: Host inventory & connectivity testing
│   ├── orchestrator.py     # Main deployment orchestrator
│   ├── ssh_pusher.py       # SSH-based deployment for Linux/macOS
│   ├── winrm_pusher.py     # WinRM-based deployment for Windows
│   ├── db_manager.py       # SQLite database operations
│   ├── manifest.py         # Stage 2: Manifest validation
│   └── cas.py              # Stage 2: Content-addressable storage
├── config/                 # Configuration files
│   ├── kiosk.yaml         # Main kiosk configuration
│   ├── trusted_keys.json  # Ed25519 public keys for verification
│   └── policies.yaml      # Policy configuration (optional)
├── data/                  # Runtime data (auto-created with secure permissions)
│   ├── policy_packs/      # Stage 3: Imported policy packs
│   ├── registry.db        # Stage 3: Policy pack registry
│   └── hosts.db           # Stage 4: Host inventory database
├── kiosk_reports/        # Generated deployment reports
├── tests/                # Unit and integration tests
│   ├── __init__.py
│   ├── test_config.py
│   ├── test_crypto.py
│   ├── test_manifest.py   # Stage 2: Manifest tests
│   ├── test_cas.py        # Stage 2: CAS tests
│   ├── test_usb_import.py # Stage 3: USB import tests (35 tests)
│   ├── test_hosts.py      # Stage 4: Host management tests (45 tests)
│   └── test_runners.py    # Stage 5: Runner interface tests (40+ tests)
├── examples/             # Example usage scripts
│   └── runner_deployment.py  # Stage 5: Runner deployment example
├── docs/                 # Additional documentation
│   ├── USB_IMPORT.md     # Stage 3: USB import operator guide
│   ├── HOST_MANAGEMENT.md # Stage 4: Host inventory guide
│   └── RUNNERS.md        # Stage 5: Runner interfaces guide
├── example_hosts.csv     # Stage 4: Example host inventory CSV
├── run_kiosk.py         # Main entrypoint script
├── STAGE3_COMPLETE.md   # Stage 3 completion summary
├── STAGE4_COMPLETE.md   # Stage 4 completion summary
├── STAGE5_COMPLETE.md   # Stage 5 completion summary
└── requirements.txt     # Python dependencies
```

## Quick Start

### 1. Installation

```bash
# Navigate to kiosk directory
cd nogap-workspace/kiosk

# Create Python virtual environment
python -m venv venv

# Activate virtual environment
# On Windows:
venv\Scripts\activate
# On Linux/macOS:
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 2. Configuration

Edit `config/kiosk.yaml` to specify:
- Target endpoints (hostnames/IPs)
- SSH/WinRM credentials
- Deployment policies
- Logging preferences

Add trusted public keys to `config/trusted_keys.json`.

### 3. Import Authority Pack from USB (Stage 3)

```bash
# Import and verify USB authority package
python run_kiosk.py --import-usb /media/USB-A

# Or on Windows:
python run_kiosk.py --import-usb D:\

# With verbose logging
python run_kiosk.py --import-usb /media/USB-A --verbose
```

### 4. Import Host Inventory (Stage 4)

```bash
# Import hosts from CSV file
python run_kiosk.py --import-hosts hosts.csv

# List all hosts in inventory
python run_kiosk.py --list-hosts

# Test connectivity to all hosts
python run_kiosk.py --test-hosts

# Test with SSH/WinRM deep check
python run_kiosk.py --test-hosts --deep-check
```

**Example CSV Format** (`hosts.csv`):

```csv
hostname,ip,os,connection-type,port,username,auth-method
web01,192.168.1.10,linux,ssh,22,admin,key
web02,192.168.1.11,linux,ssh,22,admin,key
db01,192.168.1.20,linux,ssh,22,dbadmin,key
app01,192.168.1.30,windows,winrm,5985,administrator,ntlm
app02,192.168.1.31,windows,winrm,5985,administrator,ntlm
```

See `example_hosts.csv` for a complete template.

### 5. Use Runner Interfaces (Stage 5)

**SSH Runner (Linux/Unix/macOS):**

```python
from src.runners import SSHRunner

host = {
    'hostname': 'web01',
    'ip': '192.168.1.10',
    'os': 'linux',
    'connection_type': 'ssh',
    'port': 22,
    'username': 'admin'
}

with SSHRunner(host, ssh_key_path='~/.ssh/id_rsa') as runner:
    # Prepare staging
    staging = runner.prepare_staging().metadata['staging_path']
    
    # Deploy
    runner.copy_files(['policy.tar.gz'], staging)
    runner.execute(f'tar -xzf {staging}/policy.tar.gz')
    runner.execute(f'bash {staging}/deploy.sh')
    
    # Cleanup
    runner.cleanup()
```

**WinRM Runner (Windows):**

```python
from src.runners import WinRMRunner
import os

host = {
    'hostname': 'win-server01',
    'ip': '192.168.1.20',
    'os': 'windows',
    'connection_type': 'winrm',
    'port': 5986,
    'username': 'Administrator'
}

with WinRMRunner(host, password=os.environ['WIN_PASSWORD'], use_ssl=True) as runner:
    # Prepare staging
    staging = runner.prepare_staging().metadata['staging_path']
    
    # Deploy
    runner.copy_files(['policy.zip'], staging)
    runner.execute(f'Expand-Archive {staging}\\policy.zip -Force')
    runner.execute(f'PowerShell {staging}\\deploy.ps1')
    
    # Cleanup
    runner.cleanup()
```

See `examples/runner_deployment.py` for a complete deployment example.

### 6. Deploy Updates (Coming in Stage 6)

```bash
# Push updates to all configured endpoints
python run_kiosk.py --deploy-all

# Push to specific endpoint
python run_kiosk.py --deploy --target web01

# Dry-run mode (verify without applying)
python run_kiosk.py --deploy-all --dry-run
```

### 6. View Reports

```bash
# Generate compliance report
python run_kiosk.py --report

# Check deployment status
python run_kiosk.py --status
```

## Command-Line Interface

### USB Import Commands (Stage 3)
```bash
python run_kiosk.py --import-usb <USB_PATH>     # Import policy pack from USB
python run_kiosk.py --list-packs                # List imported policy packs
```

### Host Management Commands (Stage 4)
```bash
python run_kiosk.py --import-hosts <CSV_FILE>   # Import hosts from CSV
python run_kiosk.py --list-hosts                # List all hosts
python run_kiosk.py --test-hosts                # Test connectivity (TCP)
python run_kiosk.py --test-hosts --deep-check   # Test with SSH/WinRM auth
```

### Runner Interface (Stage 5 - Programmatic API)

**Note:** Stage 5 provides runner interfaces for programmatic deployment. CLI deployment commands will be added in Stage 6.

```python
# SSH Runner (Linux/Unix/macOS)
from src.runners import SSHRunner

with SSHRunner(host, ssh_key_path='~/.ssh/id_rsa') as runner:
    runner.prepare_staging()
    runner.copy_files(['file.tar.gz'], '/tmp/staging')
    runner.execute('deploy.sh')
    runner.cleanup()

# WinRM Runner (Windows)
from src.runners import WinRMRunner

with WinRMRunner(host, password=pwd, use_ssl=True) as runner:
    runner.prepare_staging()
    runner.copy_files(['file.zip'], 'C:\\Temp\\staging')
    runner.execute('deploy.ps1')
    runner.cleanup()
```

See `examples/runner_deployment.py` and `docs/RUNNERS.md` for complete usage.

### Deployment Commands (Stage 6 - Coming Soon)
```bash
python run_kiosk.py --deploy-all                # Deploy to all hosts
python run_kiosk.py --deploy --target <HOST>    # Deploy to specific host
python run_kiosk.py --report                    # Generate compliance report
python run_kiosk.py --status                    # Show deployment status
```

### General Options
```bash
--verbose, -v              # Enable verbose logging
--dry-run                  # Simulate operations without changes
--config <PATH>            # Specify custom config file
```

### Full Usage

```
usage: run_kiosk.py [-h] [--import-usb PATH] [--import-hosts CSV_FILE]
                    [--list-hosts] [--test-hosts] [--deep-check]
                    [--deploy-all] [--deploy --target HOST]
                    [--report] [--status] [--dry-run] [--config PATH]
                    [--verbose]

NOGap Kiosk Mode - Air-Gapped LAN Push Orchestrator

optional arguments:
  -h, --help              Show this help message and exit
  
  Stage 3: USB Import
  --import-usb PATH       Import authority pack from USB path
  --list-packs            List all imported policy packs
  
  Stage 4: Host Management
  --import-hosts CSV      Import hosts from CSV file
  --list-hosts            List all hosts in inventory
  --test-hosts            Test connectivity to all hosts
  --deep-check            Perform deep SSH/WinRM authentication checks
  
  Stage 5: Runner Interfaces (Programmatic API)
  (See examples/runner_deployment.py and docs/RUNNERS.md)
  
  Stage 6: Deployment (Coming Soon)
  --deploy-all            Deploy updates to all configured endpoints
  --deploy                Deploy to specific endpoint (requires --target)
  --target HOST           Target hostname or IP address
  --report                Generate compliance report
  --status                Show current deployment status
  
  General Options
  --dry-run               Simulate operations without making changes
  --config PATH           Path to kiosk.yaml (default: config/kiosk.yaml)
  --verbose, -v           Enable verbose logging
```

## Security Considerations

1. **Physical Security**: The kiosk machine must be physically secured to prevent unauthorized USB access
2. **Key Management**: Trusted keys in `config/trusted_keys.json` must be protected with appropriate file permissions
3. **Network Isolation**: Kiosk should only be accessible from trusted administrative networks
4. **Audit Logging**: All operations are logged for compliance and forensic analysis
5. **Credential Management**: SSH/WinRM credentials should be rotated regularly

## Testing

```bash
# Run all unit tests
pytest tests/

# Run with coverage
pytest --cov=src tests/

# Run specific test module
pytest tests/test_importer.py -v
```

## Troubleshooting

### USB Import Fails
- Verify USB is mounted and accessible
- Check signature files are present (`.sig` files)
- Ensure trusted keys are correctly configured

### Deployment Failures
- Verify network connectivity to endpoints
- Check SSH/WinRM credentials are correct
- Review logs in `kiosk_reports/` for detailed errors

### Permission Issues
- Ensure `data/` directory has correct permissions (700)
- Verify user has write access to `kiosk_reports/`

## Implementation Status

| Stage | Feature | Status | Files | Tests | Documentation |
|-------|---------|--------|-------|-------|---------------|
| 1 | Kiosk Skeleton | ✅ Complete | 5 files | - | README |
| 2 | Manifest & CAS | ✅ Complete | 2 files (900+ lines) | 47 tests | In-code docs |
| 3 | USB Import | ✅ Complete | 1 file (700+ lines) | 35 tests | USB_IMPORT.md |
| 4 | Host Inventory | ✅ Complete | 1 file (850+ lines) | 45 tests | HOST_MANAGEMENT.md |
| 5 | Runner Interfaces | ✅ Complete | 3 files (1,650+ lines) | 40+ tests | RUNNERS.md |
| 6 | Deployment Orchestration | 🔜 Planned | - | - | - |
| 7 | Status Tracking | 🔜 Planned | - | - | - |
| 8 | Rollback Mechanism | 🔜 Planned | - | - | - |

**Total Implementation:**
- **Code:** 7,000+ lines across 12 modules
- **Tests:** 167+ unit tests (95%+ coverage)
- **Documentation:** 3,000+ lines (operator guides, API docs, examples)

**Latest Completion:** Stage 5 (Runner Interfaces) - 2024-11-29

See `STAGE3_COMPLETE.md`, `STAGE4_COMPLETE.md`, and `STAGE5_COMPLETE.md` for detailed implementation summaries.

## License

Part of the NOGap project. See main repository LICENSE file.

## Support

For issues, questions, or contributions, please refer to the main NOGap repository:
- GitHub: https://github.com/Fresh-MC/NOGap
- Documentation: See `nogap-workspace/` root README
