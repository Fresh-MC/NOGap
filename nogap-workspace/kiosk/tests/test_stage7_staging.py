"""
Tests for Stage 7 - Remote Staging and Execution

Tests cover:
- Binary selection and OS detection
- File transfer methods (SSH, WinRM base64)
- Remote command execution
- Privilege escalation
- Complete staging workflow
"""

import os
import sys
import pytest
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch, MagicMock
from datetime import datetime

# Add src to path
sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))

from stage import (
    OSType, TransferMethod, PrivilegeMode,
    StagingConfig, StagingResult, ExecutionResult,
    BinarySelector, SSHTransferHelper, WinRMTransferHelper,
    RemoteExecutor, StagingHelper
)
from runners import RunnerResult


# ============================================================================
# Fixtures
# ============================================================================

@pytest.fixture
def temp_dir():
    """Create temporary directory for test files"""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
def mock_linux_binary(temp_dir):
    """Create mock Linux binary"""
    binary = temp_dir / "nogap-cli"
    binary.write_bytes(b"ELF" + b"\x00" * 2000)  # Mock ELF binary
    binary.chmod(0o755)
    return str(binary)


@pytest.fixture
def mock_windows_binary(temp_dir):
    """Create mock Windows binary"""
    binary = temp_dir / "nogap-cli.exe"
    binary.write_bytes(b"MZ" + b"\x00" * 2000)  # Mock PE binary
    return str(binary)


@pytest.fixture
def mock_manifest(temp_dir):
    """Create mock manifest file"""
    manifest = temp_dir / "manifest.yaml"
    manifest.write_text("version: 1.0\npolicies: []\n")
    return str(manifest)


@pytest.fixture
def linux_host():
    """Linux host metadata"""
    return {
        'hostname': 'linux-host-01',
        'ip': '192.168.1.100',
        'os': 'linux',
        'connection_type': 'ssh'
    }


@pytest.fixture
def windows_host():
    """Windows host metadata"""
    return {
        'hostname': 'win-host-01',
        'ip': '192.168.1.101',
        'os': 'windows',
        'connection_type': 'winrm'
    }


@pytest.fixture
def staging_config():
    """Default staging configuration"""
    return StagingConfig(
        nogap_cli_binary="nogap-cli",
        remote_staging_dir="/tmp/nogap_test",
        transfer_method=TransferMethod.AUTO,
        privilege_mode=PrivilegeMode.NONE,
        chunk_size=1024,  # Small chunks for testing
        transfer_timeout=60,
        execution_timeout=120,
        cleanup_on_success=True,
        cleanup_on_failure=False
    )


@pytest.fixture
def mock_ssh_runner():
    """Mock SSH runner"""
    runner = Mock()
    runner.execute = Mock(return_value=RunnerResult(
        success=True,
        exit_code=0,
        stdout="OK",
        stderr=""
    ))
    runner.copy_files = Mock(return_value=RunnerResult(
        success=True,
        metadata={'files_copied': 1, 'bytes_transferred': 2000}
    ))
    runner.disconnect = Mock()
    return runner


@pytest.fixture
def mock_winrm_runner():
    """Mock WinRM runner"""
    runner = Mock()
    runner.execute = Mock(return_value=RunnerResult(
        success=True,
        exit_code=0,
        stdout="1000",  # File size for verification
        stderr=""
    ))
    runner.disconnect = Mock()
    return runner


# ============================================================================
# Binary Selector Tests
# ============================================================================

class TestBinarySelector:
    """Test binary selection and OS detection"""
    
    def test_detect_os_linux(self, linux_host):
        """Test Linux OS detection"""
        selector = BinarySelector()
        os_type = selector.detect_os(linux_host)
        assert os_type == OSType.LINUX
    
    def test_detect_os_windows(self, windows_host):
        """Test Windows OS detection"""
        selector = BinarySelector()
        os_type = selector.detect_os(windows_host)
        assert os_type == OSType.WINDOWS
    
    def test_detect_os_unknown(self):
        """Test unknown OS detection"""
        selector = BinarySelector()
        host = {'os': 'unknown'}
        os_type = selector.detect_os(host)
        assert os_type == OSType.UNKNOWN
    
    def test_select_binary_linux(self, temp_dir, linux_host, mock_linux_binary):
        """Test binary selection for Linux"""
        selector = BinarySelector("nogap-cli")
        binary_path, os_type = selector.select_binary(linux_host, str(temp_dir))
        
        assert os_type == OSType.LINUX
        assert binary_path == mock_linux_binary
        assert Path(binary_path).exists()
    
    def test_select_binary_windows(self, temp_dir, windows_host, mock_windows_binary):
        """Test binary selection for Windows"""
        selector = BinarySelector("nogap-cli")
        binary_path, os_type = selector.select_binary(windows_host, str(temp_dir))
        
        assert os_type == OSType.WINDOWS
        assert binary_path == mock_windows_binary
        assert Path(binary_path).exists()
    
    def test_select_binary_not_found(self, temp_dir, linux_host):
        """Test binary not found error"""
        selector = BinarySelector("nonexistent-cli")
        
        with pytest.raises(FileNotFoundError) as exc_info:
            selector.select_binary(linux_host, str(temp_dir))
        
        assert "No nogap-cli binary found" in str(exc_info.value)
    
    def test_verify_binary_success(self, mock_linux_binary):
        """Test binary verification success"""
        selector = BinarySelector()
        result = selector.verify_binary(mock_linux_binary)
        assert result is True
    
    def test_verify_binary_not_found(self):
        """Test binary verification failure - not found"""
        selector = BinarySelector()
        result = selector.verify_binary("/nonexistent/binary")
        assert result is False
    
    def test_verify_binary_too_small(self, temp_dir):
        """Test binary verification failure - too small"""
        selector = BinarySelector()
        small_file = temp_dir / "tiny"
        small_file.write_bytes(b"x" * 100)  # Only 100 bytes
        
        result = selector.verify_binary(str(small_file))
        assert result is False
    
    def test_compute_hash(self, mock_linux_binary):
        """Test binary hash computation"""
        selector = BinarySelector()
        hash1 = selector.compute_hash(mock_linux_binary)
        hash2 = selector.compute_hash(mock_linux_binary)
        
        assert hash1 == hash2  # Same file should have same hash
        assert len(hash1) == 64  # SHA256 hex is 64 chars


# ============================================================================
# SSH Transfer Helper Tests
# ============================================================================

class TestSSHTransferHelper:
    """Test SSH-based file transfers"""
    
    def test_transfer_file_success(self, mock_ssh_runner, staging_config,
                                    mock_linux_binary):
        """Test successful file transfer via SSH"""
        helper = SSHTransferHelper(mock_ssh_runner, staging_config)
        
        result = helper.transfer_file(
            mock_linux_binary,
            "/tmp/nogap/nogap-cli"
        )
        
        assert result.success is True
        assert result.transferred_bytes > 0
        assert result.transfer_duration_ms > 0
        assert mock_ssh_runner.copy_files.called
    
    def test_transfer_file_failure(self, staging_config, mock_linux_binary):
        """Test file transfer failure"""
        # Mock runner with failure
        runner = Mock()
        runner.copy_files = Mock(return_value=RunnerResult(
            success=False,
            stderr="Connection refused"
        ))
        
        helper = SSHTransferHelper(runner, staging_config)
        result = helper.transfer_file(mock_linux_binary, "/tmp/nogap/cli")
        
        assert result.success is False
        assert "Connection refused" in result.error_message
    
    def test_transfer_directory(self, mock_ssh_runner, staging_config, temp_dir):
        """Test directory transfer"""
        # Create test directory with files
        test_dir = temp_dir / "test_pkg"
        test_dir.mkdir()
        (test_dir / "file1.txt").write_text("content1")
        (test_dir / "file2.txt").write_text("content2")
        
        helper = SSHTransferHelper(mock_ssh_runner, staging_config)
        result = helper.transfer_directory(str(test_dir), "/tmp/nogap/pkg")
        
        assert result.success is True
        assert result.transferred_bytes > 0


# ============================================================================
# WinRM Transfer Helper Tests
# ============================================================================

class TestWinRMTransferHelper:
    """Test WinRM-based file transfers"""
    
    def test_transfer_file_base64_small(self, mock_winrm_runner, staging_config,
                                        temp_dir):
        """Test base64 transfer of small file"""
        # Create small test file
        test_file = temp_dir / "test.exe"
        test_content = b"TEST" * 250  # 1000 bytes
        test_file.write_bytes(test_content)
        
        # Mock WinRM responses
        mock_winrm_runner.execute.side_effect = [
            RunnerResult(success=True, stdout=""),  # Cleanup
            RunnerResult(success=True, stdout=""),  # Chunk 1
            RunnerResult(success=True, stdout=""),  # Decode
            RunnerResult(success=True, stdout=str(len(test_content)))  # Verify size
        ]
        
        helper = WinRMTransferHelper(mock_winrm_runner, staging_config)
        result = helper.transfer_file_base64(
            str(test_file),
            "C:\\temp\\test.exe"
        )
        
        assert result.success is True
        assert result.transferred_bytes == len(test_content)
        assert result.metadata['method'] == 'base64_chunked'
        assert mock_winrm_runner.execute.call_count == 4
    
    def test_transfer_file_base64_large(self, mock_winrm_runner, staging_config,
                                        temp_dir):
        """Test base64 transfer of larger file (multiple chunks)"""
        # Create larger test file
        test_file = temp_dir / "large.exe"
        test_content = b"X" * 10000  # 10KB
        test_file.write_bytes(test_content)
        
        # Mock responses for multiple chunks
        responses = [RunnerResult(success=True, stdout="")]  # Cleanup
        
        # Calculate expected chunks
        import base64
        encoded = base64.b64encode(test_content).decode('ascii')
        chunk_count = (len(encoded) + staging_config.chunk_size - 1) // staging_config.chunk_size
        
        # Add chunk responses
        responses.extend([RunnerResult(success=True, stdout="")] * chunk_count)
        # Add decode and verify responses
        responses.extend([
            RunnerResult(success=True, stdout=""),
            RunnerResult(success=True, stdout=str(len(test_content)))
        ])
        
        mock_winrm_runner.execute.side_effect = responses
        
        helper = WinRMTransferHelper(mock_winrm_runner, staging_config)
        result = helper.transfer_file_base64(
            str(test_file),
            "C:\\temp\\large.exe"
        )
        
        assert result.success is True
        assert result.transferred_bytes == len(test_content)
        assert result.metadata['chunks_sent'] == chunk_count
    
    def test_transfer_file_base64_chunk_failure(self, staging_config, temp_dir):
        """Test base64 transfer with chunk upload failure"""
        test_file = temp_dir / "test.exe"
        test_file.write_bytes(b"TEST" * 100)
        
        # Mock runner that fails on chunk upload
        runner = Mock()
        runner.execute.side_effect = [
            RunnerResult(success=True, stdout=""),  # Cleanup
            RunnerResult(success=False, stderr="Chunk upload failed")  # Chunk fails
        ]
        
        helper = WinRMTransferHelper(runner, staging_config)
        result = helper.transfer_file_base64(str(test_file), "C:\\temp\\test.exe")
        
        assert result.success is False
        assert "Chunk upload failed" in result.error_message
    
    def test_transfer_file_base64_size_mismatch(self, staging_config, temp_dir):
        """Test base64 transfer with size verification failure"""
        test_file = temp_dir / "test.exe"
        test_content = b"TEST" * 250
        test_file.write_bytes(test_content)
        
        # Mock runner that reports wrong size
        runner = Mock()
        runner.execute.side_effect = [
            RunnerResult(success=True, stdout=""),  # Cleanup
            RunnerResult(success=True, stdout=""),  # Chunk
            RunnerResult(success=True, stdout=""),  # Decode
            RunnerResult(success=True, stdout="500")  # Wrong size!
        ]
        
        helper = WinRMTransferHelper(runner, staging_config)
        result = helper.transfer_file_base64(str(test_file), "C:\\temp\\test.exe")
        
        assert result.success is False
        assert "Size mismatch" in result.error_message
    
    def test_transfer_file_smb_not_implemented(self, mock_winrm_runner, staging_config,
                                               temp_dir):
        """Test SMB transfer (not yet implemented)"""
        test_file = temp_dir / "test.exe"
        test_file.write_bytes(b"TEST")
        
        helper = WinRMTransferHelper(mock_winrm_runner, staging_config)
        result = helper.transfer_file_smb(
            str(test_file),
            "C:\\temp\\test.exe",
            "\\\\server\\share"
        )
        
        assert result.success is False
        assert "not implemented" in result.error_message.lower()


# ============================================================================
# Remote Executor Tests
# ============================================================================

class TestRemoteExecutor:
    """Test remote command execution"""
    
    def test_execute_with_privilege_none(self, mock_ssh_runner, staging_config,
                                         linux_host):
        """Test command execution without privilege escalation"""
        executor = RemoteExecutor(mock_ssh_runner, staging_config, linux_host)
        
        result = executor.execute_with_privilege("ls -la", PrivilegeMode.NONE)
        
        assert result.success is True
        assert mock_ssh_runner.execute.called
        
        # Verify command was not wrapped
        call_args = mock_ssh_runner.execute.call_args[0]
        assert call_args[0] == "ls -la"
    
    def test_execute_with_sudo_nopasswd(self, mock_ssh_runner, staging_config,
                                        linux_host):
        """Test command execution with sudo (no password)"""
        config = staging_config
        config.privilege_mode = PrivilegeMode.SUDO_NOPASSWD
        
        executor = RemoteExecutor(mock_ssh_runner, config, linux_host)
        result = executor.execute_with_privilege("apt-get update")
        
        assert result.success is True
        
        # Verify sudo wrapper
        call_args = mock_ssh_runner.execute.call_args[0]
        assert "sudo -n apt-get update" in call_args[0]
    
    def test_execute_with_sudo_password(self, mock_ssh_runner, staging_config,
                                       linux_host):
        """Test command execution with sudo (with password)"""
        config = staging_config
        config.privilege_mode = PrivilegeMode.SUDO
        config.sudo_password = "secret123"
        
        executor = RemoteExecutor(mock_ssh_runner, config, linux_host)
        result = executor.execute_with_privilege("systemctl restart nginx")
        
        assert result.success is True
        
        # Verify password is passed via stdin
        call_args = mock_ssh_runner.execute.call_args[0]
        assert "sudo -S" in call_args[0]
    
    def test_execute_nogap_cli_linux(self, mock_ssh_runner, staging_config,
                                     linux_host):
        """Test nogap-cli execution on Linux"""
        executor = RemoteExecutor(mock_ssh_runner, staging_config, linux_host)
        
        result = executor.execute_nogap_cli(
            "/tmp/nogap/nogap-cli",
            "/tmp/nogap/manifest.yaml"
        )
        
        assert result.success is True
        assert result.remote_log_path
        assert "remote_apply.log" in result.remote_log_path
        
        # Verify chmod was called
        calls = mock_ssh_runner.execute.call_args_list
        assert len(calls) >= 2
        
        # First call should be chmod
        chmod_call = calls[0][0][0]
        assert "chmod +x" in chmod_call
    
    def test_execute_nogap_cli_windows(self, mock_winrm_runner, staging_config,
                                      windows_host):
        """Test nogap-cli execution on Windows"""
        executor = RemoteExecutor(mock_winrm_runner, staging_config, windows_host)
        
        result = executor.execute_nogap_cli(
            "C:\\temp\\nogap\\nogap-cli.exe",
            "C:\\temp\\nogap\\manifest.yaml"
        )
        
        assert result.success is True
        assert result.remote_log_path
        assert "remote_apply.log" in result.remote_log_path
        
        # Verify PowerShell Tee-Object for logging
        call_args = mock_winrm_runner.execute.call_args[0]
        assert "Tee-Object" in call_args[0]
    
    def test_execute_nogap_cli_failure(self, staging_config, linux_host):
        """Test nogap-cli execution failure"""
        # Mock runner with failure
        runner = Mock()
        runner.execute = Mock(return_value=RunnerResult(
            success=False,
            exit_code=1,
            stderr="Policy validation failed"
        ))
        
        executor = RemoteExecutor(runner, staging_config, linux_host)
        result = executor.execute_nogap_cli(
            "/tmp/nogap/nogap-cli",
            "/tmp/nogap/manifest.yaml"
        )
        
        assert result.success is False
        assert result.exit_code == 1
        assert "Policy validation failed" in result.stderr


# ============================================================================
# Staging Helper Integration Tests
# ============================================================================

class TestStagingHelper:
    """Test complete staging workflow"""
    
    def test_stage_and_execute_linux_success(self, mock_ssh_runner, staging_config,
                                             linux_host, temp_dir):
        """Test complete staging and execution workflow for Linux"""
        # Create test binaries
        binary = temp_dir / "nogap-cli"
        binary.write_bytes(b"ELF" + b"\x00" * 2000)
        binary.chmod(0o755)
        
        manifest = temp_dir / "manifest.yaml"
        manifest.write_text("version: 1.0\n")
        
        # Update config
        staging_config.nogap_cli_binary = str(binary)
        
        # Mock runner responses
        mock_ssh_runner.execute.side_effect = [
            RunnerResult(success=True, stdout="/tmp/nogap_staging_test"),  # mkdir
            RunnerResult(success=True, stdout="", exit_code=0),  # chmod
            RunnerResult(success=True, stdout="Applied successfully", exit_code=0)  # nogap-cli
        ]
        
        helper = StagingHelper(staging_config)
        staging_result, exec_result = helper.stage_and_execute(
            mock_ssh_runner,
            linux_host,
            str(manifest)
        )
        
        assert staging_result.success is True
        assert exec_result.success is True
        assert exec_result.exit_code == 0
        assert "Applied successfully" in exec_result.stdout
    
    def test_stage_and_execute_windows_success(self, mock_winrm_runner, staging_config,
                                               windows_host, temp_dir):
        """Test complete staging and execution workflow for Windows"""
        # Create test binaries
        binary = temp_dir / "nogap-cli.exe"
        binary.write_bytes(b"MZ" + b"\x00" * 2000)
        
        manifest = temp_dir / "manifest.yaml"
        manifest.write_text("version: 1.0\n")
        
        # Update config
        staging_config.nogap_cli_binary = str(binary)
        staging_config.transfer_method = TransferMethod.WINRM_BASE64
        
        # Mock WinRM responses
        responses = [
            RunnerResult(success=True, stdout="C:\\temp\\nogap_staging"),  # mkdir
            # Base64 transfer for binary (cleanup + chunks + decode + verify)
            RunnerResult(success=True, stdout=""),  # cleanup
            RunnerResult(success=True, stdout=""),  # chunk
            RunnerResult(success=True, stdout=""),  # chunk
            RunnerResult(success=True, stdout=""),  # decode
            RunnerResult(success=True, stdout="2003"),  # verify size
            # Base64 transfer for manifest
            RunnerResult(success=True, stdout=""),  # cleanup
            RunnerResult(success=True, stdout=""),  # chunk
            RunnerResult(success=True, stdout=""),  # decode
            RunnerResult(success=True, stdout=str(len("version: 1.0\n"))),  # verify
            # Execute nogap-cli
            RunnerResult(success=True, stdout="Applied successfully", exit_code=0)
        ]
        mock_winrm_runner.execute.side_effect = responses
        
        helper = StagingHelper(staging_config)
        staging_result, exec_result = helper.stage_and_execute(
            mock_winrm_runner,
            windows_host,
            str(manifest)
        )
        
        assert staging_result.success is True
        assert exec_result.success is True
        assert "Applied successfully" in exec_result.stdout
    
    def test_stage_and_execute_binary_not_found(self, mock_ssh_runner, staging_config,
                                                linux_host, temp_dir):
        """Test staging failure when binary not found"""
        manifest = temp_dir / "manifest.yaml"
        manifest.write_text("version: 1.0\n")
        
        staging_config.nogap_cli_binary = "nonexistent-cli"
        
        helper = StagingHelper(staging_config)
        staging_result, exec_result = helper.stage_and_execute(
            mock_ssh_runner,
            linux_host,
            str(manifest)
        )
        
        assert staging_result.success is False
        assert exec_result.success is False
        assert "No nogap-cli binary found" in staging_result.error_message
    
    def test_stage_and_execute_staging_dir_failure(self, mock_ssh_runner,
                                                   staging_config, linux_host,
                                                   temp_dir, mock_linux_binary,
                                                   mock_manifest):
        """Test staging failure when directory creation fails"""
        staging_config.nogap_cli_binary = mock_linux_binary
        
        # Mock mkdir failure
        mock_ssh_runner.execute.return_value = RunnerResult(
            success=False,
            stderr="Permission denied"
        )
        
        helper = StagingHelper(staging_config)
        staging_result, exec_result = helper.stage_and_execute(
            mock_ssh_runner,
            linux_host,
            mock_manifest
        )
        
        assert staging_result.success is False
        assert "Permission denied" in staging_result.error_message
    
    def test_stage_and_execute_transfer_failure(self, staging_config, linux_host,
                                               temp_dir, mock_linux_binary,
                                               mock_manifest):
        """Test staging failure when file transfer fails"""
        staging_config.nogap_cli_binary = mock_linux_binary
        
        # Mock successful mkdir but failed transfer
        runner = Mock()
        runner.execute.return_value = RunnerResult(
            success=True,
            stdout="/tmp/nogap_test"
        )
        runner.copy_files.return_value = RunnerResult(
            success=False,
            stderr="Connection timeout"
        )
        
        helper = StagingHelper(staging_config)
        staging_result, exec_result = helper.stage_and_execute(
            runner,
            linux_host,
            mock_manifest
        )
        
        assert staging_result.success is False
        assert exec_result.success is False
        assert "File transfer failed" in exec_result.error_message
    
    def test_stage_and_execute_with_cleanup_on_success(self, mock_ssh_runner,
                                                       staging_config, linux_host,
                                                       temp_dir, mock_linux_binary,
                                                       mock_manifest):
        """Test cleanup after successful execution"""
        staging_config.nogap_cli_binary = mock_linux_binary
        staging_config.cleanup_on_success = True
        
        # Mock all operations as success
        mock_ssh_runner.execute.side_effect = [
            RunnerResult(success=True, stdout="/tmp/nogap_test"),  # mkdir
            RunnerResult(success=True, stdout="", exit_code=0),  # chmod
            RunnerResult(success=True, stdout="OK", exit_code=0),  # nogap-cli
            RunnerResult(success=True, stdout="")  # cleanup
        ]
        
        helper = StagingHelper(staging_config)
        staging_result, exec_result = helper.stage_and_execute(
            mock_ssh_runner,
            linux_host,
            mock_manifest
        )
        
        assert staging_result.success is True
        assert exec_result.success is True
        
        # Verify cleanup was called
        calls = mock_ssh_runner.execute.call_args_list
        last_call = calls[-1][0][0]
        assert "rm -rf" in last_call


# ============================================================================
# Edge Cases and Error Handling
# ============================================================================

class TestEdgeCases:
    """Test edge cases and error conditions"""
    
    def test_os_type_from_string_variations(self):
        """Test OS type detection with various string formats"""
        assert OSType.from_string("Windows") == OSType.WINDOWS
        assert OSType.from_string("windows") == OSType.WINDOWS
        assert OSType.from_string("Win10") == OSType.WINDOWS
        assert OSType.from_string("Linux") == OSType.LINUX
        assert OSType.from_string("linux") == OSType.LINUX
        assert OSType.from_string("Ubuntu") == OSType.UNKNOWN
        assert OSType.from_string("Darwin") == OSType.DARWIN
        assert OSType.from_string("macOS") == OSType.DARWIN
        assert OSType.from_string("unknown") == OSType.UNKNOWN
    
    def test_staging_config_defaults(self):
        """Test StagingConfig default values"""
        config = StagingConfig()
        
        assert config.chunk_size == 8192
        assert config.transfer_timeout == 300
        assert config.execution_timeout == 600
        assert config.cleanup_on_success is True
        assert config.cleanup_on_failure is False
        assert config.transfer_method == TransferMethod.AUTO
        assert config.privilege_mode == PrivilegeMode.NONE
    
    def test_binary_selector_with_architecture_variants(self, temp_dir, linux_host):
        """Test binary selection with architecture-specific binaries"""
        # Create variants
        (temp_dir / "nogap-cli-linux").write_bytes(b"ELF" + b"\x00" * 2000)
        
        selector = BinarySelector("nogap-cli")
        binary_path, os_type = selector.select_binary(linux_host, str(temp_dir))
        
        assert os_type == OSType.LINUX
        assert "nogap-cli-linux" in binary_path


# ============================================================================
# Performance and Stress Tests (Optional)
# ============================================================================

class TestPerformance:
    """Performance-related tests (optional, can be slow)"""
    
    def test_base64_transfer_large_file(self, staging_config, temp_dir):
        """Test base64 transfer with large file (1MB)"""
        # This test is marked as slow - skip in normal test runs
        pytest.skip("Slow test - run manually")
        
        # Create 1MB file
        large_file = temp_dir / "large.bin"
        large_file.write_bytes(b"X" * (1024 * 1024))
        
        # Mock runner
        runner = Mock()
        responses = [RunnerResult(success=True, stdout="")] * 1000  # Many chunks
        runner.execute.side_effect = responses
        
        helper = WinRMTransferHelper(runner, staging_config)
        result = helper.transfer_file_base64(str(large_file), "C:\\temp\\large.bin")
        
        # Just verify it completes (actual assertions would depend on mock responses)
        assert result.transferred_bytes == 1024 * 1024


# ============================================================================
# Run Tests
# ============================================================================

if __name__ == '__main__':
    pytest.main([__file__, '-v', '--tb=short'])
