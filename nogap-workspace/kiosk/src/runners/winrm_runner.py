"""
WinRM Runner Implementation

This module provides a WinRM-based runner implementation using pywinrm
for executing remote operations on Windows hosts.

Author: NOGap Team
Stage: 5 - Runner Interfaces & Abstract Worker Contract
"""

import os
import base64
from datetime import datetime
from typing import List, Dict, Optional
import logging

try:
    import winrm
    from winrm.exceptions import WinRMTransportError, WinRMOperationTimeoutError
    WINRM_AVAILABLE = True
except ImportError:
    WINRM_AVAILABLE = False
    winrm = None
    WinRMTransportError = None
    WinRMOperationTimeoutError = None

from .runner_base import (
    Runner, RunnerResult, RunnerError, RunnerConnectionError,
    RunnerAuthenticationError, RunnerTimeoutError, RunnerExecutionError,
    RunnerFileTransferError
)

logger = logging.getLogger(__name__)


class WinRMRunner(Runner):
    """
    WinRM-based runner implementation using pywinrm.
    
    Features:
    - WinRM connection with NTLM/Kerberos/Basic authentication
    - PowerShell script execution
    - File transfer via PowerShell (base64 encoding)
    - Remote command execution with timeout
    - Automatic connection management
    - Comprehensive error handling
    
    Requirements:
    - pywinrm: WinRM protocol implementation
    
    Install: pip install pywinrm[kerberos]
    
    Note: For Kerberos, additional system dependencies may be required:
    - Linux: apt-get install python3-dev libkrb5-dev
    - Windows: Included in pywinrm
    """
    
    def __init__(self, host: Dict, timeout: int = 300, verbose: bool = False,
                 password: str = None, auth_method: str = 'ntlm',
                 transport: str = 'ntlm', use_ssl: bool = True,
                 cert_validation: bool = True, ca_trust_path: Optional[str] = None):
        """
        Initialize WinRM runner.
        
        Args:
            host: Host dictionary from Stage 4 inventory
            timeout: Default operation timeout in seconds
            verbose: Enable verbose logging
            password: Windows password (required)
            auth_method: Authentication method:
                - 'ntlm': NTLM authentication (default)
                - 'kerberos': Kerberos authentication
                - 'basic': Basic authentication (less secure)
                - 'credssp': CredSSP authentication
            transport: WinRM transport (usually same as auth_method)
            use_ssl: Use HTTPS (port 5986) instead of HTTP (port 5985)
                     REQUIRED for production (plain HTTP refused in Stage 11)
            cert_validation: Validate server certificate (default: True)
            ca_trust_path: Path to CA certificate for validation
            
        Security (Stage 11):
            - TLS/SSL is ENFORCED for production (use_ssl must be True)
            - Plain HTTP connections are REFUSED (security hardening)
            - Certificate validation is RECOMMENDED (cert_validation=True)
            - For self-signed certs, use ca_trust_path
        """
        super().__init__(host, timeout, verbose)
        
        # Check dependencies
        if not WINRM_AVAILABLE:
            raise ImportError(
                "pywinrm is required for WinRMRunner. "
                "Install with: pip install pywinrm[kerberos]"
            )
        
        # STAGE 11 SECURITY HARDENING: Enforce TLS for WinRM
        if not use_ssl:
            # Check if we're in test/development mode
            allow_plain_http = os.environ.get('KIOSK_ALLOW_PLAIN_HTTP', 'false').lower() == 'true'
            
            if not allow_plain_http:
                raise RunnerError(
                    "Plain HTTP WinRM connections are REFUSED for security reasons. "
                    "Use use_ssl=True to enable HTTPS (port 5986). "
                    "For testing only, set KIOSK_ALLOW_PLAIN_HTTP=true environment variable."
                )
            else:
                self.logger.warning(
                    "⚠️  SECURITY WARNING: Plain HTTP WinRM enabled via KIOSK_ALLOW_PLAIN_HTTP. "
                    "This is INSECURE and should ONLY be used for testing!"
                )
        
        self.password = password
        self.auth_method = auth_method.lower()
        self.transport = transport.lower()
        self.use_ssl = use_ssl
        self.cert_validation = cert_validation
        self.ca_trust_path = ca_trust_path
        
        # WinRM session (created on connect)
        self._session = None
        self._staging_path: Optional[str] = None
        
        # Validate configuration
        self.validate_host()
        
        if not self.password and self.auth_method not in ['kerberos']:
            raise ValueError(
                "Password is required for WinRM authentication. "
                "Use password parameter or ensure Kerberos is configured."
            )
        
        # Set default WinRM port if not specified
        if self.port == 22:  # Default SSH port, not WinRM
            self.port = 5986 if self.use_ssl else 5985
            self.logger.info(f"Using default WinRM port: {self.port}")
    
    def connect(self) -> None:
        """
        Establish WinRM connection to remote host.
        
        Raises:
            RunnerConnectionError: If connection fails
            RunnerAuthenticationError: If authentication fails
            RunnerTimeoutError: If connection times out
        """
        if self.is_connected():
            self.logger.debug(f"Already connected to {self.hostname}")
            return
        
        self.logger.info(
            f"Connecting to {self.hostname} ({self.ip}:{self.port}) "
            f"via WinRM ({self.auth_method})"
        )
        
        try:
            # Build endpoint URL
            protocol = 'https' if self.use_ssl else 'http'
            endpoint = f"{protocol}://{self.ip}:{self.port}/wsman"
            
            # STAGE 11 SECURITY: Configure certificate validation
            if self.use_ssl:
                if self.cert_validation:
                    # Validate certificate (production mode)
                    if self.ca_trust_path:
                        # Use custom CA certificate
                        server_cert_validation = self.ca_trust_path
                        self.logger.info(f"Using CA certificate: {self.ca_trust_path}")
                    else:
                        # Use system CA store
                        server_cert_validation = 'validate'
                        self.logger.info("Certificate validation enabled (system CA store)")
                else:
                    # Skip validation (development only - log warning)
                    server_cert_validation = 'ignore'
                    self.logger.warning(
                        "⚠️  Certificate validation DISABLED. "
                        "Enable cert_validation=True for production!"
                    )
            else:
                server_cert_validation = 'validate'  # Not used for HTTP
            
            # Create session
            self._session = winrm.Session(
                endpoint,
                auth=(self.username, self.password),
                transport=self.transport,
                server_cert_validation=server_cert_validation,
                operation_timeout_sec=self.timeout,
                read_timeout_sec=self.timeout + 10
            )
            
            # Test connection with simple command
            test_result = self._session.run_ps('Write-Host "Connection test"')
            
            if test_result.status_code != 0:
                raise RunnerConnectionError(
                    f"Connection test failed with status {test_result.status_code}",
                    host=self.host,
                    details={
                        'status_code': test_result.status_code,
                        'stderr': test_result.std_err.decode('utf-8', errors='replace')
                    }
                )
            
            self.logger.info(f"Connected to {self.hostname}")
            
        except WinRMTransportError as e:
            error_str = str(e).lower()
            
            if 'unauthorized' in error_str or '401' in error_str:
                raise RunnerAuthenticationError(
                    f"Authentication failed: {str(e)}",
                    host=self.host,
                    details={'error': str(e), 'auth_method': self.auth_method}
                )
            elif 'timed out' in error_str or 'timeout' in error_str:
                raise RunnerTimeoutError(
                    f"Connection timed out: {str(e)}",
                    host=self.host,
                    details={'error': str(e), 'timeout': self.timeout}
                )
            elif 'connection refused' in error_str or 'connect' in error_str:
                raise RunnerConnectionError(
                    f"Connection refused: {str(e)}",
                    host=self.host,
                    details={'error': str(e), 'port': self.port}
                )
            else:
                raise RunnerConnectionError(
                    f"WinRM connection failed: {str(e)}",
                    host=self.host,
                    details={'error': str(e)}
                )
                
        except Exception as e:
            raise RunnerConnectionError(
                f"Failed to connect: {str(e)}",
                host=self.host,
                details={'error': str(e), 'error_type': type(e).__name__}
            )
    
    def disconnect(self) -> None:
        """Close WinRM connection"""
        if self._session:
            try:
                # WinRM session doesn't need explicit close
                self.logger.info(f"Disconnected from {self.hostname}")
            except Exception as e:
                self.logger.warning(f"Error closing connection: {e}")
            finally:
                self._session = None
                self._staging_path = None
    
    def is_connected(self) -> bool:
        """Check if WinRM connection is active"""
        return self._session is not None
    
    def prepare_staging(self, remote_path: str = None) -> RunnerResult:
        """
        Prepare staging directory on remote Windows host.
        
        Args:
            remote_path: Specific path to use (default: C:\\Temp\\nogap-staging-*)
        
        Returns:
            RunnerResult with staging_path in metadata
        """
        if not self.is_connected():
            raise RunnerConnectionError("Not connected", host=self.host)
        
        start_ts = datetime.utcnow().isoformat()
        
        try:
            if remote_path:
                # Use specified path
                ps_script = f"""
                    $path = "{remote_path}"
                    if (!(Test-Path $path)) {{
                        New-Item -ItemType Directory -Path $path -Force | Out-Null
                    }}
                    Write-Host $path
                """
                result = self._execute_powershell(ps_script)
                if result.exit_code != 0:
                    raise RunnerExecutionError(
                        f"Failed to create staging directory: {result.stderr}",
                        host=self.host
                    )
                staging_path = result.stdout.strip()
            else:
                # Create temporary directory
                ps_script = """
                    $tempPath = [System.IO.Path]::GetTempPath()
                    $guid = [System.Guid]::NewGuid().ToString().Substring(0,8)
                    $stagingPath = Join-Path $tempPath "nogap-staging-$guid"
                    New-Item -ItemType Directory -Path $stagingPath -Force | Out-Null
                    Write-Host $stagingPath
                """
                result = self._execute_powershell(ps_script)
                if result.exit_code != 0:
                    raise RunnerExecutionError(
                        f"Failed to create staging directory: {result.stderr}",
                        host=self.host
                    )
                staging_path = result.stdout.strip()
            
            self._staging_path = staging_path
            end_ts = datetime.utcnow().isoformat()
            
            self.logger.info(f"Staging directory created: {staging_path}")
            
            return RunnerResult(
                success=True,
                stdout=staging_path,
                start_ts=start_ts,
                end_ts=end_ts,
                metadata={'staging_path': staging_path}
            )
            
        except RunnerExecutionError:
            raise
        except Exception as e:
            raise RunnerExecutionError(
                f"Failed to prepare staging: {str(e)}",
                host=self.host,
                details={'error': str(e)}
            )
    
    def copy_files(self, local_paths: List[str], remote_path: str) -> RunnerResult:
        """
        Copy files to remote Windows host using PowerShell base64 transfer.
        
        Note: This method uses base64 encoding for file transfer, which is
        slower than native protocols but works across all WinRM configurations.
        For large files, consider using SMB/CIFS shares instead.
        
        Args:
            local_paths: List of local file paths (directories not supported)
            remote_path: Remote destination path
        
        Returns:
            RunnerResult with transfer statistics
        """
        if not self.is_connected():
            raise RunnerConnectionError("Not connected", host=self.host)
        
        start_ts = datetime.utcnow().isoformat()
        bytes_transferred = 0
        files_copied = 0
        
        try:
            # Ensure remote directory exists
            ps_ensure_dir = f"""
                if (!(Test-Path "{remote_path}")) {{
                    New-Item -ItemType Directory -Path "{remote_path}" -Force | Out-Null
                }}
            """
            dir_result = self._execute_powershell(ps_ensure_dir)
            if dir_result.exit_code != 0:
                raise RunnerFileTransferError(
                    f"Failed to create remote directory: {dir_result.stderr}",
                    host=self.host
                )
            
            # Transfer each file
            for local_path in local_paths:
                if not os.path.exists(local_path):
                    raise RunnerFileTransferError(
                        f"Local path not found: {local_path}",
                        host=self.host
                    )
                
                if os.path.isdir(local_path):
                    raise RunnerFileTransferError(
                        f"Directory transfer not supported: {local_path}. "
                        "Please create a zip/tar archive first.",
                        host=self.host
                    )
                
                self.logger.debug(f"Copying {local_path} to {remote_path}")
                
                # Read file and encode as base64
                with open(local_path, 'rb') as f:
                    file_data = f.read()
                    file_size = len(file_data)
                    encoded_data = base64.b64encode(file_data).decode('ascii')
                
                # Build remote file path
                filename = os.path.basename(local_path)
                remote_file = os.path.join(remote_path, filename).replace('\\', '\\\\')
                
                # PowerShell script to write file
                # Split base64 data into chunks to avoid command line limits
                chunk_size = 8000  # Conservative limit for WinRM
                chunks = [encoded_data[i:i+chunk_size] 
                         for i in range(0, len(encoded_data), chunk_size)]
                
                # Create empty file first
                ps_init = f'$null > "{remote_file}"'
                self._execute_powershell(ps_init)
                
                # Append chunks
                for chunk in chunks:
                    ps_append = f"""
                        $bytes = [System.Convert]::FromBase64String("{chunk}")
                        Add-Content -Path "{remote_file}" -Value $bytes -Encoding Byte
                    """
                    result = self._execute_powershell(ps_append)
                    if result.exit_code != 0:
                        raise RunnerFileTransferError(
                            f"Failed to write file chunk: {result.stderr}",
                            host=self.host
                        )
                
                bytes_transferred += file_size
                files_copied += 1
                
                self.logger.debug(f"Copied {filename} ({file_size} bytes)")
            
            end_ts = datetime.utcnow().isoformat()
            
            self.logger.info(
                f"Copied {files_copied} files ({bytes_transferred} bytes) to {remote_path}"
            )
            
            return RunnerResult(
                success=True,
                stdout=f"Copied {files_copied} files ({bytes_transferred} bytes)",
                start_ts=start_ts,
                end_ts=end_ts,
                metadata={
                    'bytes_transferred': bytes_transferred,
                    'files_copied': files_copied,
                    'remote_path': remote_path
                }
            )
            
        except RunnerFileTransferError:
            raise
        except Exception as e:
            raise RunnerFileTransferError(
                f"File transfer failed: {str(e)}",
                host=self.host,
                details={'error': str(e), 'error_type': type(e).__name__}
            )
    
    def execute(self, command: str, timeout: int = None,
                cwd: str = None, env: Dict[str, str] = None) -> RunnerResult:
        """
        Execute PowerShell command on remote Windows host.
        
        Args:
            command: PowerShell command/script to execute
            timeout: Command timeout in seconds (None = use default)
            cwd: Working directory (uses Set-Location in PowerShell)
            env: Environment variables (uses $env: in PowerShell)
        
        Returns:
            RunnerResult with command output and exit code
        """
        if not self.is_connected():
            raise RunnerConnectionError("Not connected", host=self.host)
        
        # Build full PowerShell script
        ps_script_parts = []
        
        # Set environment variables
        if env:
            for key, value in env.items():
                ps_script_parts.append(f'$env:{key} = "{value}"')
        
        # Change directory
        if cwd:
            ps_script_parts.append(f'Set-Location "{cwd}"')
        
        # Add main command
        ps_script_parts.append(command)
        
        full_script = '\n'.join(ps_script_parts)
        
        start_ts = datetime.utcnow().isoformat()
        cmd_timeout = timeout or self.timeout
        
        self.logger.debug(f"Executing PowerShell: {command}")
        
        try:
            result = self._execute_powershell(full_script, timeout=cmd_timeout)
            end_ts = datetime.utcnow().isoformat()
            
            success = (result.exit_code == 0)
            
            if not success:
                self.logger.warning(
                    f"Command failed with exit code {result.exit_code}: {command}"
                )
            
            return RunnerResult(
                success=success,
                stdout=result.stdout,
                stderr=result.stderr,
                exit_code=result.exit_code,
                start_ts=start_ts,
                end_ts=end_ts,
                metadata={'command': command}
            )
            
        except WinRMOperationTimeoutError as e:
            raise RunnerTimeoutError(
                f"Command timed out after {cmd_timeout}s: {command}",
                host=self.host,
                details={'command': command, 'timeout': cmd_timeout}
            )
        except Exception as e:
            raise RunnerExecutionError(
                f"Command execution failed: {str(e)}",
                host=self.host,
                details={'command': command, 'error': str(e)}
            )
    
    def fetch_files(self, remote_paths: List[str], local_dest: str) -> RunnerResult:
        """
        Fetch files from remote Windows host using PowerShell base64 transfer.
        
        Note: This method uses base64 encoding for file transfer, which is
        slower than native protocols. For large files, consider using SMB/CIFS.
        
        Args:
            remote_paths: List of remote file paths (directories not supported)
            local_dest: Local destination directory
        
        Returns:
            RunnerResult with transfer statistics
        """
        if not self.is_connected():
            raise RunnerConnectionError("Not connected", host=self.host)
        
        # Ensure local destination exists
        os.makedirs(local_dest, exist_ok=True)
        
        start_ts = datetime.utcnow().isoformat()
        bytes_transferred = 0
        files_fetched = 0
        
        try:
            for remote_path in remote_paths:
                self.logger.debug(f"Fetching {remote_path} to {local_dest}")
                
                # Read remote file as base64
                ps_script = f"""
                    $path = "{remote_path}"
                    if (!(Test-Path $path)) {{
                        Write-Error "File not found: $path"
                        exit 1
                    }}
                    $bytes = [System.IO.File]::ReadAllBytes($path)
                    $base64 = [System.Convert]::ToBase64String($bytes)
                    Write-Host $base64
                """
                
                result = self._execute_powershell(ps_script)
                if result.exit_code != 0:
                    raise RunnerFileTransferError(
                        f"Failed to read remote file: {result.stderr}",
                        host=self.host
                    )
                
                # Decode and write to local file
                try:
                    file_data = base64.b64decode(result.stdout.strip())
                except Exception as e:
                    raise RunnerFileTransferError(
                        f"Failed to decode file data: {str(e)}",
                        host=self.host
                    )
                
                filename = os.path.basename(remote_path)
                local_path = os.path.join(local_dest, filename)
                
                with open(local_path, 'wb') as f:
                    f.write(file_data)
                
                bytes_transferred += len(file_data)
                files_fetched += 1
                
                self.logger.debug(f"Fetched {filename} ({len(file_data)} bytes)")
            
            end_ts = datetime.utcnow().isoformat()
            
            self.logger.info(
                f"Fetched {files_fetched} files ({bytes_transferred} bytes) to {local_dest}"
            )
            
            return RunnerResult(
                success=True,
                stdout=f"Fetched {files_fetched} files ({bytes_transferred} bytes)",
                start_ts=start_ts,
                end_ts=end_ts,
                metadata={
                    'bytes_transferred': bytes_transferred,
                    'files_fetched': files_fetched,
                    'local_dest': local_dest
                }
            )
            
        except RunnerFileTransferError:
            raise
        except Exception as e:
            raise RunnerFileTransferError(
                f"File fetch failed: {str(e)}",
                host=self.host,
                details={'error': str(e), 'error_type': type(e).__name__}
            )
    
    def cleanup(self, remote_path: str = None) -> RunnerResult:
        """
        Clean up staging directory on remote Windows host.
        
        Args:
            remote_path: Specific path to remove (default: staging directory)
        
        Returns:
            RunnerResult with cleanup summary
        """
        if not self.is_connected():
            raise RunnerConnectionError("Not connected", host=self.host)
        
        cleanup_path = remote_path or self._staging_path
        
        if not cleanup_path:
            self.logger.warning("No staging path to clean up")
            return RunnerResult(
                success=True,
                stdout="No staging path to clean up"
            )
        
        start_ts = datetime.utcnow().isoformat()
        
        try:
            ps_script = f"""
                $path = "{cleanup_path}"
                if (Test-Path $path) {{
                    Remove-Item -Path $path -Recurse -Force
                    Write-Host "Removed $path"
                }} else {{
                    Write-Host "Path not found: $path"
                }}
            """
            
            result = self._execute_powershell(ps_script)
            
            end_ts = datetime.utcnow().isoformat()
            
            if result.exit_code == 0:
                self.logger.info(f"Cleaned up: {cleanup_path}")
                self._staging_path = None
            else:
                self.logger.warning(f"Cleanup failed: {result.stderr}")
            
            return RunnerResult(
                success=(result.exit_code == 0),
                stdout=result.stdout,
                stderr=result.stderr,
                exit_code=result.exit_code,
                start_ts=start_ts,
                end_ts=end_ts,
                metadata={'cleaned_path': cleanup_path}
            )
            
        except Exception as e:
            raise RunnerExecutionError(
                f"Cleanup failed: {str(e)}",
                host=self.host,
                details={'path': cleanup_path, 'error': str(e)}
            )
    
    # ========================================================================
    # Private Helper Methods
    # ========================================================================
    
    def _execute_powershell(self, script: str, timeout: int = None) -> RunnerResult:
        """
        Execute PowerShell script and return structured result.
        
        Args:
            script: PowerShell script to execute
            timeout: Script timeout in seconds
        
        Returns:
            RunnerResult with script output
        """
        if not self._session:
            raise RunnerConnectionError("Not connected", host=self.host)
        
        try:
            # Update timeout if specified
            if timeout:
                original_timeout = self._session.operation_timeout_sec
                self._session.operation_timeout_sec = timeout
            
            # Execute script
            result = self._session.run_ps(script)
            
            # Restore original timeout
            if timeout:
                self._session.operation_timeout_sec = original_timeout
            
            # Decode output
            stdout = result.std_out.decode('utf-8', errors='replace')
            stderr = result.std_err.decode('utf-8', errors='replace')
            
            return RunnerResult(
                success=(result.status_code == 0),
                stdout=stdout,
                stderr=stderr,
                exit_code=result.status_code
            )
            
        except Exception as e:
            raise RunnerExecutionError(
                f"PowerShell execution failed: {str(e)}",
                host=self.host,
                details={'script': script[:100], 'error': str(e)}
            )


# ============================================================================
# Example Usage
# ============================================================================

if __name__ == "__main__":
    """Example WinRM runner usage"""
    import sys
    
    print("WinRMRunner - Example Usage")
    print("=" * 70)
    print()
    
    # Example host (from Stage 4 inventory)
    host = {
        'hostname': 'win-server01',
        'ip': '192.168.1.20',
        'os': 'windows',
        'connection_type': 'winrm',
        'port': 5986,
        'username': 'Administrator',
        'auth_method': 'ntlm'
    }
    
    print("Example 1: Basic PowerShell execution")
    print("-" * 70)
    print("try:")
    print("    with WinRMRunner(host, password='P@ssw0rd') as runner:")
    print("        result = runner.execute('Get-ComputerInfo | Select-Object CsName,OsName')")
    print("        print(f'Computer Info: {result.stdout}')")
    print("except RunnerConnectionError as e:")
    print("    print(f'Connection failed: {e}')")
    print()
    
    print("Example 2: File deployment workflow")
    print("-" * 70)
    print("try:")
    print("    runner = WinRMRunner(host, password='P@ssw0rd', use_ssl=True)")
    print("    runner.connect()")
    print("    ")
    print("    # Prepare staging")
    print("    stage_result = runner.prepare_staging()")
    print("    staging_path = stage_result.metadata['staging_path']")
    print("    ")
    print("    # Copy files")
    print("    runner.copy_files(['policy.zip'], staging_path)")
    print("    ")
    print("    # Execute deployment")
    print("    runner.execute(f'Expand-Archive {staging_path}\\policy.zip -Force')")
    print("    ")
    print("    # Cleanup")
    print("    runner.cleanup()")
    print("    runner.disconnect()")
    print("except RunnerError as e:")
    print("    print(f'Deployment failed: {e}')")
    print()
    
    print("Example 3: Error handling")
    print("-" * 70)
    print("try:")
    print("    runner = WinRMRunner(host, password='wrong_password')")
    print("    runner.connect()")
    print("except RunnerAuthenticationError as e:")
    print("    print(f'Auth failed: {e.message}')")
    print("    print(f'Host: {e.hostname}')")
    print("except RunnerConnectionError as e:")
    print("    print(f'Connection failed: {e.message}')")
    print("except RunnerTimeoutError as e:")
    print("    print(f'Timeout: {e.message}')")
    print()
    
    print("Note: WinRM requires proper configuration on Windows hosts:")
    print("  1. Enable WinRM: winrm quickconfig")
    print("  2. Configure HTTPS: winrm create winrm/config/Listener?Address=*+Transport=HTTPS")
    print("  3. Set authentication: winrm set winrm/config/service/auth @{Basic='true'}")
    print("  4. Allow remote access: Enable-PSRemoting -Force")
