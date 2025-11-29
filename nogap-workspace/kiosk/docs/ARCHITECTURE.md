# NOGap Kiosk Mode - Documentation

## Architecture Overview

The kiosk mode implements a secure air-gapped update distribution system with the following architecture:

### Components

1. **USB Importer** (`usb_importer.py`)
   - Detects and validates USB authority pack structure
   - Verifies Ed25519 signatures on all packages
   - Imports packages to local repository
   - Quarantines invalid packages

2. **Orchestrator** (`orchestrator.py`)
   - Manages deployment workflow
   - Schedules parallel deployments
   - Handles retries and failures
   - Logs all operations

3. **Deployment Pushers**
   - **SSH Pusher** (`ssh_pusher.py`): For Linux/macOS via SSH
   - **WinRM Pusher** (`winrm_pusher.py`): For Windows via WinRM

4. **Database Manager** (`db_manager.py`)
   - Tracks deployment history
   - Maintains endpoint status
   - Logs import operations

5. **Reporter** (`reporter.py`)
   - Generates compliance reports
   - Provides deployment statistics
   - Creates audit trail

### Security Model

- **Ed25519 Signatures**: All packages must be signed with trusted keys
- **Key Management**: Trusted keys stored in `config/trusted_keys.json`
- **Secure Permissions**: Data directory locked to owner-only (700)
- **Audit Logging**: All operations logged with timestamps

### Deployment Flow

```
1. USB Import
   └─> Verify signatures
       └─> Import to local repository
           └─> Log import operation

2. Deployment
   └─> Load configuration
       └─> Select enabled endpoints
           └─> Parallel deployment
               ├─> SSH (Linux/macOS)
               └─> WinRM (Windows)
                   └─> Log results
```

## Configuration Guide

See `config/kiosk.yaml` for full configuration options.

Key sections:
- **kiosk**: Kiosk identity and metadata
- **endpoints**: Target machines for deployment
- **deployment**: Parallelism and retry settings
- **security**: Signature verification rules

## Testing

Run the test suite:
```bash
pytest tests/ -v
```

Run with coverage:
```bash
pytest --cov=src --cov-report=html tests/
```

## Troubleshooting

### Import Fails
- Check USB is mounted and accessible
- Verify signature files exist (.sig)
- Ensure trusted keys are configured correctly

### Deployment Fails
- Check network connectivity to endpoints
- Verify SSH/WinRM credentials
- Review logs in `kiosk_reports/`

### Permission Errors
- Ensure user has write access to `data/` and `kiosk_reports/`
- On Unix: run `chmod 700 data/`
