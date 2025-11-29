"""
Unit Tests for Runner Implementations

This module contains comprehensive unit tests for SSH and WinRM runners,
including mocked connection scenarios and error handling.

Author: NOGap Team
Stage: 5 - Runner Interfaces & Abstract Worker Contract
"""

import unittest
from unittest.mock import Mock, MagicMock, patch, mock_open
import tempfile
import os
from datetime import datetime

# Import runner classes and exceptions
from src.runners.runner_base import (
    Runner, RunnerResult, RunnerError, RunnerConnectionError,
    RunnerAuthenticationError, RunnerTimeoutError, RunnerExecutionError,
    RunnerFileTransferError
)


# ============================================================================
# Test Fixtures
# ============================================================================

class MockSSHClient:
    """Mock SSH client for testing"""
    def __init__(self):
        self.connected = False
        self.transport = Mock()
        self.transport.is_active.return_value = True
    
    def set_missing_host_key_policy(self, policy):
        pass
    
    def load_system_host_keys(self):
        pass
    
    def connect(self, **kwargs):
        self.connected = True
    
    def close(self):
        self.connected = False
        self.transport.is_active.return_value = False
    
    def get_transport(self):
        return self.transport
    
    def exec_command(self, command, timeout=None):
        stdin = Mock()
        stdout = Mock()
        stderr = Mock()
        
        stdout.read.return_value = b"command output\n"
        stderr.read.return_value = b""
        stdout.channel.recv_exit_status.return_value = 0
        
        return stdin, stdout, stderr


class MockSCPClient:
    """Mock SCP client for testing"""
    def __init__(self, transport):
        self.transport = transport
    
    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        pass
    
    def put(self, local_path, remote_path, recursive=False):
        pass
    
    def get(self, remote_path, local_path, recursive=False):
        pass


class MockWinRMSession:
    """Mock WinRM session for testing"""
    def __init__(self, endpoint, auth, transport='ntlm', **kwargs):
        self.endpoint = endpoint
        self.auth = auth
        self.transport = transport
        self.operation_timeout_sec = kwargs.get('operation_timeout_sec', 300)
    
    def run_ps(self, script):
        result = Mock()
        result.status_code = 0
        result.std_out = b"PowerShell output\n"
        result.std_err = b""
        return result


# ============================================================================
# Test RunnerResult
# ============================================================================

class TestRunnerResult(unittest.TestCase):
    """Test RunnerResult data class"""
    
    def test_runner_result_creation(self):
        """Test creating RunnerResult with all fields"""
        result = RunnerResult(
            success=True,
            stdout="output",
            stderr="",
            exit_code=0,
            start_ts="2024-01-01T00:00:00",
            end_ts="2024-01-01T00:00:01",
            metadata={'test': 'value'}
        )
        
        self.assertTrue(result.success)
        self.assertEqual(result.stdout, "output")
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(result.metadata['test'], 'value')
        self.assertGreater(result.duration_ms, 0)
    
    def test_runner_result_str(self):
        """Test RunnerResult string representation"""
        result = RunnerResult(success=True, exit_code=0)
        result.duration_ms = 123.45
        
        result_str = str(result)
        self.assertIn("SUCCESS", result_str)
        self.assertIn("exit_code=0", result_str)
        self.assertIn("123.45ms", result_str)
    
    def test_runner_result_failure(self):
        """Test RunnerResult for failed operations"""
        result = RunnerResult(
            success=False,
            stderr="error message",
            exit_code=1
        )
        
        self.assertFalse(result.success)
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(result.stderr, "error message")


# ============================================================================
# Test Runner Exceptions
# ============================================================================

class TestRunnerExceptions(unittest.TestCase):
    """Test runner exception hierarchy"""
    
    def test_runner_error_base(self):
        """Test base RunnerError exception"""
        host = {'hostname': 'test01', 'ip': '192.168.1.10'}
        error = RunnerError("Test error", host=host, details={'key': 'value'})
        
        self.assertEqual(error.message, "Test error")
        self.assertEqual(error.hostname, 'test01')
        self.assertEqual(error.details['key'], 'value')
        self.assertIn('test01', str(error))
    
    def test_connection_error(self):
        """Test RunnerConnectionError"""
        host = {'hostname': 'test01'}
        error = RunnerConnectionError("Connection refused", host=host)
        
        self.assertIsInstance(error, RunnerError)
        self.assertIn("Connection refused", str(error))
    
    def test_authentication_error(self):
        """Test RunnerAuthenticationError"""
        host = {'hostname': 'test01'}
        error = RunnerAuthenticationError("Auth failed", host=host)
        
        self.assertIsInstance(error, RunnerError)
        self.assertIn("Auth failed", str(error))
    
    def test_timeout_error(self):
        """Test RunnerTimeoutError"""
        host = {'hostname': 'test01'}
        error = RunnerTimeoutError("Operation timed out", host=host)
        
        self.assertIsInstance(error, RunnerError)
        self.assertIn("timed out", str(error))
    
    def test_execution_error(self):
        """Test RunnerExecutionError"""
        host = {'hostname': 'test01'}
        error = RunnerExecutionError("Command failed", host=host)
        
        self.assertIsInstance(error, RunnerError)
        self.assertIn("Command failed", str(error))
    
    def test_file_transfer_error(self):
        """Test RunnerFileTransferError"""
        host = {'hostname': 'test01'}
        error = RunnerFileTransferError("Transfer failed", host=host)
        
        self.assertIsInstance(error, RunnerError)
        self.assertIn("Transfer failed", str(error))


# ============================================================================
# Test SSHRunner
# ============================================================================

@patch('src.runners.ssh_runner.PARAMIKO_AVAILABLE', True)
@patch('src.runners.ssh_runner.paramiko')
class TestSSHRunner(unittest.TestCase):
    """Test SSH runner implementation"""
    
    def setUp(self):
        """Set up test fixtures"""
        self.host = {
            'hostname': 'linux01',
            'ip': '192.168.1.10',
            'os': 'linux',
            'connection_type': 'ssh',
            'port': 22,
            'username': 'admin',
            'auth_method': 'key'
        }
    
    def test_ssh_runner_initialization(self, mock_paramiko):
        """Test SSHRunner initialization"""
        from src.runners.ssh_runner import SSHRunner
        
        runner = SSHRunner(self.host, ssh_key_path='/path/to/key')
        
        self.assertEqual(runner.hostname, 'linux01')
        self.assertEqual(runner.ip, '192.168.1.10')
        self.assertEqual(runner.port, 22)
        self.assertEqual(runner.username, 'admin')
        self.assertEqual(runner.ssh_key_path, '/path/to/key')
    
    def test_ssh_runner_connect_success(self, mock_paramiko):
        """Test successful SSH connection"""
        from src.runners.ssh_runner import SSHRunner
        
        mock_client = MockSSHClient()
        mock_paramiko.SSHClient.return_value = mock_client
        mock_paramiko.AutoAddPolicy.return_value = Mock()
        
        runner = SSHRunner(self.host, ssh_key_path='/path/to/key')
        runner.connect()
        
        self.assertTrue(runner.is_connected())
    
    def test_ssh_runner_connect_refused(self, mock_paramiko):
        """Test SSH connection refused"""
        from src.runners.ssh_runner import SSHRunner
        
        mock_client = Mock()
        mock_client.connect.side_effect = Exception("Connection refused")
        mock_paramiko.SSHClient.return_value = mock_client
        mock_paramiko.AutoAddPolicy.return_value = Mock()
        
        runner = SSHRunner(self.host, ssh_key_path='/path/to/key')
        
        with self.assertRaises(RunnerConnectionError) as ctx:
            runner.connect()
        
        self.assertIn("connection", str(ctx.exception).lower())
    
    def test_ssh_runner_authentication_failed(self, mock_paramiko):
        """Test SSH authentication failure"""
        from src.runners.ssh_runner import SSHRunner
        
        mock_client = Mock()
        mock_client.connect.side_effect = mock_paramiko.AuthenticationException("Auth failed")
        mock_paramiko.SSHClient.return_value = mock_client
        mock_paramiko.AutoAddPolicy.return_value = Mock()
        
        runner = SSHRunner(self.host, ssh_key_path='/path/to/key')
        
        with self.assertRaises(RunnerAuthenticationError) as ctx:
            runner.connect()
        
        self.assertIn("authentication", str(ctx.exception).lower())
    
    def test_ssh_runner_timeout(self, mock_paramiko):
        """Test SSH connection timeout"""
        from src.runners.ssh_runner import SSHRunner
        
        mock_client = Mock()
        mock_client.connect.side_effect = mock_paramiko.SSHException("timed out")
        mock_paramiko.SSHClient.return_value = mock_client
        mock_paramiko.AutoAddPolicy.return_value = Mock()
        
        runner = SSHRunner(self.host, ssh_key_path='/path/to/key', timeout=5)
        
        with self.assertRaises(RunnerTimeoutError) as ctx:
            runner.connect()
        
        self.assertIn("timeout", str(ctx.exception).lower())
    
    def test_ssh_runner_execute(self, mock_paramiko):
        """Test SSH command execution"""
        from src.runners.ssh_runner import SSHRunner
        
        mock_client = MockSSHClient()
        mock_paramiko.SSHClient.return_value = mock_client
        mock_paramiko.AutoAddPolicy.return_value = Mock()
        
        runner = SSHRunner(self.host, ssh_key_path='/path/to/key')
        runner.connect()
        
        result = runner.execute('ls -la')
        
        self.assertTrue(result.success)
        self.assertEqual(result.exit_code, 0)
        self.assertIn("command output", result.stdout)
    
    def test_ssh_runner_context_manager(self, mock_paramiko):
        """Test SSH runner as context manager"""
        from src.runners.ssh_runner import SSHRunner
        
        mock_client = MockSSHClient()
        mock_paramiko.SSHClient.return_value = mock_client
        mock_paramiko.AutoAddPolicy.return_value = Mock()
        
        with SSHRunner(self.host, ssh_key_path='/path/to/key') as runner:
            self.assertTrue(runner.is_connected())
        
        self.assertFalse(mock_client.connected)
    
    @patch('src.runners.ssh_runner.SCPClient')
    def test_ssh_runner_copy_files(self, mock_scp, mock_paramiko):
        """Test SSH file copy"""
        from src.runners.ssh_runner import SSHRunner
        
        mock_client = MockSSHClient()
        mock_paramiko.SSHClient.return_value = mock_client
        mock_paramiko.AutoAddPolicy.return_value = Mock()
        
        # Mock SCP client
        mock_scp_instance = MockSCPClient(mock_client.transport)
        mock_scp.return_value.__enter__.return_value = mock_scp_instance
        
        # Create temp file
        with tempfile.NamedTemporaryFile(delete=False, mode='w') as f:
            f.write("test content")
            temp_file = f.name
        
        try:
            runner = SSHRunner(self.host, ssh_key_path='/path/to/key')
            runner.connect()
            
            result = runner.copy_files([temp_file], '/tmp')
            
            self.assertTrue(result.success)
            self.assertGreater(result.metadata['files_copied'], 0)
        finally:
            os.unlink(temp_file)
    
    def test_ssh_runner_file_not_found(self, mock_paramiko):
        """Test SSH copy with missing file"""
        from src.runners.ssh_runner import SSHRunner
        
        mock_client = MockSSHClient()
        mock_paramiko.SSHClient.return_value = mock_client
        mock_paramiko.AutoAddPolicy.return_value = Mock()
        
        runner = SSHRunner(self.host, ssh_key_path='/path/to/key')
        runner.connect()
        
        with self.assertRaises(RunnerFileTransferError) as ctx:
            runner.copy_files(['/nonexistent/file'], '/tmp')
        
        self.assertIn("not found", str(ctx.exception).lower())


# ============================================================================
# Test WinRMRunner
# ============================================================================

@patch('src.runners.winrm_runner.WINRM_AVAILABLE', True)
@patch('src.runners.winrm_runner.winrm')
class TestWinRMRunner(unittest.TestCase):
    """Test WinRM runner implementation"""
    
    def setUp(self):
        """Set up test fixtures"""
        self.host = {
            'hostname': 'win-server01',
            'ip': '192.168.1.20',
            'os': 'windows',
            'connection_type': 'winrm',
            'port': 5986,
            'username': 'Administrator',
            'auth_method': 'ntlm'
        }
    
    def test_winrm_runner_initialization(self, mock_winrm):
        """Test WinRMRunner initialization"""
        from src.runners.winrm_runner import WinRMRunner
        
        runner = WinRMRunner(self.host, password='P@ssw0rd')
        
        self.assertEqual(runner.hostname, 'win-server01')
        self.assertEqual(runner.ip, '192.168.1.20')
        self.assertEqual(runner.port, 5986)
        self.assertEqual(runner.username, 'Administrator')
        self.assertEqual(runner.password, 'P@ssw0rd')
    
    def test_winrm_runner_connect_success(self, mock_winrm):
        """Test successful WinRM connection"""
        from src.runners.winrm_runner import WinRMRunner
        
        mock_session = MockWinRMSession('https://192.168.1.20:5986/wsman', ('Administrator', 'P@ssw0rd'))
        mock_winrm.Session.return_value = mock_session
        
        runner = WinRMRunner(self.host, password='P@ssw0rd')
        runner.connect()
        
        self.assertTrue(runner.is_connected())
    
    def test_winrm_runner_connect_refused(self, mock_winrm):
        """Test WinRM connection refused"""
        from src.runners.winrm_runner import WinRMRunner
        
        mock_session = Mock()
        mock_session.run_ps.side_effect = Exception("Connection refused")
        mock_winrm.Session.return_value = mock_session
        
        runner = WinRMRunner(self.host, password='P@ssw0rd')
        
        with self.assertRaises(RunnerConnectionError) as ctx:
            runner.connect()
        
        self.assertIn("connection", str(ctx.exception).lower())
    
    def test_winrm_runner_authentication_failed(self, mock_winrm):
        """Test WinRM authentication failure"""
        from src.runners.winrm_runner import WinRMRunner
        
        # Mock WinRMTransportError for authentication failure
        transport_error = Exception("Unauthorized")
        transport_error.__class__.__name__ = 'WinRMTransportError'
        
        mock_session = Mock()
        mock_session.run_ps.side_effect = transport_error
        mock_winrm.Session.return_value = mock_session
        mock_winrm.exceptions.WinRMTransportError = Exception
        
        runner = WinRMRunner(self.host, password='wrong_password')
        
        with self.assertRaises(RunnerConnectionError) as ctx:
            runner.connect()
        
        self.assertIn("unauthorized", str(ctx.exception).lower())
    
    def test_winrm_runner_execute(self, mock_winrm):
        """Test WinRM PowerShell execution"""
        from src.runners.winrm_runner import WinRMRunner
        
        mock_session = MockWinRMSession('https://192.168.1.20:5986/wsman', ('Administrator', 'P@ssw0rd'))
        mock_winrm.Session.return_value = mock_session
        
        runner = WinRMRunner(self.host, password='P@ssw0rd')
        runner.connect()
        
        result = runner.execute('Get-ComputerInfo')
        
        self.assertTrue(result.success)
        self.assertEqual(result.exit_code, 0)
        self.assertIn("PowerShell output", result.stdout)
    
    def test_winrm_runner_context_manager(self, mock_winrm):
        """Test WinRM runner as context manager"""
        from src.runners.winrm_runner import WinRMRunner
        
        mock_session = MockWinRMSession('https://192.168.1.20:5986/wsman', ('Administrator', 'P@ssw0rd'))
        mock_winrm.Session.return_value = mock_session
        
        with WinRMRunner(self.host, password='P@ssw0rd') as runner:
            self.assertTrue(runner.is_connected())
        
        self.assertIsNone(runner._session)
    
    def test_winrm_runner_prepare_staging(self, mock_winrm):
        """Test WinRM staging directory preparation"""
        from src.runners.winrm_runner import WinRMRunner
        
        mock_session = MockWinRMSession('https://192.168.1.20:5986/wsman', ('Administrator', 'P@ssw0rd'))
        
        # Mock PowerShell response with staging path
        ps_result = Mock()
        ps_result.status_code = 0
        ps_result.std_out = b"C:\\Temp\\nogap-staging-12345\n"
        ps_result.std_err = b""
        
        mock_session.run_ps = Mock(side_effect=[
            ps_result,  # Connection test
            ps_result   # Staging directory creation
        ])
        
        mock_winrm.Session.return_value = mock_session
        
        runner = WinRMRunner(self.host, password='P@ssw0rd')
        runner.connect()
        
        result = runner.prepare_staging()
        
        self.assertTrue(result.success)
        self.assertIn('staging_path', result.metadata)
        self.assertIn('nogap-staging', result.metadata['staging_path'])
    
    def test_winrm_runner_not_connected(self, mock_winrm):
        """Test WinRM operations when not connected"""
        from src.runners.winrm_runner import WinRMRunner
        
        runner = WinRMRunner(self.host, password='P@ssw0rd')
        
        with self.assertRaises(RunnerConnectionError) as ctx:
            runner.execute('Get-ComputerInfo')
        
        self.assertIn("not connected", str(ctx.exception).lower())


# ============================================================================
# Integration Tests
# ============================================================================

class TestRunnerIntegration(unittest.TestCase):
    """Integration tests for runner workflow"""
    
    @patch('src.runners.ssh_runner.PARAMIKO_AVAILABLE', True)
    @patch('src.runners.ssh_runner.paramiko')
    @patch('src.runners.ssh_runner.SCPClient')
    def test_ssh_full_workflow(self, mock_scp, mock_paramiko):
        """Test complete SSH deployment workflow"""
        from src.runners.ssh_runner import SSHRunner
        
        # Setup mocks
        mock_client = MockSSHClient()
        mock_paramiko.SSHClient.return_value = mock_client
        mock_paramiko.AutoAddPolicy.return_value = Mock()
        
        mock_scp_instance = MockSCPClient(mock_client.transport)
        mock_scp.return_value.__enter__.return_value = mock_scp_instance
        
        host = {
            'hostname': 'linux01',
            'ip': '192.168.1.10',
            'os': 'linux',
            'connection_type': 'ssh',
            'port': 22,
            'username': 'admin',
            'auth_method': 'key'
        }
        
        # Test workflow
        with SSHRunner(host, ssh_key_path='/path/to/key') as runner:
            # Prepare staging
            stage_result = runner.prepare_staging()
            self.assertTrue(stage_result.success)
            
            # Execute command
            exec_result = runner.execute('ls -la')
            self.assertTrue(exec_result.success)
            self.assertEqual(exec_result.exit_code, 0)
            
            # Cleanup
            cleanup_result = runner.cleanup()
            self.assertTrue(cleanup_result.success)
    
    @patch('src.runners.winrm_runner.WINRM_AVAILABLE', True)
    @patch('src.runners.winrm_runner.winrm')
    def test_winrm_full_workflow(self, mock_winrm):
        """Test complete WinRM deployment workflow"""
        from src.runners.winrm_runner import WinRMRunner
        
        # Setup mocks
        mock_session = MockWinRMSession('https://192.168.1.20:5986/wsman', ('Administrator', 'P@ssw0rd'))
        mock_winrm.Session.return_value = mock_session
        
        host = {
            'hostname': 'win-server01',
            'ip': '192.168.1.20',
            'os': 'windows',
            'connection_type': 'winrm',
            'port': 5986,
            'username': 'Administrator',
            'auth_method': 'ntlm'
        }
        
        # Test workflow
        with WinRMRunner(host, password='P@ssw0rd') as runner:
            # Prepare staging
            stage_result = runner.prepare_staging()
            self.assertTrue(stage_result.success)
            
            # Execute command
            exec_result = runner.execute('Get-Process')
            self.assertTrue(exec_result.success)
            self.assertEqual(exec_result.exit_code, 0)
            
            # Cleanup
            cleanup_result = runner.cleanup()
            self.assertTrue(cleanup_result.success)


# ============================================================================
# Test Runner Base Class
# ============================================================================

class TestRunnerBase(unittest.TestCase):
    """Test abstract Runner base class"""
    
    def test_runner_base_cannot_instantiate(self):
        """Test that Runner abstract class cannot be instantiated"""
        host = {'hostname': 'test', 'ip': '192.168.1.1', 'connection_type': 'ssh'}
        
        with self.assertRaises(TypeError):
            runner = Runner(host)
    
    def test_runner_validate_host(self):
        """Test host validation"""
        from src.runners.ssh_runner import SSHRunner
        
        # Missing required fields
        invalid_host = {'hostname': 'test'}
        
        with self.assertRaises(ValueError):
            runner = SSHRunner(invalid_host, ssh_key_path='/path/to/key')
            runner.validate_host()
    
    def test_runner_get_host_info(self):
        """Test get_host_info utility method"""
        from src.runners.ssh_runner import SSHRunner
        
        host = {
            'hostname': 'test01',
            'ip': '192.168.1.10',
            'os': 'linux',
            'connection_type': 'ssh',
            'port': 22,
            'username': 'admin'
        }
        
        runner = SSHRunner(host, ssh_key_path='/path/to/key')
        info = runner.get_host_info()
        
        self.assertEqual(info['hostname'], 'test01')
        self.assertEqual(info['ip'], '192.168.1.10')
        self.assertEqual(info['port'], 22)


# ============================================================================
# Main Test Runner
# ============================================================================

if __name__ == '__main__':
    # Run all tests with verbose output
    unittest.main(verbosity=2)
