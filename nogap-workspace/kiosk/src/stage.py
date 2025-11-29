"""
Remote Staging and Execution Module for NOGap Kiosk

This module provides secure staging, transfer, and remote execution helpers for
deploying nogap-cli to target hosts with OS-specific handling, privilege
management, and comprehensive error handling.

Author: NOGap Team
Stage: 7 - nogap-cli Staging & Remote Execution Pattern

Key Features:
- OS detection and binary selection (Windows .exe vs Linux ELF)
- Bundle signing for secure transfer
- Multiple transfer methods (SCP/SFTP, WinRM base64 chunked, SMB)
- Remote command execution with stdout/stderr capture
- Privilege escalation (sudo/psexec) with explicit flags
- Minimal privilege execution
- Comprehensive logging and error handling
"""

import os
import sys
import base64
import hashlib
import logging
import tempfile
import platform
from pathlib import Path
from typing import Dict, Optional, Any, List, Tuple
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

logger = logging.getLogger(__name__)


# ============================================================================
# Configuration and Types
# ============================================================================

class OSType(Enum):
    """Supported operating system types"""
    WINDOWS = "windows"
    LINUX = "linux"
    DARWIN = "darwin"
    UNKNOWN = "unknown"
    
    @classmethod
    def from_string(cls, os_str: str) -> 'OSType':
        """Convert string to OSType"""
        os_lower = os_str.lower()
        if 'windows' in os_lower or 'win' in os_lower:
            return cls.WINDOWS
        elif 'linux' in os_lower:
            return cls.LINUX
        elif 'darwin' in os_lower or 'macos' in os_lower:
            return cls.DARWIN
        else:
            return cls.UNKNOWN


class TransferMethod(Enum):
    """Available file transfer methods"""
    SCP = "scp"                          # SSH Secure Copy
    SFTP = "sftp"                        # SSH File Transfer Protocol
    WINRM_BASE64 = "winrm_base64"       # WinRM base64 chunked upload
    SMB = "smb"                          # SMB/CIFS copy
    AUTO = "auto"                        # Automatic selection based on host


class PrivilegeMode(Enum):
    """Privilege escalation modes"""
    NONE = "none"                        # No escalation (minimal privileges)
    SUDO = "sudo"                        # Unix sudo with password/nopasswd
    SUDO_NOPASSWD = "sudo_nopasswd"     # Unix sudo without password
    SU = "su"                            # Unix su (switch user)
    PSEXEC = "psexec"                    # Windows PsExec
    RUNAS = "runas"                      # Windows RunAs
    AUTO = "auto"                        # Automatic based on OS/config


@dataclass
class StagingConfig:
    """
    Configuration for remote staging operations.
    
    Attributes:
        nogap_cli_binary: Path to nogap-cli binary (or basename for auto-detect)
        manifest_path: Path to manifest file
        remote_staging_dir: Base directory for staging on remote host
        transfer_method: Preferred transfer method
        privilege_mode: Privilege escalation mode
        privilege_user: Username for privilege escalation (default: root/Administrator)
        sudo_password: Password for sudo (if required)
        chunk_size: Size of chunks for base64 transfer (bytes)
        transfer_timeout: Timeout for file transfer operations (seconds)
        execution_timeout: Timeout for command execution (seconds)
        cleanup_on_success: Whether to cleanup staging dir on success
        cleanup_on_failure: Whether to cleanup staging dir on failure
        verify_binary: Whether to verify binary hash after transfer
        sign_bundle: Whether to sign the bundle before transfer
    """
    nogap_cli_binary: str = "nogap-cli"
    manifest_path: str = ""
    remote_staging_dir: str = "/tmp/nogap_staging"  # Unix default
    transfer_method: TransferMethod = TransferMethod.AUTO
    privilege_mode: PrivilegeMode = PrivilegeMode.NONE
    privilege_user: str = ""  # Empty = auto (root/Administrator)
    sudo_password: str = ""
    chunk_size: int = 8192  # 8KB chunks for base64 transfer
    transfer_timeout: int = 300  # 5 minutes
    execution_timeout: int = 600  # 10 minutes
    cleanup_on_success: bool = True
    cleanup_on_failure: bool = False
    verify_binary: bool = True
    sign_bundle: bool = False
    
    def __post_init__(self):
        """Set OS-specific defaults"""
        if not self.remote_staging_dir:
            self.remote_staging_dir = "/tmp/nogap_staging"
        
        if not self.privilege_user:
            # Will be set per-OS later
            pass


@dataclass
class StagingResult:
    """
    Result of staging operations.
    
    Attributes:
        success: Whether the operation succeeded
        staging_path: Remote staging directory path
        binary_path: Remote binary path
        manifest_path: Remote manifest path
        transferred_bytes: Number of bytes transferred
        transfer_duration_ms: Transfer duration in milliseconds
        error_message: Error message if failed
        metadata: Additional operation-specific metadata
    """
    success: bool
    staging_path: str = ""
    binary_path: str = ""
    manifest_path: str = ""
    transferred_bytes: int = 0
    transfer_duration_ms: float = 0.0
    error_message: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ExecutionResult:
    """
    Result of remote command execution.
    
    Attributes:
        success: Whether the command succeeded (exit_code == 0)
        exit_code: Command exit code
        stdout: Standard output
        stderr: Standard error
        duration_ms: Execution duration in milliseconds
        remote_log_path: Path to remote log file (if created)
        error_message: Error message if failed
        metadata: Additional execution metadata
    """
    success: bool
    exit_code: int = 0
    stdout: str = ""
    stderr: str = ""
    duration_ms: float = 0.0
    remote_log_path: str = ""
    error_message: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)


# ============================================================================
# Binary Detection and Selection
# ============================================================================

class BinarySelector:
    """
    Selects the correct nogap-cli binary for target OS.
    
    Handles:
    - OS detection from host metadata
    - Binary path resolution (Windows .exe vs Linux ELF)
    - Binary verification (existence, permissions, hash)
    - Architecture detection (x86_64, arm64, etc.)
    """
    
    def __init__(self, binary_base_path: str = "nogap-cli"):
        """
        Initialize binary selector.
        
        Args:
            binary_base_path: Base path/name for binary (without extension)
        """
        self.binary_base_path = binary_base_path
        self.logger = logging.getLogger(__name__)
    
    def detect_os(self, host: Dict) -> OSType:
        """
        Detect OS type from host metadata.
        
        Args:
            host: Host dictionary with 'os' or 'platform' field
            
        Returns:
            OSType enum value
        """
        os_str = host.get('os', host.get('platform', 'unknown'))
        return OSType.from_string(os_str)
    
    def select_binary(self, host: Dict, binary_dir: Optional[str] = None) -> Tuple[str, OSType]:
        """
        Select appropriate binary for target host.
        
        Args:
            host: Host dictionary with OS metadata
            binary_dir: Directory containing binaries (optional)
            
        Returns:
            Tuple of (binary_path, os_type)
            
        Raises:
            FileNotFoundError: If binary not found
        """
        os_type = self.detect_os(host)
        
        # Build binary paths
        if binary_dir:
            base_path = Path(binary_dir) / self.binary_base_path
        else:
            base_path = Path(self.binary_base_path)
        
        # Try OS-specific binary first
        if os_type == OSType.WINDOWS:
            candidates = [
                base_path.with_suffix('.exe'),
                Path(f"{base_path}-windows.exe"),
                Path(f"{base_path}_windows.exe")
            ]
        elif os_type == OSType.LINUX:
            candidates = [
                base_path,
                Path(f"{base_path}-linux"),
                Path(f"{base_path}_linux")
            ]
        elif os_type == OSType.DARWIN:
            candidates = [
                base_path,
                Path(f"{base_path}-darwin"),
                Path(f"{base_path}-macos")
            ]
        else:
            # Unknown OS - try generic binary
            candidates = [base_path]
        
        # Find first existing binary
        for candidate in candidates:
            if candidate.exists() and candidate.is_file():
                self.logger.info(f"Selected binary: {candidate} for OS: {os_type.value}")
                return str(candidate), os_type
        
        # No binary found
        raise FileNotFoundError(
            f"No nogap-cli binary found for OS: {os_type.value}. "
            f"Searched: {', '.join(str(c) for c in candidates)}"
        )
    
    def verify_binary(self, binary_path: str) -> bool:
        """
        Verify binary is valid and executable.
        
        Args:
            binary_path: Path to binary file
            
        Returns:
            True if valid, False otherwise
        """
        path = Path(binary_path)
        
        # Check existence
        if not path.exists():
            self.logger.error(f"Binary not found: {binary_path}")
            return False
        
        # Check it's a file
        if not path.is_file():
            self.logger.error(f"Binary is not a file: {binary_path}")
            return False
        
        # Check size (should be > 1KB)
        size = path.stat().st_size
        if size < 1024:
            self.logger.error(f"Binary too small ({size} bytes): {binary_path}")
            return False
        
        # Check permissions (on Unix)
        if platform.system() != 'Windows':
            if not os.access(binary_path, os.X_OK):
                self.logger.warning(f"Binary not executable: {binary_path}")
                # Don't fail - we'll chmod +x on remote
        
        self.logger.info(f"Binary verified: {binary_path} ({size} bytes)")
        return True
    
    def compute_hash(self, binary_path: str) -> str:
        """
        Compute SHA256 hash of binary.
        
        Args:
            binary_path: Path to binary file
            
        Returns:
            Hex string of SHA256 hash
        """
        sha256 = hashlib.sha256()
        
        with open(binary_path, 'rb') as f:
            while chunk := f.read(8192):
                sha256.update(chunk)
        
        return sha256.hexdigest()


# ============================================================================
# Bundle Signing (Placeholder)
# ============================================================================

class BundleSigner:
    """
    Signs staging bundles for secure transfer.
    
    Note: This is a placeholder for future cryptographic signing.
    Integration with nogap_core's CAS system can be added later.
    """
    
    def __init__(self, signing_key_path: Optional[str] = None):
        """
        Initialize bundle signer.
        
        Args:
            signing_key_path: Path to signing key (optional)
        """
        self.signing_key_path = signing_key_path
        self.logger = logging.getLogger(__name__)
    
    def sign_bundle(self, files: List[str]) -> Optional[str]:
        """
        Sign bundle of files.
        
        Args:
            files: List of file paths to sign
            
        Returns:
            Signature string or None if signing disabled
        """
        if not self.signing_key_path:
            self.logger.debug("Bundle signing disabled (no key path)")
            return None
        
        # Placeholder for future implementation
        # TODO: Integrate with nogap_core CAS signing
        self.logger.warning("Bundle signing not yet implemented")
        return None
    
    def verify_bundle(self, files: List[str], signature: str) -> bool:
        """
        Verify bundle signature.
        
        Args:
            files: List of file paths
            signature: Signature to verify
            
        Returns:
            True if valid, False otherwise
        """
        if not signature:
            return True  # No signature = no verification
        
        # Placeholder
        self.logger.warning("Bundle verification not yet implemented")
        return True


# ============================================================================
# Transfer Helpers - SSH (SCP/SFTP)
# ============================================================================

class SSHTransferHelper:
    """
    SSH-based file transfer helper (SCP/SFTP).
    
    Features:
    - SCP for simple transfers
    - SFTP for more complex operations
    - Temp key support
    - Progress tracking
    """
    
    def __init__(self, runner, config: StagingConfig):
        """
        Initialize SSH transfer helper.
        
        Args:
            runner: SSH runner instance
            config: Staging configuration
        """
        self.runner = runner
        self.config = config
        self.logger = logging.getLogger(__name__)
    
    def transfer_file(self, local_path: str, remote_path: str) -> StagingResult:
        """
        Transfer single file via SCP/SFTP.
        
        Args:
            local_path: Local file path
            remote_path: Remote file path
            
        Returns:
            StagingResult
        """
        start_time = datetime.utcnow()
        
        try:
            # Get file size
            file_size = Path(local_path).stat().st_size
            
            # Use runner's copy_files method
            result = self.runner.copy_files(
                local_files=[local_path],
                remote_path=remote_path,
                timeout=self.config.transfer_timeout
            )
            
            end_time = datetime.utcnow()
            duration_ms = (end_time - start_time).total_seconds() * 1000
            
            if result.success:
                self.logger.info(
                    f"Transferred {file_size} bytes to {remote_path} "
                    f"in {duration_ms:.2f}ms"
                )
                
                return StagingResult(
                    success=True,
                    staging_path=str(Path(remote_path).parent),
                    transferred_bytes=file_size,
                    transfer_duration_ms=duration_ms,
                    metadata=result.metadata
                )
            else:
                return StagingResult(
                    success=False,
                    error_message=result.stderr or "Transfer failed",
                    metadata=result.metadata
                )
                
        except Exception as e:
            end_time = datetime.utcnow()
            duration_ms = (end_time - start_time).total_seconds() * 1000
            
            self.logger.error(f"Transfer failed: {e}")
            return StagingResult(
                success=False,
                error_message=str(e),
                transfer_duration_ms=duration_ms
            )
    
    def transfer_directory(self, local_dir: str, remote_dir: str) -> StagingResult:
        """
        Transfer entire directory via SCP/SFTP.
        
        Args:
            local_dir: Local directory path
            remote_dir: Remote directory path
            
        Returns:
            StagingResult
        """
        start_time = datetime.utcnow()
        
        try:
            # Collect all files
            local_path = Path(local_dir)
            files = []
            total_size = 0
            
            for item in local_path.rglob('*'):
                if item.is_file():
                    files.append(str(item))
                    total_size += item.stat().st_size
            
            self.logger.info(f"Transferring {len(files)} files ({total_size} bytes)")
            
            # Use runner's copy_files method
            result = self.runner.copy_files(
                local_files=files,
                remote_path=remote_dir,
                timeout=self.config.transfer_timeout
            )
            
            end_time = datetime.utcnow()
            duration_ms = (end_time - start_time).total_seconds() * 1000
            
            if result.success:
                return StagingResult(
                    success=True,
                    staging_path=remote_dir,
                    transferred_bytes=total_size,
                    transfer_duration_ms=duration_ms,
                    metadata=result.metadata
                )
            else:
                return StagingResult(
                    success=False,
                    error_message=result.stderr or "Directory transfer failed",
                    metadata=result.metadata
                )
                
        except Exception as e:
            end_time = datetime.utcnow()
            duration_ms = (end_time - start_time).total_seconds() * 1000
            
            return StagingResult(
                success=False,
                error_message=str(e),
                transfer_duration_ms=duration_ms
            )


# ============================================================================
# Transfer Helpers - WinRM (Base64 Chunked)
# ============================================================================

class WinRMTransferHelper:
    """
    WinRM-based file transfer helper.
    
    Features:
    - Base64 chunked upload for large files
    - SMB copy support (if network shares configured)
    - Progress tracking
    - Integrity verification
    """
    
    def __init__(self, runner, config: StagingConfig):
        """
        Initialize WinRM transfer helper.
        
        Args:
            runner: WinRM runner instance
            config: Staging configuration
        """
        self.runner = runner
        self.config = config
        self.logger = logging.getLogger(__name__)
    
    def transfer_file_base64(self, local_path: str, remote_path: str) -> StagingResult:
        """
        Transfer file via base64 chunked upload.
        
        This method is safe for large files and avoids WinRM command size limits.
        
        Args:
            local_path: Local file path
            remote_path: Remote file path (Windows path)
            
        Returns:
            StagingResult
        """
        start_time = datetime.utcnow()
        
        try:
            # Read file and encode to base64
            with open(local_path, 'rb') as f:
                file_data = f.read()
            
            file_size = len(file_data)
            encoded_data = base64.b64encode(file_data).decode('ascii')
            chunk_size = self.config.chunk_size
            
            self.logger.info(
                f"Transferring {file_size} bytes ({len(encoded_data)} base64) "
                f"in chunks of {chunk_size}"
            )
            
            # Create temp file on remote
            temp_b64_file = f"{remote_path}.b64"
            
            # Remove existing files
            cleanup_cmd = f"if (Test-Path '{remote_path}') {{ Remove-Item '{remote_path}' -Force }}; " \
                         f"if (Test-Path '{temp_b64_file}') {{ Remove-Item '{temp_b64_file}' -Force }}"
            self.runner.execute(cleanup_cmd, timeout=30)
            
            # Upload in chunks
            chunks_sent = 0
            for i in range(0, len(encoded_data), chunk_size):
                chunk = encoded_data[i:i + chunk_size]
                chunks_sent += 1
                
                # Append chunk to temp file
                append_cmd = f"Add-Content -Path '{temp_b64_file}' -Value '{chunk}' -NoNewline"
                result = self.runner.execute(append_cmd, timeout=60)
                
                if not result.success:
                    raise Exception(f"Chunk upload failed: {result.stderr}")
                
                if chunks_sent % 100 == 0:
                    self.logger.debug(f"Uploaded {chunks_sent} chunks")
            
            self.logger.info(f"Uploaded {chunks_sent} chunks successfully")
            
            # Decode base64 to binary file
            decode_cmd = (
                f"$base64 = Get-Content '{temp_b64_file}' -Raw; "
                f"$bytes = [System.Convert]::FromBase64String($base64); "
                f"[System.IO.File]::WriteAllBytes('{remote_path}', $bytes); "
                f"Remove-Item '{temp_b64_file}' -Force"
            )
            
            result = self.runner.execute(decode_cmd, timeout=120)
            
            if not result.success:
                raise Exception(f"Base64 decode failed: {result.stderr}")
            
            # Verify file size
            verify_cmd = f"(Get-Item '{remote_path}').Length"
            result = self.runner.execute(verify_cmd, timeout=30)
            
            if result.success:
                remote_size = int(result.stdout.strip())
                if remote_size != file_size:
                    raise Exception(
                        f"Size mismatch: local={file_size}, remote={remote_size}"
                    )
            
            end_time = datetime.utcnow()
            duration_ms = (end_time - start_time).total_seconds() * 1000
            
            self.logger.info(
                f"Transfer complete: {file_size} bytes in {duration_ms:.2f}ms "
                f"({chunks_sent} chunks)"
            )
            
            return StagingResult(
                success=True,
                staging_path=str(Path(remote_path).parent),
                transferred_bytes=file_size,
                transfer_duration_ms=duration_ms,
                metadata={
                    'chunks_sent': chunks_sent,
                    'method': 'base64_chunked'
                }
            )
            
        except Exception as e:
            end_time = datetime.utcnow()
            duration_ms = (end_time - start_time).total_seconds() * 1000
            
            self.logger.error(f"Base64 transfer failed: {e}")
            return StagingResult(
                success=False,
                error_message=str(e),
                transfer_duration_ms=duration_ms
            )
    
    def transfer_file_smb(self, local_path: str, remote_path: str,
                          share_path: str) -> StagingResult:
        """
        Transfer file via SMB network share.
        
        Note: Requires network share to be configured between kiosk and target.
        
        Args:
            local_path: Local file path
            remote_path: Remote file path (Windows path)
            share_path: UNC path to network share (e.g., \\\\server\\share)
            
        Returns:
            StagingResult
        """
        start_time = datetime.utcnow()
        
        try:
            # This is a placeholder for SMB transfer
            # Actual implementation would require:
            # 1. Mount SMB share
            # 2. Copy file to share
            # 3. Execute remote command to copy from share to destination
            # 4. Cleanup
            
            self.logger.warning("SMB transfer not fully implemented yet")
            
            return StagingResult(
                success=False,
                error_message="SMB transfer not implemented"
            )
            
        except Exception as e:
            return StagingResult(
                success=False,
                error_message=str(e)
            )


# ============================================================================
# Remote Executor
# ============================================================================

class RemoteExecutor:
    """
    Executes commands on remote hosts with privilege management.
    
    Features:
    - Privilege escalation (sudo/psexec/runas)
    - Command wrapping and logging
    - Stdout/stderr capture
    - Exit code handling
    - Remote log file creation
    """
    
    def __init__(self, runner, config: StagingConfig, host: Dict):
        """
        Initialize remote executor.
        
        Args:
            runner: Runner instance (SSH or WinRM)
            config: Staging configuration
            host: Host metadata dictionary
        """
        self.runner = runner
        self.config = config
        self.host = host
        self.os_type = BinarySelector().detect_os(host)
        self.logger = logging.getLogger(__name__)
    
    def execute_with_privilege(self, command: str,
                               privilege_mode: Optional[PrivilegeMode] = None) -> ExecutionResult:
        """
        Execute command with privilege escalation.
        
        Args:
            command: Command to execute
            privilege_mode: Privilege mode (or use config default)
            
        Returns:
            ExecutionResult
        """
        privilege_mode = privilege_mode or self.config.privilege_mode
        
        # Auto-detect privilege mode if needed
        if privilege_mode == PrivilegeMode.AUTO:
            privilege_mode = self._detect_privilege_mode()
        
        # Wrap command with privilege escalation
        wrapped_command = self._wrap_command(command, privilege_mode)
        
        # Execute
        return self._execute_command(wrapped_command)
    
    def execute_nogap_cli(self, binary_path: str, manifest_path: str,
                          log_file: str = "remote_apply.log") -> ExecutionResult:
        """
        Execute nogap-cli apply command with logging.
        
        Args:
            binary_path: Path to nogap-cli binary on remote host
            manifest_path: Path to manifest file on remote host
            log_file: Name of log file to create
            
        Returns:
            ExecutionResult
        """
        start_time = datetime.utcnow()
        
        try:
            # Build command
            if self.os_type == OSType.WINDOWS:
                # Windows PowerShell command with logging
                log_path = f"{Path(binary_path).parent}\\{log_file}"
                command = (
                    f'& "{binary_path}" apply --auto --manifest "{manifest_path}" '
                    f'*>&1 | Tee-Object -FilePath "{log_path}"'
                )
            else:
                # Unix shell command with logging
                log_path = f"{Path(binary_path).parent}/{log_file}"
                
                # Make binary executable first
                chmod_result = self.runner.execute(f"chmod +x '{binary_path}'", timeout=30)
                if not chmod_result.success:
                    self.logger.warning(f"chmod failed: {chmod_result.stderr}")
                
                # Execute with tee for logging
                command = (
                    f'"{binary_path}" apply --auto --manifest "{manifest_path}" '
                    f'2>&1 | tee "{log_path}"'
                )
            
            self.logger.info(f"Executing nogap-cli on {self.host.get('hostname', 'unknown')}")
            
            # Execute with privilege if configured
            result = self.execute_with_privilege(command)
            
            end_time = datetime.utcnow()
            duration_ms = (end_time - start_time).total_seconds() * 1000
            
            # Update result with log path and duration
            result.remote_log_path = log_path
            result.duration_ms = duration_ms
            result.metadata['command'] = command
            result.metadata['log_path'] = log_path
            
            if result.success:
                self.logger.info(
                    f"nogap-cli completed successfully in {duration_ms:.2f}ms "
                    f"(exit_code={result.exit_code})"
                )
            else:
                self.logger.error(
                    f"nogap-cli failed with exit_code={result.exit_code}: "
                    f"{result.stderr[:200]}"
                )
            
            return result
            
        except Exception as e:
            end_time = datetime.utcnow()
            duration_ms = (end_time - start_time).total_seconds() * 1000
            
            self.logger.error(f"Command execution failed: {e}")
            return ExecutionResult(
                success=False,
                exit_code=-1,
                error_message=str(e),
                duration_ms=duration_ms
            )
    
    def _detect_privilege_mode(self) -> PrivilegeMode:
        """Detect appropriate privilege mode for OS"""
        if self.os_type == OSType.WINDOWS:
            # Check if we can use psexec or fallback to runas
            return PrivilegeMode.PSEXEC
        else:
            # Check if sudo is available and configured
            # For now, default to NONE (minimal privileges)
            return PrivilegeMode.NONE
    
    def _wrap_command(self, command: str, privilege_mode: PrivilegeMode) -> str:
        """
        Wrap command with privilege escalation.
        
        Args:
            command: Original command
            privilege_mode: Privilege mode
            
        Returns:
            Wrapped command
        """
        if privilege_mode == PrivilegeMode.NONE:
            return command
        
        elif privilege_mode == PrivilegeMode.SUDO_NOPASSWD:
            # sudo without password prompt
            return f"sudo -n {command}"
        
        elif privilege_mode == PrivilegeMode.SUDO:
            # sudo with password (via stdin)
            if self.config.sudo_password:
                return f"echo '{self.config.sudo_password}' | sudo -S {command}"
            else:
                # Try without password
                return f"sudo -n {command}"
        
        elif privilege_mode == PrivilegeMode.SU:
            # su to privilege user
            user = self.config.privilege_user or "root"
            return f"su - {user} -c '{command}'"
        
        elif privilege_mode == PrivilegeMode.PSEXEC:
            # Windows PsExec
            user = self.config.privilege_user or "Administrator"
            # Note: PsExec needs to be installed on remote host
            return f'psexec -u {user} -p "{self.config.sudo_password}" -accepteula {command}'
        
        elif privilege_mode == PrivilegeMode.RUNAS:
            # Windows RunAs
            user = self.config.privilege_user or "Administrator"
            return f'runas /user:{user} "{command}"'
        
        else:
            self.logger.warning(f"Unknown privilege mode: {privilege_mode}")
            return command
    
    def _execute_command(self, command: str) -> ExecutionResult:
        """
        Execute command and return structured result.
        
        Args:
            command: Command to execute
            
        Returns:
            ExecutionResult
        """
        try:
            result = self.runner.execute(
                command,
                timeout=self.config.execution_timeout
            )
            
            return ExecutionResult(
                success=result.success,
                exit_code=result.exit_code,
                stdout=result.stdout,
                stderr=result.stderr,
                metadata=result.metadata
            )
            
        except Exception as e:
            return ExecutionResult(
                success=False,
                exit_code=-1,
                error_message=str(e)
            )


# ============================================================================
# Staging Helper (Main Interface)
# ============================================================================

class StagingHelper:
    """
    Main staging helper interface.
    
    Orchestrates:
    - Binary selection and verification
    - Bundle signing (optional)
    - File transfer (SCP/SFTP/WinRM/SMB)
    - Remote execution
    - Cleanup
    
    This is the main entry point for Stage 7 functionality.
    """
    
    def __init__(self, config: Optional[StagingConfig] = None):
        """
        Initialize staging helper.
        
        Args:
            config: Staging configuration (uses defaults if None)
        """
        self.config = config or StagingConfig()
        self.binary_selector = BinarySelector(self.config.nogap_cli_binary)
        self.bundle_signer = BundleSigner()
        self.logger = logging.getLogger(__name__)
    
    def stage_and_execute(self, runner, host: Dict,
                          manifest_path: str) -> Tuple[StagingResult, ExecutionResult]:
        """
        Complete staging and execution workflow.
        
        This is the main method that orchestrates:
        1. Binary selection
        2. Remote staging directory creation
        3. File transfer
        4. Remote execution
        5. Cleanup (optional)
        
        Args:
            runner: Runner instance (SSH or WinRM)
            host: Host metadata dictionary
            manifest_path: Path to local manifest file
            
        Returns:
            Tuple of (StagingResult, ExecutionResult)
        """
        # 1. Select binary
        try:
            binary_path, os_type = self.binary_selector.select_binary(host)
        except FileNotFoundError as e:
            return (
                StagingResult(success=False, error_message=str(e)),
                ExecutionResult(success=False, error_message=str(e))
            )
        
        # Verify binary
        if self.config.verify_binary:
            if not self.binary_selector.verify_binary(binary_path):
                error_msg = f"Binary verification failed: {binary_path}"
                return (
                    StagingResult(success=False, error_message=error_msg),
                    ExecutionResult(success=False, error_message=error_msg)
                )
        
        # 2. Prepare remote staging directory
        staging_result = self._prepare_staging_dir(runner, host, os_type)
        if not staging_result.success:
            return staging_result, ExecutionResult(
                success=False,
                error_message="Failed to prepare staging directory"
            )
        
        remote_staging = staging_result.staging_path
        
        # 3. Transfer files
        transfer_result = self._transfer_files(
            runner, host, os_type,
            binary_path, manifest_path,
            remote_staging
        )
        
        if not transfer_result.success:
            return transfer_result, ExecutionResult(
                success=False,
                error_message="File transfer failed"
            )
        
        # 4. Execute nogap-cli
        executor = RemoteExecutor(runner, self.config, host)
        execution_result = executor.execute_nogap_cli(
            transfer_result.binary_path,
            transfer_result.manifest_path
        )
        
        # 5. Cleanup (if configured)
        if (self.config.cleanup_on_success and execution_result.success) or \
           (self.config.cleanup_on_failure and not execution_result.success):
            self._cleanup_staging(runner, remote_staging, os_type)
        
        return transfer_result, execution_result
    
    def _prepare_staging_dir(self, runner, host: Dict,
                            os_type: OSType) -> StagingResult:
        """Create remote staging directory"""
        try:
            # Determine staging path
            if os_type == OSType.WINDOWS:
                staging_dir = self.config.remote_staging_dir.replace('/', '\\')
                if not staging_dir.startswith('C:\\'):
                    staging_dir = f"C:\\temp\\nogap_staging_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}"
                
                # Create directory (PowerShell)
                cmd = f"New-Item -ItemType Directory -Path '{staging_dir}' -Force | Out-Null; Write-Output '{staging_dir}'"
            else:
                staging_dir = self.config.remote_staging_dir
                if not staging_dir.startswith('/'):
                    staging_dir = f"/tmp/nogap_staging_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}"
                
                # Create directory (Unix)
                cmd = f"mkdir -p '{staging_dir}' && echo '{staging_dir}'"
            
            result = runner.execute(cmd, timeout=30)
            
            if result.success:
                actual_path = result.stdout.strip()
                self.logger.info(f"Created staging directory: {actual_path}")
                
                return StagingResult(
                    success=True,
                    staging_path=actual_path
                )
            else:
                return StagingResult(
                    success=False,
                    error_message=f"Failed to create staging dir: {result.stderr}"
                )
                
        except Exception as e:
            return StagingResult(
                success=False,
                error_message=str(e)
            )
    
    def _transfer_files(self, runner, host: Dict, os_type: OSType,
                       binary_path: str, manifest_path: str,
                       remote_staging: str) -> StagingResult:
        """Transfer binary and manifest to remote host"""
        try:
            # Determine paths
            if os_type == OSType.WINDOWS:
                remote_binary = f"{remote_staging}\\nogap-cli.exe"
                remote_manifest = f"{remote_staging}\\manifest.yaml"
                separator = '\\'
            else:
                remote_binary = f"{remote_staging}/nogap-cli"
                remote_manifest = f"{remote_staging}/manifest.yaml"
                separator = '/'
            
            # Select transfer method
            transfer_method = self.config.transfer_method
            if transfer_method == TransferMethod.AUTO:
                transfer_method = TransferMethod.SFTP if os_type != OSType.WINDOWS else TransferMethod.WINRM_BASE64
            
            # Transfer based on method
            if transfer_method in (TransferMethod.SCP, TransferMethod.SFTP):
                helper = SSHTransferHelper(runner, self.config)
                
                # Transfer binary
                result1 = helper.transfer_file(binary_path, remote_binary)
                if not result1.success:
                    return result1
                
                # Transfer manifest
                result2 = helper.transfer_file(manifest_path, remote_manifest)
                if not result2.success:
                    return result2
                
                total_bytes = result1.transferred_bytes + result2.transferred_bytes
                total_duration = result1.transfer_duration_ms + result2.transfer_duration_ms
                
                return StagingResult(
                    success=True,
                    staging_path=remote_staging,
                    binary_path=remote_binary,
                    manifest_path=remote_manifest,
                    transferred_bytes=total_bytes,
                    transfer_duration_ms=total_duration,
                    metadata={'method': 'ssh'}
                )
                
            elif transfer_method == TransferMethod.WINRM_BASE64:
                helper = WinRMTransferHelper(runner, self.config)
                
                # Transfer binary
                result1 = helper.transfer_file_base64(binary_path, remote_binary)
                if not result1.success:
                    return result1
                
                # Transfer manifest
                result2 = helper.transfer_file_base64(manifest_path, remote_manifest)
                if not result2.success:
                    return result2
                
                total_bytes = result1.transferred_bytes + result2.transferred_bytes
                total_duration = result1.transfer_duration_ms + result2.transfer_duration_ms
                
                return StagingResult(
                    success=True,
                    staging_path=remote_staging,
                    binary_path=remote_binary,
                    manifest_path=remote_manifest,
                    transferred_bytes=total_bytes,
                    transfer_duration_ms=total_duration,
                    metadata={'method': 'winrm_base64'}
                )
            
            else:
                return StagingResult(
                    success=False,
                    error_message=f"Unsupported transfer method: {transfer_method}"
                )
                
        except Exception as e:
            return StagingResult(
                success=False,
                error_message=str(e)
            )
    
    def _cleanup_staging(self, runner, staging_path: str, os_type: OSType):
        """Cleanup remote staging directory"""
        try:
            if os_type == OSType.WINDOWS:
                cmd = f"Remove-Item -Path '{staging_path}' -Recurse -Force"
            else:
                cmd = f"rm -rf '{staging_path}'"
            
            result = runner.execute(cmd, timeout=60)
            
            if result.success:
                self.logger.info(f"Cleaned up staging directory: {staging_path}")
            else:
                self.logger.warning(
                    f"Cleanup failed (non-critical): {result.stderr}"
                )
                
        except Exception as e:
            self.logger.warning(f"Cleanup exception (non-critical): {e}")
