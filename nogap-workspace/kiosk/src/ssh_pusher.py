"""
SSH Pusher Module

Handles deployment to Linux/macOS endpoints via SSH.
"""

import logging
from pathlib import Path
from typing import Dict, Any, List
import os

try:
    import paramiko
    PARAMIKO_AVAILABLE = True
except ImportError:
    PARAMIKO_AVAILABLE = False
    logging.warning("Paramiko not available - SSH deployment disabled")

logger = logging.getLogger(__name__)


class SSHPusher:
    """Deploy updates via SSH to Linux/macOS endpoints"""
    
    def __init__(
        self,
        endpoint: Dict[str, Any],
        package_dir: Path,
        config: Dict[str, Any]
    ):
        """
        Initialize SSH pusher.
        
        Args:
            endpoint: Endpoint configuration
            package_dir: Local directory with packages
            config: Global configuration
        """
        self.endpoint = endpoint
        self.package_dir = Path(package_dir)
        self.config = config
        self.deployment_config = config.get('deployment', {})
    
    def deploy(self, dry_run: bool = False) -> Dict[str, Any]:
        """
        Deploy packages to endpoint via SSH.
        
        Args:
            dry_run: If True, simulate without deploying
        
        Returns:
            Deployment result dictionary
        """
        if not PARAMIKO_AVAILABLE:
            return {
                'success': False,
                'error': 'Paramiko not installed - SSH deployment unavailable'
            }
        
        hostname = self.endpoint.get('hostname')
        username = self.endpoint.get('username')
        port = self.endpoint.get('port', 22)
        
        logger.info(f"SSH deploying to {username}@{hostname}:{port}")
        
        if dry_run:
            logger.info(f"[DRY-RUN] Would deploy to {hostname}")
            return {
                'success': True,
                'dry_run': True,
                'deployed_files': 0
            }
        
        try:
            # Create SSH client
            client = self._create_ssh_client()
            
            # Connect
            self._connect(client)
            
            # Deploy packages
            deployed_files = self._transfer_packages(client)
            
            # Execute remote commands (e.g., apply updates)
            self._execute_remote_commands(client)
            
            # Cleanup
            client.close()
            
            logger.info(f"✓ Deployed {deployed_files} file(s) to {hostname}")
            return {
                'success': True,
                'deployed_files': deployed_files,
                'endpoint': hostname
            }
            
        except Exception as e:
            logger.error(f"✗ SSH deployment to {hostname} failed: {e}")
            return {
                'success': False,
                'error': str(e),
                'endpoint': hostname
            }
    
    def _create_ssh_client(self) -> 'paramiko.SSHClient':
        """Create and configure SSH client"""
        client = paramiko.SSHClient()
        
        if self.endpoint.get('verify_host_key', True):
            client.load_system_host_keys()
        else:
            client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        
        return client
    
    def _connect(self, client: 'paramiko.SSHClient') -> None:
        """Establish SSH connection"""
        hostname = self.endpoint.get('hostname')
        username = self.endpoint.get('username')
        port = self.endpoint.get('port', 22)
        
        # Get authentication method
        ssh_key_path = self.endpoint.get('ssh_key_path')
        password_env = self.endpoint.get('password_env')
        
        if ssh_key_path:
            # Key-based authentication
            logger.debug(f"Using SSH key: {ssh_key_path}")
            client.connect(
                hostname=hostname,
                port=port,
                username=username,
                key_filename=ssh_key_path,
                timeout=self.deployment_config.get('connectivity_timeout_seconds', 10)
            )
        elif password_env:
            # Password-based authentication
            password = os.environ.get(password_env)
            if not password:
                raise ValueError(f"Password environment variable not set: {password_env}")
            
            client.connect(
                hostname=hostname,
                port=port,
                username=username,
                password=password,
                timeout=self.deployment_config.get('connectivity_timeout_seconds', 10)
            )
        else:
            raise ValueError("No authentication method specified (ssh_key_path or password_env)")
    
    def _transfer_packages(self, client: 'paramiko.SSHClient') -> int:
        """Transfer packages to remote host via SFTP"""
        sftp = client.open_sftp()
        transferred = 0
        
        # Create remote directory
        remote_dir = '/tmp/nogap_updates'
        try:
            sftp.mkdir(remote_dir)
        except IOError:
            pass  # Directory might already exist
        
        # Transfer all packages
        for package_file in self.package_dir.glob('*.tar.gz'):
            remote_path = f"{remote_dir}/{package_file.name}"
            logger.debug(f"Transferring {package_file.name} -> {remote_path}")
            
            sftp.put(str(package_file), remote_path)
            transferred += 1
        
        sftp.close()
        return transferred
    
    def _execute_remote_commands(self, client: 'paramiko.SSHClient') -> None:
        """Execute commands on remote host"""
        # Example: Apply updates using nogap_cli
        commands = [
            'cd /tmp/nogap_updates',
            'nogap_cli apply-updates --source /tmp/nogap_updates',
        ]
        
        for cmd in commands:
            logger.debug(f"Executing: {cmd}")
            stdin, stdout, stderr = client.exec_command(cmd)
            
            exit_status = stdout.channel.recv_exit_status()
            if exit_status != 0:
                error_output = stderr.read().decode()
                logger.warning(f"Command failed: {cmd}\nError: {error_output}")
            else:
                output = stdout.read().decode()
                logger.debug(f"Command output: {output}")
