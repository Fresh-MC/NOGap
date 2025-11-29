"""
Shared pytest fixtures and configuration for NOGap kiosk tests.

This module provides common fixtures used across unit, integration, and e2e tests.
"""

import pytest
import tempfile
import yaml
from pathlib import Path
from datetime import datetime
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives import serialization


# ============================================================================
# Key Management Fixtures
# ============================================================================

@pytest.fixture
def valid_key_pair():
    """Generate a valid Ed25519 key pair for testing."""
    private_key = ed25519.Ed25519PrivateKey.generate()
    public_key = private_key.public_key()
    return private_key, public_key


@pytest.fixture
def invalid_key_pair():
    """Generate a different Ed25519 key pair (for negative tests)."""
    private_key = ed25519.Ed25519PrivateKey.generate()
    public_key = private_key.public_key()
    return private_key, public_key


@pytest.fixture
def key_pair_pem(valid_key_pair, tmp_path):
    """Export key pair to PEM files."""
    private_key, public_key = valid_key_pair
    
    private_pem = tmp_path / "private_key.pem"
    public_pem = tmp_path / "public_key.pem"
    
    # Export private key
    private_bytes = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption()
    )
    private_pem.write_bytes(private_bytes)
    
    # Export public key
    public_bytes = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo
    )
    public_pem.write_bytes(public_bytes)
    
    return private_pem, public_pem


# ============================================================================
# USB Drive Fixtures
# ============================================================================

@pytest.fixture
def tmp_usb_a(tmp_path):
    """Create temporary USB-A structure with manifest and packages."""
    usb_a = tmp_path / "usb_a"
    usb_a.mkdir()
    
    # Create manifest
    manifest = {
        "name": "test-deployment",
        "version": "1.0.0",
        "created": datetime.utcnow().isoformat(),
        "targets": [
            {
                "host": "linux-host-01",
                "platform": "linux",
                "packages": [
                    {
                        "name": "nginx",
                        "version": "1.24.0",
                        "hash": "sha256:abc123def456",
                        "size": 1024
                    }
                ]
            }
        ],
        "signature": "ed25519:placeholder"
    }
    
    (usb_a / "manifest.yaml").write_text(yaml.dump(manifest))
    
    # Create packages directory
    packages_dir = usb_a / "packages"
    packages_dir.mkdir()
    
    # Create sample package
    (packages_dir / "nginx-1.24.0.tar.gz").write_bytes(b"fake package data")
    
    return usb_a


@pytest.fixture
def tmp_usb_b(tmp_path):
    """Create temporary USB-B structure for reports export."""
    usb_b = tmp_path / "usb_b"
    usb_b.mkdir()
    return usb_b


@pytest.fixture
def signed_usb_a(tmp_usb_a, valid_key_pair):
    """Create USB-A with properly signed manifest."""
    private_key, public_key = valid_key_pair
    
    manifest_file = tmp_usb_a / "manifest.yaml"
    manifest_data = yaml.safe_load(manifest_file.read_text())
    
    # Remove placeholder signature
    manifest_data.pop('signature', None)
    
    # Create canonical representation
    canonical = yaml.dump(manifest_data, sort_keys=True)
    signature = private_key.sign(canonical.encode('utf-8'))
    
    # Add signature
    manifest_data['signature'] = f"ed25519:{signature.hex()}"
    
    # Write back
    manifest_file.write_text(yaml.dump(manifest_data))
    
    return tmp_usb_a, public_key


# ============================================================================
# Host Fixtures
# ============================================================================

@pytest.fixture
def mock_linux_host():
    """Mock Linux host for testing."""
    from unittest.mock import Mock
    
    host = Mock()
    host.hostname = "linux-host-01"
    host.platform = "linux"
    host.ip = "192.168.1.10"
    host.port = 22
    host.username = "deploy"
    
    return host


@pytest.fixture
def mock_windows_host():
    """Mock Windows host for testing."""
    from unittest.mock import Mock
    
    host = Mock()
    host.hostname = "windows-host-01"
    host.platform = "windows"
    host.ip = "192.168.1.20"
    host.port = 5986
    host.username = "Administrator"
    
    return host


@pytest.fixture
def mixed_hosts(mock_linux_host, mock_windows_host):
    """List of mixed Linux and Windows hosts."""
    linux_host_2 = mock_linux_host.__class__()
    linux_host_2.hostname = "linux-host-02"
    linux_host_2.platform = "linux"
    linux_host_2.ip = "192.168.1.11"
    
    return [mock_linux_host, linux_host_2, mock_windows_host]


# ============================================================================
# Manifest Fixtures
# ============================================================================

SAMPLE_MANIFEST = """
name: "test-deployment"
version: "1.0.0"
created: "2025-11-29T12:00:00Z"
description: "Test deployment manifest"
targets:
  - host: "linux-host-01"
    platform: "linux"
    packages:
      - name: "nginx"
        version: "1.24.0"
        hash: "sha256:abc123def456"
        size: 1048576
  - host: "windows-host-01"
    platform: "windows"
    packages:
      - name: "IIS"
        version: "10.0"
        hash: "sha256:def456abc123"
        size: 2097152
signature: "ed25519:placeholder"
"""


@pytest.fixture
def sample_manifest_dict():
    """Return sample manifest as dictionary."""
    return yaml.safe_load(SAMPLE_MANIFEST)


@pytest.fixture
def sample_manifest_file(tmp_path):
    """Create sample manifest file."""
    manifest_file = tmp_path / "manifest.yaml"
    manifest_file.write_text(SAMPLE_MANIFEST)
    return manifest_file


# ============================================================================
# Deployment Result Fixtures
# ============================================================================

@pytest.fixture
def sample_deployment_result():
    """Sample successful deployment result."""
    return {
        "host": "linux-host-01",
        "platform": "linux",
        "status": "success",
        "packages": [
            {
                "name": "nginx",
                "version": "1.24.0",
                "hash": "sha256:abc123",
                "status": "installed"
            }
        ],
        "timestamp": datetime.utcnow().isoformat(),
        "stdout": "Package installed successfully",
        "stderr": "",
        "exit_code": 0
    }


@pytest.fixture
def sample_failed_deployment():
    """Sample failed deployment result."""
    return {
        "host": "windows-host-01",
        "platform": "windows",
        "status": "failure",
        "packages": [
            {
                "name": "IIS",
                "version": "10.0",
                "hash": "sha256:def456",
                "status": "failed"
            }
        ],
        "timestamp": datetime.utcnow().isoformat(),
        "stdout": "",
        "stderr": "Installation failed: Permission denied",
        "exit_code": 1
    }


# ============================================================================
# Test Data Fixtures
# ============================================================================

@pytest.fixture
def sample_package_file(tmp_path):
    """Create a sample package file."""
    package_file = tmp_path / "nginx-1.24.0.tar.gz"
    package_file.write_bytes(b"sample package content")
    return package_file


@pytest.fixture
def large_package_file(tmp_path):
    """Create a large package file (10 MB)."""
    large_file = tmp_path / "large-package.tar.gz"
    with open(large_file, 'wb') as f:
        f.write(b'x' * (10 * 1024 * 1024))
    return large_file


# ============================================================================
# CAS Fixtures
# ============================================================================

@pytest.fixture
def cas_store(tmp_path):
    """Create a CAS store in a temporary directory."""
    from src.cas import ContentAddressedStorage
    
    store_path = tmp_path / "cas"
    store_path.mkdir()
    return ContentAddressedStorage(store_path)


# ============================================================================
# Evidence Fixtures
# ============================================================================

@pytest.fixture
def evidence_collector():
    """Create evidence collector instance."""
    from src.evidence import EvidenceCollector
    return EvidenceCollector()


# ============================================================================
# Orchestrator Fixtures
# ============================================================================

@pytest.fixture
def orchestrator(tmp_path):
    """Create orchestrator instance."""
    from src.orchestrator import Orchestrator
    
    config = {
        "workspace": str(tmp_path / "workspace"),
        "cas_path": str(tmp_path / "cas"),
        "evidence_path": str(tmp_path / "evidence")
    }
    
    return Orchestrator(config)


# ============================================================================
# Mock Helper Classes
# ============================================================================

class MockHost:
    """Mock host for testing."""
    
    def __init__(self, hostname, platform, ip="192.168.1.1", port=22):
        self.hostname = hostname
        self.platform = platform
        self.ip = ip
        self.port = port
        self.username = "deploy" if platform == "linux" else "Administrator"
        self.connected = False
    
    def connect(self):
        """Simulate connection."""
        self.connected = True
    
    def disconnect(self):
        """Simulate disconnection."""
        self.connected = False
    
    def execute(self, command):
        """Simulate command execution."""
        return {
            "stdout": f"Executed: {command}",
            "stderr": "",
            "exit_code": 0
        }


class MockUSBDrive:
    """Mock USB drive for testing."""
    
    def __init__(self, mount_point, drive_type="usb-a"):
        self.mount_point = Path(mount_point)
        self.drive_type = drive_type
        self.mounted = False
    
    def mount(self):
        """Simulate mounting."""
        self.mounted = True
    
    def unmount(self):
        """Simulate unmounting."""
        self.mounted = False
    
    def get_manifest_path(self):
        """Get manifest path."""
        return self.mount_point / "manifest.yaml"


# ============================================================================
# Pytest Configuration
# ============================================================================

def pytest_configure(config):
    """Configure pytest with custom markers."""
    config.addinivalue_line(
        "markers", "integration: mark test as integration test"
    )
    config.addinivalue_line(
        "markers", "e2e: mark test as end-to-end test"
    )
    config.addinivalue_line(
        "markers", "slow: mark test as slow running"
    )
    config.addinivalue_line(
        "markers", "requires_docker: mark test as requiring Docker"
    )


def pytest_addoption(parser):
    """Add custom command-line options."""
    parser.addoption(
        "--run-slow",
        action="store_true",
        default=False,
        help="Run slow tests"
    )
    parser.addoption(
        "--run-integration",
        action="store_true",
        default=False,
        help="Run integration tests"
    )
    parser.addoption(
        "--run-e2e",
        action="store_true",
        default=False,
        help="Run end-to-end tests"
    )


def pytest_collection_modifyitems(config, items):
    """Modify test collection based on command-line options."""
    skip_slow = pytest.mark.skip(reason="Use --run-slow to run")
    skip_integration = pytest.mark.skip(reason="Use --run-integration to run")
    skip_e2e = pytest.mark.skip(reason="Use --run-e2e to run")
    
    for item in items:
        if "slow" in item.keywords and not config.getoption("--run-slow"):
            item.add_marker(skip_slow)
        if "integration" in item.keywords and not config.getoption("--run-integration"):
            item.add_marker(skip_integration)
        if "e2e" in item.keywords and not config.getoption("--run-e2e"):
            item.add_marker(skip_e2e)


# ============================================================================
# Test Utilities
# ============================================================================

def create_signed_manifest(manifest_data, private_key):
    """Helper to create signed manifest."""
    # Remove existing signature
    manifest_copy = manifest_data.copy()
    manifest_copy.pop('signature', None)
    
    # Create canonical representation
    canonical = yaml.dump(manifest_copy, sort_keys=True)
    signature = private_key.sign(canonical.encode('utf-8'))
    
    # Add signature
    manifest_copy['signature'] = f"ed25519:{signature.hex()}"
    
    return manifest_copy


def verify_file_permissions(file_path, expected_mode):
    """Helper to verify file permissions."""
    import stat
    actual_mode = stat.S_IMODE(file_path.stat().st_mode)
    return actual_mode == expected_mode


def calculate_file_hash(file_path, algorithm='sha256'):
    """Helper to calculate file hash."""
    import hashlib
    
    hash_func = hashlib.new(algorithm)
    with open(file_path, 'rb') as f:
        for chunk in iter(lambda: f.read(4096), b''):
            hash_func.update(chunk)
    
    return f"{algorithm}:{hash_func.hexdigest()}"


# Export utility functions
__all__ = [
    'MockHost',
    'MockUSBDrive',
    'create_signed_manifest',
    'verify_file_permissions',
    'calculate_file_hash'
]
