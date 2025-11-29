# Host Inventory Management Guide

## Overview

The NOGap Kiosk host inventory system provides comprehensive host management capabilities for tracking and testing connectivity to deployment endpoints. This system supports:

- **CSV Import**: Bulk import hosts from CSV files
- **CRUD Operations**: Add, update, delete, and query hosts
- **Connectivity Testing**: TCP and deep SSH/WinRM connectivity checks
- **Database Persistence**: SQLite database for reliable host tracking
- **Audit Trail**: Last-seen timestamps and reachability status

## Table of Contents

1. [CSV Format](#csv-format)
2. [Importing Hosts](#importing-hosts)
3. [Managing Hosts](#managing-hosts)
4. [Connectivity Testing](#connectivity-testing)
5. [Database Schema](#database-schema)
6. [CLI Reference](#cli-reference)
7. [Programmatic Usage](#programmatic-usage)
8. [Troubleshooting](#troubleshooting)

---

## CSV Format

### Required Columns

The CSV file MUST contain these columns:

| Column | Description | Example |
|--------|-------------|---------|
| `hostname` | Unique host identifier | `web01` |
| `ip` | IPv4 address | `192.168.1.10` |
| `os` | Operating system | `linux`, `windows`, `macos`, `unix`, `other` |

### Optional Columns

| Column | Description | Default | Example |
|--------|-------------|---------|---------|
| `connection-type` | Connection method | `auto` | `ssh`, `winrm`, `auto` |
| `port` | Connection port | Auto-detect | `22`, `5985` |
| `username` | SSH/WinRM username | None | `admin` |
| `auth-method` | Authentication method | `auto` | `key`, `password`, `kerberos`, `ntlm`, `auto` |

### CSV Example

```csv
hostname,ip,os,connection-type,port,username,auth-method
web01,192.168.1.10,linux,ssh,22,admin,key
web02,192.168.1.11,linux,ssh,22,admin,key
db01,192.168.1.20,linux,ssh,22,dbadmin,key
app01,192.168.1.30,windows,winrm,5985,administrator,ntlm
app02,192.168.1.31,windows,winrm,5985,administrator,ntlm
cache01,192.168.1.40,linux,ssh,22,cache,key
```

### Auto-Detection Rules

When `connection-type` is set to `auto` or omitted:

- **Linux/macOS/Unix** → SSH (port 22)
- **Windows** → WinRM (port 5985)

When `port` is omitted:

- **SSH** → Port 22
- **WinRM** → Port 5985 (HTTP) or 5986 (HTTPS)

---

## Importing Hosts

### CLI Import

```bash
# Import hosts from CSV file
python run_kiosk.py --import-hosts hosts.csv

# With verbose logging
python run_kiosk.py --import-hosts hosts.csv --verbose
```

### Import Output

```
======================================================================
  IMPORTING HOSTS FROM CSV
======================================================================

CSV File: hosts.csv

Starting import...

======================================================================
  ✓ IMPORT SUCCESSFUL
======================================================================

Imported 10 hosts:

  ✓ web01                192.168.1.10    linux      ssh      port 22
  ✓ web02                192.168.1.11    linux      ssh      port 22
  ✓ db01                 192.168.1.20    linux      ssh      port 22
  ✓ app01                192.168.1.30    windows    winrm    port 5985

Hosts saved to database: data/hosts.db

Next steps:
  1. Review imported hosts: python run_kiosk.py --list-hosts
  2. Test connectivity:     python run_kiosk.py --test-hosts
```

### Import Validation

The import process validates:

✅ **Required fields**: hostname, ip, os  
✅ **IP address format**: Must be valid IPv4 (e.g., `192.168.1.10`)  
✅ **OS type**: Must be one of: `linux`, `windows`, `macos`, `unix`, `other`  
✅ **Connection type**: Must be one of: `ssh`, `winrm`, `auto`  
✅ **Port range**: Must be 1-65535  
✅ **Auth method**: Must be one of: `key`, `password`, `kerberos`, `ntlm`, `auto`

### Handling Import Errors

**Invalid rows are skipped** and reported in the output:

```
CSV import complete: 8 hosts imported, 2 errors

Import errors:
Row 5: Invalid IP address format: 999.999.999.999
Row 7: Invalid OS: freebsd. Valid options: linux, windows, macos, unix, other
```

---

## Managing Hosts

### List All Hosts

```bash
# List all hosts in inventory
python run_kiosk.py --list-hosts
```

**Output:**

```
======================================================================
  HOST INVENTORY
======================================================================

Total hosts: 10

Reachable:   8
Unreachable: 2

HOSTNAME             IP ADDRESS      OS         TYPE     PORT   STATUS
-------------------- --------------- ---------- -------- ------ ------------
app01                192.168.1.30    windows    winrm    5985   ✓ Reachable
app02                192.168.1.31    windows    winrm    5985   ✗ Unknown
backup01             192.168.1.60    linux      ssh      22     ✓ Reachable
cache01              192.168.1.40    linux      ssh      22     ✓ Reachable
db01                 192.168.1.20    linux      ssh      22     ✓ Reachable
db02                 192.168.1.21    linux      ssh      22     ✗ Unknown
web01                192.168.1.10    linux      ssh      22     ✓ Reachable
web02                192.168.1.11    linux      ssh      22     ✓ Reachable

Database: data/hosts.db
```

### Programmatic Host Management

```python
from src.hosts import HostManager

# Initialize manager
manager = HostManager(db_path="data/hosts.db")

# Add a host manually
host = manager.add_host({
    'hostname': 'new-server',
    'ip': '192.168.1.99',
    'os': 'linux',
    'connection_type': 'ssh',
    'port': 22,
    'username': 'admin',
    'auth_method': 'key'
})

# Get all hosts
hosts = manager.get_hosts()

# Get specific host
host = manager.get_host('web01')

# Delete a host
deleted = manager.delete_host('old-server')

# Filter reachable hosts
reachable = manager.get_hosts(filter_reachable=True)
unreachable = manager.get_hosts(filter_reachable=False)
```

---

## Connectivity Testing

### TCP Connectivity Test

Performs lightweight TCP connection test to the specified port:

```bash
# Test all hosts (TCP only)
python run_kiosk.py --test-hosts
```

**Output:**

```
======================================================================
  TESTING HOST CONNECTIVITY
======================================================================

Mode: TCP connectivity test

Testing 10 hosts...

======================================================================
  CONNECTIVITY TEST RESULTS
======================================================================

✓ app01                REACHABLE    [winrm]
✗ app02                UNREACHABLE
   → TCP connection failed to 192.168.1.31:5985
✓ backup01             REACHABLE    [ssh]
✓ cache01              REACHABLE    [ssh]
✓ db01                 REACHABLE    [ssh]
✗ db02                 UNREACHABLE
   → TCP connection failed to 192.168.1.21:22
✓ web01                REACHABLE    [ssh]
✓ web02                REACHABLE    [ssh]

======================================================================
  SUMMARY
======================================================================

Total hosts:      10
Reachable:        8
Unreachable:      2

⚠ 2 host(s) unreachable. Check network connectivity.
```

### Deep Connectivity Check

Performs SSH/WinRM protocol and authentication test (requires `paramiko` and `pywinrm`):

```bash
# Test with SSH/WinRM authentication
python run_kiosk.py --test-hosts --deep-check
```

**Deep Check Process:**

1. **TCP Connection**: Test if port is open
2. **Protocol Test**: Verify SSH/WinRM protocol is responding
3. **Auth Test**: Test authentication (without actual credentials - checks if auth mechanism is available)

### Install Deep Check Dependencies

```bash
# Install SSH support
pip install paramiko

# Install WinRM support
pip install pywinrm

# Install both
pip install paramiko pywinrm
```

### Programmatic Testing

```python
from src.hosts import HostManager

manager = HostManager(db_path="data/hosts.db")

# Test a specific host
host = manager.get_host('web01')
reachable, status, runner = manager.connectivity_test(host, deep_check=True)

if reachable:
    print(f"✓ {host['hostname']} is reachable via {runner}")
else:
    print(f"✗ {host['hostname']} failed: {status}")

# Test all hosts
results = manager.test_all_hosts(deep_check=False)

for hostname, (reachable, status, runner) in results.items():
    print(f"{'✓' if reachable else '✗'} {hostname}: {status}")
```

---

## Database Schema

### Hosts Table

```sql
CREATE TABLE hosts (
    hostname TEXT PRIMARY KEY,           -- Unique host identifier
    ip TEXT NOT NULL,                    -- IPv4 address
    os TEXT NOT NULL,                    -- Operating system
    connection_type TEXT NOT NULL,       -- Connection method (ssh, winrm)
    port INTEGER NOT NULL,               -- Connection port
    username TEXT,                       -- SSH/WinRM username
    auth_method TEXT,                    -- Authentication method
    last_seen TEXT,                      -- ISO timestamp of last successful contact
    reachable INTEGER DEFAULT 0,         -- 1 = reachable, 0 = unreachable/unknown
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_hosts_ip ON hosts(ip);
CREATE INDEX idx_hosts_reachable ON hosts(reachable);
```

### Database Location

- **Default**: `data/hosts.db`
- **Custom**: Can be specified via `db_path` parameter

### Querying the Database

```bash
# Query hosts directly
sqlite3 data/hosts.db "SELECT * FROM hosts"

# Count reachable hosts
sqlite3 data/hosts.db "SELECT COUNT(*) FROM hosts WHERE reachable = 1"

# Find Windows hosts
sqlite3 data/hosts.db "SELECT hostname, ip FROM hosts WHERE os = 'windows'"

# Get recently seen hosts
sqlite3 data/hosts.db "SELECT hostname, last_seen FROM hosts WHERE last_seen IS NOT NULL ORDER BY last_seen DESC"
```

---

## CLI Reference

### Full Command Reference

```bash
# Import hosts from CSV
python run_kiosk.py --import-hosts <csv_file>

# List all hosts
python run_kiosk.py --list-hosts

# Test connectivity (TCP only)
python run_kiosk.py --test-hosts

# Test connectivity (with SSH/WinRM deep check)
python run_kiosk.py --test-hosts --deep-check

# Enable verbose logging
python run_kiosk.py --import-hosts hosts.csv --verbose
```

### Exit Codes

| Code | Meaning |
|------|---------|
| `0` | Success (all hosts imported/tested successfully) |
| `1` | Failure (import error or hosts unreachable) |

---

## Programmatic Usage

### Example: Import and Test Workflow

```python
#!/usr/bin/env python3
from src.hosts import HostManager

def main():
    # Initialize manager
    manager = HostManager(db_path="data/hosts.db")
    
    # Import hosts from CSV
    print("Importing hosts...")
    imported = manager.import_hosts_csv("hosts.csv")
    print(f"Imported {len(imported)} hosts")
    
    # Test all hosts
    print("\nTesting connectivity...")
    results = manager.test_all_hosts(deep_check=False)
    
    reachable_count = sum(1 for r in results.values() if r[0])
    print(f"\nReachable: {reachable_count}/{len(results)}")
    
    # Get reachable hosts for deployment
    reachable_hosts = manager.get_hosts(filter_reachable=True)
    
    print("\nReady for deployment:")
    for host in reachable_hosts:
        print(f"  - {host['hostname']} ({host['ip']})")

if __name__ == '__main__':
    main()
```

### Example: Custom Connectivity Check

```python
from src.hosts import HostManager
import socket

def custom_check(host):
    """Custom connectivity check with extended timeout"""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(10)  # 10 second timeout
        result = sock.connect_ex((host['ip'], host['port']))
        sock.close()
        return result == 0
    except:
        return False

# Use custom check
manager = HostManager()
hosts = manager.get_hosts()

for host in hosts:
    if custom_check(host):
        print(f"✓ {host['hostname']} reachable")
    else:
        print(f"✗ {host['hostname']} unreachable")
```

---

## Troubleshooting

### Common Issues

#### 1. CSV Import Fails: "File not found"

**Symptoms:**
```
✗ CSV IMPORT ERROR: CSV file not found: hosts.csv
```

**Solution:**
- Verify the CSV file path is correct
- Use absolute paths: `python run_kiosk.py --import-hosts /full/path/to/hosts.csv`
- Check file permissions (must be readable)

#### 2. CSV Import: "Missing required fields"

**Symptoms:**
```
✗ CSV IMPORT ERROR: CSV missing required fields
```

**Solution:**
- Ensure CSV has header row
- Required columns: `hostname`, `ip`, `os`
- Check for typos in column names
- Use exact column names (case-sensitive)

#### 3. Validation Error: "Invalid IP address"

**Symptoms:**
```
✗ VALIDATION ERROR: Invalid IP address format: 999.999.999.999
```

**Solution:**
- Verify IP addresses are valid IPv4 (e.g., `192.168.1.10`)
- Check for typos in IP addresses
- Each octet must be 0-255

#### 4. All Hosts Show "Unreachable"

**Symptoms:**
- All hosts fail connectivity test
- TCP connection errors

**Solutions:**

1. **Check Network Connectivity:**
   ```bash
   # Test basic network connectivity
   ping 192.168.1.10
   
   # Test specific port
   telnet 192.168.1.10 22
   nc -zv 192.168.1.10 22
   ```

2. **Verify Firewall Rules:**
   - Ensure kiosk machine can reach target networks
   - Check that SSH (22) or WinRM (5985) ports are open

3. **Check Host Configuration:**
   - Verify IP addresses are correct
   - Ensure services (SSH/WinRM) are running on targets

#### 5. Deep Check Fails: "Library not available"

**Symptoms:**
```
TCP connection successful to 192.168.1.10:22 (deep check not available)
```

**Solution:**
```bash
# Install required libraries
pip install paramiko pywinrm

# Verify installation
python -c "import paramiko; import winrm; print('OK')"
```

#### 6. Database Error: "Permission denied"

**Symptoms:**
```
✗ DATABASE ERROR: Failed to initialize database: Permission denied
```

**Solution:**
- Ensure `data/` directory is writable
- Check file permissions: `chmod 755 data/`
- Verify disk space is available

#### 7. Import Continues with Errors

**Behavior:** Some hosts imported, others skipped

**Expected:** This is normal behavior - invalid rows are logged but don't stop import

**Action:** Review error messages and fix problematic rows in CSV

### Logging and Debugging

#### Enable Verbose Logging

```bash
python run_kiosk.py --import-hosts hosts.csv --verbose
python run_kiosk.py --test-hosts --deep-check --verbose
```

#### Check Log Files

```bash
# View recent logs
tail -n 100 kiosk_reports/kiosk.log

# Search for errors
grep ERROR kiosk_reports/kiosk.log

# Watch logs in real-time
tail -f kiosk_reports/kiosk.log
```

#### Database Debugging

```bash
# Verify database exists and has correct schema
sqlite3 data/hosts.db ".schema hosts"

# Check host count
sqlite3 data/hosts.db "SELECT COUNT(*) FROM hosts"

# View all hosts
sqlite3 data/hosts.db "SELECT * FROM hosts"

# Check for duplicates
sqlite3 data/hosts.db "SELECT hostname, COUNT(*) FROM hosts GROUP BY hostname HAVING COUNT(*) > 1"
```

### Performance Tips

#### Large Host Inventories

For inventories with 100+ hosts:

1. **Use TCP-only tests** by default (skip `--deep-check`)
2. **Import in batches** if CSV is very large
3. **Monitor database size**: SQLite is efficient but check `data/hosts.db` size periodically

#### Slow Connectivity Tests

If connectivity tests are slow:

1. **Reduce timeout**: Modify timeout in `hosts.py` (default: 5 seconds)
2. **Skip unreachable networks**: Remove hosts from CSV if entire subnet is down
3. **Use parallel testing**: The test runs hosts sequentially; for large numbers, consider batching

### Getting Help

If issues persist:

1. **Check documentation**: Review this guide and `STAGE4_COMPLETE.md`
2. **Review examples**: See `example_hosts.csv` for proper CSV format
3. **Check logs**: Enable `--verbose` and review `kiosk_reports/kiosk.log`
4. **Database inspection**: Query `data/hosts.db` directly to debug state

---

## Security Considerations

### Database Security

- **Location**: Store `data/hosts.db` in secure location
- **Permissions**: Set restrictive permissions: `chmod 600 data/hosts.db`
- **Backup**: Regularly backup host inventory

### Credential Management

- **CSV Files**: DO NOT store passwords in CSV files
- **Authentication**: Use key-based auth for SSH, Kerberos/NTLM for WinRM
- **Secrets**: Store credentials separately (e.g., in vault or encrypted config)

### Network Security

- **Isolated Networks**: Kiosk should be on management network
- **Firewall Rules**: Restrict kiosk to only access deployment targets
- **Audit Trail**: Review `last_seen` timestamps regularly

---

## Next Steps

After setting up host inventory:

1. **✅ Stage 4 Complete**: Host inventory and connectivity testing operational
2. **🔜 Stage 5**: Policy pack deployment to endpoints via SSH/WinRM
3. **🔜 Stage 6**: Rollback and recovery mechanisms
4. **🔜 Stage 7**: Web dashboard for monitoring

---

## Appendix: CSV Template

Save this as `hosts_template.csv`:

```csv
hostname,ip,os,connection-type,port,username,auth-method
# Web Servers
web01,192.168.1.10,linux,ssh,22,admin,key
web02,192.168.1.11,linux,ssh,22,admin,key

# Database Servers
db01,192.168.1.20,linux,ssh,22,dbadmin,key
db02,192.168.1.21,linux,ssh,22,dbadmin,key

# Application Servers
app01,192.168.1.30,windows,winrm,5985,administrator,ntlm
app02,192.168.1.31,windows,winrm,5985,administrator,ntlm

# Infrastructure
cache01,192.168.1.40,linux,ssh,22,cache,key
monitoring01,192.168.1.50,linux,ssh,22,monitor,key
backup01,192.168.1.60,linux,ssh,22,backup,key
jumpbox,192.168.1.100,linux,ssh,22,ops,key
```

**Note:** Lines starting with `#` are treated as data rows (not comments). Remove them or make them proper CSV rows.

---

**Document Version:** 1.0  
**Last Updated:** Stage 4 Implementation  
**Related Documents:** `STAGE4_COMPLETE.md`, `README.md`, `CLI_GUIDE.md`
