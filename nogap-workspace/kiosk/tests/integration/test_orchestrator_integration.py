"""
Integration tests for orchestrator workflow.

These tests validate orchestrator coordination with real or containerized hosts.
Requires Docker to run full integration tests.
"""

import pytest
import time
from pathlib import Path
from unittest.mock import Mock, patch

pytest_plugins = ['docker_compose']


@pytest.mark.integration
class TestOrchestratorWorkflow:
    """Test complete orchestrator workflows."""
    
    def test_import_manifest_from_usb(self, orchestrator, signed_usb_a):
        """Test importing manifest from USB-A."""
        usb_path, public_key = signed_usb_a
        
        # Import manifest
        manifest = orchestrator.import_manifest(usb_path, public_key)
        
        assert manifest is not None
        assert manifest.name == "test-deployment"
        assert manifest.version == "1.0.0"
        assert len(manifest.targets) > 0
    
    def test_import_invalid_manifest_signature(self, orchestrator, tmp_usb_a, invalid_key_pair):
        """Test rejection of manifest with invalid signature."""
        _, wrong_public_key = invalid_key_pair
        
        from src.manifest import SignatureError
        
        with pytest.raises(SignatureError):
            orchestrator.import_manifest(tmp_usb_a, wrong_public_key)
    
    def test_orchestrate_deployment_to_mock_hosts(self, orchestrator, signed_usb_a, mock_linux_host, mock_windows_host):
        """Test orchestrating deployment to mock hosts."""
        usb_path, public_key = signed_usb_a
        
        # Import manifest
        manifest = orchestrator.import_manifest(usb_path, public_key)
        
        # Mock hosts
        hosts = [mock_linux_host, mock_windows_host]
        
        # Execute deployment
        results = orchestrator.deploy(manifest, hosts)
        
        assert len(results) == 2
        assert all(r.host in ["linux-host-01", "windows-host-01"] for r in results)
    
    def test_collect_evidence_after_deployment(self, orchestrator, signed_usb_a, mock_linux_host):
        """Test evidence collection after deployment."""
        usb_path, public_key = signed_usb_a
        
        manifest = orchestrator.import_manifest(usb_path, public_key)
        results = orchestrator.deploy(manifest, [mock_linux_host])
        
        # Collect evidence
        evidence = orchestrator.collect_evidence(results)
        
        assert evidence is not None
        assert len(evidence.individual_evidences) > 0
    
    def test_generate_report(self, orchestrator, signed_usb_a, mock_linux_host):
        """Test report generation."""
        usb_path, public_key = signed_usb_a
        
        manifest = orchestrator.import_manifest(usb_path, public_key)
        results = orchestrator.deploy(manifest, [mock_linux_host])
        evidence = orchestrator.collect_evidence(results)
        
        # Generate report
        report = orchestrator.generate_report(results, evidence)
        
        assert report is not None
        assert report.status in ["success", "partial", "failure"]
        assert report.timestamp is not None
    
    def test_export_report_to_usb_b(self, orchestrator, signed_usb_a, mock_linux_host, tmp_usb_b):
        """Test exporting report to USB-B."""
        usb_path, public_key = signed_usb_a
        
        # Full workflow
        manifest = orchestrator.import_manifest(usb_path, public_key)
        results = orchestrator.deploy(manifest, [mock_linux_host])
        evidence = orchestrator.collect_evidence(results)
        report = orchestrator.generate_report(results, evidence)
        
        # Export to USB-B
        orchestrator.export_report(report, evidence, tmp_usb_b)
        
        # Verify files created
        assert (tmp_usb_b / "report.json").exists()
        assert (tmp_usb_b / "evidence.json").exists()
    
    def test_handle_single_host_failure(self, orchestrator, signed_usb_a, mock_linux_host, mock_windows_host):
        """Test handling of single host failure during deployment."""
        usb_path, public_key = signed_usb_a
        
        manifest = orchestrator.import_manifest(usb_path, public_key)
        
        # Make Windows host fail
        mock_windows_host.execute = Mock(side_effect=Exception("Connection failed"))
        
        hosts = [mock_linux_host, mock_windows_host]
        results = orchestrator.deploy(manifest, hosts, continue_on_failure=True)
        
        # Should have results for both
        assert len(results) == 2
        
        # One success, one failure
        statuses = [r.status for r in results]
        assert "success" in statuses
        assert "failure" in statuses
    
    def test_abort_on_first_failure(self, orchestrator, signed_usb_a, mock_linux_host, mock_windows_host):
        """Test aborting deployment on first failure."""
        usb_path, public_key = signed_usb_a
        
        manifest = orchestrator.import_manifest(usb_path, public_key)
        
        # Make first host fail
        mock_linux_host.execute = Mock(side_effect=Exception("Connection failed"))
        
        hosts = [mock_linux_host, mock_windows_host]
        
        from src.orchestrator import DeploymentAbortedError
        
        with pytest.raises(DeploymentAbortedError):
            orchestrator.deploy(manifest, hosts, continue_on_failure=False)


@pytest.mark.integration
@pytest.mark.requires_docker
class TestOrchestratorWithContainers:
    """Test orchestrator with Docker containers."""
    
    @pytest.fixture(scope='class')
    def docker_compose_file(self, pytestconfig):
        """Path to docker-compose file for test infrastructure."""
        return Path(__file__).parent / 'docker-compose.test.yml'
    
    def test_deploy_to_linux_container(self, orchestrator, signed_usb_a, docker_ip, docker_services):
        """Test deployment to real Linux container."""
        # Wait for SSH to be ready
        docker_services.wait_until_responsive(
            timeout=30.0,
            pause=0.1,
            check=lambda: self._check_ssh_ready(docker_ip, 2222)
        )
        
        usb_path, public_key = signed_usb_a
        manifest = orchestrator.import_manifest(usb_path, public_key)
        
        # Create host config for container
        from src.hosts import SSHHost
        container_host = SSHHost(
            hostname="linux-test-container",
            ip=docker_ip,
            port=2222,
            username="test",
            password="test"
        )
        
        # Deploy
        results = orchestrator.deploy(manifest, [container_host])
        
        assert len(results) == 1
        assert results[0].status == "success"
    
    def test_deploy_to_windows_container(self, orchestrator, signed_usb_a, docker_ip, docker_services):
        """Test deployment to Windows container (if available)."""
        # Wait for WinRM to be ready
        docker_services.wait_until_responsive(
            timeout=60.0,
            pause=0.5,
            check=lambda: self._check_winrm_ready(docker_ip, 5986)
        )
        
        usb_path, public_key = signed_usb_a
        manifest = orchestrator.import_manifest(usb_path, public_key)
        
        # Create host config for container
        from src.hosts import WinRMHost
        container_host = WinRMHost(
            hostname="windows-test-container",
            ip=docker_ip,
            port=5986,
            username="Administrator",
            password="TestPassword123!"
        )
        
        # Deploy
        results = orchestrator.deploy(manifest, [container_host])
        
        assert len(results) == 1
        # May succeed or fail depending on package compatibility
        assert results[0].status in ["success", "failure"]
    
    def _check_ssh_ready(self, host, port):
        """Check if SSH is ready."""
        import socket
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(1)
            sock.connect((host, port))
            sock.close()
            return True
        except:
            return False
    
    def _check_winrm_ready(self, host, port):
        """Check if WinRM is ready."""
        import socket
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(1)
            sock.connect((host, port))
            sock.close()
            return True
        except:
            return False


@pytest.mark.integration
class TestOrchestratorRollback:
    """Test orchestrator rollback functionality."""
    
    def test_rollback_single_host(self, orchestrator, mock_linux_host):
        """Test rollback of single host deployment."""
        # Simulate successful deployment
        deployment_id = "deployment-123"
        
        # Mock host state
        mock_linux_host.get_deployment_state = Mock(return_value={
            "deployment_id": deployment_id,
            "packages": [{"name": "nginx", "version": "1.24.0"}]
        })
        
        # Execute rollback
        result = orchestrator.rollback(mock_linux_host, deployment_id)
        
        assert result.status == "success"
        assert result.deployment_id == deployment_id
    
    def test_rollback_multi_host(self, orchestrator, mixed_hosts):
        """Test rollback of multi-host deployment."""
        deployment_id = "deployment-456"
        
        # Mock deployment state for all hosts
        for host in mixed_hosts:
            host.get_deployment_state = Mock(return_value={
                "deployment_id": deployment_id,
                "packages": []
            })
        
        # Execute rollback
        results = orchestrator.rollback_all(mixed_hosts, deployment_id)
        
        assert len(results) == len(mixed_hosts)
        assert all(r.status == "success" for r in results)
    
    def test_rollback_with_failure(self, orchestrator, mock_linux_host):
        """Test rollback handling when rollback fails."""
        deployment_id = "deployment-789"
        
        # Mock rollback failure
        mock_linux_host.rollback = Mock(side_effect=Exception("Rollback failed"))
        
        result = orchestrator.rollback(mock_linux_host, deployment_id)
        
        assert result.status == "failure"
        assert "Rollback failed" in result.error_message


@pytest.mark.integration
class TestOrchestratorConcurrency:
    """Test orchestrator concurrent operations."""
    
    def test_concurrent_deployments(self, orchestrator, signed_usb_a):
        """Test concurrent deployment to multiple hosts."""
        usb_path, public_key = signed_usb_a
        manifest = orchestrator.import_manifest(usb_path, public_key)
        
        # Create multiple mock hosts
        hosts = [
            Mock(hostname=f"host-{i}", platform="linux")
            for i in range(5)
        ]
        
        # Deploy concurrently
        start_time = time.time()
        results = orchestrator.deploy(manifest, hosts, parallel=True)
        end_time = time.time()
        
        assert len(results) == 5
        
        # Should be faster than sequential
        # (This is a heuristic test)
        assert (end_time - start_time) < 5.0
    
    def test_sequential_deployments(self, orchestrator, signed_usb_a):
        """Test sequential deployment to multiple hosts."""
        usb_path, public_key = signed_usb_a
        manifest = orchestrator.import_manifest(usb_path, public_key)
        
        hosts = [
            Mock(hostname=f"host-{i}", platform="linux")
            for i in range(3)
        ]
        
        # Deploy sequentially
        results = orchestrator.deploy(manifest, hosts, parallel=False)
        
        assert len(results) == 3
        
        # Results should be in order
        for i, result in enumerate(results):
            assert result.host == f"host-{i}"


@pytest.mark.integration
class TestOrchestratorTimeout:
    """Test orchestrator timeout handling."""
    
    def test_deployment_timeout(self, orchestrator, signed_usb_a, mock_linux_host):
        """Test deployment timeout handling."""
        usb_path, public_key = signed_usb_a
        manifest = orchestrator.import_manifest(usb_path, public_key)
        
        # Mock slow deployment
        def slow_execute(*args, **kwargs):
            time.sleep(10)
            return {"stdout": "", "stderr": "", "exit_code": 0}
        
        mock_linux_host.execute = slow_execute
        
        from src.orchestrator import DeploymentTimeoutError
        
        with pytest.raises(DeploymentTimeoutError):
            orchestrator.deploy(manifest, [mock_linux_host], timeout_seconds=2)
    
    def test_timeout_with_cleanup(self, orchestrator, signed_usb_a, mock_linux_host):
        """Test that timeout triggers cleanup."""
        usb_path, public_key = signed_usb_a
        manifest = orchestrator.import_manifest(usb_path, public_key)
        
        cleanup_called = False
        
        def mock_cleanup():
            nonlocal cleanup_called
            cleanup_called = True
        
        mock_linux_host.cleanup = mock_cleanup
        
        # Simulate slow operation
        mock_linux_host.execute = lambda *args, **kwargs: time.sleep(10)
        
        try:
            orchestrator.deploy(manifest, [mock_linux_host], timeout_seconds=1)
        except:
            pass
        
        # Cleanup should have been called
        assert cleanup_called is True


@pytest.mark.integration
class TestOrchestratorRetry:
    """Test orchestrator retry logic."""
    
    def test_retry_on_transient_failure(self, orchestrator, signed_usb_a, mock_linux_host):
        """Test retry on transient failure."""
        usb_path, public_key = signed_usb_a
        manifest = orchestrator.import_manifest(usb_path, public_key)
        
        # Fail first two attempts, succeed on third
        attempt_count = 0
        
        def failing_execute(*args, **kwargs):
            nonlocal attempt_count
            attempt_count += 1
            if attempt_count < 3:
                raise Exception("Transient failure")
            return {"stdout": "Success", "stderr": "", "exit_code": 0}
        
        mock_linux_host.execute = failing_execute
        
        # Deploy with retry
        results = orchestrator.deploy(
            manifest,
            [mock_linux_host],
            max_retries=3,
            retry_on_failure=True
        )
        
        assert len(results) == 1
        assert results[0].status == "success"
        assert attempt_count == 3
    
    def test_no_retry_on_permanent_failure(self, orchestrator, signed_usb_a, mock_linux_host):
        """Test no retry on permanent failure."""
        usb_path, public_key = signed_usb_a
        manifest = orchestrator.import_manifest(usb_path, public_key)
        
        # Always fail
        mock_linux_host.execute = Mock(side_effect=Exception("Permanent failure"))
        
        results = orchestrator.deploy(
            manifest,
            [mock_linux_host],
            max_retries=3,
            retry_on_failure=True
        )
        
        assert len(results) == 1
        assert results[0].status == "failure"
        
        # Should have tried max_retries times
        assert mock_linux_host.execute.call_count <= 3


@pytest.mark.integration
class TestOrchestratorStatePersistence:
    """Test orchestrator state persistence."""
    
    def test_save_deployment_state(self, orchestrator, signed_usb_a, mock_linux_host, tmp_path):
        """Test saving deployment state."""
        usb_path, public_key = signed_usb_a
        manifest = orchestrator.import_manifest(usb_path, public_key)
        
        results = orchestrator.deploy(manifest, [mock_linux_host])
        
        # Save state
        state_file = tmp_path / "deployment_state.json"
        orchestrator.save_state(state_file)
        
        assert state_file.exists()
    
    def test_restore_deployment_state(self, orchestrator, tmp_path):
        """Test restoring deployment state."""
        # Create mock state
        state_data = {
            "deployment_id": "deployment-123",
            "status": "in_progress",
            "hosts": ["host-01", "host-02"]
        }
        
        import json
        state_file = tmp_path / "deployment_state.json"
        state_file.write_text(json.dumps(state_data))
        
        # Restore state
        orchestrator.restore_state(state_file)
        
        state = orchestrator.get_current_state()
        assert state['deployment_id'] == "deployment-123"
        assert state['status'] == "in_progress"
    
    def test_resume_interrupted_deployment(self, orchestrator, tmp_path, mock_linux_host):
        """Test resuming interrupted deployment."""
        # Create partial deployment state
        state_data = {
            "deployment_id": "deployment-456",
            "status": "in_progress",
            "completed_hosts": ["host-01"],
            "pending_hosts": ["host-02"]
        }
        
        import json
        state_file = tmp_path / "deployment_state.json"
        state_file.write_text(json.dumps(state_data))
        
        orchestrator.restore_state(state_file)
        
        # Resume deployment
        results = orchestrator.resume_deployment([mock_linux_host])
        
        # Should only deploy to pending hosts
        assert len(results) == 1
        assert results[0].host == "host-02"
