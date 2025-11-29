"""
Unit Tests for Host Inventory Management Module

This test suite validates the host management functionality including:
- CSV import with validation
- CRUD operations (add, delete, get hosts)
- Connectivity testing with mocked network connections
- Database persistence
- Error handling for invalid data and unreachable hosts

Author: NOGap Team
Stage: 4 - Host Inventory & CSV Import
"""

import pytest
import sqlite3
import tempfile
import socket
from pathlib import Path
from unittest.mock import patch, MagicMock, mock_open
import sys

# Add src to path
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from hosts import (
    HostManager,
    HostError,
    HostCSVImportError,
    HostDatabaseError,
    HostNotFoundError,
    HostValidationError,
    HostConnectivityError,
    import_hosts_csv,
    add_host,
    delete_host,
    get_hosts,
    connectivity_test,
    test_all_hosts
)


# ============================================================================
# Fixtures
# ============================================================================

@pytest.fixture
def temp_db():
    """Create a temporary database file"""
    with tempfile.NamedTemporaryFile(suffix='.db', delete=False) as f:
        db_path = f.name
    yield db_path
    # Cleanup
    Path(db_path).unlink(missing_ok=True)


@pytest.fixture
def host_manager(temp_db):
    """Create a HostManager instance with temporary database"""
    return HostManager(db_path=temp_db)


@pytest.fixture
def sample_host():
    """Sample valid host data"""
    return {
        'hostname': 'web01',
        'ip': '192.168.1.10',
        'os': 'linux',
        'connection_type': 'ssh',
        'port': 22,
        'username': 'admin',
        'auth_method': 'key'
    }


@pytest.fixture
def sample_csv():
    """Create a temporary CSV file with sample hosts"""
    with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False, newline='') as f:
        f.write("hostname,ip,os,connection-type,port,username,auth-method\n")
        f.write("web01,192.168.1.10,linux,ssh,22,admin,key\n")
        f.write("db01,192.168.1.20,linux,ssh,22,dbadmin,key\n")
        f.write("app01,192.168.1.30,windows,winrm,5985,administrator,ntlm\n")
        csv_path = f.name
    yield csv_path
    # Cleanup
    Path(csv_path).unlink(missing_ok=True)


# ============================================================================
# Test HostManager Initialization
# ============================================================================

class TestHostManagerInitialization:
    """Test HostManager initialization and database setup"""
    
    def test_init_creates_database(self, temp_db):
        """Test that database is created on initialization"""
        manager = HostManager(db_path=temp_db)
        assert Path(temp_db).exists()
    
    def test_init_creates_hosts_table(self, temp_db):
        """Test that hosts table is created"""
        manager = HostManager(db_path=temp_db)
        
        conn = sqlite3.connect(temp_db)
        cursor = conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='hosts'")
        result = cursor.fetchone()
        conn.close()
        
        assert result is not None
        assert result[0] == 'hosts'
    
    def test_init_with_custom_path(self):
        """Test initialization with custom database path"""
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "custom" / "hosts.db"
            manager = HostManager(db_path=str(db_path))
            assert db_path.exists()


# ============================================================================
# Test CSV Import
# ============================================================================

class TestCSVImport:
    """Test CSV import functionality"""
    
    def test_import_valid_csv(self, host_manager, sample_csv):
        """Test importing a valid CSV file"""
        imported = host_manager.import_hosts_csv(sample_csv)
        
        assert len(imported) == 3
        assert imported[0]['hostname'] == 'web01'
        assert imported[1]['hostname'] == 'db01'
        assert imported[2]['hostname'] == 'app01'
    
    def test_import_csv_not_found(self, host_manager):
        """Test importing non-existent CSV file"""
        with pytest.raises(HostCSVImportError, match="CSV file not found"):
            host_manager.import_hosts_csv("nonexistent.csv")
    
    def test_import_csv_missing_required_fields(self, host_manager):
        """Test importing CSV with missing required fields"""
        with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False, newline='') as f:
            f.write("hostname,ip\n")  # Missing 'os' field
            f.write("web01,192.168.1.10\n")
            csv_path = f.name
        
        try:
            with pytest.raises(HostCSVImportError, match="missing required fields"):
                host_manager.import_hosts_csv(csv_path)
        finally:
            Path(csv_path).unlink(missing_ok=True)
    
    def test_import_csv_auto_detects_connection_type(self, host_manager):
        """Test that connection type is auto-detected based on OS"""
        with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False, newline='') as f:
            f.write("hostname,ip,os\n")
            f.write("linux01,192.168.1.10,linux\n")
            f.write("win01,192.168.1.20,windows\n")
            csv_path = f.name
        
        try:
            imported = host_manager.import_hosts_csv(csv_path)
            
            # Linux should default to SSH
            assert imported[0]['connection_type'] == 'ssh'
            assert imported[0]['port'] == 22
            
            # Windows should default to WinRM
            assert imported[1]['connection_type'] == 'winrm'
            assert imported[1]['port'] == 5985
        finally:
            Path(csv_path).unlink(missing_ok=True)
    
    def test_import_csv_with_errors_continues(self, host_manager):
        """Test that import continues after row errors"""
        with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False, newline='') as f:
            f.write("hostname,ip,os\n")
            f.write("valid01,192.168.1.10,linux\n")
            f.write("invalid,999.999.999.999,linux\n")  # Invalid IP
            f.write("valid02,192.168.1.20,linux\n")
            csv_path = f.name
        
        try:
            imported = host_manager.import_hosts_csv(csv_path)
            # Should import valid rows and skip invalid
            assert len(imported) == 2
            assert imported[0]['hostname'] == 'valid01'
            assert imported[1]['hostname'] == 'valid02'
        finally:
            Path(csv_path).unlink(missing_ok=True)


# ============================================================================
# Test Add Host
# ============================================================================

class TestAddHost:
    """Test add_host functionality"""
    
    def test_add_valid_host(self, host_manager, sample_host):
        """Test adding a valid host"""
        result = host_manager.add_host(sample_host)
        
        assert result['hostname'] == 'web01'
        assert result['ip'] == '192.168.1.10'
        assert result['os'] == 'linux'
    
    def test_add_host_missing_required_field(self, host_manager):
        """Test adding host with missing required field"""
        invalid_host = {'hostname': 'web01', 'ip': '192.168.1.10'}  # Missing 'os'
        
        with pytest.raises(HostValidationError, match="Missing required field: os"):
            host_manager.add_host(invalid_host)
    
    def test_add_host_invalid_os(self, host_manager):
        """Test adding host with invalid OS"""
        invalid_host = {
            'hostname': 'web01',
            'ip': '192.168.1.10',
            'os': 'invalid_os'
        }
        
        with pytest.raises(HostValidationError, match="Invalid OS"):
            host_manager.add_host(invalid_host)
    
    def test_add_host_invalid_ip(self, host_manager):
        """Test adding host with invalid IP address"""
        invalid_host = {
            'hostname': 'web01',
            'ip': '999.999.999.999',
            'os': 'linux'
        }
        
        with pytest.raises(HostValidationError, match="Invalid IP address"):
            host_manager.add_host(invalid_host)
    
    def test_add_host_invalid_port(self, host_manager):
        """Test adding host with invalid port number"""
        invalid_host = {
            'hostname': 'web01',
            'ip': '192.168.1.10',
            'os': 'linux',
            'port': 99999  # Out of range
        }
        
        with pytest.raises(HostValidationError, match="Invalid port number"):
            host_manager.add_host(invalid_host)
    
    def test_add_host_auto_connection_type(self, host_manager):
        """Test that connection type is auto-detected"""
        linux_host = {
            'hostname': 'linux01',
            'ip': '192.168.1.10',
            'os': 'linux',
            'connection_type': 'auto'
        }
        
        result = host_manager.add_host(linux_host)
        assert result['connection_type'] == 'ssh'
        
        windows_host = {
            'hostname': 'win01',
            'ip': '192.168.1.20',
            'os': 'windows',
            'connection_type': 'auto'
        }
        
        result = host_manager.add_host(windows_host)
        assert result['connection_type'] == 'winrm'
    
    def test_add_duplicate_host_replaces(self, host_manager, sample_host):
        """Test that adding duplicate hostname replaces existing"""
        # Add first time
        host_manager.add_host(sample_host)
        
        # Add again with different IP
        sample_host['ip'] = '192.168.1.99'
        result = host_manager.add_host(sample_host)
        
        # Should be replaced
        assert result['ip'] == '192.168.1.99'
        
        # Check database only has one entry
        hosts = host_manager.get_hosts()
        assert len(hosts) == 1


# ============================================================================
# Test Delete Host
# ============================================================================

class TestDeleteHost:
    """Test delete_host functionality"""
    
    def test_delete_existing_host(self, host_manager, sample_host):
        """Test deleting an existing host"""
        host_manager.add_host(sample_host)
        
        deleted = host_manager.delete_host('web01')
        assert deleted is True
        
        # Verify it's gone
        hosts = host_manager.get_hosts()
        assert len(hosts) == 0
    
    def test_delete_nonexistent_host(self, host_manager):
        """Test deleting a non-existent host"""
        deleted = host_manager.delete_host('nonexistent')
        assert deleted is False


# ============================================================================
# Test Get Hosts
# ============================================================================

class TestGetHosts:
    """Test get_hosts functionality"""
    
    def test_get_all_hosts(self, host_manager):
        """Test getting all hosts"""
        # Add multiple hosts
        for i in range(3):
            host_manager.add_host({
                'hostname': f'host{i}',
                'ip': f'192.168.1.{10+i}',
                'os': 'linux'
            })
        
        hosts = host_manager.get_hosts()
        assert len(hosts) == 3
    
    def test_get_hosts_empty_database(self, host_manager):
        """Test getting hosts from empty database"""
        hosts = host_manager.get_hosts()
        assert hosts == []
    
    def test_get_hosts_filter_reachable(self, host_manager, sample_host):
        """Test filtering hosts by reachability"""
        # Add host
        host_manager.add_host(sample_host)
        
        # Mark as reachable
        host_manager._update_host_reachability('web01', True, '2023-01-01T00:00:00')
        
        # Get reachable hosts
        reachable = host_manager.get_hosts(filter_reachable=True)
        assert len(reachable) == 1
        assert reachable[0]['reachable'] == 1
        
        # Get unreachable hosts
        unreachable = host_manager.get_hosts(filter_reachable=False)
        assert len(unreachable) == 0
    
    def test_get_specific_host(self, host_manager, sample_host):
        """Test getting a specific host by hostname"""
        host_manager.add_host(sample_host)
        
        host = host_manager.get_host('web01')
        assert host is not None
        assert host['hostname'] == 'web01'
        assert host['ip'] == '192.168.1.10'
    
    def test_get_nonexistent_host(self, host_manager):
        """Test getting a non-existent host"""
        host = host_manager.get_host('nonexistent')
        assert host is None


# ============================================================================
# Test Connectivity Testing
# ============================================================================

class TestConnectivityTesting:
    """Test connectivity testing functionality"""
    
    def test_tcp_connect_success(self, host_manager, sample_host):
        """Test successful TCP connection"""
        host_manager.add_host(sample_host)
        host = host_manager.get_host('web01')
        
        # Mock successful TCP connection
        with patch.object(host_manager, '_tcp_connect_test', return_value=True):
            reachable, status, runner = host_manager.connectivity_test(host)
            
            assert reachable is True
            assert 'successful' in status.lower()
            assert runner == 'ssh'
    
    def test_tcp_connect_failure(self, host_manager, sample_host):
        """Test failed TCP connection"""
        host_manager.add_host(sample_host)
        host = host_manager.get_host('web01')
        
        # Mock failed TCP connection
        with patch.object(host_manager, '_tcp_connect_test', return_value=False):
            reachable, status, runner = host_manager.connectivity_test(host)
            
            assert reachable is False
            assert 'failed' in status.lower()
            assert runner == 'unknown'
    
    def test_tcp_connect_test_timeout(self, host_manager):
        """Test TCP connection with unreachable host (timeout)"""
        # Test actual socket timeout with invalid IP
        result = host_manager._tcp_connect_test('192.168.255.254', 22, timeout=1)
        assert result is False
    
    def test_ssh_deep_check_success(self, host_manager, sample_host):
        """Test successful SSH deep check"""
        host_manager.add_host(sample_host)
        host = host_manager.get_host('web01')
        
        # Mock successful TCP and SSH
        with patch.object(host_manager, '_tcp_connect_test', return_value=True):
            with patch.object(host_manager, '_ssh_deep_check', return_value=(True, "SSH OK")):
                reachable, status, runner = host_manager.connectivity_test(host, deep_check=True)
                
                assert reachable is True
                assert runner == 'ssh'
    
    def test_ssh_deep_check_auth_failure(self, host_manager, sample_host):
        """Test SSH deep check with authentication failure"""
        host_manager.add_host(sample_host)
        host = host_manager.get_host('web01')
        
        # Mock TCP success but SSH auth failure
        with patch.object(host_manager, '_tcp_connect_test', return_value=True):
            with patch.object(host_manager, '_ssh_deep_check', return_value=(False, "Auth failed")):
                reachable, status, runner = host_manager.connectivity_test(host, deep_check=True)
                
                assert reachable is False
                assert 'failed' in status.lower()
    
    def test_winrm_deep_check_success(self, host_manager):
        """Test successful WinRM deep check"""
        windows_host = {
            'hostname': 'win01',
            'ip': '192.168.1.30',
            'os': 'windows',
            'connection_type': 'winrm',
            'port': 5985
        }
        
        host_manager.add_host(windows_host)
        host = host_manager.get_host('win01')
        
        # Mock successful TCP and WinRM
        with patch.object(host_manager, '_tcp_connect_test', return_value=True):
            with patch.object(host_manager, '_winrm_deep_check', return_value=(True, "WinRM OK")):
                reachable, status, runner = host_manager.connectivity_test(host, deep_check=True)
                
                assert reachable is True
                assert runner == 'winrm'
    
    def test_deep_check_without_library(self, host_manager, sample_host):
        """Test deep check when paramiko/pywinrm not available"""
        host_manager.add_host(sample_host)
        host = host_manager.get_host('web01')
        
        # Mock TCP success but no deep check library
        with patch.object(host_manager, '_tcp_connect_test', return_value=True):
            with patch('hosts.PARAMIKO_AVAILABLE', False):
                reachable, status, runner = host_manager.connectivity_test(host, deep_check=True)
                
                assert reachable is True
                assert 'not available' in status.lower()
    
    def test_test_all_hosts(self, host_manager):
        """Test testing all hosts at once"""
        # Add multiple hosts
        for i in range(3):
            host_manager.add_host({
                'hostname': f'host{i}',
                'ip': f'192.168.1.{10+i}',
                'os': 'linux'
            })
        
        # Mock TCP tests (2 success, 1 failure)
        def mock_tcp_test(ip, port, timeout=5):
            return ip != '192.168.1.11'  # host1 fails
        
        with patch.object(host_manager, '_tcp_connect_test', side_effect=mock_tcp_test):
            results = host_manager.test_all_hosts()
            
            assert len(results) == 3
            assert results['host0'][0] is True   # reachable
            assert results['host1'][0] is False  # unreachable
            assert results['host2'][0] is True   # reachable


# ============================================================================
# Test Reachability Tracking
# ============================================================================

class TestReachabilityTracking:
    """Test that reachability status is persisted to database"""
    
    def test_reachability_updated_on_success(self, host_manager, sample_host):
        """Test that reachability is updated after successful test"""
        host_manager.add_host(sample_host)
        host = host_manager.get_host('web01')
        
        # Initially unreachable
        assert host['reachable'] == 0
        
        # Mock successful connection
        with patch.object(host_manager, '_tcp_connect_test', return_value=True):
            host_manager.connectivity_test(host)
        
        # Check database updated
        host = host_manager.get_host('web01')
        assert host['reachable'] == 1
        assert host['last_seen'] is not None
    
    def test_reachability_updated_on_failure(self, host_manager, sample_host):
        """Test that reachability is updated after failed test"""
        host_manager.add_host(sample_host)
        
        # Mock failed connection
        host = host_manager.get_host('web01')
        with patch.object(host_manager, '_tcp_connect_test', return_value=False):
            host_manager.connectivity_test(host)
        
        # Check database updated
        host = host_manager.get_host('web01')
        assert host['reachable'] == 0
        assert host['last_seen'] is None


# ============================================================================
# Test Convenience Functions
# ============================================================================

class TestConvenienceFunctions:
    """Test convenience wrapper functions"""
    
    def test_import_hosts_csv_function(self, sample_csv, temp_db):
        """Test import_hosts_csv convenience function"""
        imported = import_hosts_csv(sample_csv, db_path=temp_db)
        assert len(imported) == 3
    
    def test_add_host_function(self, sample_host, temp_db):
        """Test add_host convenience function"""
        result = add_host(sample_host, db_path=temp_db)
        assert result['hostname'] == 'web01'
    
    def test_delete_host_function(self, sample_host, temp_db):
        """Test delete_host convenience function"""
        add_host(sample_host, db_path=temp_db)
        deleted = delete_host('web01', db_path=temp_db)
        assert deleted is True
    
    def test_get_hosts_function(self, sample_host, temp_db):
        """Test get_hosts convenience function"""
        add_host(sample_host, db_path=temp_db)
        hosts = get_hosts(db_path=temp_db)
        assert len(hosts) == 1
    
    def test_connectivity_test_function(self, sample_host, temp_db):
        """Test connectivity_test convenience function"""
        add_host(sample_host, db_path=temp_db)
        hosts = get_hosts(db_path=temp_db)
        
        with patch('hosts.HostManager._tcp_connect_test', return_value=True):
            reachable, status, runner = connectivity_test(hosts[0], db_path=temp_db)
            assert reachable is True
    
    def test_test_all_hosts_function(self, sample_host, temp_db):
        """Test test_all_hosts convenience function"""
        add_host(sample_host, db_path=temp_db)
        
        with patch('hosts.HostManager._tcp_connect_test', return_value=True):
            results = test_all_hosts(db_path=temp_db)
            assert len(results) == 1
            assert results['web01'][0] is True


# ============================================================================
# Test Error Handling
# ============================================================================

class TestErrorHandling:
    """Test error handling and edge cases"""
    
    def test_database_error_handling(self):
        """Test handling of database errors"""
        # Try to create database in invalid location
        with pytest.raises(HostDatabaseError):
            manager = HostManager(db_path="/invalid/path/hosts.db")
            manager._ensure_database()
    
    def test_csv_malformed_data(self, host_manager):
        """Test handling of malformed CSV data"""
        with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False, newline='') as f:
            f.write("hostname,ip,os\n")
            f.write("host1,192.168.1.10,linux\n")
            f.write("host2,not_an_ip,linux\n")  # Invalid IP
            csv_path = f.name
        
        try:
            # Should continue past bad row
            imported = host_manager.import_hosts_csv(csv_path)
            assert len(imported) == 1  # Only valid row imported
        finally:
            Path(csv_path).unlink(missing_ok=True)
    
    def test_empty_csv(self, host_manager):
        """Test importing empty CSV file"""
        with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False, newline='') as f:
            f.write("hostname,ip,os\n")  # Header only
            csv_path = f.name
        
        try:
            imported = host_manager.import_hosts_csv(csv_path)
            assert len(imported) == 0
        finally:
            Path(csv_path).unlink(missing_ok=True)


# ============================================================================
# Test IP Validation
# ============================================================================

class TestIPValidation:
    """Test IP address validation"""
    
    def test_valid_ips(self, host_manager):
        """Test validation accepts valid IPs"""
        valid_ips = [
            '192.168.1.1',
            '10.0.0.1',
            '172.16.0.1',
            '1.1.1.1',
            '255.255.255.255'
        ]
        
        for ip in valid_ips:
            assert host_manager._is_valid_ip(ip) is True
    
    def test_invalid_ips(self, host_manager):
        """Test validation rejects invalid IPs"""
        invalid_ips = [
            '256.1.1.1',      # Out of range
            '1.1.1',          # Too few octets
            '1.1.1.1.1',      # Too many octets
            'not.an.ip.addr', # Non-numeric
            '192.168.1',      # Missing octet
            ''                # Empty
        ]
        
        for ip in invalid_ips:
            assert host_manager._is_valid_ip(ip) is False


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
