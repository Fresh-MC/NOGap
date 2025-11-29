"""
Integration Tests for Stage 6 Deployment Orchestrator

Tests parallel deployment orchestration with mocked runners,
validating concurrency, retry behavior, event emission, and error handling.

Author: NOGap Team
Stage: 6 - Parallel Execution Engine (Integration Tests)
"""

import pytest
import time
import tempfile
import shutil
from pathlib import Path
from unittest.mock import Mock, MagicMock, patch
from datetime import datetime
from typing import Dict, List

# Import Stage 6 orchestrator
import sys
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from orchestrator import (
    DeploymentOrchestrator,
    DeploymentWorker,
    OrchestratorConfig,
    DeploymentResult,
    DeploymentEvent,
    EventType
)


# ============================================================================
# Fixtures
# ============================================================================

@pytest.fixture
def temp_dir():
    """Create temporary directory for tests"""
    tmpdir = tempfile.mkdtemp()
    yield Path(tmpdir)
    shutil.rmtree(tmpdir)


@pytest.fixture
def orchestrator_config(temp_dir):
    """Create test orchestrator configuration"""
    return OrchestratorConfig(
        concurrency=5,
        per_host_timeout=30,
        retries=2,
        retry_delay=0.1,  # Fast for testing
        backoff_multiplier=2.0,
        max_retry_delay=1.0,
        output_dir=str(temp_dir / "output"),
        reports_dir=str(temp_dir / "reports"),
        nogap_cli_binary=str(temp_dir / "nogap-cli")
    )


@pytest.fixture
def sample_hosts():
    """Sample host inventory"""
    return [
        {
            'hostname': 'host1',
            'ip': '192.168.1.10',
            'os': 'linux',
            'connection_type': 'ssh',
            'port': 22,
            'username': 'admin'
        },
        {
            'hostname': 'host2',
            'ip': '192.168.1.11',
            'os': 'linux',
            'connection_type': 'ssh',
            'port': 22,
            'username': 'admin'
        },
        {
            'hostname': 'host3',
            'ip': '192.168.1.20',
            'os': 'windows',
            'connection_type': 'winrm',
            'port': 5986,
            'username': 'Administrator'
        }
    ]


@pytest.fixture
def sample_policy_pack(temp_dir):
    """Sample policy pack"""
    policy_dir = temp_dir / "policy"
    policy_dir.mkdir()
    
    manifest = policy_dir / "manifest.yaml"
    manifest.write_text("version: 1.0.0\n")
    
    return {
        'id': 'test-policy',
        'version': '1.0.0',
        'path': str(policy_dir)
    }


@pytest.fixture
def mock_cli_binary(temp_dir):
    """Create mock CLI binary"""
    cli_path = temp_dir / "nogap-cli"
    cli_path.write_text("#!/bin/sh\necho 'mock cli'")
    cli_path.chmod(0o755)
    return cli_path


# ============================================================================
# Mock Runner
# ============================================================================

class MockRunner:
    """Mock runner for testing"""
    
    def __init__(self, host: Dict, timeout: int = 60, **kwargs):
        self.host = host
        self.timeout = timeout
        self.connected = False
        self.fail_connectivity = False
        self.fail_staging = False
        self.fail_copy = False
        self.fail_execute = False
        self.fail_fetch = False
        self.delay = 0.0  # Simulate slow operations
    
    def connect(self):
        """Mock connect"""
        time.sleep(self.delay)
        if self.fail_connectivity:
            from orchestrator import RunnerConnectionError
            raise RunnerConnectionError("Connection failed", host=self.host)
        self.connected = True
    
    def disconnect(self):
        """Mock disconnect"""
        self.connected = False
    
    def is_connected(self):
        """Check if connected"""
        return self.connected
    
    def execute(self, command: str, timeout: int = None):
        """Mock execute"""
        time.sleep(self.delay)
        
        from orchestrator import RunnerResult
        
        if self.fail_execute:
            return RunnerResult(
                success=False,
                stdout="",
                stderr="Execution failed",
                exit_code=1,
                start_ts=datetime.utcnow().isoformat(),
                end_ts=datetime.utcnow().isoformat(),
                duration_ms=10
            )
        
        return RunnerResult(
            success=True,
            stdout="Command output",
            stderr="",
            exit_code=0,
            start_ts=datetime.utcnow().isoformat(),
            end_ts=datetime.utcnow().isoformat(),
            duration_ms=10
        )
    
    def prepare_staging(self):
        """Mock prepare staging"""
        time.sleep(self.delay)
        
        from orchestrator import RunnerResult
        
        if self.fail_staging:
            return RunnerResult(
                success=False,
                stdout="",
                stderr="Staging failed",
                exit_code=1,
                start_ts=datetime.utcnow().isoformat(),
                end_ts=datetime.utcnow().isoformat(),
                duration_ms=10
            )
        
        staging_path = "/tmp/nogap-staging-test" if self.host.get('os') != 'windows' else "C:\\Temp\\nogap-staging-test"
        
        return RunnerResult(
            success=True,
            stdout="",
            stderr="",
            exit_code=0,
            start_ts=datetime.utcnow().isoformat(),
            end_ts=datetime.utcnow().isoformat(),
            duration_ms=10,
            metadata={'staging_path': staging_path}
        )
    
    def copy_files(self, local_paths: List[str], remote_path: str):
        """Mock copy files"""
        time.sleep(self.delay)
        
        from orchestrator import RunnerResult
        
        if self.fail_copy:
            return RunnerResult(
                success=False,
                stdout="",
                stderr="Copy failed",
                exit_code=1,
                start_ts=datetime.utcnow().isoformat(),
                end_ts=datetime.utcnow().isoformat(),
                duration_ms=10
            )
        
        return RunnerResult(
            success=True,
            stdout="",
            stderr="",
            exit_code=0,
            start_ts=datetime.utcnow().isoformat(),
            end_ts=datetime.utcnow().isoformat(),
            duration_ms=10,
            metadata={'files_copied': len(local_paths), 'bytes_transferred': 1024}
        )
    
    def fetch_files(self, remote_paths: List[str], local_dir: str):
        """Mock fetch files"""
        time.sleep(self.delay)
        
        from orchestrator import RunnerResult
        
        if self.fail_fetch:
            return RunnerResult(
                success=False,
                stdout="",
                stderr="Fetch failed",
                exit_code=1,
                start_ts=datetime.utcnow().isoformat(),
                end_ts=datetime.utcnow().isoformat(),
                duration_ms=10
            )
        
        return RunnerResult(
            success=True,
            stdout="",
            stderr="",
            exit_code=0,
            start_ts=datetime.utcnow().isoformat(),
            end_ts=datetime.utcnow().isoformat(),
            duration_ms=10,
            metadata={'files_fetched': len(remote_paths)}
        )
    
    def cleanup(self, staging_path: str):
        """Mock cleanup"""
        time.sleep(self.delay)
        
        from orchestrator import RunnerResult
        
        return RunnerResult(
            success=True,
            stdout="",
            stderr="",
            exit_code=0,
            start_ts=datetime.utcnow().isoformat(),
            end_ts=datetime.utcnow().isoformat(),
            duration_ms=10
        )


# ============================================================================
# Orchestrator Tests
# ============================================================================

@patch('orchestrator.SSHRunner', MockRunner)
@patch('orchestrator.WinRMRunner', MockRunner)
class TestStage6Orchestrator:
    """Test Stage 6 deployment orchestrator"""
    
    def test_successful_deployment(self, orchestrator_config, sample_hosts, 
                                   sample_policy_pack, mock_cli_binary):
        """Test successful deployment to all hosts"""
        # Update config with mock CLI
        orchestrator_config.nogap_cli_binary = str(mock_cli_binary)
        
        orchestrator = DeploymentOrchestrator(orchestrator_config)
        
        results = orchestrator.deploy(sample_hosts, sample_policy_pack)
        
        # Check results
        assert len(results) == 3
        assert all(r.success for r in results.values())
        
        # Check state
        state = orchestrator.get_state()
        assert state['total_hosts'] == 3
        assert state['completed'] == 3
        assert state['failed'] == 0
    
    def test_concurrency(self, orchestrator_config, sample_hosts,
                        sample_policy_pack, mock_cli_binary):
        """Test parallel execution"""
        orchestrator_config.nogap_cli_binary = str(mock_cli_binary)
        orchestrator_config.concurrency = 3
        orchestrator_config.retries = 0
        
        # Add delay to mock operations
        def mock_runner_factory(host, **kwargs):
            runner = MockRunner(host, **kwargs)
            runner.delay = 0.1  # 100ms per operation
            return runner
        
        with patch('orchestrator.SSHRunner', mock_runner_factory):
            with patch('orchestrator.WinRMRunner', mock_runner_factory):
                start_time = time.time()
                orchestrator = DeploymentOrchestrator(orchestrator_config)
                results = orchestrator.deploy(sample_hosts, sample_policy_pack)
                duration = time.time() - start_time
        
        # With concurrency=3 and 3 hosts, should complete in parallel
        assert duration < 1.0  # Allow some overhead
        
        assert all(r.success for r in results.values())


# ============================================================================
# Configuration Tests
# ============================================================================

class TestStage6Config:
    """Test Stage 6 orchestrator configuration"""
    
    def test_valid_config(self):
        """Test valid configuration"""
        config = OrchestratorConfig(
            concurrency=10,
            per_host_timeout=600,
            retries=3,
            retry_delay=5.0,
            backoff_multiplier=2.0
        )
        
        config.validate()  # Should not raise
    
    def test_invalid_concurrency(self):
        """Test invalid concurrency"""
        config = OrchestratorConfig(concurrency=0)
        
        with pytest.raises(ValueError, match="concurrency must be >= 1"):
            config.validate()


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
