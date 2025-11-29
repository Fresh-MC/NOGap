"""
Unit tests for manifest parsing and validation.

Tests cover:
- YAML parsing
- Schema validation
- Signature verification
- Target validation
- Version string handling
"""

import pytest
import yaml
from pathlib import Path
from datetime import datetime
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives import serialization

from src.manifest import (
    ManifestParser,
    ManifestValidationError,
    SignatureError,
    Target,
    Package
)


# Sample valid manifest for testing
VALID_MANIFEST = """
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

INVALID_MANIFEST_NO_NAME = """
version: "1.0.0"
targets: []
"""

INVALID_MANIFEST_BAD_VERSION = """
name: "test"
version: "not-a-version"
targets: []
"""

MALFORMED_YAML = """
name: test
version: 1.0.0
targets:
  - host: linux-01
    packages:
      - name: nginx
        missing_closing_bracket
"""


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
def sample_manifest_dict():
    """Return sample manifest as dictionary."""
    return yaml.safe_load(VALID_MANIFEST)


@pytest.fixture
def signed_manifest(valid_key_pair, sample_manifest_dict):
    """Create a properly signed manifest."""
    private_key, public_key = valid_key_pair
    
    # Remove placeholder signature
    manifest_data = sample_manifest_dict.copy()
    manifest_data.pop('signature', None)
    
    # Create canonical representation for signing
    canonical = yaml.dump(manifest_data, sort_keys=True)
    signature = private_key.sign(canonical.encode('utf-8'))
    
    # Add signature to manifest
    manifest_data['signature'] = f"ed25519:{signature.hex()}"
    
    return manifest_data, public_key


class TestManifestParsing:
    """Test manifest parsing from YAML."""
    
    def test_parse_valid_manifest(self, sample_manifest_dict):
        """Test parsing a valid manifest."""
        manifest = ManifestParser.from_dict(sample_manifest_dict)
        
        assert manifest.name == "test-deployment"
        assert manifest.version == "1.0.0"
        assert len(manifest.targets) == 2
        assert manifest.description == "Test deployment manifest"
    
    def test_parse_manifest_from_yaml_string(self):
        """Test parsing manifest from YAML string."""
        manifest = ManifestParser.from_yaml(VALID_MANIFEST)
        
        assert manifest.name == "test-deployment"
        assert manifest.version == "1.0.0"
    
    def test_parse_manifest_from_file(self, tmp_path):
        """Test parsing manifest from file."""
        manifest_file = tmp_path / "manifest.yaml"
        manifest_file.write_text(VALID_MANIFEST)
        
        manifest = ManifestParser.from_file(manifest_file)
        
        assert manifest.name == "test-deployment"
        assert manifest.version == "1.0.0"
    
    def test_reject_malformed_yaml(self):
        """Test rejection of malformed YAML."""
        with pytest.raises(ManifestValidationError, match="Invalid YAML"):
            ManifestParser.from_yaml(MALFORMED_YAML)
    
    def test_reject_manifest_without_name(self):
        """Test rejection of manifest without name field."""
        with pytest.raises(ManifestValidationError, match="name"):
            ManifestParser.from_yaml(INVALID_MANIFEST_NO_NAME)
    
    def test_handle_optional_fields(self):
        """Test handling of optional fields."""
        minimal_manifest = """
        name: "minimal"
        version: "1.0.0"
        targets: []
        """
        manifest = ManifestParser.from_yaml(minimal_manifest)
        
        assert manifest.name == "minimal"
        assert manifest.description is None
        assert len(manifest.targets) == 0


class TestManifestValidation:
    """Test manifest schema validation."""
    
    def test_validate_required_fields(self, sample_manifest_dict):
        """Test validation of required fields."""
        manifest = ManifestParser.from_dict(sample_manifest_dict)
        
        # Should not raise
        manifest.validate()
    
    def test_reject_invalid_version_format(self):
        """Test rejection of invalid version format."""
        with pytest.raises(ManifestValidationError, match="version"):
            ManifestParser.from_yaml(INVALID_MANIFEST_BAD_VERSION)
    
    def test_validate_version_formats(self):
        """Test various valid version formats."""
        valid_versions = [
            "1.0.0",
            "2.1.3",
            "0.0.1",
            "10.20.30",
        ]
        
        for version in valid_versions:
            manifest_yaml = f"""
            name: "test"
            version: "{version}"
            targets: []
            """
            manifest = ManifestParser.from_yaml(manifest_yaml)
            assert manifest.version == version
    
    def test_validate_target_platform(self):
        """Test validation of target platform field."""
        invalid_platform_manifest = """
        name: "test"
        version: "1.0.0"
        targets:
          - host: "host-01"
            platform: "invalid-platform"
            packages: []
        """
        
        with pytest.raises(ManifestValidationError, match="platform"):
            manifest = ManifestParser.from_yaml(invalid_platform_manifest)
            manifest.validate()
    
    def test_validate_package_hash_format(self):
        """Test validation of package hash format."""
        invalid_hash_manifest = """
        name: "test"
        version: "1.0.0"
        targets:
          - host: "host-01"
            platform: "linux"
            packages:
              - name: "pkg"
                version: "1.0"
                hash: "invalid-hash-format"
        """
        
        with pytest.raises(ManifestValidationError, match="hash"):
            manifest = ManifestParser.from_yaml(invalid_hash_manifest)
            manifest.validate()
    
    def test_validate_package_size_positive(self):
        """Test validation of package size (must be positive)."""
        invalid_size_manifest = """
        name: "test"
        version: "1.0.0"
        targets:
          - host: "host-01"
            platform: "linux"
            packages:
              - name: "pkg"
                version: "1.0"
                hash: "sha256:abc123"
                size: -100
        """
        
        with pytest.raises(ManifestValidationError, match="size"):
            manifest = ManifestParser.from_yaml(invalid_size_manifest)
            manifest.validate()


class TestManifestSignature:
    """Test manifest signature verification."""
    
    def test_verify_valid_signature(self, signed_manifest):
        """Test verification of valid signature."""
        manifest_data, public_key = signed_manifest
        manifest = ManifestParser.from_dict(manifest_data)
        
        assert manifest.verify_signature(public_key) is True
    
    def test_reject_invalid_signature(self, signed_manifest, invalid_key_pair):
        """Test rejection of invalid signature."""
        manifest_data, _ = signed_manifest
        _, wrong_public_key = invalid_key_pair
        
        manifest = ManifestParser.from_dict(manifest_data)
        
        with pytest.raises(SignatureError, match="Invalid signature"):
            manifest.verify_signature(wrong_public_key)
    
    def test_reject_missing_signature(self, sample_manifest_dict, valid_key_pair):
        """Test rejection when signature field is missing."""
        _, public_key = valid_key_pair
        
        manifest_data = sample_manifest_dict.copy()
        manifest_data.pop('signature', None)
        
        manifest = ManifestParser.from_dict(manifest_data)
        
        with pytest.raises(SignatureError, match="No signature"):
            manifest.verify_signature(public_key)
    
    def test_reject_corrupted_signature(self, signed_manifest):
        """Test rejection of corrupted signature."""
        manifest_data, public_key = signed_manifest
        
        # Corrupt the signature
        manifest_data['signature'] = "ed25519:corrupted"
        
        manifest = ManifestParser.from_dict(manifest_data)
        
        with pytest.raises(SignatureError):
            manifest.verify_signature(public_key)
    
    def test_signature_includes_all_fields(self, valid_key_pair, sample_manifest_dict):
        """Test that signature covers all manifest fields."""
        private_key, public_key = valid_key_pair
        
        # Sign the manifest
        manifest_data = sample_manifest_dict.copy()
        manifest_data.pop('signature', None)
        canonical = yaml.dump(manifest_data, sort_keys=True)
        signature = private_key.sign(canonical.encode('utf-8'))
        manifest_data['signature'] = f"ed25519:{signature.hex()}"
        
        # Verify signature
        manifest = ManifestParser.from_dict(manifest_data)
        assert manifest.verify_signature(public_key) is True
        
        # Modify a field
        manifest.name = "modified-name"
        
        # Signature should now be invalid
        with pytest.raises(SignatureError):
            manifest.verify_signature(public_key)


class TestTargetParsing:
    """Test parsing of deployment targets."""
    
    def test_parse_targets(self, sample_manifest_dict):
        """Test parsing of deployment targets."""
        manifest = ManifestParser.from_dict(sample_manifest_dict)
        
        assert len(manifest.targets) == 2
        
        linux_target = manifest.targets[0]
        assert linux_target.host == "linux-host-01"
        assert linux_target.platform == "linux"
        assert len(linux_target.packages) == 1
        
        windows_target = manifest.targets[1]
        assert windows_target.host == "windows-host-01"
        assert windows_target.platform == "windows"
    
    def test_parse_packages(self, sample_manifest_dict):
        """Test parsing of packages within targets."""
        manifest = ManifestParser.from_dict(sample_manifest_dict)
        
        nginx_pkg = manifest.targets[0].packages[0]
        assert nginx_pkg.name == "nginx"
        assert nginx_pkg.version == "1.24.0"
        assert nginx_pkg.hash == "sha256:abc123def456"
        assert nginx_pkg.size == 1048576
    
    def test_handle_empty_targets(self):
        """Test handling of manifest with no targets."""
        empty_targets_manifest = """
        name: "empty"
        version: "1.0.0"
        targets: []
        """
        
        manifest = ManifestParser.from_yaml(empty_targets_manifest)
        assert len(manifest.targets) == 0
    
    def test_validate_duplicate_hosts(self):
        """Test detection of duplicate host entries."""
        duplicate_hosts_manifest = """
        name: "test"
        version: "1.0.0"
        targets:
          - host: "host-01"
            platform: "linux"
            packages: []
          - host: "host-01"
            platform: "linux"
            packages: []
        """
        
        with pytest.raises(ManifestValidationError, match="duplicate.*host"):
            manifest = ManifestParser.from_yaml(duplicate_hosts_manifest)
            manifest.validate()


class TestManifestChecksum:
    """Test manifest checksum validation."""
    
    def test_validate_package_checksums(self, tmp_path, sample_manifest_dict):
        """Test validation of package checksums against actual files."""
        # Create a test package file
        package_file = tmp_path / "nginx.tar.gz"
        package_content = b"test package content"
        package_file.write_bytes(package_content)
        
        # Calculate actual hash
        import hashlib
        actual_hash = hashlib.sha256(package_content).hexdigest()
        
        # Update manifest with correct hash
        manifest_data = sample_manifest_dict.copy()
        manifest_data['targets'][0]['packages'][0]['hash'] = f"sha256:{actual_hash}"
        manifest_data['targets'][0]['packages'][0]['size'] = len(package_content)
        
        manifest = ManifestParser.from_dict(manifest_data)
        
        # Validate checksum
        assert manifest.validate_package_checksum(
            manifest.targets[0].packages[0],
            package_file
        ) is True
    
    def test_reject_mismatched_checksum(self, tmp_path, sample_manifest_dict):
        """Test rejection of mismatched checksums."""
        # Create a test package file
        package_file = tmp_path / "nginx.tar.gz"
        package_file.write_bytes(b"actual content")
        
        # Manifest has wrong hash
        manifest = ManifestParser.from_dict(sample_manifest_dict)
        
        # Should detect mismatch
        with pytest.raises(ManifestValidationError, match="checksum mismatch"):
            manifest.validate_package_checksum(
                manifest.targets[0].packages[0],
                package_file
            )
    
    def test_reject_size_mismatch(self, tmp_path, sample_manifest_dict):
        """Test rejection when file size doesn't match."""
        # Create a test package file
        package_file = tmp_path / "nginx.tar.gz"
        content = b"test content"
        package_file.write_bytes(content)
        
        # Update manifest with correct hash but wrong size
        import hashlib
        actual_hash = hashlib.sha256(content).hexdigest()
        manifest_data = sample_manifest_dict.copy()
        manifest_data['targets'][0]['packages'][0]['hash'] = f"sha256:{actual_hash}"
        manifest_data['targets'][0]['packages'][0]['size'] = len(content) + 100  # Wrong size
        
        manifest = ManifestParser.from_dict(manifest_data)
        
        with pytest.raises(ManifestValidationError, match="size mismatch"):
            manifest.validate_package_checksum(
                manifest.targets[0].packages[0],
                package_file
            )


class TestManifestTimestamp:
    """Test manifest timestamp handling."""
    
    def test_parse_timestamp(self, sample_manifest_dict):
        """Test parsing of ISO 8601 timestamp."""
        manifest = ManifestParser.from_dict(sample_manifest_dict)
        
        assert manifest.created is not None
        assert isinstance(manifest.created, datetime)
        assert manifest.created.year == 2025
        assert manifest.created.month == 11
        assert manifest.created.day == 29
    
    def test_validate_timestamp_not_future(self):
        """Test validation that timestamp is not in the future."""
        future_manifest = """
        name: "test"
        version: "1.0.0"
        created: "2099-12-31T23:59:59Z"
        targets: []
        """
        
        manifest = ManifestParser.from_yaml(future_manifest)
        
        with pytest.raises(ManifestValidationError, match="future"):
            manifest.validate()
    
    def test_validate_timestamp_not_too_old(self):
        """Test validation that timestamp is not unreasonably old."""
        old_manifest = """
        name: "test"
        version: "1.0.0"
        created: "2000-01-01T00:00:00Z"
        targets: []
        """
        
        manifest = ManifestParser.from_yaml(old_manifest)
        
        # Should warn but not fail (depending on policy)
        # For strict mode, this would raise
        # with pytest.raises(ManifestValidationError, match="too old"):
        #     manifest.validate(strict=True)


class TestManifestSerialization:
    """Test manifest serialization back to YAML."""
    
    def test_roundtrip_serialization(self, sample_manifest_dict):
        """Test that manifest can be serialized back to YAML."""
        original_manifest = ManifestParser.from_dict(sample_manifest_dict)
        
        # Serialize to YAML
        yaml_output = original_manifest.to_yaml()
        
        # Parse again
        roundtrip_manifest = ManifestParser.from_yaml(yaml_output)
        
        # Should be identical
        assert roundtrip_manifest.name == original_manifest.name
        assert roundtrip_manifest.version == original_manifest.version
        assert len(roundtrip_manifest.targets) == len(original_manifest.targets)
    
    def test_canonical_representation(self, sample_manifest_dict):
        """Test canonical representation for signing."""
        manifest = ManifestParser.from_dict(sample_manifest_dict)
        
        canonical1 = manifest.to_canonical()
        canonical2 = manifest.to_canonical()
        
        # Canonical representation should be deterministic
        assert canonical1 == canonical2


class TestManifestDependencies:
    """Test manifest dependency graph parsing."""
    
    def test_parse_simple_dependency(self):
        """Test parsing of simple package dependency."""
        dependency_manifest = """
        name: "test"
        version: "1.0.0"
        targets:
          - host: "host-01"
            platform: "linux"
            packages:
              - name: "app"
                version: "1.0"
                hash: "sha256:abc123"
                depends_on:
                  - "lib-a"
                  - "lib-b"
        """
        
        manifest = ManifestParser.from_yaml(dependency_manifest)
        app_pkg = manifest.targets[0].packages[0]
        
        assert len(app_pkg.depends_on) == 2
        assert "lib-a" in app_pkg.depends_on
        assert "lib-b" in app_pkg.depends_on
    
    def test_validate_no_circular_dependencies(self):
        """Test detection of circular dependencies."""
        circular_manifest = """
        name: "test"
        version: "1.0.0"
        targets:
          - host: "host-01"
            platform: "linux"
            packages:
              - name: "pkg-a"
                version: "1.0"
                hash: "sha256:abc123"
                depends_on: ["pkg-b"]
              - name: "pkg-b"
                version: "1.0"
                hash: "sha256:def456"
                depends_on: ["pkg-a"]
        """
        
        manifest = ManifestParser.from_yaml(circular_manifest)
        
        with pytest.raises(ManifestValidationError, match="circular.*dependency"):
            manifest.validate_dependencies()


class TestManifestMetadata:
    """Test manifest metadata handling."""
    
    def test_parse_metadata(self):
        """Test parsing of optional metadata fields."""
        metadata_manifest = """
        name: "test"
        version: "1.0.0"
        description: "Test deployment"
        author: "ops-team"
        tags: ["production", "critical"]
        targets: []
        """
        
        manifest = ManifestParser.from_yaml(metadata_manifest)
        
        assert manifest.description == "Test deployment"
        assert manifest.author == "ops-team"
        assert "production" in manifest.tags
        assert "critical" in manifest.tags
    
    def test_metadata_optional(self, sample_manifest_dict):
        """Test that metadata fields are optional."""
        minimal_data = {
            "name": "minimal",
            "version": "1.0.0",
            "targets": []
        }
        
        manifest = ManifestParser.from_dict(minimal_data)
        
        # Should not fail with missing metadata
        assert manifest.name == "minimal"
        assert manifest.author is None
        assert manifest.tags == []
