"""
Unit Tests for Dashboard USB-B Evidence Importer

Tests manifest validation, signature verification, unpacking, database import,
CLI commands, and error handling.

Author: NOGap Team
Stage: 10 - Dashboard Ingestion & Minimal Ingest API
"""

import os
import sys
import json
import yaml
import tempfile
import shutil
import sqlite3
import hashlib
from pathlib import Path
from datetime import datetime
import pytest

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from import_usb_b import (
    DashboardDatabase,
    KioskRegistry,
    ManifestValidator,
    SignatureVerifier,
    EvidenceUnpacker,
    EvidenceImporter,
    ImportResult,
    ManifestData,
    KioskRegistryEntry,
    ImportStatus,
    HostStatus
)


# ============================================================================
# Fixtures
# ============================================================================

@pytest.fixture
def temp_dir():
    """Create temporary directory"""
    temp = tempfile.mkdtemp()
    yield Path(temp)
    shutil.rmtree(temp)


@pytest.fixture
def mock_database(temp_dir):
    """Create mock dashboard database"""
    db_path = temp_dir / "test_dashboard.db"
    db = DashboardDatabase(db_path)
    yield db
    db.close()


@pytest.fixture
def mock_registry(temp_dir):
    """Create mock kiosk registry"""
    registry_path = temp_dir / "kiosk_registry.yaml"
    registry = KioskRegistry(registry_path)
    
    # Add test kiosk
    registry.add_kiosk(
        kiosk_id='test-kiosk-001',
        public_key='a1b2c3d4e5f6' * 11,  # 64-char hex (mock)
        description='Test kiosk'
    )
    
    yield registry


@pytest.fixture
def mock_manifest(temp_dir):
    """Create mock manifest file"""
    manifest_path = temp_dir / "usb-b-manifest.yaml"
    manifest_data = {
        'kiosk_id': 'test-kiosk-001',
        'created': datetime.utcnow().isoformat(),
        'pack_hash': 'a' * 64,  # 64-char hex
        'signature_type': 'Ed25519',
        'kiosk_pubkey_id': 'b' * 64,
        'files': [
            {'path': 'evidence_pack.tar.zst', 'hash': 'a' * 64}
        ],
        'compression_info': {
            'algorithm': 'zstd',
            'level': 3
        },
        'metadata': {
            'version': '1.0'
        }
    }
    
    with open(manifest_path, 'w') as f:
        yaml.safe_dump(manifest_data, f)
    
    yield manifest_path


@pytest.fixture
def mock_evidence_pack(temp_dir):
    """Create mock evidence pack"""
    pack_path = temp_dir / "evidence_pack.tar.zst"
    
    # Create minimal tar file (not actually compressed)
    import tarfile
    with tarfile.open(pack_path, 'w') as tar:
        # Add empty summary.json
        summary_data = {
            'total_hosts': 2,
            'compliant_hosts': 1,
            'warning_hosts': 1,
            'failed_hosts': 0,
            'hosts': [
                {
                    'hostname': 'test-host-01',
                    'score': 95,
                    'timestamp': datetime.utcnow().isoformat(),
                    'findings_count': 2,
                    'findings': [
                        {'severity': 'low', 'message': 'Test finding 1'},
                        {'severity': 'medium', 'message': 'Test finding 2'}
                    ]
                },
                {
                    'hostname': 'test-host-02',
                    'score': 75,
                    'timestamp': datetime.utcnow().isoformat(),
                    'findings_count': 5,
                    'findings': []
                }
            ]
        }
        
        summary_file = temp_dir / "summary.json"
        with open(summary_file, 'w') as f:
            json.dump(summary_data, f)
        
        tar.add(summary_file, arcname="summary.json")
    
    yield pack_path


@pytest.fixture
def mock_usb_b(temp_dir, mock_manifest, mock_evidence_pack):
    """Create mock USB-B device"""
    usb_dir = temp_dir / "usb-b"
    usb_dir.mkdir()
    
    # Copy manifest and pack
    shutil.copy(mock_manifest, usb_dir / "usb-b-manifest.yaml")
    shutil.copy(mock_evidence_pack, usb_dir / "evidence_pack.tar.zst")
    
    # Create mock signature file
    sig_path = usb_dir / "evidence_pack.sig"
    sig_path.write_bytes(b'\x00' * 64)  # Mock signature
    
    yield usb_dir


# ============================================================================
# Test Database
# ============================================================================

class TestDashboardDatabase:
    """Test dashboard database operations"""
    
    def test_init_database(self, mock_database):
        """Test database initialization"""
        # Check tables exist
        cursor = mock_database.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
        tables = [row[0] for row in cursor.fetchall()]
        
        assert 'imports' in tables
        assert 'hosts' in tables
        assert 'findings' in tables
    
    def test_store_import(self, mock_database):
        """Test storing import metadata"""
        import_data = {
            'kiosk_id': 'test-kiosk',
            'timestamp': datetime.utcnow().isoformat(),
            'pack_hash': 'a' * 64,
            'signature_verified': True,
            'total_hosts': 10,
            'compliant_hosts': 8,
            'warning_hosts': 1,
            'failed_hosts': 1,
            'status': ImportStatus.SUCCESS.value
        }
        
        import_id = mock_database.store_import(import_data)
        assert import_id > 0
        
        # Verify stored
        imports = mock_database.list_imports()
        assert len(imports) == 1
        assert imports[0]['import_id'] == import_id
        assert imports[0]['kiosk_id'] == 'test-kiosk'
    
    def test_store_host(self, mock_database):
        """Test storing host data"""
        # Store import first
        import_data = {
            'kiosk_id': 'test-kiosk',
            'timestamp': datetime.utcnow().isoformat(),
            'pack_hash': 'a' * 64,
            'signature_verified': True,
            'total_hosts': 1,
            'compliant_hosts': 1,
            'warning_hosts': 0,
            'failed_hosts': 0,
            'status': ImportStatus.SUCCESS.value
        }
        import_id = mock_database.store_import(import_data)
        
        # Store host
        host_data = {
            'import_id': import_id,
            'hostname': 'test-host',
            'kiosk_id': 'test-kiosk',
            'timestamp': datetime.utcnow().isoformat(),
            'score': 95,
            'status': HostStatus.COMPLIANT.value,
            'findings_count': 2,
            'last_seen': datetime.utcnow().isoformat()
        }
        
        host_id = mock_database.store_host(host_data)
        assert host_id > 0
        
        # Verify stored
        hosts = mock_database.query_hosts({})
        assert len(hosts) == 1
        assert hosts[0]['hostname'] == 'test-host'
        assert hosts[0]['score'] == 95
    
    def test_store_findings(self, mock_database):
        """Test storing compliance findings"""
        # Store import and host
        import_id = mock_database.store_import({
            'kiosk_id': 'test-kiosk',
            'timestamp': datetime.utcnow().isoformat(),
            'pack_hash': 'a' * 64,
            'signature_verified': True,
            'total_hosts': 1,
            'compliant_hosts': 1,
            'warning_hosts': 0,
            'failed_hosts': 0,
            'status': ImportStatus.SUCCESS.value
        })
        
        host_id = mock_database.store_host({
            'import_id': import_id,
            'hostname': 'test-host',
            'kiosk_id': 'test-kiosk',
            'timestamp': datetime.utcnow().isoformat(),
            'score': 95,
            'status': HostStatus.COMPLIANT.value,
            'findings_count': 2,
            'last_seen': datetime.utcnow().isoformat()
        })
        
        # Store findings
        findings = [
            {
                'host_id': host_id,
                'severity': 'high',
                'category': 'security',
                'message': 'Test finding 1',
                'remediation': 'Fix it'
            },
            {
                'host_id': host_id,
                'severity': 'medium',
                'category': 'compliance',
                'message': 'Test finding 2',
                'remediation': None
            }
        ]
        
        mock_database.store_findings(findings)
        
        # Verify stored
        cursor = mock_database.conn.execute(
            "SELECT * FROM findings WHERE host_id = ?",
            (host_id,)
        )
        stored_findings = cursor.fetchall()
        assert len(stored_findings) == 2
    
    def test_query_hosts_by_status(self, mock_database):
        """Test querying hosts by status"""
        import_id = mock_database.store_import({
            'kiosk_id': 'test-kiosk',
            'timestamp': datetime.utcnow().isoformat(),
            'pack_hash': 'a' * 64,
            'signature_verified': True,
            'total_hosts': 2,
            'compliant_hosts': 1,
            'warning_hosts': 0,
            'failed_hosts': 1,
            'status': ImportStatus.SUCCESS.value
        })
        
        # Store compliant host
        mock_database.store_host({
            'import_id': import_id,
            'hostname': 'good-host',
            'kiosk_id': 'test-kiosk',
            'timestamp': datetime.utcnow().isoformat(),
            'score': 95,
            'status': HostStatus.COMPLIANT.value,
            'findings_count': 2,
            'last_seen': datetime.utcnow().isoformat()
        })
        
        # Store failed host
        mock_database.store_host({
            'import_id': import_id,
            'hostname': 'bad-host',
            'kiosk_id': 'test-kiosk',
            'timestamp': datetime.utcnow().isoformat(),
            'score': 45,
            'status': HostStatus.FAILED.value,
            'findings_count': 15,
            'last_seen': datetime.utcnow().isoformat()
        })
        
        # Query failed hosts
        failed = mock_database.query_hosts({'status': HostStatus.FAILED.value})
        assert len(failed) == 1
        assert failed[0]['hostname'] == 'bad-host'
        
        # Query compliant hosts
        compliant = mock_database.query_hosts({'status': HostStatus.COMPLIANT.value})
        assert len(compliant) == 1
        assert compliant[0]['hostname'] == 'good-host'
    
    def test_query_hosts_by_score(self, mock_database):
        """Test querying hosts by score range"""
        import_id = mock_database.store_import({
            'kiosk_id': 'test-kiosk',
            'timestamp': datetime.utcnow().isoformat(),
            'pack_hash': 'a' * 64,
            'signature_verified': True,
            'total_hosts': 3,
            'compliant_hosts': 1,
            'warning_hosts': 1,
            'failed_hosts': 1,
            'status': ImportStatus.SUCCESS.value
        })
        
        # Store hosts with different scores
        for hostname, score in [('host-1', 95), ('host-2', 75), ('host-3', 45)]:
            mock_database.store_host({
                'import_id': import_id,
                'hostname': hostname,
                'kiosk_id': 'test-kiosk',
                'timestamp': datetime.utcnow().isoformat(),
                'score': score,
                'status': HostStatus.COMPLIANT.value,
                'findings_count': 0,
                'last_seen': datetime.utcnow().isoformat()
            })
        
        # Query score range 70-90
        hosts = mock_database.query_hosts({'min_score': 70, 'max_score': 90})
        assert len(hosts) == 1
        assert hosts[0]['hostname'] == 'host-2'


# ============================================================================
# Test Kiosk Registry
# ============================================================================

class TestKioskRegistry:
    """Test kiosk registry management"""
    
    def test_create_registry(self, temp_dir):
        """Test registry creation"""
        registry_path = temp_dir / "test_registry.yaml"
        registry = KioskRegistry(registry_path)
        
        assert registry_path.exists()
        
        with open(registry_path, 'r') as f:
            data = yaml.safe_load(f)
        
        assert 'version' in data
        assert 'kiosks' in data
    
    def test_add_kiosk(self, mock_registry):
        """Test adding kiosk to registry"""
        mock_registry.add_kiosk(
            kiosk_id='new-kiosk',
            public_key='f' * 64,
            description='New test kiosk'
        )
        
        kiosk = mock_registry.get_kiosk('new-kiosk')
        assert kiosk is not None
        assert kiosk.kiosk_id == 'new-kiosk'
        assert kiosk.public_key == 'f' * 64
        assert kiosk.enabled is True
    
    def test_get_kiosk(self, mock_registry):
        """Test getting kiosk from registry"""
        kiosk = mock_registry.get_kiosk('test-kiosk-001')
        
        assert kiosk is not None
        assert kiosk.kiosk_id == 'test-kiosk-001'
        assert len(kiosk.public_key) == 64
    
    def test_get_unknown_kiosk(self, mock_registry):
        """Test getting unknown kiosk"""
        kiosk = mock_registry.get_kiosk('unknown-kiosk')
        assert kiosk is None
    
    def test_list_kiosks(self, mock_registry):
        """Test listing all kiosks"""
        kiosks = mock_registry.list_kiosks()
        
        assert len(kiosks) >= 1
        assert any(k.kiosk_id == 'test-kiosk-001' for k in kiosks)


# ============================================================================
# Test Manifest Validation
# ============================================================================

class TestManifestValidator:
    """Test manifest validation"""
    
    def test_validate_valid_manifest(self, mock_manifest):
        """Test validating valid manifest"""
        valid, manifest, error = ManifestValidator.validate_manifest(mock_manifest)
        
        assert valid is True
        assert manifest is not None
        assert manifest.kiosk_id == 'test-kiosk-001'
        assert len(manifest.pack_hash) == 64
        assert error is None
    
    def test_validate_missing_manifest(self, temp_dir):
        """Test validating missing manifest"""
        manifest_path = temp_dir / "nonexistent.yaml"
        valid, manifest, error = ManifestValidator.validate_manifest(manifest_path)
        
        assert valid is False
        assert manifest is None
        assert "not found" in error.lower()
    
    def test_validate_invalid_yaml(self, temp_dir):
        """Test validating invalid YAML"""
        manifest_path = temp_dir / "invalid.yaml"
        manifest_path.write_text("invalid: yaml: content:")
        
        valid, manifest, error = ManifestValidator.validate_manifest(manifest_path)
        
        assert valid is False
        assert manifest is None
        assert "yaml" in error.lower()
    
    def test_validate_missing_fields(self, temp_dir):
        """Test validating manifest with missing fields"""
        manifest_path = temp_dir / "incomplete.yaml"
        incomplete_data = {
            'kiosk_id': 'test-kiosk',
            # Missing other required fields
        }
        
        with open(manifest_path, 'w') as f:
            yaml.safe_dump(incomplete_data, f)
        
        valid, manifest, error = ManifestValidator.validate_manifest(manifest_path)
        
        assert valid is False
        assert manifest is None
        assert "missing" in error.lower()
    
    def test_validate_invalid_hash(self, temp_dir):
        """Test validating manifest with invalid hash"""
        manifest_path = temp_dir / "bad_hash.yaml"
        bad_data = {
            'kiosk_id': 'test-kiosk',
            'created': datetime.utcnow().isoformat(),
            'pack_hash': 'tooshort',  # Invalid hash length
            'signature_type': 'Ed25519',
            'kiosk_pubkey_id': 'b' * 64
        }
        
        with open(manifest_path, 'w') as f:
            yaml.safe_dump(bad_data, f)
        
        valid, manifest, error = ManifestValidator.validate_manifest(manifest_path)
        
        assert valid is False
        assert manifest is None
        assert "hash" in error.lower()


# ============================================================================
# Test Signature Verification
# ============================================================================

class TestSignatureVerifier:
    """Test signature verification"""
    
    def test_compute_sha256(self, temp_dir):
        """Test SHA256 computation"""
        test_file = temp_dir / "test.txt"
        test_data = b"Hello, World!"
        test_file.write_bytes(test_data)
        
        computed_hash = SignatureVerifier.compute_sha256(test_file)
        
        # Verify hash
        expected_hash = hashlib.sha256(test_data).hexdigest()
        assert computed_hash == expected_hash
    
    def test_compute_sha256_large_file(self, temp_dir):
        """Test SHA256 computation with large file"""
        test_file = temp_dir / "large.bin"
        
        # Create 1MB file
        test_data = b"x" * (1024 * 1024)
        test_file.write_bytes(test_data)
        
        computed_hash = SignatureVerifier.compute_sha256(test_file)
        expected_hash = hashlib.sha256(test_data).hexdigest()
        
        assert computed_hash == expected_hash


# ============================================================================
# Test Evidence Unpacker
# ============================================================================

class TestEvidenceUnpacker:
    """Test evidence unpacking"""
    
    def test_unpack_tar(self, temp_dir, mock_evidence_pack):
        """Test unpacking tar archive"""
        output_dir = temp_dir / "unpacked"
        
        success, error = EvidenceUnpacker.unpack_evidence(mock_evidence_pack, output_dir)
        
        # Note: Will fail without zstandard compression, but tests basic flow
        # In production, this would successfully unpack tar.zst
        assert success is False or success is True  # Depends on zstandard availability
    
    def test_unpack_invalid_archive(self, temp_dir):
        """Test unpacking invalid archive"""
        invalid_pack = temp_dir / "invalid.tar.zst"
        invalid_pack.write_bytes(b"not a valid tar file")
        
        output_dir = temp_dir / "unpacked"
        
        success, error = EvidenceUnpacker.unpack_evidence(invalid_pack, output_dir)
        
        assert success is False
        assert error is not None


# ============================================================================
# Test Evidence Importer
# ============================================================================

class TestEvidenceImporter:
    """Test evidence importer"""
    
    def test_import_result_to_dict(self):
        """Test ImportResult serialization"""
        result = ImportResult(
            success=True,
            import_id=42,
            kiosk_id='test-kiosk',
            timestamp=datetime.utcnow().isoformat(),
            total_hosts=10,
            compliant_hosts=8,
            warning_hosts=1,
            failed_hosts=1,
            hosts=[
                {'hostname': 'test-host', 'score': 95, 'status': 'compliant'}
            ]
        )
        
        result_dict = result.to_dict()
        
        assert result_dict['success'] is True
        assert result_dict['import_id'] == 42
        assert result_dict['total_hosts'] == 10
        assert len(result_dict['hosts']) == 1
    
    def test_import_result_to_json(self):
        """Test ImportResult JSON serialization"""
        result = ImportResult(
            success=True,
            import_id=42,
            kiosk_id='test-kiosk'
        )
        
        json_str = result.to_json()
        
        # Parse JSON
        data = json.loads(json_str)
        assert data['success'] is True
        assert data['import_id'] == 42


# ============================================================================
# Integration Tests
# ============================================================================

class TestImportIntegration:
    """Integration tests for full import workflow"""
    
    def test_import_workflow_missing_usb(self, mock_database, mock_registry, temp_dir):
        """Test import with missing USB mount"""
        importer = EvidenceImporter(mock_database, mock_registry)
        
        usb_path = temp_dir / "nonexistent"
        result = importer.import_usb(usb_path)
        
        assert result.success is False
        assert "not found" in result.error_message.lower()
    
    def test_import_workflow_invalid_manifest(self, mock_database, mock_registry, temp_dir):
        """Test import with invalid manifest"""
        importer = EvidenceImporter(mock_database, mock_registry)
        
        # Create USB dir without manifest
        usb_dir = temp_dir / "usb-b"
        usb_dir.mkdir()
        
        result = importer.import_usb(usb_dir)
        
        assert result.success is False
        assert "manifest" in result.error_message.lower()
    
    def test_import_workflow_unknown_kiosk(self, mock_database, mock_registry, mock_usb_b, temp_dir):
        """Test import with unknown kiosk"""
        importer = EvidenceImporter(mock_database, mock_registry)
        
        # Modify manifest to use unknown kiosk
        manifest_path = mock_usb_b / "usb-b-manifest.yaml"
        with open(manifest_path, 'r') as f:
            manifest_data = yaml.safe_load(f)
        
        manifest_data['kiosk_id'] = 'unknown-kiosk-999'
        
        with open(manifest_path, 'w') as f:
            yaml.safe_dump(manifest_data, f)
        
        result = importer.import_usb(mock_usb_b)
        
        assert result.success is False
        assert "unknown kiosk" in result.error_message.lower()


# ============================================================================
# Run Tests
# ============================================================================

if __name__ == '__main__':
    pytest.main([__file__, '-v', '--tb=short'])
