"""
WinRM Pusher Module

Handles deployment to Windows endpoints via WinRM.
"""

import logging
from pathlib import Path
from typing import Dict, Any, List
import os
import base64

try:
    import winrm
    WINRM_AVAILABLE = True
except ImportError:
    WINRM_AVAILABLE = False
    logging.warning("pywinrm not available - WinRM deployment disabled")

logger = logging.getLogger(__name__)


class WinRMPusher:
    """Deploy updates via WinRM to Windows endpoints"""
    
    def __init__(
        self,
        endpoint: Dict[str, Any],
        package_dir: Path,
        config: Dict[str, Any]
    ):
        """
        Initialize WinRM pusher.
        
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
        Deploy packages to endpoint via WinRM.
        
        Args:
            dry_run: If True, simulate without deploying
        
        Returns:
            Deployment result dictionary
        """
        if not WINRM_AVAILABLE:
            return {
                'success': False,
                'error': 'pywinrm not installed - WinRM deployment unavailable'
            }
        
        hostname = self.endpoint.get('hostname')
        username = self.endpoint.get('username')
        port = self.endpoint.get('port', 5985)
        
        logger.info(f"WinRM deploying to {username}@{hostname}:{port}")
        
        if dry_run:
            logger.info(f"[DRY-RUN] Would deploy to {hostname}")
            return {
                'success': True,
                'dry_run': True,
                'deployed_files': 0
            }
        
        try:
            # Create WinRM session
            session = self._create_winrm_session()
            
            # Test connection
            self._test_connection(session)
            
            # Create remote directory
            self._create_remote_directory(session)
            
            # Transfer packages
            deployed_files = self._transfer_packages(session)
            
            # Execute remote commands
            self._execute_remote_commands(session)
            
            logger.info(f"✓ Deployed {deployed_files} file(s) to {hostname}")
            return {
                'success': True,
                'deployed_files': deployed_files,
                'endpoint': hostname
            }
            
        except Exception as e:
            logger.error(f"✗ WinRM deployment to {hostname} failed: {e}")
            return {
                'success': False,
                'error': str(e),
                'endpoint': hostname
            }
    
    def _create_winrm_session(self) -> 'winrm.Session':
        """Create WinRM session"""
        hostname = self.endpoint.get('hostname')
        username = self.endpoint.get('username')
        port = self.endpoint.get('port', 5985)
        verify_ssl = self.endpoint.get('verify_ssl', False)
        
        # Get password from environment
        password_env = self.endpoint.get('password_env')
        if not password_env:
            raise ValueError("WinRM requires password_env to be set")
        
        password = os.environ.get(password_env)
        if not password:
            raise ValueError(f"Password environment variable not set: {password_env}")
        
        # Build endpoint URL
        protocol = 'https' if port == 5986 else 'http'
        endpoint = f"{protocol}://{hostname}:{port}/wsman"
        
        logger.debug(f"Connecting to WinRM endpoint: {endpoint}")
        
        session = winrm.Session(
            endpoint,
            auth=(username, password),
            server_cert_validation='ignore' if not verify_ssl else 'validate'
        )
        
        return session
    
    def _test_connection(self, session: 'winrm.Session') -> None:
        """Test WinRM connection"""
        result = session.run_cmd('echo', ['test'])
        if result.status_code != 0:
            raise ConnectionError(f"WinRM connection test failed: {result.std_err.decode()}")
        logger.debug("WinRM connection test successful")
    
    def _create_remote_directory(self, session: 'winrm.Session') -> None:
        """Create directory on remote Windows host"""
        remote_dir = r'C:\Temp\nogap_updates'
        
        # Create directory using PowerShell
        ps_script = f"""
        if (-not (Test-Path '{remote_dir}')) {{
            New-Item -Path '{remote_dir}' -ItemType Directory -Force | Out-Null
        }}
        """
        
        result = session.run_ps(ps_script)
        if result.status_code != 0:
            logger.warning(f"Failed to create remote directory: {result.std_err.decode()}")
    
    def _transfer_packages(self, session: 'winrm.Session') -> int:
        """Transfer packages to remote Windows host"""
        transferred = 0
        remote_dir = r'C:\Temp\nogap_updates'
        
        for package_file in self.package_dir.glob('*.tar.gz'):
            logger.debug(f"Transferring {package_file.name}")
            
            # Read file and encode to base64
            with open(package_file, 'rb') as f:
                file_data = f.read()
            
            encoded_data = base64.b64encode(file_data).decode('utf-8')
            
            # Transfer using PowerShell
            remote_path = f"{remote_dir}\\{package_file.name}"
            ps_script = f"""
            $bytes = [System.Convert]::FromBase64String('{encoded_data}')
            [System.IO.File]::WriteAllBytes('{remote_path}', $bytes)
            """
            
            result = session.run_ps(ps_script)
            if result.status_code == 0:
                transferred += 1
            else:
                logger.error(f"Failed to transfer {package_file.name}: {result.std_err.decode()}")
        
        return transferred
    
    def _execute_remote_commands(self, session: 'winrm.Session') -> None:
        """Execute commands on remote Windows host"""
        # Example: Apply updates using nogap_cli
        ps_script = """
        cd C:\\Temp\\nogap_updates
        nogap_cli.exe apply-updates --source C:\\Temp\\nogap_updates
        """
        
        logger.debug("Executing remote commands")
        result = session.run_ps(ps_script)
        
        if result.status_code != 0:
            error_output = result.std_err.decode()
            logger.warning(f"Remote command failed: {error_output}")
        else:
            output = result.std_out.decode()
            logger.debug(f"Command output: {output}")
