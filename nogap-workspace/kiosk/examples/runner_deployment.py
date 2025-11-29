"""
Example: Using Runners for Policy Deployment

This example demonstrates how to use SSH and WinRM runners
for deploying policies to remote hosts.

Author: NOGap Team
Stage: 5 - Runner Interfaces & Abstract Worker Contract
"""

import sys
import os
from pathlib import Path

# Add src to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from src.runners import SSHRunner, WinRMRunner
from src.runners import (
    RunnerConnectionError, RunnerAuthenticationError,
    RunnerTimeoutError, RunnerExecutionError, RunnerFileTransferError
)


def deploy_to_linux_host(host_config, policy_archive):
    """
    Deploy policy archive to Linux host via SSH.
    
    Args:
        host_config: Host dictionary from inventory
        policy_archive: Path to policy tar.gz file
    
    Returns:
        bool: True if deployment successful
    """
    print(f"\n{'='*70}")
    print(f"Deploying to Linux host: {host_config['hostname']}")
    print(f"{'='*70}")
    
    try:
        # Create SSH runner
        runner = SSHRunner(
            host_config,
            ssh_key_path='~/.ssh/id_rsa',
            timeout=300,
            verbose=True
        )
        
        # Connect
        print("Connecting...")
        runner.connect()
        print("✓ Connected")
        
        # Prepare staging directory
        print("\nPreparing staging directory...")
        stage_result = runner.prepare_staging()
        staging_path = stage_result.metadata['staging_path']
        print(f"✓ Staging: {staging_path}")
        
        # Copy policy archive
        print(f"\nCopying policy archive: {policy_archive}")
        copy_result = runner.copy_files([policy_archive], staging_path)
        print(f"✓ Copied {copy_result.metadata['files_copied']} files "
              f"({copy_result.metadata['bytes_transferred']} bytes)")
        
        # Extract archive
        print("\nExtracting policy archive...")
        archive_name = os.path.basename(policy_archive)
        extract_cmd = f"tar -xzf {staging_path}/{archive_name} -C {staging_path}"
        extract_result = runner.execute(extract_cmd)
        
        if not extract_result.success:
            print(f"✗ Extraction failed: {extract_result.stderr}")
            return False
        print("✓ Extracted")
        
        # Run deployment script
        print("\nRunning deployment script...")
        deploy_cmd = f"bash {staging_path}/deploy.sh"
        deploy_result = runner.execute(deploy_cmd, timeout=600)
        
        if not deploy_result.success:
            print(f"✗ Deployment failed: {deploy_result.stderr}")
            return False
        
        print("✓ Deployment successful")
        print(f"\nDeployment output:\n{deploy_result.stdout}")
        
        # Fetch deployment logs
        print("\nFetching deployment logs...")
        fetch_result = runner.fetch_files(
            [f"{staging_path}/deploy.log"],
            "./logs"
        )
        print(f"✓ Fetched logs to ./logs")
        
        # Cleanup
        print("\nCleaning up...")
        cleanup_result = runner.cleanup()
        print("✓ Cleanup complete")
        
        # Disconnect
        runner.disconnect()
        print("✓ Disconnected")
        
        return True
        
    except RunnerConnectionError as e:
        print(f"\n✗ Connection failed: {e.message}")
        print(f"  Host: {e.hostname}")
        print(f"  Details: {e.details}")
        return False
    
    except RunnerAuthenticationError as e:
        print(f"\n✗ Authentication failed: {e.message}")
        print(f"  Host: {e.hostname}")
        print(f"  Check SSH key or credentials")
        return False
    
    except RunnerTimeoutError as e:
        print(f"\n✗ Operation timed out: {e.message}")
        print(f"  Host: {e.hostname}")
        return False
    
    except (RunnerExecutionError, RunnerFileTransferError) as e:
        print(f"\n✗ Operation failed: {e.message}")
        print(f"  Host: {e.hostname}")
        print(f"  Details: {e.details}")
        return False
    
    except Exception as e:
        print(f"\n✗ Unexpected error: {str(e)}")
        return False


def deploy_to_windows_host(host_config, policy_archive):
    """
    Deploy policy archive to Windows host via WinRM.
    
    Args:
        host_config: Host dictionary from inventory
        policy_archive: Path to policy zip file
    
    Returns:
        bool: True if deployment successful
    """
    print(f"\n{'='*70}")
    print(f"Deploying to Windows host: {host_config['hostname']}")
    print(f"{'='*70}")
    
    try:
        # Create WinRM runner
        runner = WinRMRunner(
            host_config,
            password=os.environ.get('WINRM_PASSWORD'),
            auth_method='ntlm',
            use_ssl=True,
            timeout=300,
            verbose=True
        )
        
        # Connect
        print("Connecting...")
        runner.connect()
        print("✓ Connected")
        
        # Prepare staging directory
        print("\nPreparing staging directory...")
        stage_result = runner.prepare_staging()
        staging_path = stage_result.metadata['staging_path']
        print(f"✓ Staging: {staging_path}")
        
        # Copy policy archive
        print(f"\nCopying policy archive: {policy_archive}")
        copy_result = runner.copy_files([policy_archive], staging_path)
        print(f"✓ Copied {copy_result.metadata['files_copied']} files "
              f"({copy_result.metadata['bytes_transferred']} bytes)")
        
        # Extract archive
        print("\nExtracting policy archive...")
        archive_name = os.path.basename(policy_archive)
        extract_cmd = f"Expand-Archive -Path {staging_path}\\{archive_name} " \
                     f"-DestinationPath {staging_path} -Force"
        extract_result = runner.execute(extract_cmd)
        
        if not extract_result.success:
            print(f"✗ Extraction failed: {extract_result.stderr}")
            return False
        print("✓ Extracted")
        
        # Run deployment script
        print("\nRunning deployment script...")
        deploy_cmd = f"PowerShell -ExecutionPolicy Bypass -File {staging_path}\\deploy.ps1"
        deploy_result = runner.execute(deploy_cmd, timeout=600)
        
        if not deploy_result.success:
            print(f"✗ Deployment failed: {deploy_result.stderr}")
            return False
        
        print("✓ Deployment successful")
        print(f"\nDeployment output:\n{deploy_result.stdout}")
        
        # Fetch deployment logs
        print("\nFetching deployment logs...")
        fetch_result = runner.fetch_files(
            [f"{staging_path}\\deploy.log"],
            "./logs"
        )
        print(f"✓ Fetched logs to ./logs")
        
        # Cleanup
        print("\nCleaning up...")
        cleanup_result = runner.cleanup()
        print("✓ Cleanup complete")
        
        # Disconnect
        runner.disconnect()
        print("✓ Disconnected")
        
        return True
        
    except RunnerConnectionError as e:
        print(f"\n✗ Connection failed: {e.message}")
        print(f"  Host: {e.hostname}")
        print(f"  Details: {e.details}")
        return False
    
    except RunnerAuthenticationError as e:
        print(f"\n✗ Authentication failed: {e.message}")
        print(f"  Host: {e.hostname}")
        print(f"  Check credentials")
        return False
    
    except RunnerTimeoutError as e:
        print(f"\n✗ Operation timed out: {e.message}")
        print(f"  Host: {e.hostname}")
        return False
    
    except (RunnerExecutionError, RunnerFileTransferError) as e:
        print(f"\n✗ Operation failed: {e.message}")
        print(f"  Host: {e.hostname}")
        print(f"  Details: {e.details}")
        return False
    
    except Exception as e:
        print(f"\n✗ Unexpected error: {str(e)}")
        return False


def main():
    """Main deployment orchestration"""
    print("NOGap Kiosk - Policy Deployment Example")
    print("=" * 70)
    
    # Example host configurations
    linux_host = {
        'hostname': 'web01',
        'ip': '192.168.1.10',
        'os': 'linux',
        'connection_type': 'ssh',
        'port': 22,
        'username': 'admin',
        'auth_method': 'key'
    }
    
    windows_host = {
        'hostname': 'win-server01',
        'ip': '192.168.1.20',
        'os': 'windows',
        'connection_type': 'winrm',
        'port': 5986,
        'username': 'Administrator',
        'auth_method': 'ntlm'
    }
    
    # Deploy to Linux host
    linux_success = deploy_to_linux_host(
        linux_host,
        'policies/linux-policy.tar.gz'
    )
    
    # Deploy to Windows host
    windows_success = deploy_to_windows_host(
        windows_host,
        'policies/windows-policy.zip'
    )
    
    # Summary
    print(f"\n{'='*70}")
    print("Deployment Summary")
    print(f"{'='*70}")
    print(f"Linux (web01): {'✓ SUCCESS' if linux_success else '✗ FAILED'}")
    print(f"Windows (win-server01): {'✓ SUCCESS' if windows_success else '✗ FAILED'}")
    
    return 0 if (linux_success and windows_success) else 1


if __name__ == '__main__':
    sys.exit(main())
