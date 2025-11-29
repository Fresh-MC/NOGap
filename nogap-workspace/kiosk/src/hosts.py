"""
Host Inventory Management Module

This module provides comprehensive host management capabilities for the NOGap Kiosk system,
including:
- CSV import of host inventories
- CRUD operations for host records
- Connectivity testing (TCP, SSH, WinRM)
- SQLite database persistence
- Automatic connection type detection

Author: NOGap Team
Stage: 4 - Host Inventory & CSV Import
"""

import csv
import socket
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Optional, Tuple
import logging

# Optional imports for deep connectivity checks
try:
    import paramiko
    PARAMIKO_AVAILABLE = True
except ImportError:
    PARAMIKO_AVAILABLE = False

try:
    import winrm
    WINRM_AVAILABLE = True
except ImportError:
    WINRM_AVAILABLE = False


# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


# ============================================================================
# Custom Exceptions
# ============================================================================

class HostError(Exception):
    """Base exception for host management errors"""
    pass


class HostCSVImportError(HostError):
    """Exception raised when CSV import fails"""
    pass


class HostDatabaseError(HostError):
    """Exception raised when database operations fail"""
    pass


class HostNotFoundError(HostError):
    """Exception raised when a host is not found"""
    pass


class HostValidationError(HostError):
    """Exception raised when host data validation fails"""
    pass


class HostConnectivityError(HostError):
    """Exception raised when connectivity test fails"""
    pass


# ============================================================================
# Host Manager Class
# ============================================================================

class HostManager:
    """
    Manages host inventory with SQLite persistence and connectivity testing.
    
    Features:
    - CSV import with validation
    - CRUD operations
    - TCP connectivity testing
    - SSH/WinRM deep connectivity checks
    - Automatic connection type detection
    - Audit trail (last_seen timestamps)
    """
    
    # Database schema version
    SCHEMA_VERSION = 1
    
    # Supported connection types
    VALID_CONNECTION_TYPES = ['ssh', 'winrm', 'auto']
    
    # Supported OS types
    VALID_OS_TYPES = ['linux', 'windows', 'macos', 'unix', 'other']
    
    # Supported authentication methods
    VALID_AUTH_METHODS = ['password', 'key', 'kerberos', 'ntlm', 'auto']
    
    # Default ports
    DEFAULT_PORTS = {
        'ssh': 22,
        'winrm': 5985,
        'winrm-https': 5986
    }
    
    def __init__(self, db_path: str = "data/hosts.db"):
        """
        Initialize HostManager with database path.
        
        Args:
            db_path: Path to SQLite database file (default: data/hosts.db)
        """
        self.db_path = db_path
        self._ensure_database()
        logger.info(f"HostManager initialized with database: {db_path}")
    
    def _ensure_database(self):
        """Create database and tables if they don't exist"""
        # Create data directory if needed
        db_dir = Path(self.db_path).parent
        db_dir.mkdir(parents=True, exist_ok=True)
        
        # Connect and create schema
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            # Create hosts table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS hosts (
                    hostname TEXT PRIMARY KEY,
                    ip TEXT NOT NULL,
                    os TEXT NOT NULL,
                    connection_type TEXT NOT NULL,
                    port INTEGER NOT NULL,
                    username TEXT,
                    auth_method TEXT,
                    last_seen TEXT,
                    reachable INTEGER DEFAULT 0,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            
            # Create index for faster lookups
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_hosts_ip ON hosts(ip)
            """)
            
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_hosts_reachable ON hosts(reachable)
            """)
            
            conn.commit()
            conn.close()
            logger.info("Database schema initialized successfully")
            
        except sqlite3.Error as e:
            raise HostDatabaseError(f"Failed to initialize database: {e}")
    
    # ========================================================================
    # CSV Import
    # ========================================================================
    
    def import_hosts_csv(self, csv_path: str) -> List[Dict]:
        """
        Import hosts from CSV file.
        
        CSV Format:
            hostname,ip,os,connection-type,port,username,auth-method
        
        Args:
            csv_path: Path to CSV file
            
        Returns:
            List of imported host dictionaries
            
        Raises:
            HostCSVImportError: If CSV import fails
            HostValidationError: If host data validation fails
        """
        csv_path = Path(csv_path)
        
        if not csv_path.exists():
            raise HostCSVImportError(f"CSV file not found: {csv_path}")
        
        imported_hosts = []
        errors = []
        
        try:
            with open(csv_path, 'r', encoding='utf-8') as f:
                reader = csv.DictReader(f)
                
                # Validate CSV headers
                required_fields = ['hostname', 'ip', 'os']
                if not all(field in reader.fieldnames for field in required_fields):
                    raise HostCSVImportError(
                        f"CSV missing required fields. Required: {required_fields}, "
                        f"Found: {reader.fieldnames}"
                    )
                
                for row_num, row in enumerate(reader, start=2):  # Start at 2 (header is row 1)
                    try:
                        # Normalize field names (handle both dash and underscore)
                        host_data = {
                            'hostname': row['hostname'].strip(),
                            'ip': row['ip'].strip(),
                            'os': row['os'].strip().lower(),
                            'connection_type': row.get('connection-type', row.get('connection_type', 'auto')).strip().lower(),
                            'port': int(row.get('port', 0)) if row.get('port') else None,
                            'username': row.get('username', '').strip() or None,
                            'auth_method': row.get('auth-method', row.get('auth_method', 'auto')).strip().lower()
                        }
                        
                        # Set default port based on connection type if not specified
                        if not host_data['port']:
                            if host_data['connection_type'] == 'ssh' or host_data['os'] in ['linux', 'macos', 'unix']:
                                host_data['port'] = self.DEFAULT_PORTS['ssh']
                            elif host_data['connection_type'] == 'winrm' or host_data['os'] == 'windows':
                                host_data['port'] = self.DEFAULT_PORTS['winrm']
                            else:
                                host_data['port'] = self.DEFAULT_PORTS['ssh']  # Default to SSH
                        
                        # Add the host
                        self.add_host(host_data)
                        imported_hosts.append(host_data)
                        logger.info(f"Imported host: {host_data['hostname']} ({host_data['ip']})")
                        
                    except (HostValidationError, ValueError) as e:
                        error_msg = f"Row {row_num}: {e}"
                        errors.append(error_msg)
                        logger.warning(error_msg)
                        continue
        
        except csv.Error as e:
            raise HostCSVImportError(f"CSV parsing error: {e}")
        except Exception as e:
            raise HostCSVImportError(f"Unexpected error during CSV import: {e}")
        
        # Report summary
        logger.info(f"CSV import complete: {len(imported_hosts)} hosts imported, {len(errors)} errors")
        
        if errors:
            logger.warning("Import errors:\n" + "\n".join(errors))
        
        return imported_hosts
    
    # ========================================================================
    # CRUD Operations
    # ========================================================================
    
    def add_host(self, host_data: Dict) -> Dict:
        """
        Add a new host to the inventory.
        
        Args:
            host_data: Dictionary with host information:
                - hostname (required): Host identifier
                - ip (required): IP address
                - os (required): Operating system (linux, windows, macos, unix, other)
                - connection_type: Connection method (ssh, winrm, auto)
                - port: Connection port (default: 22 for SSH, 5985 for WinRM)
                - username: SSH/WinRM username
                - auth_method: Authentication method (password, key, kerberos, ntlm, auto)
                
        Returns:
            Dictionary of added host data
            
        Raises:
            HostValidationError: If host data is invalid
            HostDatabaseError: If database operation fails
        """
        # Validate required fields
        required_fields = ['hostname', 'ip', 'os']
        for field in required_fields:
            if field not in host_data or not host_data[field]:
                raise HostValidationError(f"Missing required field: {field}")
        
        # Normalize and validate data
        hostname = host_data['hostname'].strip()
        ip = host_data['ip'].strip()
        os_type = host_data['os'].strip().lower()
        connection_type = host_data.get('connection_type', 'auto').strip().lower()
        username = host_data.get('username', '').strip() or None
        auth_method = host_data.get('auth_method', 'auto').strip().lower()
        
        # Validate OS
        if os_type not in self.VALID_OS_TYPES:
            raise HostValidationError(
                f"Invalid OS: {os_type}. Valid options: {', '.join(self.VALID_OS_TYPES)}"
            )
        
        # Validate connection type
        if connection_type not in self.VALID_CONNECTION_TYPES:
            raise HostValidationError(
                f"Invalid connection type: {connection_type}. "
                f"Valid options: {', '.join(self.VALID_CONNECTION_TYPES)}"
            )
        
        # Validate auth method
        if auth_method not in self.VALID_AUTH_METHODS:
            raise HostValidationError(
                f"Invalid auth method: {auth_method}. "
                f"Valid options: {', '.join(self.VALID_AUTH_METHODS)}"
            )
        
        # Auto-detect connection type if set to 'auto'
        if connection_type == 'auto':
            if os_type == 'windows':
                connection_type = 'winrm'
            else:
                connection_type = 'ssh'
        
        # Set default port based on connection type
        port = host_data.get('port')
        if not port:
            if connection_type == 'ssh':
                port = self.DEFAULT_PORTS['ssh']
            elif connection_type == 'winrm':
                port = self.DEFAULT_PORTS['winrm']
            else:
                port = self.DEFAULT_PORTS['ssh']
        
        # Validate IP address format (basic check)
        if not self._is_valid_ip(ip):
            raise HostValidationError(f"Invalid IP address format: {ip}")
        
        # Validate port range
        if not (1 <= port <= 65535):
            raise HostValidationError(f"Invalid port number: {port}. Must be 1-65535")
        
        # Insert into database
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            now = datetime.utcnow().isoformat()
            
            cursor.execute("""
                INSERT OR REPLACE INTO hosts 
                (hostname, ip, os, connection_type, port, username, auth_method, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (hostname, ip, os_type, connection_type, port, username, auth_method, now))
            
            conn.commit()
            conn.close()
            
            logger.info(f"Host added: {hostname} ({ip}:{port})")
            
            return {
                'hostname': hostname,
                'ip': ip,
                'os': os_type,
                'connection_type': connection_type,
                'port': port,
                'username': username,
                'auth_method': auth_method
            }
            
        except sqlite3.IntegrityError as e:
            raise HostDatabaseError(f"Host already exists: {hostname}")
        except sqlite3.Error as e:
            raise HostDatabaseError(f"Database error: {e}")
    
    def delete_host(self, hostname: str) -> bool:
        """
        Delete a host from the inventory.
        
        Args:
            hostname: Hostname to delete
            
        Returns:
            True if host was deleted, False if not found
            
        Raises:
            HostDatabaseError: If database operation fails
        """
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute("DELETE FROM hosts WHERE hostname = ?", (hostname,))
            deleted = cursor.rowcount > 0
            
            conn.commit()
            conn.close()
            
            if deleted:
                logger.info(f"Host deleted: {hostname}")
            else:
                logger.warning(f"Host not found for deletion: {hostname}")
            
            return deleted
            
        except sqlite3.Error as e:
            raise HostDatabaseError(f"Failed to delete host: {e}")
    
    def get_hosts(self, filter_reachable: Optional[bool] = None) -> List[Dict]:
        """
        Get all hosts from the inventory.
        
        Args:
            filter_reachable: If True, return only reachable hosts.
                            If False, return only unreachable hosts.
                            If None, return all hosts.
                            
        Returns:
            List of host dictionaries
            
        Raises:
            HostDatabaseError: If database operation fails
        """
        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row  # Return rows as dictionaries
            cursor = conn.cursor()
            
            if filter_reachable is None:
                cursor.execute("SELECT * FROM hosts ORDER BY hostname")
            else:
                reachable_value = 1 if filter_reachable else 0
                cursor.execute(
                    "SELECT * FROM hosts WHERE reachable = ? ORDER BY hostname",
                    (reachable_value,)
                )
            
            rows = cursor.fetchall()
            conn.close()
            
            hosts = [dict(row) for row in rows]
            logger.debug(f"Retrieved {len(hosts)} hosts from database")
            
            return hosts
            
        except sqlite3.Error as e:
            raise HostDatabaseError(f"Failed to retrieve hosts: {e}")
    
    def get_host(self, hostname: str) -> Optional[Dict]:
        """
        Get a specific host by hostname.
        
        Args:
            hostname: Hostname to retrieve
            
        Returns:
            Host dictionary or None if not found
            
        Raises:
            HostDatabaseError: If database operation fails
        """
        try:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            
            cursor.execute("SELECT * FROM hosts WHERE hostname = ?", (hostname,))
            row = cursor.fetchone()
            conn.close()
            
            if row:
                return dict(row)
            return None
            
        except sqlite3.Error as e:
            raise HostDatabaseError(f"Failed to retrieve host: {e}")
    
    # ========================================================================
    # Connectivity Testing
    # ========================================================================
    
    def connectivity_test(self, host: Dict, deep_check: bool = False) -> Tuple[bool, str, str]:
        """
        Test connectivity to a host.
        
        Performs:
        1. TCP connection test to the specified port
        2. Optional deep check using SSH/WinRM authentication
        
        Args:
            host: Host dictionary (from get_host or get_hosts)
            deep_check: If True, perform SSH/WinRM authentication test
            
        Returns:
            Tuple of (reachable: bool, status: str, runner: str)
            - reachable: True if host is reachable
            - status: Human-readable status message
            - runner: Preferred runner type ('ssh', 'winrm', or 'unknown')
            
        Raises:
            HostConnectivityError: If test encounters unexpected error
        """
        hostname = host['hostname']
        ip = host['ip']
        port = host['port']
        connection_type = host['connection_type']
        
        logger.info(f"Testing connectivity to {hostname} ({ip}:{port})")
        
        # Step 1: TCP connection test
        tcp_reachable = self._tcp_connect_test(ip, port)
        
        if not tcp_reachable:
            status = f"TCP connection failed to {ip}:{port}"
            logger.warning(f"{hostname}: {status}")
            self._update_host_reachability(hostname, False, None)
            return False, status, 'unknown'
        
        # Step 2: Deep check (if requested and libraries available)
        if deep_check:
            if connection_type == 'ssh' and PARAMIKO_AVAILABLE:
                ssh_ok, ssh_msg = self._ssh_deep_check(host)
                if ssh_ok:
                    status = f"SSH connection successful to {ip}:{port}"
                    logger.info(f"{hostname}: {status}")
                    self._update_host_reachability(hostname, True, datetime.utcnow().isoformat())
                    return True, status, 'ssh'
                else:
                    status = f"TCP OK but SSH failed: {ssh_msg}"
                    logger.warning(f"{hostname}: {status}")
                    self._update_host_reachability(hostname, False, None)
                    return False, status, 'ssh'
            
            elif connection_type == 'winrm' and WINRM_AVAILABLE:
                winrm_ok, winrm_msg = self._winrm_deep_check(host)
                if winrm_ok:
                    status = f"WinRM connection successful to {ip}:{port}"
                    logger.info(f"{hostname}: {status}")
                    self._update_host_reachability(hostname, True, datetime.utcnow().isoformat())
                    return True, status, 'winrm'
                else:
                    status = f"TCP OK but WinRM failed: {winrm_msg}"
                    logger.warning(f"{hostname}: {status}")
                    self._update_host_reachability(hostname, False, None)
                    return False, status, 'winrm'
            
            else:
                # Deep check requested but library not available
                status = f"TCP connection successful to {ip}:{port} (deep check not available)"
                logger.info(f"{hostname}: {status}")
                self._update_host_reachability(hostname, True, datetime.utcnow().isoformat())
                return True, status, connection_type
        
        else:
            # TCP test passed, no deep check requested
            status = f"TCP connection successful to {ip}:{port}"
            logger.info(f"{hostname}: {status}")
            self._update_host_reachability(hostname, True, datetime.utcnow().isoformat())
            return True, status, connection_type
    
    def test_all_hosts(self, deep_check: bool = False) -> Dict[str, Tuple[bool, str, str]]:
        """
        Test connectivity to all hosts in inventory.
        
        Args:
            deep_check: If True, perform deep SSH/WinRM checks
            
        Returns:
            Dictionary mapping hostname to (reachable, status, runner) tuples
        """
        hosts = self.get_hosts()
        results = {}
        
        logger.info(f"Testing connectivity to {len(hosts)} hosts...")
        
        for host in hosts:
            hostname = host['hostname']
            try:
                results[hostname] = self.connectivity_test(host, deep_check=deep_check)
            except Exception as e:
                logger.error(f"Error testing {hostname}: {e}")
                results[hostname] = (False, f"Test error: {e}", 'unknown')
        
        # Summary
        reachable_count = sum(1 for r in results.values() if r[0])
        logger.info(f"Connectivity test complete: {reachable_count}/{len(hosts)} hosts reachable")
        
        return results
    
    # ========================================================================
    # Private Helper Methods
    # ========================================================================
    
    def _tcp_connect_test(self, ip: str, port: int, timeout: int = 5) -> bool:
        """
        Test TCP connectivity to host:port.
        
        Args:
            ip: IP address
            port: Port number
            timeout: Connection timeout in seconds
            
        Returns:
            True if connection successful, False otherwise
        """
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(timeout)
            result = sock.connect_ex((ip, port))
            sock.close()
            return result == 0
        except socket.error:
            return False
    
    def _ssh_deep_check(self, host: Dict) -> Tuple[bool, str]:
        """
        Perform deep SSH connectivity check using paramiko.
        
        Args:
            host: Host dictionary
            
        Returns:
            Tuple of (success: bool, message: str)
        """
        if not PARAMIKO_AVAILABLE:
            return False, "Paramiko not installed"
        
        try:
            client = paramiko.SSHClient()
            client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            
            # Attempt connection (this will fail without credentials, but tests protocol)
            # In production, you would use actual credentials from host['username'] etc.
            try:
                client.connect(
                    host['ip'],
                    port=host['port'],
                    username=host.get('username', 'test'),
                    timeout=5,
                    allow_agent=False,
                    look_for_keys=False
                )
                client.close()
                return True, "SSH connection successful"
            except paramiko.AuthenticationException:
                # Authentication failed, but SSH protocol works
                return True, "SSH protocol OK (auth would fail without credentials)"
            except paramiko.SSHException as e:
                return False, f"SSH protocol error: {e}"
            
        except Exception as e:
            return False, f"SSH connection error: {e}"
    
    def _winrm_deep_check(self, host: Dict) -> Tuple[bool, str]:
        """
        Perform deep WinRM connectivity check.
        
        Args:
            host: Host dictionary
            
        Returns:
            Tuple of (success: bool, message: str)
        """
        if not WINRM_AVAILABLE:
            return False, "pywinrm not installed"
        
        try:
            # Attempt WinRM connection
            # In production, you would use actual credentials
            url = f"http://{host['ip']}:{host['port']}/wsman"
            session = winrm.Session(
                url,
                auth=(host.get('username', 'test'), 'test_password'),
                transport='ntlm'
            )
            
            # Try a simple command
            try:
                result = session.run_cmd('echo test')
                return True, "WinRM connection successful"
            except Exception as e:
                # Connection attempt tells us WinRM is listening
                if 'unauthorized' in str(e).lower() or 'authentication' in str(e).lower():
                    return True, "WinRM protocol OK (auth would fail without credentials)"
                return False, f"WinRM error: {e}"
            
        except Exception as e:
            return False, f"WinRM connection error: {e}"
    
    def _update_host_reachability(self, hostname: str, reachable: bool, last_seen: Optional[str]):
        """
        Update host reachability status in database.
        
        Args:
            hostname: Hostname to update
            reachable: Whether host is reachable
            last_seen: ISO timestamp of last successful contact (or None)
        """
        try:
            conn = sqlite3.connect(self.db_path)
            cursor = conn.cursor()
            
            cursor.execute("""
                UPDATE hosts 
                SET reachable = ?, last_seen = ?, updated_at = ?
                WHERE hostname = ?
            """, (1 if reachable else 0, last_seen, datetime.utcnow().isoformat(), hostname))
            
            conn.commit()
            conn.close()
            
        except sqlite3.Error as e:
            logger.error(f"Failed to update host reachability: {e}")
    
    def _is_valid_ip(self, ip: str) -> bool:
        """
        Validate IP address format.
        
        Args:
            ip: IP address string
            
        Returns:
            True if valid IPv4 address
        """
        try:
            parts = ip.split('.')
            if len(parts) != 4:
                return False
            for part in parts:
                num = int(part)
                if num < 0 or num > 255:
                    return False
            return True
        except (ValueError, AttributeError):
            return False


# ============================================================================
# Convenience Functions
# ============================================================================

def import_hosts_csv(csv_path: str, db_path: str = "data/hosts.db") -> List[Dict]:
    """
    Convenience function to import hosts from CSV.
    
    Args:
        csv_path: Path to CSV file
        db_path: Database path (default: data/hosts.db)
        
    Returns:
        List of imported host dictionaries
    """
    manager = HostManager(db_path=db_path)
    return manager.import_hosts_csv(csv_path)


def add_host(host_data: Dict, db_path: str = "data/hosts.db") -> Dict:
    """
    Convenience function to add a host.
    
    Args:
        host_data: Host dictionary
        db_path: Database path (default: data/hosts.db)
        
    Returns:
        Added host dictionary
    """
    manager = HostManager(db_path=db_path)
    return manager.add_host(host_data)


def delete_host(hostname: str, db_path: str = "data/hosts.db") -> bool:
    """
    Convenience function to delete a host.
    
    Args:
        hostname: Hostname to delete
        db_path: Database path (default: data/hosts.db)
        
    Returns:
        True if deleted, False if not found
    """
    manager = HostManager(db_path=db_path)
    return manager.delete_host(hostname)


def get_hosts(db_path: str = "data/hosts.db", filter_reachable: Optional[bool] = None) -> List[Dict]:
    """
    Convenience function to get all hosts.
    
    Args:
        db_path: Database path (default: data/hosts.db)
        filter_reachable: Filter by reachability status
        
    Returns:
        List of host dictionaries
    """
    manager = HostManager(db_path=db_path)
    return manager.get_hosts(filter_reachable=filter_reachable)


def connectivity_test(host: Dict, deep_check: bool = False, db_path: str = "data/hosts.db") -> Tuple[bool, str, str]:
    """
    Convenience function to test host connectivity.
    
    Args:
        host: Host dictionary
        deep_check: Perform deep SSH/WinRM check
        db_path: Database path (default: data/hosts.db)
        
    Returns:
        Tuple of (reachable, status, runner)
    """
    manager = HostManager(db_path=db_path)
    return manager.connectivity_test(host, deep_check=deep_check)


def test_all_hosts(deep_check: bool = False, db_path: str = "data/hosts.db") -> Dict[str, Tuple[bool, str, str]]:
    """
    Convenience function to test all hosts.
    
    Args:
        deep_check: Perform deep SSH/WinRM checks
        db_path: Database path (default: data/hosts.db)
        
    Returns:
        Dictionary mapping hostname to (reachable, status, runner) tuples
    """
    manager = HostManager(db_path=db_path)
    return manager.test_all_hosts(deep_check=deep_check)


# ============================================================================
# Example Usage
# ============================================================================

if __name__ == "__main__":
    # Example: Import hosts from CSV
    print("=== Host Inventory Management Demo ===\n")
    
    # Create sample CSV
    sample_csv = "example_hosts.csv"
    with open(sample_csv, 'w') as f:
        f.write("hostname,ip,os,connection-type,port,username,auth-method\n")
        f.write("web01,192.168.1.10,linux,ssh,22,admin,key\n")
        f.write("db01,192.168.1.20,linux,ssh,22,dbadmin,key\n")
        f.write("app01,192.168.1.30,windows,winrm,5985,administrator,ntlm\n")
    
    print(f"1. Importing hosts from {sample_csv}...")
    hosts = import_hosts_csv(sample_csv)
    print(f"   Imported {len(hosts)} hosts\n")
    
    print("2. Listing all hosts...")
    all_hosts = get_hosts()
    for host in all_hosts:
        print(f"   - {host['hostname']} ({host['ip']}) - {host['os']} via {host['connection_type']}")
    print()
    
    print("3. Testing connectivity...")
    results = test_all_hosts(deep_check=False)
    for hostname, (reachable, status, runner) in results.items():
        status_icon = "✓" if reachable else "✗"
        print(f"   {status_icon} {hostname}: {status} [runner: {runner}]")
    print()
    
    print("4. Adding a manual host...")
    new_host = add_host({
        'hostname': 'backup01',
        'ip': '192.168.1.40',
        'os': 'linux',
        'connection_type': 'ssh',
        'port': 22,
        'username': 'backup',
        'auth_method': 'key'
    })
    print(f"   Added: {new_host['hostname']}\n")
    
    print("5. Getting reachable hosts only...")
    reachable_hosts = get_hosts(filter_reachable=True)
    print(f"   Found {len(reachable_hosts)} reachable hosts\n")
    
    print("Demo complete!")
