"""
Unit tests for evidence collection and verification.

Tests cover:
- Evidence collection from deployments
- Evidence signature verification
- Evidence aggregation
- Chain-of-custody tracking
- Evidence schema validation
- Timestamp validation
"""

import pytest
import json
from datetime import datetime, timedelta
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives import serialization

from src.evidence import (
    EvidenceCollector,
    Evidence,
    EvidenceVerifier,
    EvidenceAggregator,
    EvidenceError,
    ChainOfCustodyError,
    TimestampError
)


@pytest.fixture
def valid_key_pair():
    """Generate valid Ed25519 key pair for signing."""
    private_key = ed25519.Ed25519PrivateKey.generate()
    public_key = private_key.public_key()
    return private_key, public_key


@pytest.fixture
def evidence_collector():
    """Create evidence collector instance."""
    return EvidenceCollector()


@pytest.fixture
def sample_deployment_result():
    """Sample deployment result for evidence collection."""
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
    """Sample failed deployment for evidence collection."""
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


class TestEvidenceCollection:
    """Test evidence collection from deployments."""
    
    def test_collect_evidence_from_success(self, evidence_collector, sample_deployment_result):
        """Test collecting evidence from successful deployment."""
        evidence = evidence_collector.collect(sample_deployment_result)
        
        assert evidence.host == "linux-host-01"
        assert evidence.status == "success"
        assert evidence.exit_code == 0
        assert len(evidence.packages) == 1
        assert evidence.timestamp is not None
    
    def test_collect_evidence_from_failure(self, evidence_collector, sample_failed_deployment):
        """Test collecting evidence from failed deployment."""
        evidence = evidence_collector.collect(sample_failed_deployment)
        
        assert evidence.host == "windows-host-01"
        assert evidence.status == "failure"
        assert evidence.exit_code == 1
        assert "Permission denied" in evidence.stderr
    
    def test_evidence_includes_package_details(self, evidence_collector, sample_deployment_result):
        """Test that evidence includes package details."""
        evidence = evidence_collector.collect(sample_deployment_result)
        
        package = evidence.packages[0]
        assert package['name'] == "nginx"
        assert package['version'] == "1.24.0"
        assert package['hash'] == "sha256:abc123"
        assert package['status'] == "installed"
    
    def test_evidence_includes_timestamp(self, evidence_collector, sample_deployment_result):
        """Test that evidence includes timestamp."""
        evidence = evidence_collector.collect(sample_deployment_result)
        
        assert evidence.timestamp is not None
        assert isinstance(evidence.timestamp, datetime)
        
        # Timestamp should be recent (within last minute)
        now = datetime.utcnow()
        assert (now - evidence.timestamp).total_seconds() < 60
    
    def test_evidence_includes_stdout_stderr(self, evidence_collector, sample_deployment_result):
        """Test that evidence captures stdout/stderr."""
        evidence = evidence_collector.collect(sample_deployment_result)
        
        assert evidence.stdout == "Package installed successfully"
        assert evidence.stderr == ""
    
    def test_collect_evidence_with_context(self, evidence_collector, sample_deployment_result):
        """Test collecting evidence with additional context."""
        context = {
            "operator": "alice",
            "session_id": "session-123",
            "manifest_version": "1.0.0"
        }
        
        evidence = evidence_collector.collect(sample_deployment_result, context=context)
        
        assert evidence.context['operator'] == "alice"
        assert evidence.context['session_id'] == "session-123"


class TestEvidenceSignature:
    """Test evidence signature operations."""
    
    def test_sign_evidence(self, evidence_collector, sample_deployment_result, valid_key_pair):
        """Test signing evidence."""
        private_key, public_key = valid_key_pair
        
        evidence = evidence_collector.collect(sample_deployment_result)
        signed_evidence = evidence.sign(private_key)
        
        assert signed_evidence.signature is not None
        assert signed_evidence.signature.startswith("ed25519:")
    
    def test_verify_valid_signature(self, evidence_collector, sample_deployment_result, valid_key_pair):
        """Test verifying valid evidence signature."""
        private_key, public_key = valid_key_pair
        
        evidence = evidence_collector.collect(sample_deployment_result)
        signed_evidence = evidence.sign(private_key)
        
        verifier = EvidenceVerifier()
        assert verifier.verify_signature(signed_evidence, public_key) is True
    
    def test_reject_invalid_signature(self, evidence_collector, sample_deployment_result, valid_key_pair):
        """Test rejection of invalid signature."""
        private_key, public_key = valid_key_pair
        
        # Sign with first key
        evidence = evidence_collector.collect(sample_deployment_result)
        signed_evidence = evidence.sign(private_key)
        
        # Verify with different key
        wrong_private = ed25519.Ed25519PrivateKey.generate()
        wrong_public = wrong_private.public_key()
        
        verifier = EvidenceVerifier()
        with pytest.raises(EvidenceError, match="Invalid signature"):
            verifier.verify_signature(signed_evidence, wrong_public)
    
    def test_reject_tampered_evidence(self, evidence_collector, sample_deployment_result, valid_key_pair):
        """Test rejection of tampered evidence."""
        private_key, public_key = valid_key_pair
        
        evidence = evidence_collector.collect(sample_deployment_result)
        signed_evidence = evidence.sign(private_key)
        
        # Tamper with evidence
        signed_evidence.status = "failure"
        
        verifier = EvidenceVerifier()
        with pytest.raises(EvidenceError, match="signature"):
            verifier.verify_signature(signed_evidence, public_key)
    
    def test_signature_includes_all_fields(self, evidence_collector, sample_deployment_result, valid_key_pair):
        """Test that signature covers all evidence fields."""
        private_key, public_key = valid_key_pair
        
        evidence = evidence_collector.collect(sample_deployment_result)
        signed_evidence = evidence.sign(private_key)
        
        # Modify any field
        original_host = signed_evidence.host
        signed_evidence.host = "modified-host"
        
        verifier = EvidenceVerifier()
        with pytest.raises(EvidenceError):
            verifier.verify_signature(signed_evidence, public_key)
        
        # Restore
        signed_evidence.host = original_host


class TestEvidenceAggregation:
    """Test aggregation of evidence from multiple hosts."""
    
    def test_aggregate_multiple_evidence(self, evidence_collector):
        """Test aggregating evidence from multiple hosts."""
        results = [
            {
                "host": f"host-{i}",
                "platform": "linux",
                "status": "success",
                "packages": [],
                "timestamp": datetime.utcnow().isoformat(),
                "exit_code": 0
            }
            for i in range(3)
        ]
        
        evidences = [evidence_collector.collect(r) for r in results]
        
        aggregator = EvidenceAggregator()
        aggregate = aggregator.aggregate(evidences)
        
        assert len(aggregate.individual_evidences) == 3
        assert aggregate.overall_status == "success"
    
    def test_aggregate_mixed_success_failure(self, evidence_collector, sample_deployment_result, sample_failed_deployment):
        """Test aggregating mixed success/failure results."""
        evidence1 = evidence_collector.collect(sample_deployment_result)
        evidence2 = evidence_collector.collect(sample_failed_deployment)
        
        aggregator = EvidenceAggregator()
        aggregate = aggregator.aggregate([evidence1, evidence2])
        
        assert aggregate.overall_status == "partial"
        assert aggregate.success_count == 1
        assert aggregate.failure_count == 1
    
    def test_aggregate_all_failures(self, evidence_collector, sample_failed_deployment):
        """Test aggregating all failures."""
        results = [sample_failed_deployment.copy() for _ in range(3)]
        evidences = [evidence_collector.collect(r) for r in results]
        
        aggregator = EvidenceAggregator()
        aggregate = aggregator.aggregate(evidences)
        
        assert aggregate.overall_status == "failure"
        assert aggregate.failure_count == 3
    
    def test_aggregate_preserves_individual_evidence(self, evidence_collector):
        """Test that aggregation preserves individual evidence."""
        results = [
            {
                "host": f"host-{i}",
                "platform": "linux",
                "status": "success",
                "packages": [{"name": f"pkg-{i}", "version": "1.0"}],
                "timestamp": datetime.utcnow().isoformat(),
                "exit_code": 0
            }
            for i in range(2)
        ]
        
        evidences = [evidence_collector.collect(r) for r in results]
        
        aggregator = EvidenceAggregator()
        aggregate = aggregator.aggregate(evidences)
        
        # Should be able to retrieve individual evidence
        for i, evidence in enumerate(aggregate.individual_evidences):
            assert evidence.host == f"host-{i}"
            assert evidence.packages[0]['name'] == f"pkg-{i}"


class TestChainOfCustody:
    """Test chain-of-custody tracking."""
    
    def test_initialize_chain_of_custody(self, evidence_collector, sample_deployment_result):
        """Test initializing chain of custody."""
        evidence = evidence_collector.collect(sample_deployment_result)
        
        chain = evidence.get_chain_of_custody()
        
        assert len(chain) >= 1
        assert chain[0]['event'] == "evidence_collected"
        assert 'timestamp' in chain[0]
    
    def test_add_custody_event(self, evidence_collector, sample_deployment_result):
        """Test adding custody event."""
        evidence = evidence_collector.collect(sample_deployment_result)
        
        evidence.add_custody_event(
            event="evidence_signed",
            actor="kiosk",
            details={"key_id": "kiosk-key-123"}
        )
        
        chain = evidence.get_chain_of_custody()
        
        assert len(chain) >= 2
        assert chain[-1]['event'] == "evidence_signed"
        assert chain[-1]['actor'] == "kiosk"
    
    def test_custody_chain_immutability(self, evidence_collector, sample_deployment_result):
        """Test that custody chain is immutable."""
        evidence = evidence_collector.collect(sample_deployment_result)
        
        chain = evidence.get_chain_of_custody()
        original_length = len(chain)
        
        # Attempt to modify chain (should not affect internal chain)
        chain.append({"event": "tampered"})
        
        # Get chain again
        new_chain = evidence.get_chain_of_custody()
        assert len(new_chain) == original_length
    
    def test_custody_timestamps_monotonic(self, evidence_collector, sample_deployment_result):
        """Test that custody timestamps are monotonically increasing."""
        evidence = evidence_collector.collect(sample_deployment_result)
        
        evidence.add_custody_event("event1", "actor1")
        evidence.add_custody_event("event2", "actor2")
        
        chain = evidence.get_chain_of_custody()
        
        for i in range(len(chain) - 1):
            t1 = datetime.fromisoformat(chain[i]['timestamp'])
            t2 = datetime.fromisoformat(chain[i + 1]['timestamp'])
            assert t2 >= t1
    
    def test_verify_custody_chain(self, evidence_collector, sample_deployment_result, valid_key_pair):
        """Test verification of custody chain integrity."""
        private_key, public_key = valid_key_pair
        
        evidence = evidence_collector.collect(sample_deployment_result)
        evidence.add_custody_event("exported_to_usb", "kiosk")
        signed_evidence = evidence.sign(private_key)
        
        verifier = EvidenceVerifier()
        assert verifier.verify_custody_chain(signed_evidence) is True


class TestEvidenceSchema:
    """Test evidence schema validation."""
    
    def test_validate_evidence_schema(self, evidence_collector, sample_deployment_result):
        """Test validation of evidence schema."""
        evidence = evidence_collector.collect(sample_deployment_result)
        
        # Should pass schema validation
        assert evidence.validate_schema() is True
    
    def test_reject_missing_required_fields(self):
        """Test rejection of evidence with missing required fields."""
        incomplete_evidence = {
            "host": "host-01",
            # Missing status, timestamp, etc.
        }
        
        with pytest.raises(EvidenceError, match="required field"):
            Evidence.from_dict(incomplete_evidence)
    
    def test_validate_package_schema(self, evidence_collector):
        """Test validation of package schema within evidence."""
        result = {
            "host": "host-01",
            "platform": "linux",
            "status": "success",
            "packages": [
                {
                    "name": "nginx",
                    # Missing version, hash
                }
            ],
            "timestamp": datetime.utcnow().isoformat(),
            "exit_code": 0
        }
        
        with pytest.raises(EvidenceError, match="package.*required"):
            evidence_collector.collect(result)
    
    def test_validate_status_values(self, evidence_collector):
        """Test validation of status field values."""
        result = {
            "host": "host-01",
            "platform": "linux",
            "status": "invalid-status",
            "packages": [],
            "timestamp": datetime.utcnow().isoformat(),
            "exit_code": 0
        }
        
        with pytest.raises(EvidenceError, match="status.*invalid"):
            evidence = evidence_collector.collect(result)
            evidence.validate_schema()
    
    def test_validate_platform_values(self, evidence_collector):
        """Test validation of platform field values."""
        result = {
            "host": "host-01",
            "platform": "invalid-platform",
            "status": "success",
            "packages": [],
            "timestamp": datetime.utcnow().isoformat(),
            "exit_code": 0
        }
        
        with pytest.raises(EvidenceError, match="platform.*invalid"):
            evidence = evidence_collector.collect(result)
            evidence.validate_schema()


class TestEvidenceTimestamp:
    """Test evidence timestamp validation."""
    
    def test_timestamp_not_future(self, evidence_collector):
        """Test rejection of future timestamps."""
        future_time = datetime.utcnow() + timedelta(hours=1)
        
        result = {
            "host": "host-01",
            "platform": "linux",
            "status": "success",
            "packages": [],
            "timestamp": future_time.isoformat(),
            "exit_code": 0
        }
        
        evidence = evidence_collector.collect(result)
        
        with pytest.raises(TimestampError, match="future"):
            evidence.validate_timestamp()
    
    def test_timestamp_not_too_old(self, evidence_collector):
        """Test warning for very old timestamps."""
        old_time = datetime.utcnow() - timedelta(days=400)
        
        result = {
            "host": "host-01",
            "platform": "linux",
            "status": "success",
            "packages": [],
            "timestamp": old_time.isoformat(),
            "exit_code": 0
        }
        
        evidence = evidence_collector.collect(result)
        
        # Should warn but not fail
        with pytest.warns(UserWarning, match="old"):
            evidence.validate_timestamp(warn_threshold_days=365)
    
    def test_timestamp_format_validation(self, evidence_collector):
        """Test validation of timestamp format."""
        result = {
            "host": "host-01",
            "platform": "linux",
            "status": "success",
            "packages": [],
            "timestamp": "invalid-timestamp",
            "exit_code": 0
        }
        
        with pytest.raises(TimestampError, match="format"):
            evidence_collector.collect(result)


class TestEvidenceSerialization:
    """Test evidence serialization."""
    
    def test_serialize_to_json(self, evidence_collector, sample_deployment_result):
        """Test serialization of evidence to JSON."""
        evidence = evidence_collector.collect(sample_deployment_result)
        
        json_str = evidence.to_json()
        
        # Should be valid JSON
        data = json.loads(json_str)
        assert data['host'] == "linux-host-01"
        assert data['status'] == "success"
    
    def test_deserialize_from_json(self, evidence_collector, sample_deployment_result):
        """Test deserialization of evidence from JSON."""
        evidence = evidence_collector.collect(sample_deployment_result)
        json_str = evidence.to_json()
        
        # Deserialize
        deserialized = Evidence.from_json(json_str)
        
        assert deserialized.host == evidence.host
        assert deserialized.status == evidence.status
        assert len(deserialized.packages) == len(evidence.packages)
    
    def test_roundtrip_serialization(self, evidence_collector, sample_deployment_result, valid_key_pair):
        """Test roundtrip serialization preserves all data."""
        private_key, public_key = valid_key_pair
        
        evidence = evidence_collector.collect(sample_deployment_result)
        evidence.add_custody_event("test_event", "test_actor")
        signed_evidence = evidence.sign(private_key)
        
        # Serialize and deserialize
        json_str = signed_evidence.to_json()
        deserialized = Evidence.from_json(json_str)
        
        # Verify signature still valid
        verifier = EvidenceVerifier()
        assert verifier.verify_signature(deserialized, public_key) is True
        
        # Verify custody chain preserved
        assert len(deserialized.get_chain_of_custody()) == len(signed_evidence.get_chain_of_custody())


class TestEvidenceExport:
    """Test evidence export functionality."""
    
    def test_export_to_file(self, evidence_collector, sample_deployment_result, tmp_path):
        """Test exporting evidence to file."""
        evidence = evidence_collector.collect(sample_deployment_result)
        
        export_file = tmp_path / "evidence.json"
        evidence.export_to_file(export_file)
        
        assert export_file.exists()
        
        # Should be readable
        imported = Evidence.from_file(export_file)
        assert imported.host == evidence.host
    
    def test_export_aggregate_evidence(self, evidence_collector, tmp_path):
        """Test exporting aggregate evidence."""
        results = [
            {
                "host": f"host-{i}",
                "platform": "linux",
                "status": "success",
                "packages": [],
                "timestamp": datetime.utcnow().isoformat(),
                "exit_code": 0
            }
            for i in range(3)
        ]
        
        evidences = [evidence_collector.collect(r) for r in results]
        
        aggregator = EvidenceAggregator()
        aggregate = aggregator.aggregate(evidences)
        
        export_file = tmp_path / "aggregate_evidence.json"
        aggregate.export_to_file(export_file)
        
        assert export_file.exists()
        
        # Should contain all individual evidences
        data = json.loads(export_file.read_text())
        assert len(data['individual_evidences']) == 3


class TestEvidenceQuery:
    """Test evidence querying functionality."""
    
    def test_query_by_host(self, evidence_collector):
        """Test querying evidence by host."""
        results = [
            {
                "host": f"host-{i}",
                "platform": "linux",
                "status": "success",
                "packages": [],
                "timestamp": datetime.utcnow().isoformat(),
                "exit_code": 0
            }
            for i in range(3)
        ]
        
        evidences = [evidence_collector.collect(r) for r in results]
        
        aggregator = EvidenceAggregator()
        aggregate = aggregator.aggregate(evidences)
        
        # Query for specific host
        host_evidence = aggregate.query_by_host("host-1")
        
        assert host_evidence is not None
        assert host_evidence.host == "host-1"
    
    def test_query_by_status(self, evidence_collector, sample_deployment_result, sample_failed_deployment):
        """Test querying evidence by status."""
        evidence1 = evidence_collector.collect(sample_deployment_result)
        evidence2 = evidence_collector.collect(sample_failed_deployment)
        
        aggregator = EvidenceAggregator()
        aggregate = aggregator.aggregate([evidence1, evidence2])
        
        # Query for failures
        failures = aggregate.query_by_status("failure")
        
        assert len(failures) == 1
        assert failures[0].host == "windows-host-01"
    
    def test_query_by_package(self, evidence_collector, sample_deployment_result):
        """Test querying evidence by package name."""
        evidence = evidence_collector.collect(sample_deployment_result)
        
        aggregator = EvidenceAggregator()
        aggregate = aggregator.aggregate([evidence])
        
        # Query for nginx package
        nginx_evidences = aggregate.query_by_package("nginx")
        
        assert len(nginx_evidences) == 1
        assert nginx_evidences[0].packages[0]['name'] == "nginx"
