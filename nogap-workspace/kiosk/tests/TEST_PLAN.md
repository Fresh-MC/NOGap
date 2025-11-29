# NOGap Kiosk Testing Strategy

## Overview

This document outlines the comprehensive testing strategy for the NOGap kiosk system, covering unit, integration, and end-to-end (e2e) testing across all components.

## Testing Philosophy

The NOGap testing strategy follows a three-tier approach:

1. **Unit Tests**: Fast, isolated tests for individual components
2. **Integration Tests**: Tests for component interactions within the kiosk
3. **E2E Tests**: Full workflow validation including hardware interactions

### Test Coverage Goals

- **Unit Tests**: 90%+ code coverage for core modules
- **Integration Tests**: 80%+ coverage for orchestrator workflows
- **E2E Tests**: 100% coverage of critical user journeys

## Test Structure

```
tests/
├── TEST_PLAN.md              # This document
├── conftest.py               # Shared pytest fixtures
├── unit/                     # Fast, isolated tests
│   ├── test_manifest.py      # Manifest parsing and validation
│   ├── test_cas.py           # Content-addressed storage
│   ├── test_evidence.py      # Evidence collection and verification
│   ├── test_transport.py     # USB transport operations
│   ├── test_signing.py       # Cryptographic signing
│   └── test_reporting.py     # Report generation
├── integration/              # Component interaction tests
│   ├── test_orchestrator.py # Orchestrator workflow tests
│   ├── test_host_integration.py # Host connection tests
│   ├── test_usb_workflow.py  # USB import/export tests
│   └── test_rollback.py      # Rollback operation tests
└── e2e/                      # Full workflow tests
    ├── test_full_workflow.py # Complete import->deploy->export
    ├── test_multi_host.py    # Multiple host deployment
    ├── test_failure_recovery.py # Error handling scenarios
    └── fixtures/             # Test data
        ├── sample_usb_a/     # Mock USB-A content
        ├── sample_policies/  # Test policies
        └── expected_outputs/ # Expected results
```

## Unit Testing

### 1. Manifest Testing (`test_manifest.py`)

**Purpose**: Validate manifest parsing, validation, and signature verification.

**Test Cases**:
- ✅ Parse valid manifest YAML
- ✅ Reject malformed manifest
- ✅ Validate required fields (name, version, targets)
- ✅ Verify manifest signature with valid key
- ✅ Reject manifest with invalid signature
- ✅ Validate target checksums match declared values
- ✅ Handle missing optional fields gracefully
- ✅ Parse complex dependency graphs
- ✅ Validate version string formats

**Example**:
```python
def test_manifest_signature_verification(sample_manifest, valid_key):
    """Test manifest signature verification."""
    manifest = ManifestParser.from_yaml(sample_manifest)
    assert manifest.verify_signature(valid_key) is True
    
def test_manifest_rejects_invalid_signature(sample_manifest, invalid_key):
    """Test manifest rejects invalid signature."""
    manifest = ManifestParser.from_yaml(sample_manifest)
    with pytest.raises(SignatureError):
        manifest.verify_signature(invalid_key)
```

### 2. CAS Testing (`test_cas.py`)

**Purpose**: Validate content-addressed storage operations.

**Test Cases**:
- ✅ Store file and generate correct content hash
- ✅ Retrieve file by content hash
- ✅ Detect hash collisions (if any)
- ✅ Handle large files efficiently
- ✅ Verify file integrity after storage
- ✅ Handle concurrent access safely
- ✅ Cleanup orphaned blobs
- ✅ Validate chunk-based storage for large files
- ✅ Test deduplication logic

**Example**:
```python
def test_cas_store_and_retrieve(cas_store, tmp_path):
    """Test storing and retrieving files from CAS."""
    test_file = tmp_path / "test.txt"
    test_file.write_text("Hello, NOGap!")
    
    content_hash = cas_store.store(test_file)
    assert content_hash.startswith("sha256:")
    
    retrieved = cas_store.retrieve(content_hash)
    assert retrieved.read_text() == "Hello, NOGap!"
```

### 3. Evidence Testing (`test_evidence.py`)

**Purpose**: Validate evidence collection and verification.

**Test Cases**:
- ✅ Collect evidence from successful deployment
- ✅ Collect evidence from failed deployment
- ✅ Verify evidence signature
- ✅ Validate evidence timestamp
- ✅ Aggregate evidence from multiple hosts
- ✅ Handle missing evidence gracefully
- ✅ Validate evidence schema compliance
- ✅ Test evidence chain-of-custody
- ✅ Verify evidence immutability

**Example**:
```python
def test_evidence_signature_verification(evidence_collector, valid_key):
    """Test evidence signature verification."""
    evidence = evidence_collector.collect()
    signed_evidence = evidence.sign(valid_key)
    
    assert signed_evidence.verify_signature(valid_key) is True
    assert signed_evidence.timestamp is not None
```

### 4. Transport Testing (`test_transport.py`)

**Purpose**: Validate USB transport operations.

**Test Cases**:
- ✅ Detect USB-A drive
- ✅ Detect USB-B drive
- ✅ Import manifest from USB-A
- ✅ Import packages from USB-A
- ✅ Export reports to USB-B
- ✅ Handle missing USB drive
- ✅ Validate USB drive signature
- ✅ Handle corrupted USB content
- ✅ Test USB drive unmounting

**Example**:
```python
def test_usb_import_manifest(usb_transport, mock_usb_a):
    """Test importing manifest from USB-A."""
    manifest = usb_transport.import_manifest(mock_usb_a)
    
    assert manifest.name == "sample-deployment"
    assert manifest.version == "1.0.0"
    assert len(manifest.targets) > 0
```

### 5. Signing Testing (`test_signing.py`)

**Purpose**: Validate cryptographic signing operations.

**Test Cases**:
- ✅ Sign data with Ed25519 key
- ✅ Verify signature with matching public key
- ✅ Reject signature with mismatched public key
- ✅ Handle corrupted signatures
- ✅ Test signature timestamp validation
- ✅ Validate signature chain-of-trust
- ✅ Test HMAC-based signatures
- ✅ Handle expired signatures

**Example**:
```python
def test_ed25519_signature(signing_service, valid_key_pair):
    """Test Ed25519 signature creation and verification."""
    data = b"Test data for signing"
    signature = signing_service.sign(data, valid_key_pair.private_key)
    
    assert signing_service.verify(data, signature, valid_key_pair.public_key) is True
```

### 6. Reporting Testing (`test_reporting.py`)

**Purpose**: Validate report generation and aggregation.

**Test Cases**:
- ✅ Generate host deployment report
- ✅ Aggregate reports from multiple hosts
- ✅ Generate summary report
- ✅ Handle partial failures in reporting
- ✅ Validate report schema
- ✅ Test report signing
- ✅ Generate JSON and YAML outputs
- ✅ Include evidence in reports

**Example**:
```python
def test_report_generation(report_generator, deployment_results):
    """Test report generation from deployment results."""
    report = report_generator.generate(deployment_results)
    
    assert report.status in ["success", "partial", "failure"]
    assert len(report.hosts) == len(deployment_results)
    assert report.timestamp is not None
```

## Integration Testing

### 1. Orchestrator Testing (`test_orchestrator.py`)

**Purpose**: Validate orchestrator workflow coordination.

**Test Cases**:
- ✅ Import from USB-A and parse manifest
- ✅ Connect to target hosts
- ✅ Push packages to hosts
- ✅ Execute deployment on hosts
- ✅ Collect evidence from hosts
- ✅ Generate aggregate report
- ✅ Handle host connection failures
- ✅ Handle deployment failures
- ✅ Test rollback scenarios

**Mock Strategy**:
- Use `unittest.mock` to simulate host connections
- Use `pytest-docker` to spin up test containers for SSH/WinRM
- Use `tempfile` for temporary USB mount points

**Example**:
```python
@pytest.mark.integration
def test_orchestrator_full_workflow(orchestrator, mock_usb_a, test_containers):
    """Test full orchestrator workflow with test containers."""
    # Import phase
    manifest = orchestrator.import_from_usb(mock_usb_a)
    assert manifest is not None
    
    # Deploy phase
    results = orchestrator.deploy(manifest, test_containers)
    assert all(r.status == "success" for r in results)
    
    # Report phase
    report = orchestrator.generate_report(results)
    assert report.status == "success"
```

### 2. Host Integration Testing (`test_host_integration.py`)

**Purpose**: Validate host connection and command execution.

**Test Cases**:
- ✅ Connect to Linux host via SSH
- ✅ Connect to Windows host via WinRM
- ✅ Execute shell commands on Linux
- ✅ Execute PowerShell commands on Windows
- ✅ Transfer files via SCP
- ✅ Validate TLS enforcement for WinRM
- ✅ Handle authentication failures
- ✅ Test connection timeout handling

**Test Infrastructure**:
- Use Docker containers for Linux hosts (ubuntu:22.04)
- Use Windows containers for WinRM testing (if available)
- Use mock servers for negative tests

**Example**:
```python
@pytest.mark.integration
def test_ssh_connection_to_linux_host(ssh_runner, linux_container):
    """Test SSH connection to Linux container."""
    with ssh_runner.connect(linux_container.host, linux_container.port) as session:
        result = session.execute("echo 'Hello from container'")
        assert result.stdout.strip() == "Hello from container"
```

### 3. USB Workflow Testing (`test_usb_workflow.py`)

**Purpose**: Validate USB import/export workflows.

**Test Cases**:
- ✅ Import manifest and packages from USB-A
- ✅ Validate USB-A structure
- ✅ Export reports to USB-B
- ✅ Validate USB-B structure
- ✅ Handle USB mount/unmount
- ✅ Test USB drive signature validation
- ✅ Handle corrupted USB drives

**Mock Strategy**:
- Use `tempfile.TemporaryDirectory` for USB mount points
- Create sample USB-A structure with manifest and packages
- Validate USB-B structure after export

**Example**:
```python
@pytest.mark.integration
def test_usb_import_export_workflow(usb_transport, tmp_path):
    """Test USB import and export workflow."""
    # Setup mock USB-A
    usb_a = tmp_path / "usb_a"
    usb_a.mkdir()
    (usb_a / "manifest.yaml").write_text(SAMPLE_MANIFEST)
    
    # Import
    manifest = usb_transport.import_manifest(usb_a)
    assert manifest.name == "test-deployment"
    
    # Export
    usb_b = tmp_path / "usb_b"
    usb_b.mkdir()
    usb_transport.export_report(SAMPLE_REPORT, usb_b)
    assert (usb_b / "report.json").exists()
```

### 4. Rollback Testing (`test_rollback.py`)

**Purpose**: Validate rollback operations.

**Test Cases**:
- ✅ Rollback single host deployment
- ✅ Rollback multi-host deployment
- ✅ Validate rollback evidence collection
- ✅ Test partial rollback scenarios
- ✅ Handle rollback failures

**Example**:
```python
@pytest.mark.integration
def test_orchestrator_rollback(orchestrator, deployed_hosts):
    """Test rollback of deployed hosts."""
    rollback_results = orchestrator.rollback(deployed_hosts)
    assert all(r.status == "success" for r in rollback_results)
    
    # Verify original state restored
    for host in deployed_hosts:
        assert host.get_package_state() == host.original_state
```

## End-to-End Testing

### 1. Full Workflow Test (`test_full_workflow.py`)

**Purpose**: Simulate complete operational workflow.

**Scenario**:
1. Operator inserts USB-A with signed manifest and packages
2. Kiosk imports and validates manifest
3. Kiosk connects to 3 target hosts (2 Linux, 1 Windows)
4. Kiosk deploys packages to all hosts
5. Kiosk collects evidence from all hosts
6. Operator inserts USB-B
7. Kiosk exports signed reports to USB-B
8. Dashboard imports and displays reports from USB-B

**Test Cases**:
- ✅ Complete workflow success scenario
- ✅ Handle single host failure during deployment
- ✅ Handle USB-B not available during export
- ✅ Validate all signatures throughout workflow
- ✅ Verify evidence chain-of-custody

**Example**:
```python
@pytest.mark.e2e
@pytest.mark.slow
def test_full_deployment_workflow(kiosk, usb_a, usb_b, test_hosts):
    """Test complete deployment workflow from USB-A to USB-B."""
    # Step 1: Import from USB-A
    manifest = kiosk.import_from_usb(usb_a)
    assert manifest.signature_valid
    
    # Step 2: Deploy to hosts
    deployment_results = kiosk.deploy(manifest, test_hosts)
    assert deployment_results.overall_status == "success"
    assert len(deployment_results.hosts) == 3
    
    # Step 3: Collect evidence
    evidence = kiosk.collect_evidence(deployment_results)
    assert evidence.complete
    
    # Step 4: Export to USB-B
    kiosk.export_to_usb(usb_b, deployment_results, evidence)
    assert (usb_b / "report.json").exists()
    assert (usb_b / "evidence.json").exists()
    
    # Step 5: Validate dashboard import
    dashboard_import = kiosk.validate_dashboard_import(usb_b)
    assert dashboard_import.success
```

### 2. Multi-Host Test (`test_multi_host.py`)

**Purpose**: Validate deployment to multiple hosts with different platforms.

**Test Cases**:
- ✅ Deploy to Linux and Windows hosts simultaneously
- ✅ Handle mixed success/failure scenarios
- ✅ Validate platform-specific package handling
- ✅ Test concurrent host connections

**Example**:
```python
@pytest.mark.e2e
def test_multi_platform_deployment(kiosk, mixed_hosts):
    """Test deployment to mixed Linux and Windows hosts."""
    results = kiosk.deploy(SAMPLE_MANIFEST, mixed_hosts)
    
    linux_results = [r for r in results if r.platform == "linux"]
    windows_results = [r for r in results if r.platform == "windows"]
    
    assert all(r.status == "success" for r in linux_results)
    assert all(r.status == "success" for r in windows_results)
```

### 3. Failure Recovery Test (`test_failure_recovery.py`)

**Purpose**: Validate error handling and recovery.

**Test Cases**:
- ✅ Handle network interruption during deployment
- ✅ Handle host authentication failure
- ✅ Handle corrupted package files
- ✅ Handle signature verification failure
- ✅ Validate automatic rollback on failure
- ✅ Test operator intervention scenarios

**Example**:
```python
@pytest.mark.e2e
def test_network_interruption_recovery(kiosk, test_hosts):
    """Test recovery from network interruption during deployment."""
    # Simulate network interruption
    with simulate_network_failure():
        results = kiosk.deploy(SAMPLE_MANIFEST, test_hosts)
    
    # Should fail gracefully
    assert results.status == "failure"
    assert results.error_type == "network_error"
    
    # Should allow retry
    retry_results = kiosk.retry_deployment(results)
    assert retry_results.status == "success"
```

## Test Data and Fixtures

### Shared Fixtures (`conftest.py`)

```python
import pytest
from pathlib import Path
import tempfile

@pytest.fixture
def tmp_usb_a(tmp_path):
    """Create temporary USB-A structure."""
    usb_a = tmp_path / "usb_a"
    usb_a.mkdir()
    (usb_a / "manifest.yaml").write_text(SAMPLE_MANIFEST)
    (usb_a / "packages").mkdir()
    return usb_a

@pytest.fixture
def tmp_usb_b(tmp_path):
    """Create temporary USB-B structure."""
    usb_b = tmp_path / "usb_b"
    usb_b.mkdir()
    return usb_b

@pytest.fixture
def mock_linux_host():
    """Mock Linux host for testing."""
    return MockHost(platform="linux", hostname="test-linux-01")

@pytest.fixture
def mock_windows_host():
    """Mock Windows host for testing."""
    return MockHost(platform="windows", hostname="test-win-01")

@pytest.fixture
def valid_key_pair(tmp_path):
    """Generate valid Ed25519 key pair for testing."""
    from src.keys import KeyManager
    key_manager = KeyManager(tmp_path)
    return key_manager.generate_key_pair("test-passphrase")
```

### Sample Test Data

**Sample Manifest** (`fixtures/sample_manifest.yaml`):
```yaml
name: "test-deployment"
version: "1.0.0"
created: "2025-11-29T12:00:00Z"
targets:
  - host: "linux-host-01"
    platform: "linux"
    packages:
      - name: "nginx"
        version: "1.24.0"
        hash: "sha256:abc123..."
  - host: "windows-host-01"
    platform: "windows"
    packages:
      - name: "IIS"
        version: "10.0"
        hash: "sha256:def456..."
signature: "ed25519:xyz789..."
```

## CI Integration

### GitHub Actions Workflow

The CI pipeline runs:
- All unit tests on every PR and push to main
- Integration tests on PR (optional, can be skipped with label)
- E2E tests nightly on main branch

**Test Triggers**:
- `pytest tests/unit` - Always
- `pytest tests/integration` - On PR (unless labeled `skip-integration`)
- `pytest tests/e2e` - Nightly cron job

### Test Performance Goals

- Unit tests: < 30 seconds total
- Integration tests: < 5 minutes total
- E2E tests: < 15 minutes total

## Test Environment Setup

### Local Development

```bash
# Install test dependencies
pip install -r requirements-dev.txt

# Run unit tests
pytest tests/unit -v

# Run integration tests (requires Docker)
pytest tests/integration -v

# Run e2e tests (slow)
pytest tests/e2e -v --slow

# Run all tests with coverage
pytest --cov=src --cov-report=html
```

### Docker Test Environment

Use Docker Compose to spin up test infrastructure:

```yaml
# docker-compose.test.yml
version: '3.8'
services:
  linux-test-host:
    image: ubuntu:22.04
    command: /usr/sbin/sshd -D
    ports:
      - "2222:22"
  
  windows-test-host:
    image: mcr.microsoft.com/windows/servercore:ltsc2022
    # WinRM configuration
```

### Continuous Integration

See `.github/workflows/ci.yml` for GitHub Actions configuration.

## Testing Best Practices

1. **Isolation**: Each test should be independent and not rely on test execution order
2. **Determinism**: Tests should produce consistent results across runs
3. **Speed**: Unit tests should be fast; use `@pytest.mark.slow` for long-running tests
4. **Clarity**: Test names should clearly describe what is being tested
5. **Coverage**: Aim for high coverage but prioritize critical paths
6. **Mocking**: Mock external dependencies (network, filesystem) in unit tests
7. **Integration**: Use real dependencies in integration/e2e tests when possible
8. **Documentation**: Document test scenarios and expected outcomes

## Test Maintenance

- Review test coverage monthly
- Update tests when features change
- Archive obsolete tests
- Monitor test execution time
- Refactor slow tests

## References

- [pytest documentation](https://docs.pytest.org/)
- [pytest-docker plugin](https://github.com/avast/pytest-docker)
- [unittest.mock documentation](https://docs.python.org/3/library/unittest.mock.html)
- [GitHub Actions documentation](https://docs.github.com/en/actions)
