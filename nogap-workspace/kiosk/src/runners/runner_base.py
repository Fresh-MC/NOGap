"""
Abstract Runner Base Class

This module defines the abstract base class for all runner implementations
in the NOGap Kiosk system. Runners are responsible for executing remote
operations on deployment endpoints.

Author: NOGap Team
Stage: 5 - Runner Interfaces & Abstract Worker Contract
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import List, Dict, Optional, Any
from datetime import datetime
import logging

logger = logging.getLogger(__name__)


# ============================================================================
# Result Object
# ============================================================================

@dataclass
class RunnerResult:
    """
    Structured result object returned by runner operations.
    
    Attributes:
        success: Whether the operation succeeded
        stdout: Standard output from command execution
        stderr: Standard error from command execution
        exit_code: Exit code from command (0 = success, non-zero = error)
        start_ts: ISO timestamp when operation started
        end_ts: ISO timestamp when operation completed
        duration_ms: Operation duration in milliseconds
        metadata: Additional operation-specific metadata
    """
    success: bool
    stdout: str = ""
    stderr: str = ""
    exit_code: int = 0
    start_ts: str = ""
    end_ts: str = ""
    duration_ms: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    def __post_init__(self):
        """Calculate duration if timestamps are provided"""
        if self.start_ts and self.end_ts and self.duration_ms == 0.0:
            try:
                start = datetime.fromisoformat(self.start_ts)
                end = datetime.fromisoformat(self.end_ts)
                self.duration_ms = (end - start).total_seconds() * 1000
            except ValueError:
                pass
    
    def __str__(self) -> str:
        """Human-readable string representation"""
        status = "SUCCESS" if self.success else "FAILED"
        return (f"RunnerResult({status}, exit_code={self.exit_code}, "
                f"duration={self.duration_ms:.2f}ms)")
    
    def __repr__(self) -> str:
        return self.__str__()


# ============================================================================
# Structured Exceptions
# ============================================================================

class RunnerError(Exception):
    """Base exception for all runner errors"""
    def __init__(self, message: str, host: Optional[Dict] = None, 
                 details: Optional[Dict] = None):
        """
        Initialize runner error.
        
        Args:
            message: Human-readable error message
            host: Host dictionary (from Stage 4 host inventory)
            details: Additional error details
        """
        super().__init__(message)
        self.message = message
        self.host = host
        self.details = details or {}
        
        # Extract hostname for logging
        self.hostname = host.get('hostname', 'unknown') if host else 'unknown'
    
    def __str__(self) -> str:
        if self.hostname != 'unknown':
            return f"{self.__class__.__name__}: [{self.hostname}] {self.message}"
        return f"{self.__class__.__name__}: {self.message}"


class RunnerConnectionError(RunnerError):
    """
    Raised when connection to remote host fails.
    
    Common causes:
    - Host unreachable (network issue)
    - Port not open (firewall blocking)
    - Service not running (SSH/WinRM daemon down)
    - Connection timeout
    """
    pass


class RunnerAuthenticationError(RunnerError):
    """
    Raised when authentication fails.
    
    Common causes:
    - Invalid credentials (username/password)
    - SSH key not authorized
    - Kerberos ticket expired
    - Account locked or disabled
    """
    pass


class RunnerTimeoutError(RunnerError):
    """
    Raised when operation times out.
    
    Common causes:
    - Command execution exceeds timeout
    - File transfer too slow
    - Remote system unresponsive
    """
    pass


class RunnerExecutionError(RunnerError):
    """
    Raised when command execution fails.
    
    Common causes:
    - Command not found
    - Permission denied
    - Command returns non-zero exit code
    - Syntax error in command
    """
    pass


class RunnerFileTransferError(RunnerError):
    """
    Raised when file transfer fails.
    
    Common causes:
    - Permission denied on remote
    - Disk full on remote
    - File not found
    - Network error during transfer
    """
    pass


# ============================================================================
# Abstract Runner Base Class
# ============================================================================

class Runner(ABC):
    """
    Abstract base class for all runner implementations.
    
    A Runner is responsible for executing remote operations on deployment
    endpoints. It provides a consistent interface for:
    - Preparing staging directories
    - Copying files to/from remote hosts
    - Executing commands remotely
    - Fetching results
    - Cleaning up temporary resources
    
    Concrete implementations must implement all abstract methods and handle
    platform-specific details (SSH, WinRM, etc.).
    """
    
    def __init__(self, host: Dict, timeout: int = 300, verbose: bool = False):
        """
        Initialize runner with host configuration.
        
        Args:
            host: Host dictionary from Stage 4 inventory with keys:
                  hostname, ip, os, connection_type, port, username, auth_method
            timeout: Default operation timeout in seconds (default: 300)
            verbose: Enable verbose logging
        """
        self.host = host
        self.timeout = timeout
        self.verbose = verbose
        
        # Extract common host attributes
        self.hostname = host.get('hostname', 'unknown')
        self.ip = host.get('ip', '')
        self.port = host.get('port', 22)
        self.username = host.get('username', '')
        self.os = host.get('os', 'unknown')
        self.connection_type = host.get('connection_type', 'ssh')
        
        # Setup logging
        self.logger = logging.getLogger(f"{__name__}.{self.__class__.__name__}")
        if verbose:
            self.logger.setLevel(logging.DEBUG)
        
        self.logger.info(f"Initialized {self.__class__.__name__} for {self.hostname} ({self.ip})")
    
    # ========================================================================
    # Abstract Methods (must be implemented by subclasses)
    # ========================================================================
    
    @abstractmethod
    def connect(self) -> None:
        """
        Establish connection to remote host.
        
        Raises:
            RunnerConnectionError: If connection fails
            RunnerAuthenticationError: If authentication fails
            RunnerTimeoutError: If connection times out
        """
        pass
    
    @abstractmethod
    def disconnect(self) -> None:
        """
        Close connection to remote host.
        
        Should gracefully handle already-closed connections.
        """
        pass
    
    @abstractmethod
    def is_connected(self) -> bool:
        """
        Check if runner is currently connected to remote host.
        
        Returns:
            True if connected, False otherwise
        """
        pass
    
    @abstractmethod
    def prepare_staging(self, remote_path: str = None) -> RunnerResult:
        """
        Prepare staging directory on remote host.
        
        Creates a temporary directory on the remote host for staging files
        before deployment. The directory should have appropriate permissions
        and be cleaned up after deployment completes.
        
        Args:
            remote_path: Optional specific path to use. If None, creates
                        a temporary directory (e.g., /tmp/nogap-staging-*)
        
        Returns:
            RunnerResult with:
                - success: True if staging directory created
                - stdout: Path to staging directory
                - metadata: {'staging_path': '/path/to/staging'}
        
        Raises:
            RunnerConnectionError: If not connected
            RunnerExecutionError: If directory creation fails
        """
        pass
    
    @abstractmethod
    def copy_files(self, local_paths: List[str], remote_path: str) -> RunnerResult:
        """
        Copy files from local system to remote host.
        
        Args:
            local_paths: List of local file/directory paths to copy
            remote_path: Destination path on remote host
        
        Returns:
            RunnerResult with:
                - success: True if all files copied successfully
                - stdout: Summary of copied files
                - metadata: {'bytes_transferred': int, 'files_copied': int}
        
        Raises:
            RunnerConnectionError: If not connected
            RunnerFileTransferError: If file transfer fails
            RunnerTimeoutError: If transfer times out
        """
        pass
    
    @abstractmethod
    def execute(self, command: str, timeout: int = None, 
                cwd: str = None, env: Dict[str, str] = None) -> RunnerResult:
        """
        Execute command on remote host.
        
        Args:
            command: Command to execute (shell command string)
            timeout: Command timeout in seconds (None = use default)
            cwd: Working directory for command execution
            env: Environment variables to set
        
        Returns:
            RunnerResult with:
                - success: True if exit_code == 0
                - stdout: Command standard output
                - stderr: Command standard error
                - exit_code: Command exit code
                - start_ts: Command start timestamp
                - end_ts: Command end timestamp
        
        Raises:
            RunnerConnectionError: If not connected
            RunnerExecutionError: If command execution fails
            RunnerTimeoutError: If command times out
        """
        pass
    
    @abstractmethod
    def fetch_files(self, remote_paths: List[str], local_dest: str) -> RunnerResult:
        """
        Fetch files from remote host to local system.
        
        Args:
            remote_paths: List of remote file/directory paths to fetch
            local_dest: Local destination directory
        
        Returns:
            RunnerResult with:
                - success: True if all files fetched successfully
                - stdout: Summary of fetched files
                - metadata: {'bytes_transferred': int, 'files_fetched': int}
        
        Raises:
            RunnerConnectionError: If not connected
            RunnerFileTransferError: If file transfer fails
            RunnerTimeoutError: If transfer times out
        """
        pass
    
    @abstractmethod
    def cleanup(self, remote_path: str = None) -> RunnerResult:
        """
        Clean up temporary resources on remote host.
        
        Removes staging directories and temporary files created during
        deployment operations.
        
        Args:
            remote_path: Specific path to clean up. If None, cleans up
                        default staging directory.
        
        Returns:
            RunnerResult with:
                - success: True if cleanup successful
                - stdout: Summary of cleaned resources
        
        Raises:
            RunnerConnectionError: If not connected
            RunnerExecutionError: If cleanup fails
        """
        pass
    
    # ========================================================================
    # Utility Methods (provided by base class)
    # ========================================================================
    
    def __enter__(self):
        """Context manager entry: establish connection"""
        self.connect()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit: close connection"""
        self.disconnect()
        return False  # Don't suppress exceptions
    
    def __str__(self) -> str:
        """Human-readable string representation"""
        conn_status = "connected" if self.is_connected() else "disconnected"
        return (f"{self.__class__.__name__}({self.hostname}@{self.ip}:{self.port}, "
                f"{conn_status})")
    
    def __repr__(self) -> str:
        return self.__str__()
    
    def validate_host(self) -> None:
        """
        Validate that host configuration has required fields.
        
        Raises:
            ValueError: If required fields are missing
        """
        required = ['hostname', 'ip', 'connection_type']
        missing = [f for f in required if not self.host.get(f)]
        
        if missing:
            raise ValueError(
                f"Host configuration missing required fields: {', '.join(missing)}"
            )
    
    def get_host_info(self) -> Dict[str, str]:
        """
        Get formatted host information for logging.
        
        Returns:
            Dictionary with hostname, ip, port, os, connection_type
        """
        return {
            'hostname': self.hostname,
            'ip': self.ip,
            'port': self.port,
            'os': self.os,
            'connection_type': self.connection_type,
            'username': self.username
        }


# ============================================================================
# Example Usage
# ============================================================================

if __name__ == "__main__":
    """
    Example usage demonstrating the Runner interface.
    
    Note: This is conceptual - actual usage requires a concrete implementation.
    """
    print("Runner Base Class - Abstract Interface")
    print("=" * 70)
    print()
    
    # Example host configuration (from Stage 4)
    example_host = {
        'hostname': 'web01',
        'ip': '192.168.1.10',
        'os': 'linux',
        'connection_type': 'ssh',
        'port': 22,
        'username': 'admin',
        'auth_method': 'key'
    }
    
    print("Example Host Configuration:")
    for key, value in example_host.items():
        print(f"  {key}: {value}")
    print()
    
    print("Runner Interface Methods:")
    print("  1. connect()                    - Establish connection")
    print("  2. prepare_staging()            - Create staging directory")
    print("  3. copy_files(local, remote)    - Upload files")
    print("  4. execute(command)             - Run remote command")
    print("  5. fetch_files(remote, local)   - Download files")
    print("  6. cleanup()                    - Remove temporary files")
    print("  7. disconnect()                 - Close connection")
    print()
    
    print("Context Manager Usage:")
    print("  with SSHRunner(host) as runner:")
    print("      result = runner.execute('ls -la')")
    print("      print(result.stdout)")
    print()
    
    print("Exception Hierarchy:")
    print("  RunnerError")
    print("    ├── RunnerConnectionError")
    print("    ├── RunnerAuthenticationError")
    print("    ├── RunnerTimeoutError")
    print("    ├── RunnerExecutionError")
    print("    └── RunnerFileTransferError")
    print()
    
    print("RunnerResult Attributes:")
    result_attrs = [
        "success", "stdout", "stderr", "exit_code",
        "start_ts", "end_ts", "duration_ms", "metadata"
    ]
    for attr in result_attrs:
        print(f"  - {attr}")
