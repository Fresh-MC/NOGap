"""
SSH Runner Implementation

This module provides an SSH-based runner implementation using Paramiko
for executing remote operations on Linux/Unix hosts.

Author: NOGap Team
Stage: 5 - Runner Interfaces & Abstract Worker Contract
"""

import os
import tempfile
from datetime import datetime
from typing import List, Dict, Optional
import logging

try:
    import paramiko
    from paramiko import SSHClient, AutoAddPolicy
    from scp import SCPClient, SCPException
    PARAMIKO_AVAILABLE = True
except ImportError:
    PARAMIKO_AVAILABLE = False
    paramiko = None
    SSHClient = None
    SCPClient = None
    SCPException = None

from .runner_base import (
    Runner, RunnerResult, RunnerError, RunnerConnectionError,
    RunnerAuthenticationError, RunnerTimeoutError, RunnerExecutionError,
    RunnerFileTransferError
)

logger = logging.getLogger(__name__)


class SSHRunner(Runner):
    """
    SSH-based runner implementation using Paramiko.
    
    Features:
    - SSH connection with key or password authentication
    - SCP file transfer (upload/download)
    - Remote command execution with timeout
    - Automatic connection management
    - Comprehensive error handling
    
    Requirements:
    - paramiko: SSH protocol implementation
    - scp: SCP file transfer wrapper
    
    Install: pip install paramiko scp
    """
    
    def __init__(self, host: Dict, timeout: int = 300, verbose: bool = False,
                 ssh_key_path: str = None, password: str = None,
                 known_hosts_policy: str = 'auto_add'):
        """
        Initialize SSH runner.
        
        Args:
            host: Host dictionary from Stage 4 inventory
            timeout: Default operation timeout in seconds
            verbose: Enable verbose logging
            ssh_key_path: Path to SSH private key file (default: ~/.ssh/id_rsa)
            password: SSH password (if not using key auth)
            known_hosts_policy: How to handle unknown hosts:
                - 'auto_add': Automatically add (default)
                - 'strict': Reject unknown hosts
                - 'warn': Warn but allow
        """
        super().__init__(host, timeout, verbose)
        
        # Check dependencies
        if not PARAMIKO_AVAILABLE:
            raise ImportError(
                "paramiko and scp are required for SSHRunner. "
                "Install with: pip install paramiko scp"
            )
        
        self.ssh_key_path = ssh_key_path
        self.password = password
        self.known_hosts_policy = known_hosts_policy
        
        # SSH client (created on connect)
        self._client: Optional[SSHClient] = None
        self._staging_path: Optional[str] = None
        
        # Validate configuration
        self.validate_host()
        
        if not self.ssh_key_path and not self.password:
            # Try default key locations
            default_keys = [
                os.path.expanduser('~/.ssh/id_rsa'),
                os.path.expanduser('~/.ssh/id_ed25519'),
                os.path.expanduser('~/.ssh/id_ecdsa')
            ]
            for key_path in default_keys:
                if os.path.exists(key_path):
                    self.ssh_key_path = key_path
                    self.logger.info(f"Using default SSH key: {key_path}")
                    break
            
            if not self.ssh_key_path:
                raise ValueError(
                    "No SSH key or password provided. Either specify ssh_key_path "
                    "or password, or ensure default key exists at ~/.ssh/id_rsa"
                )
    
    def connect(self) -> None:
        """
        Establish SSH connection to remote host.
        
        Raises:
            RunnerConnectionError: If connection fails
            RunnerAuthenticationError: If authentication fails
            RunnerTimeoutError: If connection times out
        """
        if self.is_connected():
            self.logger.debug(f"Already connected to {self.hostname}")
            return
        
        self.logger.info(f"Connecting to {self.hostname} ({self.ip}:{self.port})")
        
        try:
            self._client = SSHClient()
            
            # Set host key policy
            if self.known_hosts_policy == 'auto_add':
                self._client.set_missing_host_key_policy(AutoAddPolicy())
            elif self.known_hosts_policy == 'strict':
                self._client.load_system_host_keys()
            else:
                self._client.set_missing_host_key_policy(paramiko.WarningPolicy())
            
            # Connect with key or password
            connect_kwargs = {
                'hostname': self.ip,
                'port': self.port,
                'username': self.username,
                'timeout': self.timeout,
                'banner_timeout': 60
            }
            
            if self.ssh_key_path:
                self.logger.debug(f"Using SSH key: {self.ssh_key_path}")
                connect_kwargs['key_filename'] = self.ssh_key_path
            elif self.password:
                self.logger.debug("Using password authentication")
                connect_kwargs['password'] = self.password
            
            self._client.connect(**connect_kwargs)
            
            self.logger.info(f"Connected to {self.hostname}")
            
        except paramiko.AuthenticationException as e:
            raise RunnerAuthenticationError(
                f"Authentication failed: {str(e)}",
                host=self.host,
                details={'error': str(e)}
            )
        except paramiko.SSHException as e:
            if 'timed out' in str(e).lower():
                raise RunnerTimeoutError(
                    f"Connection timed out: {str(e)}",
                    host=self.host,
                    details={'error': str(e), 'timeout': self.timeout}
                )
            raise RunnerConnectionError(
                f"SSH connection failed: {str(e)}",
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
        """Close SSH connection"""
        if self._client:
            try:
                self._client.close()
                self.logger.info(f"Disconnected from {self.hostname}")
            except Exception as e:
                self.logger.warning(f"Error closing connection: {e}")
            finally:
                self._client = None
                self._staging_path = None
    
    def is_connected(self) -> bool:
        """Check if SSH connection is active"""
        if not self._client:
            return False
        
        transport = self._client.get_transport()
        return transport is not None and transport.is_active()
    
    def prepare_staging(self, remote_path: str = None) -> RunnerResult:
        """
        Prepare staging directory on remote host.
        
        Args:
            remote_path: Specific path to use (default: /tmp/nogap-staging-XXXXXX)
        
        Returns:
            RunnerResult with staging_path in metadata
        """
        if not self.is_connected():
            raise RunnerConnectionError("Not connected", host=self.host)
        
        start_ts = datetime.utcnow().isoformat()
        
        try:
            if remote_path:
                # Use specified path
                cmd = f"mkdir -p '{remote_path}'"
                result = self.execute(cmd)
                if not result.success:
                    raise RunnerExecutionError(
                        f"Failed to create staging directory: {result.stderr}",
                        host=self.host
                    )
                staging_path = remote_path
            else:
                # Create temporary directory
                cmd = "mktemp -d /tmp/nogap-staging-XXXXXX"
                result = self.execute(cmd)
                if not result.success:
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
        Copy files to remote host using SCP.
        
        Args:
            local_paths: List of local file/directory paths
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
            # Create SCP client
            with SCPClient(self._client.get_transport()) as scp:
                for local_path in local_paths:
                    if not os.path.exists(local_path):
                        raise RunnerFileTransferError(
                            f"Local path not found: {local_path}",
                            host=self.host
                        )
                    
                    self.logger.debug(f"Copying {local_path} to {remote_path}")
                    
                    # Upload file or directory
                    scp.put(local_path, remote_path, recursive=True)
                    
                    # Calculate size
                    if os.path.isfile(local_path):
                        bytes_transferred += os.path.getsize(local_path)
                        files_copied += 1
                    else:
                        for root, dirs, files in os.walk(local_path):
                            for f in files:
                                file_path = os.path.join(root, f)
                                bytes_transferred += os.path.getsize(file_path)
                                files_copied += 1
            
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
            
        except SCPException as e:
            raise RunnerFileTransferError(
                f"SCP transfer failed: {str(e)}",
                host=self.host,
                details={'error': str(e)}
            )
        except Exception as e:
            raise RunnerFileTransferError(
                f"File transfer failed: {str(e)}",
                host=self.host,
                details={'error': str(e), 'error_type': type(e).__name__}
            )
    
    def execute(self, command: str, timeout: int = None,
                cwd: str = None, env: Dict[str, str] = None) -> RunnerResult:
        """
        Execute command on remote host.
        
        Args:
            command: Shell command to execute
            timeout: Command timeout in seconds (None = use default)
            cwd: Working directory
            env: Environment variables
        
        Returns:
            RunnerResult with command output and exit code
        """
        if not self.is_connected():
            raise RunnerConnectionError("Not connected", host=self.host)
        
        # Build full command with environment and working directory
        full_command = command
        if env:
            env_str = ' '.join(f"{k}='{v}'" for k, v in env.items())
            full_command = f"{env_str} {full_command}"
        if cwd:
            full_command = f"cd '{cwd}' && {full_command}"
        
        start_ts = datetime.utcnow().isoformat()
        cmd_timeout = timeout or self.timeout
        
        self.logger.debug(f"Executing: {full_command}")
        
        try:
            stdin, stdout, stderr = self._client.exec_command(
                full_command,
                timeout=cmd_timeout
            )
            
            # Read output
            stdout_data = stdout.read().decode('utf-8', errors='replace')
            stderr_data = stderr.read().decode('utf-8', errors='replace')
            exit_code = stdout.channel.recv_exit_status()
            
            end_ts = datetime.utcnow().isoformat()
            
            success = (exit_code == 0)
            
            if not success:
                self.logger.warning(
                    f"Command failed with exit code {exit_code}: {command}"
                )
            
            return RunnerResult(
                success=success,
                stdout=stdout_data,
                stderr=stderr_data,
                exit_code=exit_code,
                start_ts=start_ts,
                end_ts=end_ts,
                metadata={'command': command}
            )
            
        except Exception as e:
            if 'timed out' in str(e).lower():
                raise RunnerTimeoutError(
                    f"Command timed out after {cmd_timeout}s: {command}",
                    host=self.host,
                    details={'command': command, 'timeout': cmd_timeout}
                )
            raise RunnerExecutionError(
                f"Command execution failed: {str(e)}",
                host=self.host,
                details={'command': command, 'error': str(e)}
            )
    
    def fetch_files(self, remote_paths: List[str], local_dest: str) -> RunnerResult:
        """
        Fetch files from remote host using SCP.
        
        Args:
            remote_paths: List of remote file/directory paths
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
            with SCPClient(self._client.get_transport()) as scp:
                for remote_path in remote_paths:
                    self.logger.debug(f"Fetching {remote_path} to {local_dest}")
                    
                    # Download file or directory
                    scp.get(remote_path, local_dest, recursive=True)
                    
                    # Calculate size (estimate from local)
                    local_name = os.path.basename(remote_path)
                    local_path = os.path.join(local_dest, local_name)
                    
                    if os.path.isfile(local_path):
                        bytes_transferred += os.path.getsize(local_path)
                        files_fetched += 1
                    elif os.path.isdir(local_path):
                        for root, dirs, files in os.walk(local_path):
                            for f in files:
                                file_path = os.path.join(root, f)
                                bytes_transferred += os.path.getsize(file_path)
                                files_fetched += 1
            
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
            
        except SCPException as e:
            raise RunnerFileTransferError(
                f"SCP fetch failed: {str(e)}",
                host=self.host,
                details={'error': str(e)}
            )
        except Exception as e:
            raise RunnerFileTransferError(
                f"File fetch failed: {str(e)}",
                host=self.host,
                details={'error': str(e), 'error_type': type(e).__name__}
            )
    
    def cleanup(self, remote_path: str = None) -> RunnerResult:
        """
        Clean up staging directory on remote host.
        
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
            cmd = f"rm -rf '{cleanup_path}'"
            result = self.execute(cmd)
            
            end_ts = datetime.utcnow().isoformat()
            
            if result.success:
                self.logger.info(f"Cleaned up: {cleanup_path}")
                self._staging_path = None
            else:
                self.logger.warning(f"Cleanup failed: {result.stderr}")
            
            return RunnerResult(
                success=result.success,
                stdout=f"Removed {cleanup_path}",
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


# ============================================================================
# Example Usage
# ============================================================================

if __name__ == "__main__":
    """Example SSH runner usage"""
    import sys
    
    print("SSHRunner - Example Usage")
    print("=" * 70)
    print()
    
    # Example host (from Stage 4 inventory)
    host = {
        'hostname': 'web01',
        'ip': '192.168.1.10',
        'os': 'linux',
        'connection_type': 'ssh',
        'port': 22,
        'username': 'admin',
        'auth_method': 'key'
    }
    
    print("Example 1: Basic command execution")
    print("-" * 70)
    print("try:")
    print("    with SSHRunner(host, ssh_key_path='~/.ssh/id_rsa') as runner:")
    print("        result = runner.execute('uname -a')")
    print("        print(f'OS Info: {result.stdout}')")
    print("except RunnerConnectionError as e:")
    print("    print(f'Connection failed: {e}')")
    print()
    
    print("Example 2: File deployment workflow")
    print("-" * 70)
    print("try:")
    print("    runner = SSHRunner(host, ssh_key_path='~/.ssh/id_rsa')")
    print("    runner.connect()")
    print("    ")
    print("    # Prepare staging")
    print("    stage_result = runner.prepare_staging()")
    print("    staging_path = stage_result.metadata['staging_path']")
    print("    ")
    print("    # Copy files")
    print("    runner.copy_files(['policy.tar.gz'], staging_path)")
    print("    ")
    print("    # Execute deployment")
    print("    runner.execute(f'tar -xzf {staging_path}/policy.tar.gz')")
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
    print("    runner = SSHRunner(host)")
    print("    runner.connect()")
    print("except RunnerAuthenticationError as e:")
    print("    print(f'Auth failed: {e.message}')")
    print("    print(f'Host: {e.hostname}')")
    print("except RunnerConnectionError as e:")
    print("    print(f'Connection failed: {e.message}')")
    print("except RunnerTimeoutError as e:")
    print("    print(f'Timeout: {e.message}')")
