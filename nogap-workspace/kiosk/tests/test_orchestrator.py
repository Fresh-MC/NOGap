"""
Unit tests for deployment orchestrator
"""

import pytest
from unittest.mock import Mock, MagicMock, patch


@pytest.fixture
def mock_config():
    """Mock configuration"""
    return {
        'kiosk': {'name': 'test-kiosk'},
        'deployment': {
            'max_parallel_deployments': 5,
            'deployment_timeout_minutes': 30,
            'retry_on_failure': True,
            'max_retries': 3
        },
        'endpoints': [
            {
                'name': 'linux-01',
                'hostname': '192.168.1.10',
                'platform': 'linux',
                'protocol': 'ssh',
                'enabled': True
            },
            {
                'name': 'win-01',
                'hostname': '192.168.1.20',
                'platform': 'windows',
                'protocol': 'winrm',
                'enabled': True
            }
        ]
    }


@pytest.fixture
def mock_trusted_keys():
    """Mock trusted keys"""
    return {
        'keys': [
            {
                'key_id': 'test-key',
                'public_key': 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=',
                'enabled': True
            }
        ]
    }


@pytest.fixture
def mock_db_manager():
    """Mock database manager"""
    db = Mock()
    db.get_endpoint_status.return_value = {'status': 'ready'}
    db.update_deployment_status.return_value = True
    db.log_deployment.return_value = True
    return db


@pytest.mark.unit
class TestOrchestrator:
    """Test deployment orchestrator"""
    
    def test_orchestrator_initialization(
        self, mock_config, mock_trusted_keys, mock_db_manager, tmp_path
    ):
        """Test orchestrator initialization"""
        from src.orchestrator import KioskOrchestrator
        
        orch = KioskOrchestrator(
            config=mock_config,
            trusted_keys=mock_trusted_keys,
            db_manager=mock_db_manager,
            package_dir=tmp_path
        )
        
        assert orch is not None
        assert orch.config == mock_config
        assert len(orch.get_enabled_endpoints()) == 2
    
    def test_filter_enabled_endpoints(
        self, mock_config, mock_trusted_keys, mock_db_manager, tmp_path
    ):
        """Test filtering of enabled endpoints"""
        from src.orchestrator import KioskOrchestrator
        
        orch = KioskOrchestrator(
            config=mock_config,
            trusted_keys=mock_trusted_keys,
            db_manager=mock_db_manager,
            package_dir=tmp_path
        )
        
        enabled = orch.get_enabled_endpoints()
        
        assert len(enabled) == 2
        assert all(ep['enabled'] for ep in enabled)
    
    def test_select_deployment_strategy(
        self, mock_config, mock_trusted_keys, mock_db_manager, tmp_path
    ):
        """Test deployment strategy selection based on platform"""
        from src.orchestrator import KioskOrchestrator
        
        orch = KioskOrchestrator(
            config=mock_config,
            trusted_keys=mock_trusted_keys,
            db_manager=mock_db_manager,
            package_dir=tmp_path
        )
        
        # Test SSH strategy for Linux
        linux_endpoint = mock_config['endpoints'][0]
        strategy = orch.select_strategy(linux_endpoint)
        assert strategy == 'ssh'
        
        # Test WinRM strategy for Windows
        win_endpoint = mock_config['endpoints'][1]
        strategy = orch.select_strategy(win_endpoint)
        assert strategy == 'winrm'
    
    @patch('src.orchestrator.SSHPusher')
    def test_deploy_to_linux_endpoint(
        self, mock_ssh_pusher, mock_config, mock_trusted_keys, mock_db_manager, tmp_path
    ):
        """Test deployment to Linux endpoint via SSH"""
        from src.orchestrator import KioskOrchestrator
        
        # Mock SSH pusher
        pusher_instance = Mock()
        pusher_instance.deploy.return_value = {'success': True, 'deployed_files': 1}
        mock_ssh_pusher.return_value = pusher_instance
        
        orch = KioskOrchestrator(
            config=mock_config,
            trusted_keys=mock_trusted_keys,
            db_manager=mock_db_manager,
            package_dir=tmp_path
        )
        
        result = orch.deploy_to_target('linux-01', dry_run=False)
        
        assert result['success'] is True
        pusher_instance.deploy.assert_called_once()
    
    @patch('src.orchestrator.WinRMPusher')
    def test_deploy_to_windows_endpoint(
        self, mock_winrm_pusher, mock_config, mock_trusted_keys, mock_db_manager, tmp_path
    ):
        """Test deployment to Windows endpoint via WinRM"""
        from src.orchestrator import KioskOrchestrator
        
        # Mock WinRM pusher
        pusher_instance = Mock()
        pusher_instance.deploy.return_value = {'success': True, 'deployed_files': 1}
        mock_winrm_pusher.return_value = pusher_instance
        
        orch = KioskOrchestrator(
            config=mock_config,
            trusted_keys=mock_trusted_keys,
            db_manager=mock_db_manager,
            package_dir=tmp_path
        )
        
        result = orch.deploy_to_target('win-01', dry_run=False)
        
        assert result['success'] is True
        pusher_instance.deploy.assert_called_once()
    
    @patch('src.orchestrator.SSHPusher')
    @patch('src.orchestrator.WinRMPusher')
    def test_deploy_to_all_endpoints(
        self, mock_winrm, mock_ssh, mock_config, mock_trusted_keys, mock_db_manager, tmp_path
    ):
        """Test parallel deployment to all endpoints"""
        from src.orchestrator import KioskOrchestrator
        
        # Mock pushers
        ssh_instance = Mock()
        ssh_instance.deploy.return_value = {'success': True}
        mock_ssh.return_value = ssh_instance
        
        winrm_instance = Mock()
        winrm_instance.deploy.return_value = {'success': True}
        mock_winrm.return_value = winrm_instance
        
        orch = KioskOrchestrator(
            config=mock_config,
            trusted_keys=mock_trusted_keys,
            db_manager=mock_db_manager,
            package_dir=tmp_path
        )
        
        result = orch.deploy_to_all(dry_run=False)
        
        assert result['success'] is True
        assert result['succeeded_count'] == 2
        assert result['failed_count'] == 0
    
    def test_dry_run_deployment(
        self, mock_config, mock_trusted_keys, mock_db_manager, tmp_path
    ):
        """Test dry-run deployment (no actual changes)"""
        from src.orchestrator import KioskOrchestrator
        
        orch = KioskOrchestrator(
            config=mock_config,
            trusted_keys=mock_trusted_keys,
            db_manager=mock_db_manager,
            package_dir=tmp_path
        )
        
        result = orch.deploy_to_all(dry_run=True)
        
        assert result['success'] is True
        # Verify no actual deployments were made
        assert result.get('dry_run') is True
    
    def test_handle_deployment_failure(
        self, mock_config, mock_trusted_keys, mock_db_manager, tmp_path
    ):
        """Test handling of deployment failure"""
        from src.orchestrator import KioskOrchestrator
        
        with patch('src.orchestrator.SSHPusher') as mock_ssh:
            # Mock failure
            pusher_instance = Mock()
            pusher_instance.deploy.return_value = {
                'success': False,
                'error': 'Connection timeout'
            }
            mock_ssh.return_value = pusher_instance
            
            orch = KioskOrchestrator(
                config=mock_config,
                trusted_keys=mock_trusted_keys,
                db_manager=mock_db_manager,
                package_dir=tmp_path
            )
            
            result = orch.deploy_to_target('linux-01', dry_run=False)
            
            assert result['success'] is False
            assert 'error' in result
    
    def test_retry_on_failure(
        self, mock_config, mock_trusted_keys, mock_db_manager, tmp_path
    ):
        """Test retry mechanism on deployment failure"""
        from src.orchestrator import KioskOrchestrator
        
        with patch('src.orchestrator.SSHPusher') as mock_ssh:
            pusher_instance = Mock()
            # Fail twice, succeed on third attempt
            pusher_instance.deploy.side_effect = [
                {'success': False, 'error': 'Timeout'},
                {'success': False, 'error': 'Timeout'},
                {'success': True}
            ]
            mock_ssh.return_value = pusher_instance
            
            orch = KioskOrchestrator(
                config=mock_config,
                trusted_keys=mock_trusted_keys,
                db_manager=mock_db_manager,
                package_dir=tmp_path
            )
            
            result = orch.deploy_to_target('linux-01', dry_run=False)
            
            assert result['success'] is True
            assert pusher_instance.deploy.call_count == 3


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
