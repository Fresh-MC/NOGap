"""
Unit Tests for Stage 8 - Evidence Collection and Verification

This test suite validates:
- Report and signature collection
- SHA256 hash verification
- Signature verification (host keys + ephemeral keys)
- Tampered report detection and rejection
- Compliance score calculation
- SQLite database operations
- Summary generation
- Evidence verification CLI

Author: NOGap Team
Stage: 8
"""

import os
import sys
import json
import pytest
import hashlib
import sqlite3
import tempfile
from pathlib import Path
from datetime import datetime
from unittest.mock import Mock, MagicMock, patch

# Add src to path
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from evidence import (
    EvidenceCollector,
    EvidenceConfig,
    EvidenceReport,
    EvidenceSummary,
    EvidenceDatabase,
    VerificationHelper,
    ComplianceScoreCalculator,
    VerificationMode,
    ComplianceStatus,
    generate_summary,
    verify_all_evidence
)


# ============================================================================
# Fixtures
# ============================================================================

@pytest.fixture
def temp_dir():
    """Create temporary directory for testing"""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
def evidence_config(temp_dir):
    """Create evidence configuration for testing"""
    return EvidenceConfig(
        kiosk_reports_dir=str(temp_dir / "kiosk_reports"),
        host_keys_dir=str(temp_dir / "host_keys"),
        ephemeral_keys_dir=str(temp_dir / "ephemeral_keys"),
        db_path=str(temp_dir / "evidence.db"),
        verify_hash=True,
        verify_signature=True,
        compute_score=True
    )


@pytest.fixture
def mock_report_data():
    """Create mock report data"""
    return {
        "version": "1.0",
        "timestamp": "2024-01-15T10:30:00Z",
        "hostname": "test-host-01",
        "results": [
            {"policy": "firewall", "status": "passed", "severity": "high"},
            {"policy": "encryption", "status": "passed", "severity": "critical"},
            {"policy": "updates", "status": "failed", "severity": "medium"},
            {"policy": "audit", "status": "passed", "severity": "low"}
        ],
        "compliance_score": 87.5
    }


@pytest.fixture
def mock_tampered_report():
    """Create mock tampered report"""
    return {
        "version": "1.0",
        "timestamp": "2024-01-15T10:30:00Z",
        "hostname": "test-host-01",
        "results": [
            # Tampered: all passed (should fail)
            {"policy": "firewall", "status": "passed", "severity": "high"},
            {"policy": "encryption", "status": "passed", "severity": "critical"},
            {"policy": "updates", "status": "passed", "severity": "medium"},
            {"policy": "audit", "status": "passed", "severity": "low"}
        ],
        "compliance_score": 100.0
    }


@pytest.fixture
def mock_runner():
    """Create mock runner for file fetching"""
    runner = Mock()
    runner.fetch_files = Mock(return_value=Mock(
        success=True,
        stdout="Files fetched",
        stderr="",
        exit_code=0
    ))
    return runner


@pytest.fixture
def mock_report_files(temp_dir, mock_report_data):
    """Create mock report files on disk"""
    host_dir = temp_dir / "kiosk_reports" / "test-host-01"
    host_dir.mkdir(parents=True)
    
    # Write report.json
    report_path = host_dir / "report.json"
    with open(report_path, 'w') as f:
        json.dump(mock_report_data, f)
    
    # Compute hash
    sha256 = hashlib.sha256()
    with open(report_path, 'rb') as f:
        sha256.update(f.read())
    report_hash = sha256.hexdigest()
    
    # Write report.sig (mock signature)
    sig_path = host_dir / "report.sig"
    sig_path.write_bytes(b"MOCK_SIGNATURE_DATA_" + report_hash.encode())
    
    # Write apply.log
    log_path = host_dir / "apply.log"
    log_path.write_text("Policy application log\n")
    
    return {
        'report_path': report_path,
        'signature_path': sig_path,
        'log_path': log_path,
        'report_hash': report_hash
    }


# ============================================================================
# Test: Hash Verification
# ============================================================================

class TestHashVerification:
    """Test SHA256 hash verification"""
    
    def test_hash_verification_success(self, evidence_config, mock_report_files):
        """Test successful hash verification"""
        verifier = VerificationHelper(evidence_config)
        
        valid, computed_hash = verifier.verify_hash(
            str(mock_report_files['report_path']),
            mock_report_files['report_hash']
        )
        
        assert valid is True
        assert computed_hash == mock_report_files['report_hash']
    
    def test_hash_verification_mismatch(self, evidence_config, mock_report_files):
        """Test hash verification with mismatch"""
        verifier = VerificationHelper(evidence_config)
        
        wrong_hash = "0" * 64  # Wrong hash
        valid, computed_hash = verifier.verify_hash(
            str(mock_report_files['report_path']),
            wrong_hash
        )
        
        assert valid is False
        assert computed_hash != wrong_hash
        assert computed_hash == mock_report_files['report_hash']
    
    def test_hash_verification_file_not_found(self, evidence_config):
        """Test hash verification with missing file"""
        verifier = VerificationHelper(evidence_config)
        
        valid, computed_hash = verifier.verify_hash(
            "/nonexistent/report.json",
            "abc123"
        )
        
        assert valid is False
        assert computed_hash == ""
    
    def test_hash_verification_no_expected_hash(self, evidence_config, mock_report_files):
        """Test hash verification with no expected hash"""
        verifier = VerificationHelper(evidence_config)
        
        valid, computed_hash = verifier.verify_hash(
            str(mock_report_files['report_path']),
            None
        )
        
        # Should still compute hash, just not verify
        assert valid is True
        assert computed_hash == mock_report_files['report_hash']


# ============================================================================
# Test: Signature Verification
# ============================================================================

class TestSignatureVerification:
    """Test signature verification with host and ephemeral keys"""
    
    def test_signature_verification_with_host_key(self, evidence_config, mock_report_files):
        """Test signature verification with host public key"""
        # Create mock host key
        host_key_dir = Path(evidence_config.host_keys_dir)
        host_key_dir.mkdir(parents=True, exist_ok=True)
        host_key_path = host_key_dir / "test-host-01.pub"
        host_key_path.write_text("MOCK_HOST_PUBLIC_KEY")
        
        verifier = VerificationHelper(evidence_config)
        
        valid, errors = verifier.verify_signature(
            str(mock_report_files['report_path']),
            str(mock_report_files['signature_path']),
            "test-host-01"
        )
        
        # Placeholder implementation accepts any non-empty signature
        assert valid is True
        assert len(errors) == 0
    
    def test_signature_verification_with_ephemeral_key(self, evidence_config, mock_report_files):
        """Test signature verification with ephemeral key"""
        # Set mode to ephemeral only
        evidence_config.verification_mode = VerificationMode.EPHEMERAL_KEY
        
        # Create mock ephemeral key
        ephemeral_key_dir = Path(evidence_config.ephemeral_keys_dir)
        ephemeral_key_dir.mkdir(parents=True, exist_ok=True)
        ephemeral_key_path = ephemeral_key_dir / "test-host-01.pub"
        ephemeral_key_path.write_text("MOCK_EPHEMERAL_PUBLIC_KEY")
        
        verifier = VerificationHelper(evidence_config)
        
        valid, errors = verifier.verify_signature(
            str(mock_report_files['report_path']),
            str(mock_report_files['signature_path']),
            "test-host-01"
        )
        
        assert valid is True
        assert len(errors) == 0
    
    def test_signature_verification_no_keys(self, evidence_config, mock_report_files):
        """Test signature verification with no keys available"""
        verifier = VerificationHelper(evidence_config)
        
        valid, errors = verifier.verify_signature(
            str(mock_report_files['report_path']),
            str(mock_report_files['signature_path']),
            "test-host-01"
        )
        
        assert valid is False
        assert len(errors) > 0
        assert any("not found" in err.lower() for err in errors)
    
    def test_signature_verification_missing_signature_file(self, evidence_config, mock_report_files):
        """Test signature verification with missing signature file"""
        verifier = VerificationHelper(evidence_config)
        
        valid, errors = verifier.verify_signature(
            str(mock_report_files['report_path']),
            "/nonexistent/report.sig",
            "test-host-01"
        )
        
        assert valid is False
        assert len(errors) > 0
        assert any("not found" in err.lower() for err in errors)


# ============================================================================
# Test: Compliance Score Calculation
# ============================================================================

class TestComplianceScoreCalculation:
    """Test compliance score calculation"""
    
    def test_score_calculation_all_passed(self):
        """Test score calculation with all policies passed"""
        calculator = ComplianceScoreCalculator()
        
        report_data = {
            "results": [
                {"policy": "firewall", "status": "passed", "severity": "high"},
                {"policy": "encryption", "status": "passed", "severity": "critical"}
            ]
        }
        
        score = calculator.calculate_score(report_data)
        assert score == 100.0
    
    def test_score_calculation_with_failures(self):
        """Test score calculation with policy failures"""
        calculator = ComplianceScoreCalculator()
        
        report_data = {
            "results": [
                {"policy": "firewall", "status": "passed", "severity": "high"},
                {"policy": "encryption", "status": "failed", "severity": "critical"},  # -25
                {"policy": "updates", "status": "failed", "severity": "medium"},      # -5
                {"policy": "audit", "status": "passed", "severity": "low"}
            ]
        }
        
        score = calculator.calculate_score(report_data)
        # 100 - 25 (critical) - 5 (medium) = 70
        assert score == 70.0
    
    def test_score_calculation_existing_score(self):
        """Test score calculation with existing score in report"""
        calculator = ComplianceScoreCalculator()
        
        report_data = {
            "compliance_score": 85.5,
            "results": []
        }
        
        score = calculator.calculate_score(report_data)
        assert score == 85.5
    
    def test_score_calculation_minimum_zero(self):
        """Test score calculation never goes below zero"""
        calculator = ComplianceScoreCalculator()
        
        report_data = {
            "results": [
                {"policy": f"policy_{i}", "status": "failed", "severity": "critical"}
                for i in range(10)  # 10 critical failures = -250
            ]
        }
        
        score = calculator.calculate_score(report_data)
        assert score == 0.0
    
    def test_compliance_status_levels(self):
        """Test compliance status categorization"""
        calculator = ComplianceScoreCalculator()
        
        assert calculator.get_status(95.0) == ComplianceStatus.COMPLIANT
        assert calculator.get_status(90.0) == ComplianceStatus.COMPLIANT
        assert calculator.get_status(85.0) == ComplianceStatus.WARNING
        assert calculator.get_status(70.0) == ComplianceStatus.WARNING
        assert calculator.get_status(65.0) == ComplianceStatus.NON_COMPLIANT
        assert calculator.get_status(0.0) == ComplianceStatus.NON_COMPLIANT


# ============================================================================
# Test: Database Operations
# ============================================================================

class TestDatabaseOperations:
    """Test SQLite database operations"""
    
    def test_database_initialization(self, temp_dir):
        """Test database creation and schema"""
        db_path = temp_dir / "test.db"
        db = EvidenceDatabase(str(db_path))
        
        # Verify database exists
        assert db_path.exists()
        
        # Verify schema
        conn = sqlite3.connect(str(db_path))
        cursor = conn.cursor()
        
        cursor.execute("""
            SELECT name FROM sqlite_master 
            WHERE type='table' AND name='reports'
        """)
        tables = cursor.fetchall()
        assert len(tables) == 1
        
        conn.close()
    
    def test_insert_report(self, temp_dir):
        """Test inserting evidence report"""
        db_path = temp_dir / "test.db"
        db = EvidenceDatabase(str(db_path))
        
        evidence = EvidenceReport(
            hostname="test-host-01",
            timestamp=datetime.utcnow().isoformat(),
            score=85.0,
            status=ComplianceStatus.WARNING,
            report_path="/path/to/report.json",
            report_hash="abc123",
            signature_valid=True,
            hash_valid=True
        )
        
        row_id = db.insert_report(evidence)
        assert row_id > 0
    
    def test_get_reports(self, temp_dir):
        """Test querying reports"""
        db_path = temp_dir / "test.db"
        db = EvidenceDatabase(str(db_path))
        
        # Insert test reports
        for i in range(3):
            evidence = EvidenceReport(
                hostname=f"host-{i:02d}",
                timestamp=datetime.utcnow().isoformat(),
                score=80.0 + i * 5,
                status=ComplianceStatus.WARNING
            )
            db.insert_report(evidence)
        
        # Query all
        reports = db.get_reports()
        assert len(reports) == 3
        
        # Query by hostname
        reports = db.get_reports(hostname="host-01")
        assert len(reports) == 1
        assert reports[0]['hostname'] == "host-01"
    
    def test_get_summary_stats(self, temp_dir):
        """Test summary statistics"""
        db_path = temp_dir / "test.db"
        db = EvidenceDatabase(str(db_path))
        
        # Insert test reports
        statuses = [ComplianceStatus.COMPLIANT, ComplianceStatus.WARNING, 
                   ComplianceStatus.NON_COMPLIANT]
        
        for i, status in enumerate(statuses):
            evidence = EvidenceReport(
                hostname=f"host-{i:02d}",
                timestamp=datetime.utcnow().isoformat(),
                score=90.0 if status == ComplianceStatus.COMPLIANT else
                      80.0 if status == ComplianceStatus.WARNING else 50.0,
                status=status,
                signature_valid=True,
                hash_valid=True
            )
            db.insert_report(evidence)
        
        stats = db.get_summary_stats()
        
        assert stats['total_hosts'] == 3
        assert stats['successful'] == 3
        assert stats['compliant'] == 1
        assert stats['warning'] == 1
        assert stats['non_compliant'] == 1


# ============================================================================
# Test: Evidence Collector
# ============================================================================

class TestEvidenceCollector:
    """Test main evidence collector interface"""
    
    def test_collect_evidence_success(self, evidence_config, mock_runner, temp_dir):
        """Test successful evidence collection"""
        collector = EvidenceCollector(evidence_config)
        
        # Create mock remote files
        remote_dir = temp_dir / "remote"
        remote_dir.mkdir()
        
        remote_report = remote_dir / "report.json"
        remote_report.write_text(json.dumps({"compliance_score": 90}))
        
        remote_sig = remote_dir / "report.sig"
        remote_sig.write_bytes(b"SIGNATURE")
        
        # Mock runner to copy files
        def mock_fetch(remote_files, local_dir):
            for remote_file in remote_files:
                src = Path(remote_file)
                dst = Path(local_dir) / src.name
                if src.exists():
                    dst.write_bytes(src.read_bytes())
            return Mock(success=True, stdout="OK", stderr="")
        
        mock_runner.fetch_files = mock_fetch
        
        # Collect evidence
        evidence = collector.collect_evidence(
            hostname="test-host-01",
            remote_report_path=str(remote_report),
            remote_signature_path=str(remote_sig),
            remote_log_path=None,
            runner=mock_runner
        )
        
        assert evidence.hostname == "test-host-01"
        assert Path(evidence.report_path).exists()
    
    def test_verify_local_evidence(self, evidence_config, mock_report_files):
        """Test verification of locally stored evidence"""
        # Update config to point to test directory
        evidence_config.kiosk_reports_dir = str(mock_report_files['report_path'].parent.parent)
        
        # Create host key
        host_key_dir = Path(evidence_config.host_keys_dir)
        host_key_dir.mkdir(parents=True, exist_ok=True)
        (host_key_dir / "test-host-01.pub").write_text("KEY")
        
        collector = EvidenceCollector(evidence_config)
        
        evidence = collector.verify_local_evidence("test-host-01")
        
        assert evidence.hostname == "test-host-01"
        assert evidence.hash_valid is True
        assert evidence.score > 0


# ============================================================================
# Test: Tampered Report Detection
# ============================================================================

class TestTamperedReportDetection:
    """Test detection and rejection of tampered reports"""
    
    def test_detect_tampered_hash(self, evidence_config, temp_dir, mock_report_data):
        """Test detection of tampered report via hash mismatch"""
        # Create original report
        host_dir = temp_dir / "kiosk_reports" / "test-host-01"
        host_dir.mkdir(parents=True)
        
        report_path = host_dir / "report.json"
        with open(report_path, 'w') as f:
            json.dump(mock_report_data, f)
        
        # Compute original hash
        sha256 = hashlib.sha256()
        with open(report_path, 'rb') as f:
            sha256.update(f.read())
        original_hash = sha256.hexdigest()
        
        # Tamper with report
        mock_report_data['compliance_score'] = 100.0  # Changed!
        with open(report_path, 'w') as f:
            json.dump(mock_report_data, f)
        
        # Try to verify
        verifier = VerificationHelper(evidence_config)
        valid, computed_hash = verifier.verify_hash(str(report_path), original_hash)
        
        # Should detect mismatch
        assert valid is False
        assert computed_hash != original_hash
    
    def test_reject_empty_signature(self, evidence_config, temp_dir, mock_report_data):
        """Test rejection of empty signature"""
        host_dir = temp_dir / "kiosk_reports" / "test-host-01"
        host_dir.mkdir(parents=True)
        
        report_path = host_dir / "report.json"
        with open(report_path, 'w') as f:
            json.dump(mock_report_data, f)
        
        # Create empty signature
        sig_path = host_dir / "report.sig"
        sig_path.write_bytes(b"")  # Empty!
        
        # Create host key
        host_key_dir = Path(evidence_config.host_keys_dir)
        host_key_dir.mkdir(parents=True)
        (host_key_dir / "test-host-01.pub").write_text("KEY")
        
        verifier = VerificationHelper(evidence_config)
        valid, errors = verifier.verify_signature(
            str(report_path),
            str(sig_path),
            "test-host-01"
        )
        
        # Should reject empty signature
        assert valid is False
        assert len(errors) > 0


# ============================================================================
# Test: Summary Generation
# ============================================================================

class TestSummaryGeneration:
    """Test evidence summary generation"""
    
    def test_generate_summary(self, temp_dir):
        """Test summary generation"""
        # Create database with test data
        db_path = temp_dir / "evidence.db"
        db = EvidenceDatabase(str(db_path))
        
        # Insert test reports
        for i in range(5):
            evidence = EvidenceReport(
                hostname=f"host-{i:02d}",
                timestamp=datetime.utcnow().isoformat(),
                score=85.0 + i * 2,
                status=ComplianceStatus.WARNING if i < 3 else ComplianceStatus.COMPLIANT,
                signature_valid=True,
                hash_valid=True
            )
            db.insert_report(evidence)
        
        # Generate summary
        summary = generate_summary(kiosk_reports_dir=str(temp_dir))
        
        assert summary.total_hosts == 5
        assert summary.successful == 5
        assert summary.average_score > 0
        
        # Verify summary file written
        summary_path = temp_dir / "summary.json"
        assert summary_path.exists()
        
        with open(summary_path) as f:
            data = json.load(f)
            assert data['total_hosts'] == 5


# ============================================================================
# Test: Verification CLI
# ============================================================================

class TestVerificationCLI:
    """Test verification CLI function"""
    
    def test_verify_all_evidence_success(self, temp_dir, mock_report_files, evidence_config):
        """Test successful verification of all evidence"""
        # Update config
        evidence_config.kiosk_reports_dir = str(mock_report_files['report_path'].parent.parent)
        
        # Create host key
        host_key_dir = Path(evidence_config.host_keys_dir)
        host_key_dir.mkdir(parents=True)
        (host_key_dir / "test-host-01.pub").write_text("KEY")
        
        # Verify
        all_valid, errors = verify_all_evidence(
            kiosk_reports_dir=evidence_config.kiosk_reports_dir,
            config=evidence_config
        )
        
        assert all_valid is True
        assert len(errors) == 0
    
    def test_verify_all_evidence_with_failures(self, temp_dir, evidence_config):
        """Test verification with failures"""
        kiosk_reports_dir = temp_dir / "kiosk_reports"
        kiosk_reports_dir.mkdir()
        
        # Create host with missing signature
        host_dir = kiosk_reports_dir / "test-host-01"
        host_dir.mkdir()
        
        report_path = host_dir / "report.json"
        report_path.write_text(json.dumps({"compliance_score": 90}))
        # No signature file!
        
        evidence_config.kiosk_reports_dir = str(kiosk_reports_dir)
        
        # Verify
        all_valid, errors = verify_all_evidence(
            kiosk_reports_dir=str(kiosk_reports_dir),
            config=evidence_config
        )
        
        assert all_valid is False
        assert len(errors) > 0
    
    def test_verify_empty_directory(self, temp_dir):
        """Test verification with no evidence"""
        kiosk_reports_dir = temp_dir / "kiosk_reports"
        kiosk_reports_dir.mkdir()
        
        all_valid, errors = verify_all_evidence(
            kiosk_reports_dir=str(kiosk_reports_dir)
        )
        
        assert all_valid is False
        assert len(errors) > 0
        assert "No evidence found" in errors[0]


# ============================================================================
# Run Tests
# ============================================================================

if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
