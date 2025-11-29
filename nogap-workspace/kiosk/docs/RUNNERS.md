# Runner Interfaces Documentation

**NOGap Kiosk - Stage 5: Runner Interfaces & Abstract Worker Contract**

This document provides comprehensive documentation for the runner interface system, which enables remote execution of deployment operations on Linux and Windows endpoints.

---

## Table of Contents

1. [Overview](#overview)
2. [Architecture](#architecture)
3. [Runner Interface](#runner-interface)
4. [SSH Runner](#ssh-runner)
5. [WinRM Runner](#winrm-runner)
6. [Exception Handling](#exception-handling)
7. [Usage Examples](#usage-examples)
8. [Testing](#testing)
9. [Troubleshooting](#troubleshooting)
10. [Security Considerations](#security-considerations)

---

## Overview

The Runner system provides a unified interface for executing remote operations on deployment endpoints. It abstracts the differences between SSH (Linux/Unix) and WinRM (Windows) protocols, allowing deployment logic to work consistently across heterogeneous environments.

### Key Features

- **Abstract Interface**: Common API for all runners (SSH, WinRM, future protocols)
- **Connection Management**: Automatic connection pooling and lifecycle management
- **File Transfer**: Upload/download files with progress tracking
- **Command Execution**: Remote command/script execution with timeout support
- **Staging Management**: Automatic staging directory creation and cleanup
- **Structured Exceptions**: Detailed error information for debugging
- **Context Manager Support**: Automatic connection cleanup with `with` statement
- **Result Objects**: Standardized output with timestamps and metadata

### Supported Protocols

| Protocol | Platform | Implementation | Status |
|----------|----------|----------------|--------|
| SSH/SCP | Linux, Unix, macOS | paramiko + scp | ✅ Complete |
| WinRM | Windows | pywinrm | ✅ Complete |
| SMB/CIFS | Windows | (future) | 🔜 Planned |

---

## Architecture

### Component Hierarchy

```
Runner (Abstract Base Class)
│
├── SSHRunner (paramiko/SCP)
│   ├── SSH connection management
│   ├── SCP file transfer
│   ├── Shell command execution
│   └── Unix staging directories
│
├── WinRMRunner (pywinrm)
│   ├── WinRM session management
│   ├── PowerShell remoting
│   ├── Base64 file transfer
│   └── Windows staging directories
│
└── (Future runners: SMB, Ansible, etc.)
```

### Data Flow

```
Kiosk Orchestrator
      ↓
  Runner Factory (selects appropriate runner)
      ↓
  Runner Instance (SSH or WinRM)
      ↓
  ┌─────────────────────────────────┐
  │ 1. Connect                      │
  │ 2. Prepare Staging              │
  │ 3. Copy Files                   │
  │ 4. Execute Commands             │
  │ 5. Fetch Results                │
  │ 6. Cleanup                      │
  │ 7. Disconnect                   │
  └─────────────────────────────────┘
      ↓
  RunnerResult (with stdout/stderr/exit_code)
```

---

## Runner Interface

### Abstract Base Class

All runners inherit from the `Runner` abstract base class, which defines the contract for remote operations.

#### Required Methods

```python
class Runner(ABC):
    @abstractmethod
    def connect(self) -> None:
        """Establish connection to remote host"""
        
    @abstractmethod
    def disconnect(self) -> None:
        """Close connection to remote host"""
        
    @abstractmethod
    def is_connected(self) -> bool:
        """Check if connected"""
        
    @abstractmethod
    def prepare_staging(self, remote_path: str = None) -> RunnerResult:
        """Create staging directory on remote host"""
        
    @abstractmethod
    def copy_files(self, local_paths: List[str], remote_path: str) -> RunnerResult:
        """Copy files to remote host"""
        
    @abstractmethod
    def execute(self, command: str, timeout: int = None, 
                cwd: str = None, env: Dict[str, str] = None) -> RunnerResult:
        """Execute command on remote host"""
        
    @abstractmethod
    def fetch_files(self, remote_paths: List[str], local_dest: str) -> RunnerResult:
        """Fetch files from remote host"""
        
    @abstractmethod
    def cleanup(self, remote_path: str = None) -> RunnerResult:
        """Clean up staging directory"""
```

### RunnerResult Object

All operations return a `RunnerResult` object with structured output:

```python
@dataclass
class RunnerResult:
    success: bool                    # Operation succeeded?
    stdout: str = ""                # Standard output
    stderr: str = ""                # Standard error
    exit_code: int = 0              # Command exit code
    start_ts: str = ""              # ISO timestamp (start)
    end_ts: str = ""                # ISO timestamp (end)
    duration_ms: float = 0.0        # Duration in milliseconds
    metadata: Dict[str, Any] = {}   # Operation-specific metadata
```

**Example:**

```python
result = runner.execute('ls -la')
print(f"Success: {result.success}")
print(f"Exit Code: {result.exit_code}")
print(f"Duration: {result.duration_ms}ms")
print(f"Output:\n{result.stdout}")
```

### Context Manager Support

Runners support the context manager protocol for automatic cleanup:

```python
with SSHRunner(host, ssh_key_path='~/.ssh/id_rsa') as runner:
    result = runner.execute('uname -a')
    print(result.stdout)
# Connection automatically closed
```

---

## SSH Runner

### Overview

`SSHRunner` implements the Runner interface for SSH-based connections to Linux/Unix hosts using Paramiko and SCP.

### Installation

```bash
pip install paramiko scp
```

### Initialization

```python
from src.runners import SSHRunner

runner = SSHRunner(
    host=host_config,              # Host dict from Stage 4 inventory
    timeout=300,                   # Operation timeout (seconds)
    verbose=False,                 # Enable debug logging
    ssh_key_path='~/.ssh/id_rsa', # SSH private key
    password=None,                 # Password (if not using key)
    known_hosts_policy='auto_add'  # Host key policy
)
```

### Configuration

#### SSH Key Authentication (Recommended)

```python
runner = SSHRunner(
    host=host_config,
    ssh_key_path='~/.ssh/id_rsa'
)
runner.connect()
```

#### Password Authentication

```python
runner = SSHRunner(
    host=host_config,
    password='secret_password'
)
runner.connect()
```

#### Known Hosts Policy

- `'auto_add'`: Automatically accept unknown hosts (default)
- `'strict'`: Reject unknown hosts (requires known_hosts file)
- `'warn'`: Warn but allow unknown hosts

### Operations

#### Connect

```python
runner.connect()
# Raises: RunnerConnectionError, RunnerAuthenticationError, RunnerTimeoutError
```

#### Prepare Staging

```python
result = runner.prepare_staging()
staging_path = result.metadata['staging_path']
# Creates: /tmp/nogap-staging-XXXXXX
```

#### Copy Files

```python
result = runner.copy_files(
    local_paths=['policy.tar.gz', 'config.yaml'],
    remote_path='/tmp/staging'
)
print(f"Copied {result.metadata['files_copied']} files")
print(f"Transferred {result.metadata['bytes_transferred']} bytes")
```

#### Execute Command

```python
result = runner.execute(
    command='ls -la /var/log',
    timeout=60,
    cwd='/tmp',
    env={'PATH': '/usr/local/bin:/usr/bin'}
)

if result.success:
    print(result.stdout)
else:
    print(f"Failed: {result.stderr}")
```

#### Fetch Files

```python
result = runner.fetch_files(
    remote_paths=['/var/log/deploy.log'],
    local_dest='./logs'
)
print(f"Fetched {result.metadata['files_fetched']} files")
```

#### Cleanup

```python
result = runner.cleanup()
# Removes staging directory
```

### Full Example

```python
from src.runners import SSHRunner
from src.runners import RunnerConnectionError, RunnerExecutionError

host = {
    'hostname': 'web01',
    'ip': '192.168.1.10',
    'os': 'linux',
    'connection_type': 'ssh',
    'port': 22,
    'username': 'admin',
    'auth_method': 'key'
}

try:
    with SSHRunner(host, ssh_key_path='~/.ssh/id_rsa') as runner:
        # Prepare staging
        stage_result = runner.prepare_staging()
        staging = stage_result.metadata['staging_path']
        
        # Deploy
        runner.copy_files(['policy.tar.gz'], staging)
        runner.execute(f'tar -xzf {staging}/policy.tar.gz')
        runner.execute(f'bash {staging}/deploy.sh')
        
        # Fetch logs
        runner.fetch_files([f'{staging}/deploy.log'], './logs')
        
        # Cleanup
        runner.cleanup()
        
except RunnerConnectionError as e:
    print(f"Connection failed: {e.message}")
except RunnerExecutionError as e:
    print(f"Deployment failed: {e.message}")
```

---

## WinRM Runner

### Overview

`WinRMRunner` implements the Runner interface for WinRM-based connections to Windows hosts using pywinrm.

### Installation

```bash
# Basic installation
pip install pywinrm

# With Kerberos support
pip install pywinrm[kerberos]
```

**Linux Dependencies (for Kerberos):**

```bash
apt-get install python3-dev libkrb5-dev
```

### Initialization

```python
from src.runners import WinRMRunner

runner = WinRMRunner(
    host=host_config,           # Host dict from Stage 4 inventory
    timeout=300,                # Operation timeout (seconds)
    verbose=False,              # Enable debug logging
    password='P@ssw0rd',        # Windows password
    auth_method='ntlm',         # Auth: ntlm, kerberos, basic, credssp
    transport='ntlm',           # Transport (usually same as auth)
    use_ssl=True               # Use HTTPS (port 5986) vs HTTP (port 5985)
)
```

### Configuration

#### NTLM Authentication (Recommended)

```python
runner = WinRMRunner(
    host=host_config,
    password='P@ssw0rd',
    auth_method='ntlm',
    use_ssl=True
)
runner.connect()
```

#### Kerberos Authentication

```python
runner = WinRMRunner(
    host=host_config,
    password=None,  # Uses Kerberos ticket
    auth_method='kerberos',
    use_ssl=True
)
runner.connect()
```

#### Basic Authentication (Less Secure)

```python
runner = WinRMRunner(
    host=host_config,
    password='P@ssw0rd',
    auth_method='basic',
    use_ssl=True  # REQUIRED for basic auth
)
runner.connect()
```

### Windows Host Configuration

WinRM must be properly configured on Windows hosts:

```powershell
# Enable WinRM
winrm quickconfig

# Configure HTTPS listener
winrm create winrm/config/Listener?Address=*+Transport=HTTPS @{Hostname="SERVER"; CertificateThumbprint="THUMBPRINT"}

# Set authentication
winrm set winrm/config/service/auth @{Basic="true"}
winrm set winrm/config/service/auth @{Kerberos="true"}

# Allow remote access
Enable-PSRemoting -Force

# Configure firewall
New-NetFirewallRule -Name "WinRM-HTTPS" -DisplayName "WinRM HTTPS" -Protocol TCP -LocalPort 5986 -Action Allow
```

### Operations

#### Connect

```python
runner.connect()
# Raises: RunnerConnectionError, RunnerAuthenticationError, RunnerTimeoutError
```

#### Prepare Staging

```python
result = runner.prepare_staging()
staging_path = result.metadata['staging_path']
# Creates: C:\Temp\nogap-staging-XXXXXXXX
```

#### Copy Files

**Note:** File transfer uses PowerShell base64 encoding, which is slower than native protocols but works universally. For large files (>100MB), consider using SMB shares instead.

```python
result = runner.copy_files(
    local_paths=['policy.zip'],  # Files only, not directories
    remote_path='C:\\Temp\\staging'
)
print(f"Copied {result.metadata['files_copied']} files")
print(f"Transferred {result.metadata['bytes_transferred']} bytes")
```

#### Execute PowerShell Command

```python
result = runner.execute(
    command='Get-Process | Select-Object -First 10',
    timeout=60,
    cwd='C:\\Temp',
    env={'MY_VAR': 'value'}
)

if result.success:
    print(result.stdout)
else:
    print(f"Failed: {result.stderr}")
```

#### Fetch Files

```python
result = runner.fetch_files(
    remote_paths=['C:\\Temp\\deploy.log'],
    local_dest='./logs'
)
print(f"Fetched {result.metadata['files_fetched']} files")
```

#### Cleanup

```python
result = runner.cleanup()
# Removes staging directory
```

### Full Example

```python
from src.runners import WinRMRunner
from src.runners import RunnerConnectionError, RunnerExecutionError
import os

host = {
    'hostname': 'win-server01',
    'ip': '192.168.1.20',
    'os': 'windows',
    'connection_type': 'winrm',
    'port': 5986,
    'username': 'Administrator',
    'auth_method': 'ntlm'
}

try:
    with WinRMRunner(host, password=os.environ['WINRM_PASSWORD'], use_ssl=True) as runner:
        # Prepare staging
        stage_result = runner.prepare_staging()
        staging = stage_result.metadata['staging_path']
        
        # Deploy
        runner.copy_files(['policy.zip'], staging)
        runner.execute(f'Expand-Archive {staging}\\policy.zip -Force')
        runner.execute(f'PowerShell {staging}\\deploy.ps1')
        
        # Fetch logs
        runner.fetch_files([f'{staging}\\deploy.log'], './logs')
        
        # Cleanup
        runner.cleanup()
        
except RunnerConnectionError as e:
    print(f"Connection failed: {e.message}")
except RunnerExecutionError as e:
    print(f"Deployment failed: {e.message}")
```

---

## Exception Handling

### Exception Hierarchy

```
RunnerError (base)
├── RunnerConnectionError     # Connection failures
├── RunnerAuthenticationError # Auth failures
├── RunnerTimeoutError        # Operation timeouts
├── RunnerExecutionError      # Command execution failures
└── RunnerFileTransferError   # File transfer failures
```

### Exception Attributes

All exceptions inherit from `RunnerError` and include:

```python
error.message     # Human-readable message
error.host        # Host dictionary
error.hostname    # Hostname (for logging)
error.details     # Dict with additional context
```

### Handling Exceptions

```python
from src.runners import (
    SSHRunner, RunnerConnectionError, RunnerAuthenticationError,
    RunnerTimeoutError, RunnerExecutionError, RunnerFileTransferError
)

try:
    runner = SSHRunner(host, ssh_key_path='~/.ssh/id_rsa')
    runner.connect()
    result = runner.execute('deploy.sh')
    
except RunnerConnectionError as e:
    print(f"Connection failed: {e.message}")
    print(f"Host: {e.hostname} ({e.host['ip']})")
    print(f"Details: {e.details}")
    # Troubleshoot: network, firewall, service not running
    
except RunnerAuthenticationError as e:
    print(f"Authentication failed: {e.message}")
    print(f"Host: {e.hostname}")
    # Troubleshoot: check credentials, key authorization
    
except RunnerTimeoutError as e:
    print(f"Operation timed out: {e.message}")
    print(f"Timeout was: {e.details.get('timeout')}s")
    # Troubleshoot: increase timeout, check remote load
    
except RunnerExecutionError as e:
    print(f"Execution failed: {e.message}")
    print(f"Command: {e.details.get('command')}")
    # Troubleshoot: check command syntax, permissions
    
except RunnerFileTransferError as e:
    print(f"Transfer failed: {e.message}")
    # Troubleshoot: disk space, permissions, network
    
except Exception as e:
    print(f"Unexpected error: {str(e)}")
```

---

## Usage Examples

### Example 1: Simple Command Execution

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
    result = runner.execute('hostname && uptime')
    print(result.stdout)
```

### Example 2: Deploy with Staging

```python
from src.runners import SSHRunner

host = {...}  # Host config

with SSHRunner(host, ssh_key_path='~/.ssh/id_rsa') as runner:
    # Prepare
    staging = runner.prepare_staging().metadata['staging_path']
    
    # Upload
    runner.copy_files(['app.tar.gz', 'config.yaml'], staging)
    
    # Deploy
    runner.execute(f'cd {staging} && tar -xzf app.tar.gz')
    runner.execute(f'cd {staging} && ./install.sh')
    
    # Verify
    result = runner.execute(f'cd {staging} && ./verify.sh')
    if result.success:
        print("✓ Deployment verified")
    
    # Cleanup
    runner.cleanup()
```

### Example 3: Windows PowerShell Deployment

```python
from src.runners import WinRMRunner
import os

host = {
    'hostname': 'win-app01',
    'ip': '192.168.1.20',
    'os': 'windows',
    'connection_type': 'winrm',
    'port': 5986,
    'username': 'Administrator'
}

password = os.environ['WIN_PASSWORD']

with WinRMRunner(host, password=password, use_ssl=True) as runner:
    # Prepare
    staging = runner.prepare_staging().metadata['staging_path']
    
    # Upload
    runner.copy_files(['app.zip'], staging)
    
    # Deploy
    runner.execute(f'Expand-Archive {staging}\\app.zip -DestinationPath {staging}')
    runner.execute(f'PowerShell -ExecutionPolicy Bypass {staging}\\install.ps1')
    
    # Verify
    result = runner.execute('Get-Service MyApp')
    if 'Running' in result.stdout:
        print("✓ Service running")
    
    # Cleanup
    runner.cleanup()
```

### Example 4: Multi-Host Deployment

```python
from src.runners import SSHRunner, WinRMRunner
from src.hosts import get_hosts

# Get all hosts from inventory
hosts = get_hosts()

for host in hosts:
    print(f"\nDeploying to {host['hostname']}...")
    
    try:
        # Select runner based on connection type
        if host['connection_type'] == 'ssh':
            runner_class = SSHRunner
            runner_kwargs = {'ssh_key_path': '~/.ssh/id_rsa'}
        else:
            runner_class = WinRMRunner
            runner_kwargs = {'password': os.environ['WIN_PASSWORD'], 'use_ssl': True}
        
        with runner_class(host, **runner_kwargs) as runner:
            # Deploy
            staging = runner.prepare_staging().metadata['staging_path']
            runner.copy_files(['policy.tar.gz'], staging)
            runner.execute(f'deploy.sh' if host['os'] == 'linux' else f'deploy.ps1')
            runner.cleanup()
            
            print(f"✓ {host['hostname']} deployed successfully")
            
    except Exception as e:
        print(f"✗ {host['hostname']} failed: {str(e)}")
```

---

## Testing

### Running Unit Tests

```bash
# All tests
pytest tests/test_runners.py -v

# Specific test class
pytest tests/test_runners.py::TestSSHRunner -v

# With coverage
pytest tests/test_runners.py --cov=src.runners --cov-report=html
```

### Test Coverage

The test suite includes **40+ unit tests** covering:

- ✅ Runner initialization and configuration
- ✅ Connection success/failure scenarios
- ✅ Authentication failures (mocked)
- ✅ Connection refused (mocked)
- ✅ Connection timeouts (mocked)
- ✅ Command execution (success/failure)
- ✅ File transfer operations
- ✅ Staging directory management
- ✅ Context manager protocol
- ✅ Exception handling and propagation
- ✅ Result object creation
- ✅ Full deployment workflows

### Mocked Connection Tests

The test suite uses mocked connections to test error scenarios:

```python
def test_ssh_connection_refused(self, mock_paramiko):
    """Test SSH connection refused"""
    mock_client = Mock()
    mock_client.connect.side_effect = Exception("Connection refused")
    mock_paramiko.SSHClient.return_value = mock_client
    
    runner = SSHRunner(host, ssh_key_path='/path/to/key')
    
    with self.assertRaises(RunnerConnectionError) as ctx:
        runner.connect()
    
    self.assertIn("connection", str(ctx.exception).lower())
```

---

## Troubleshooting

### SSH Issues

#### Problem: "Connection refused"

**Symptoms:**
```
RunnerConnectionError: Connection refused: [Errno 111] Connection refused
```

**Solutions:**
1. Check SSH service is running: `systemctl status sshd`
2. Verify port is open: `telnet 192.168.1.10 22`
3. Check firewall: `iptables -L | grep ssh`
4. Verify SSH is listening: `netstat -tlnp | grep :22`

#### Problem: "Authentication failed"

**Symptoms:**
```
RunnerAuthenticationError: Authentication failed: Authentication failed.
```

**Solutions:**
1. Verify SSH key is authorized: Check `~/.ssh/authorized_keys` on remote
2. Check key permissions: `chmod 600 ~/.ssh/id_rsa`
3. Test SSH manually: `ssh -i ~/.ssh/id_rsa user@host`
4. Check SSH logs: `tail -f /var/log/auth.log`

#### Problem: "Connection timed out"

**Symptoms:**
```
RunnerTimeoutError: Connection timed out after 300s
```

**Solutions:**
1. Increase timeout: `SSHRunner(host, timeout=600)`
2. Check network latency: `ping 192.168.1.10`
3. Verify routing: `traceroute 192.168.1.10`
4. Check for packet loss

#### Problem: "Host key verification failed"

**Solutions:**
1. Use auto-add policy: `SSHRunner(host, known_hosts_policy='auto_add')`
2. Manually accept key: `ssh-keyscan -H 192.168.1.10 >> ~/.ssh/known_hosts`
3. Clear old key: `ssh-keygen -R 192.168.1.10`

### WinRM Issues

#### Problem: "Connection refused" (WinRM)

**Symptoms:**
```
RunnerConnectionError: Connection refused
```

**Solutions:**
1. Enable WinRM on Windows host:
   ```powershell
   winrm quickconfig
   Enable-PSRemoting -Force
   ```

2. Check WinRM service: `Get-Service WinRM`

3. Verify listener:
   ```powershell
   winrm enumerate winrm/config/listener
   ```

4. Check firewall:
   ```powershell
   Get-NetFirewallRule -Name "WINRM*" | Select-Object -Property Name, Enabled
   ```

#### Problem: "Unauthorized" (401)

**Symptoms:**
```
RunnerAuthenticationError: Authentication failed: Unauthorized
```

**Solutions:**
1. Verify credentials are correct
2. Check authentication is enabled:
   ```powershell
   winrm get winrm/config/service/auth
   ```

3. Enable NTLM if needed:
   ```powershell
   winrm set winrm/config/service/auth @{Basic="true"}
   winrm set winrm/config/service/auth @{Kerberos="true"}
   ```

4. Check account is in Administrators group

#### Problem: "Certificate validation failed"

**Symptoms:**
```
RunnerConnectionError: Certificate validation failed
```

**Solutions:**
1. Use proper certificate on Windows host
2. Or disable validation (dev only):
   ```python
   runner = WinRMRunner(host, use_ssl=False)  # Use HTTP instead
   ```

3. Create self-signed certificate:
   ```powershell
   New-SelfSignedCertificate -DnsName "SERVER" -CertStoreLocation "Cert:\LocalMachine\My"
   ```

#### Problem: "File transfer slow"

**Cause:** Base64 encoding overhead

**Solutions:**
1. Use SMB/CIFS shares for large files:
   ```python
   # Map network drive
   runner.execute('net use Z: \\\\kiosk\\policies password /user:admin')
   runner.execute('copy Z:\\policy.zip C:\\Temp')
   ```

2. Compress files before transfer
3. Use WinRM only for small files (<50MB)

### General Issues

#### Problem: "Operation timed out"

**Solutions:**
1. Increase timeout for long operations:
   ```python
   runner.execute('long_command', timeout=1800)  # 30 minutes
   ```

2. Check remote system load: `top` or `Task Manager`

3. Split long operations into smaller steps

#### Problem: "Permission denied"

**Solutions:**
1. Verify user has sudo/admin privileges
2. Use elevated permissions:
   ```python
   # Linux
   runner.execute('sudo deploy.sh')
   
   # Windows (run as Administrator)
   runner.execute('Start-Process PowerShell -Verb RunAs -ArgumentList "deploy.ps1"')
   ```

3. Check file ownership and permissions

---

## Security Considerations

### Credential Management

**❌ DON'T:**
```python
# Hardcoded passwords
runner = SSHRunner(host, password='P@ssw0rd')  # BAD!

# Passwords in code
runner = WinRMRunner(host, password='admin123')  # BAD!
```

**✅ DO:**
```python
# Use environment variables
import os
password = os.environ.get('DEPLOYMENT_PASSWORD')
runner = WinRMRunner(host, password=password)

# Use SSH keys (no password)
runner = SSHRunner(host, ssh_key_path='~/.ssh/id_rsa')

# Use credential vaults (Azure Key Vault, AWS Secrets Manager, etc.)
from azure.keyvault.secrets import SecretClient
secret = secret_client.get_secret("deployment-password").value
runner = WinRMRunner(host, password=secret)
```

### SSH Key Security

**Best Practices:**
1. Use strong key types: `ssh-keygen -t ed25519` or `ssh-keygen -t rsa -b 4096`
2. Protect private keys: `chmod 600 ~/.ssh/id_rsa`
3. Use key passphrases where possible
4. Rotate keys regularly
5. Use separate keys per environment (dev/staging/prod)
6. Never commit keys to version control

### Network Security

**Recommendations:**
1. **Use SSL/TLS:** Always use `use_ssl=True` for WinRM
2. **Firewall Rules:** Restrict access to SSH/WinRM ports
3. **VPN/Bastion:** Access internal hosts through VPN or bastion
4. **Network Segmentation:** Isolate deployment network
5. **Audit Logging:** Enable logging on remote hosts

### Authentication Security

**SSH:**
- Disable password authentication: `PasswordAuthentication no` in `/etc/ssh/sshd_config`
- Use certificate-based authentication
- Implement 2FA where possible
- Use SSH CA for key management

**WinRM:**
- Use NTLM or Kerberos (not Basic auth)
- Require HTTPS (port 5986)
- Implement certificate-based client authentication
- Use Group Policy for WinRM configuration

### Staging Directory Security

**Considerations:**
1. Staging directories created with secure permissions (0700 on Linux)
2. Clean up staging directories after deployment
3. Use encrypted filesystems where possible
4. Avoid storing sensitive data in staging

**Example:**
```python
try:
    with runner:
        staging = runner.prepare_staging().metadata['staging_path']
        # ... deployment operations ...
finally:
    # Always cleanup, even on error
    try:
        runner.cleanup()
    except:
        pass
```

### Audit Logging

**Recommended Practices:**
1. Log all runner operations:
   ```python
   import logging
   runner = SSHRunner(host, verbose=True)  # Enables debug logging
   ```

2. Record deployment actions:
   ```python
   logger.info(f"Deploying to {host['hostname']} by {os.getlogin()}")
   ```

3. Track success/failure:
   ```python
   if result.success:
       logger.info(f"Deployment succeeded: {host['hostname']}")
   else:
       logger.error(f"Deployment failed: {host['hostname']}: {result.stderr}")
   ```

4. Store logs securely and immutably

---

## Performance Optimization

### Connection Pooling

For multiple operations on same host, reuse connections:

```python
# ✅ GOOD: Reuse connection
with SSHRunner(host) as runner:
    for script in ['deploy1.sh', 'deploy2.sh', 'deploy3.sh']:
        runner.execute(script)

# ❌ BAD: New connection each time
for script in ['deploy1.sh', 'deploy2.sh', 'deploy3.sh']:
    with SSHRunner(host) as runner:
        runner.execute(script)
```

### Parallel Execution

Deploy to multiple hosts concurrently:

```python
from concurrent.futures import ThreadPoolExecutor, as_completed

def deploy_to_host(host):
    with SSHRunner(host, ssh_key_path='~/.ssh/id_rsa') as runner:
        # ... deployment logic ...
        return (host['hostname'], True)

hosts = get_hosts()

with ThreadPoolExecutor(max_workers=10) as executor:
    futures = {executor.submit(deploy_to_host, h): h for h in hosts}
    
    for future in as_completed(futures):
        hostname, success = future.result()
        print(f"{hostname}: {'✓' if success else '✗'}")
```

### File Transfer Optimization

**SSH/SCP:**
- Use compression: Files are automatically compressed by SCP
- Transfer archives: `tar.gz` instead of individual files

**WinRM:**
- Use SMB shares for large files (>50MB)
- Compress files before base64 transfer
- Consider alternatives for very large files

---

## Next Steps

After mastering runner interfaces, proceed to:

1. **Stage 6: Deployment Orchestration** - Batch deployment with concurrency control
2. **Stage 7: Status Tracking** - Record deployment status in database
3. **Stage 8: Rollback Mechanism** - Revert failed deployments

---

## Additional Resources

- [Paramiko Documentation](http://www.paramiko.org/)
- [pywinrm Documentation](https://github.com/diyan/pywinrm)
- [SSH Best Practices](https://www.ssh.com/academy/ssh/config)
- [WinRM Configuration Guide](https://docs.microsoft.com/en-us/windows/win32/winrm/installation-and-configuration-for-windows-remote-management)

---

**Document Version:** 1.0  
**Last Updated:** 2024-11-29  
**Stage:** 5 - Runner Interfaces & Abstract Worker Contract
