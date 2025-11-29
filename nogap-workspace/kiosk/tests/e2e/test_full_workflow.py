"""
End-to-end tests for complete NOGap kiosk workflow.

These tests simulate the full operational workflow:
1. Import manifest and packages from USB-A
2. Deploy to target hosts
3. Collect evidence
4. Export reports to USB-B
5. Verify dashboard import capability
"""

import pytest
import json
import time
from pathlib import Path
from datetime import datetime


@pytest.mark.e2e
@pytest.mark.slow
class TestFullWorkflow:
    """Test complete end-to-end workflow."""
    
    def test_complete_deployment_workflow(
        self,
        orchestrator,
        signed_usb_a,
        tmp_usb_b,
        mock_linux_host,
        valid_key_pair
    ):
        """
        Test complete deployment workflow from USB-A to USB-B.
        
        Workflow:
        1. Operator inserts USB-A
        2. Kiosk imports and validates manifest
        3. Kiosk deploys to hosts
        4. Kiosk collects evidence
        5. Operator inserts USB-B
        6. Kiosk exports reports
        7. Verify dashboard compatibility
        """
        usb_a_path, public_key = signed_usb_a
        private_key, _ = valid_key_pair
        
        # Step 1: Import from USB-A
        print("\n[Step 1] Importing manifest from USB-A...")
        manifest = orchestrator.import_manifest(usb_a_path, public_key)
        
        assert manifest is not None
        assert manifest.signature_valid
        assert manifest.name == "test-deployment"
        print(f"  ✓ Manifest imported: {manifest.name} v{manifest.version}")
        
        # Step 2: Deploy to hosts
        print("\n[Step 2] Deploying to target hosts...")
        hosts = [mock_linux_host]
        deployment_results = orchestrator.deploy(manifest, hosts)
        
        assert len(deployment_results) == 1
        assert deployment_results[0].status == "success"
        print(f"  ✓ Deployed to {len(deployment_results)} host(s)")
        
        # Step 3: Collect evidence
        print("\n[Step 3] Collecting deployment evidence...")
        evidence = orchestrator.collect_evidence(deployment_results)
        
        assert evidence is not None
        assert evidence.complete
        print(f"  ✓ Evidence collected from {len(evidence.individual_evidences)} host(s)")
        
        # Step 4: Generate report
        print("\n[Step 4] Generating deployment report...")
        report = orchestrator.generate_report(deployment_results, evidence)
        
        assert report.status == "success"
        assert report.timestamp is not None
        print(f"  ✓ Report generated: status={report.status}")
        
        # Step 5: Sign evidence and report
        print("\n[Step 5] Signing evidence and report...")
        signed_evidence = evidence.sign(private_key)
        signed_report = report.sign(private_key)
        
        assert signed_evidence.signature is not None
        assert signed_report.signature is not None
        print("  ✓ Evidence and report signed")
        
        # Step 6: Export to USB-B
        print("\n[Step 6] Exporting to USB-B...")
        orchestrator.export_to_usb(tmp_usb_b, signed_report, signed_evidence)
        
        assert (tmp_usb_b / "report.json").exists()
        assert (tmp_usb_b / "evidence.json").exists()
        print("  ✓ Exported to USB-B")
        
        # Step 7: Validate dashboard import compatibility
        print("\n[Step 7] Validating dashboard import...")
        dashboard_validation = orchestrator.validate_dashboard_import(tmp_usb_b)
        
        assert dashboard_validation.success
        assert dashboard_validation.report_valid
        assert dashboard_validation.evidence_valid
        print("  ✓ Dashboard import validation passed")
        
        print("\n[Complete] Full workflow executed successfully!")
    
    def test_multi_host_deployment_workflow(
        self,
        orchestrator,
        signed_usb_a,
        tmp_usb_b,
        mixed_hosts,
        valid_key_pair
    ):
        """Test workflow with multiple hosts (Linux and Windows)."""
        usb_a_path, public_key = signed_usb_a
        private_key, _ = valid_key_pair
        
        # Import manifest
        manifest = orchestrator.import_manifest(usb_a_path, public_key)
        
        # Deploy to mixed hosts
        deployment_results = orchestrator.deploy(manifest, mixed_hosts)
        
        assert len(deployment_results) == len(mixed_hosts)
        
        # Collect evidence from all hosts
        evidence = orchestrator.collect_evidence(deployment_results)
        
        assert len(evidence.individual_evidences) == len(mixed_hosts)
        
        # Generate and export report
        report = orchestrator.generate_report(deployment_results, evidence)
        signed_evidence = evidence.sign(private_key)
        signed_report = report.sign(private_key)
        
        orchestrator.export_to_usb(tmp_usb_b, signed_report, signed_evidence)
        
        # Verify all hosts represented in report
        report_data = json.loads((tmp_usb_b / "report.json").read_text())
        assert len(report_data['hosts']) == len(mixed_hosts)
    
    def test_workflow_with_partial_failure(
        self,
        orchestrator,
        signed_usb_a,
        tmp_usb_b,
        mock_linux_host,
        mock_windows_host,
        valid_key_pair
    ):
        """Test workflow handling partial deployment failure."""
        usb_a_path, public_key = signed_usb_a
        private_key, _ = valid_key_pair
        
        manifest = orchestrator.import_manifest(usb_a_path, public_key)
        
        # Make Windows host fail
        from unittest.mock import Mock
        mock_windows_host.execute = Mock(side_effect=Exception("Connection failed"))
        
        # Deploy with continue_on_failure
        hosts = [mock_linux_host, mock_windows_host]
        deployment_results = orchestrator.deploy(
            manifest,
            hosts,
            continue_on_failure=True
        )
        
        assert len(deployment_results) == 2
        
        # Collect evidence (should include failure evidence)
        evidence = orchestrator.collect_evidence(deployment_results)
        
        # Generate report (should indicate partial success)
        report = orchestrator.generate_report(deployment_results, evidence)
        
        assert report.status == "partial"
        assert report.success_count == 1
        assert report.failure_count == 1
        
        # Export to USB-B
        signed_evidence = evidence.sign(private_key)
        signed_report = report.sign(private_key)
        orchestrator.export_to_usb(tmp_usb_b, signed_report, signed_evidence)
        
        # Verify partial status in report
        report_data = json.loads((tmp_usb_b / "report.json").read_text())
        assert report_data['status'] == "partial"


@pytest.mark.e2e
@pytest.mark.slow
class TestFailureRecovery:
    """Test failure recovery scenarios."""
    
    def test_network_interruption_recovery(
        self,
        orchestrator,
        signed_usb_a,
        mock_linux_host
    ):
        """Test recovery from network interruption during deployment."""
        usb_a_path, public_key = signed_usb_a
        manifest = orchestrator.import_manifest(usb_a_path, public_key)
        
        # Simulate network interruption
        attempt_count = 0
        
        def intermittent_network(*args, **kwargs):
            nonlocal attempt_count
            attempt_count += 1
            if attempt_count == 2:
                raise Exception("Network timeout")
            return {"stdout": "Success", "stderr": "", "exit_code": 0}
        
        mock_linux_host.execute = intermittent_network
        
        # Deploy with retry
        results = orchestrator.deploy(
            manifest,
            [mock_linux_host],
            max_retries=3,
            retry_on_failure=True
        )
        
        # Should eventually succeed
        assert len(results) == 1
        assert results[0].status == "success"
    
    def test_corrupted_package_handling(
        self,
        orchestrator,
        tmp_usb_a,
        mock_linux_host
    ):
        """Test handling of corrupted package files."""
        # Corrupt a package file
        packages_dir = tmp_usb_a / "packages"
        corrupted_package = packages_dir / "nginx-1.24.0.tar.gz"
        corrupted_package.write_bytes(b"corrupted data")
        
        from src.manifest import ManifestValidationError
        
        # Should detect corruption during validation
        with pytest.raises(ManifestValidationError, match="checksum mismatch"):
            orchestrator.validate_packages(tmp_usb_a)
    
    def test_signature_verification_failure(
        self,
        orchestrator,
        tmp_usb_a,
        invalid_key_pair
    ):
        """Test handling of signature verification failure."""
        _, wrong_public_key = invalid_key_pair
        
        from src.manifest import SignatureError
        
        # Should reject manifest with wrong key
        with pytest.raises(SignatureError):
            orchestrator.import_manifest(tmp_usb_a, wrong_public_key)
    
    def test_usb_b_not_available(
        self,
        orchestrator,
        signed_usb_a,
        mock_linux_host,
        valid_key_pair
    ):
        """Test handling when USB-B is not available during export."""
        usb_a_path, public_key = signed_usb_a
        private_key, _ = valid_key_pair
        
        manifest = orchestrator.import_manifest(usb_a_path, public_key)
        results = orchestrator.deploy(manifest, [mock_linux_host])
        evidence = orchestrator.collect_evidence(results)
        report = orchestrator.generate_report(results, evidence)
        
        signed_evidence = evidence.sign(private_key)
        signed_report = report.sign(private_key)
        
        # Attempt export to non-existent path
        from pathlib import Path
        non_existent_usb = Path("/nonexistent/usb")
        
        from src.transport import USBNotFoundError
        
        with pytest.raises(USBNotFoundError):
            orchestrator.export_to_usb(non_existent_usb, signed_report, signed_evidence)
    
    def test_deployment_timeout_handling(
        self,
        orchestrator,
        signed_usb_a,
        mock_linux_host
    ):
        """Test handling of deployment timeout."""
        usb_a_path, public_key = signed_usb_a
        manifest = orchestrator.import_manifest(usb_a_path, public_key)
        
        # Simulate slow deployment
        def slow_deployment(*args, **kwargs):
            time.sleep(10)
            return {"stdout": "", "stderr": "", "exit_code": 0}
        
        mock_linux_host.execute = slow_deployment
        
        from src.orchestrator import DeploymentTimeoutError
        
        with pytest.raises(DeploymentTimeoutError):
            orchestrator.deploy(
                manifest,
                [mock_linux_host],
                timeout_seconds=2
            )


@pytest.mark.e2e
@pytest.mark.slow
class TestRollbackWorkflow:
    """Test complete rollback workflow."""
    
    def test_rollback_after_deployment(
        self,
        orchestrator,
        signed_usb_a,
        mock_linux_host
    ):
        """Test rollback workflow after successful deployment."""
        usb_a_path, public_key = signed_usb_a
        
        # Initial deployment
        manifest = orchestrator.import_manifest(usb_a_path, public_key)
        deployment_results = orchestrator.deploy(manifest, [mock_linux_host])
        
        assert deployment_results[0].status == "success"
        deployment_id = deployment_results[0].deployment_id
        
        # Execute rollback
        rollback_result = orchestrator.rollback(mock_linux_host, deployment_id)
        
        assert rollback_result.status == "success"
        assert rollback_result.deployment_id == deployment_id
    
    def test_rollback_multi_host(
        self,
        orchestrator,
        signed_usb_a,
        mixed_hosts
    ):
        """Test rollback across multiple hosts."""
        usb_a_path, public_key = signed_usb_a
        
        # Deploy to all hosts
        manifest = orchestrator.import_manifest(usb_a_path, public_key)
        deployment_results = orchestrator.deploy(manifest, mixed_hosts)
        
        deployment_id = deployment_results[0].deployment_id
        
        # Rollback all hosts
        rollback_results = orchestrator.rollback_all(mixed_hosts, deployment_id)
        
        assert len(rollback_results) == len(mixed_hosts)
        assert all(r.status == "success" for r in rollback_results)
    
    def test_partial_rollback(
        self,
        orchestrator,
        signed_usb_a,
        mock_linux_host,
        mock_windows_host
    ):
        """Test partial rollback when one host fails."""
        usb_a_path, public_key = signed_usb_a
        
        # Deploy
        manifest = orchestrator.import_manifest(usb_a_path, public_key)
        hosts = [mock_linux_host, mock_windows_host]
        deployment_results = orchestrator.deploy(manifest, hosts)
        
        deployment_id = deployment_results[0].deployment_id
        
        # Make Windows rollback fail
        from unittest.mock import Mock
        mock_windows_host.rollback = Mock(side_effect=Exception("Rollback failed"))
        
        # Attempt rollback
        rollback_results = orchestrator.rollback_all(hosts, deployment_id)
        
        # Linux should succeed, Windows should fail
        assert rollback_results[0].status == "success"
        assert rollback_results[1].status == "failure"


@pytest.mark.e2e
@pytest.mark.slow
class TestDashboardIntegration:
    """Test dashboard integration and import."""
    
    def test_dashboard_import_report(
        self,
        orchestrator,
        signed_usb_a,
        tmp_usb_b,
        mock_linux_host,
        valid_key_pair
    ):
        """Test that dashboard can import and parse report from USB-B."""
        usb_a_path, public_key = signed_usb_a
        private_key, _ = valid_key_pair
        
        # Full workflow
        manifest = orchestrator.import_manifest(usb_a_path, public_key)
        results = orchestrator.deploy(manifest, [mock_linux_host])
        evidence = orchestrator.collect_evidence(results)
        report = orchestrator.generate_report(results, evidence)
        
        signed_evidence = evidence.sign(private_key)
        signed_report = report.sign(private_key)
        
        orchestrator.export_to_usb(tmp_usb_b, signed_report, signed_evidence)
        
        # Simulate dashboard import
        from src.dashboard_import import DashboardImporter
        
        importer = DashboardImporter()
        imported_data = importer.import_from_usb(tmp_usb_b, public_key)
        
        assert imported_data.report is not None
        assert imported_data.evidence is not None
        assert importer.verify_signatures(imported_data, public_key)
    
    def test_dashboard_visualize_evidence(
        self,
        orchestrator,
        signed_usb_a,
        tmp_usb_b,
        mixed_hosts,
        valid_key_pair
    ):
        """Test dashboard evidence visualization."""
        usb_a_path, public_key = signed_usb_a
        private_key, _ = valid_key_pair
        
        # Deploy to multiple hosts
        manifest = orchestrator.import_manifest(usb_a_path, public_key)
        results = orchestrator.deploy(manifest, mixed_hosts)
        evidence = orchestrator.collect_evidence(results)
        report = orchestrator.generate_report(results, evidence)
        
        signed_evidence = evidence.sign(private_key)
        signed_report = report.sign(private_key)
        
        orchestrator.export_to_usb(tmp_usb_b, signed_report, signed_evidence)
        
        # Dashboard should be able to create visualizations
        from src.dashboard_import import DashboardImporter
        
        importer = DashboardImporter()
        imported_data = importer.import_from_usb(tmp_usb_b, public_key)
        
        # Generate visualizations
        viz_data = importer.generate_visualizations(imported_data)
        
        assert viz_data.deployment_timeline is not None
        assert viz_data.host_status_summary is not None
        assert viz_data.package_distribution is not None
    
    def test_dashboard_chain_of_custody_view(
        self,
        orchestrator,
        signed_usb_a,
        tmp_usb_b,
        mock_linux_host,
        valid_key_pair
    ):
        """Test dashboard chain-of-custody visualization."""
        usb_a_path, public_key = signed_usb_a
        private_key, _ = valid_key_pair
        
        # Full workflow
        manifest = orchestrator.import_manifest(usb_a_path, public_key)
        results = orchestrator.deploy(manifest, [mock_linux_host])
        evidence = orchestrator.collect_evidence(results)
        
        # Add custody events
        evidence.add_custody_event("exported_to_usb_b", "kiosk")
        
        report = orchestrator.generate_report(results, evidence)
        signed_evidence = evidence.sign(private_key)
        signed_report = report.sign(private_key)
        
        orchestrator.export_to_usb(tmp_usb_b, signed_report, signed_evidence)
        
        # Dashboard should display chain of custody
        from src.dashboard_import import DashboardImporter
        
        importer = DashboardImporter()
        imported_data = importer.import_from_usb(tmp_usb_b, public_key)
        
        chain = importer.get_chain_of_custody(imported_data.evidence)
        
        assert len(chain) > 0
        assert any(event['event'] == "exported_to_usb_b" for event in chain)


@pytest.mark.e2e
@pytest.mark.slow
class TestSecurityWorkflow:
    """Test security-focused end-to-end workflows."""
    
    def test_tampered_manifest_detection(
        self,
        orchestrator,
        tmp_usb_a,
        valid_key_pair
    ):
        """Test detection of tampered manifest."""
        _, public_key = valid_key_pair
        
        # Tamper with manifest after signing
        manifest_file = tmp_usb_a / "manifest.yaml"
        manifest_content = manifest_file.read_text()
        tampered_content = manifest_content.replace("test-deployment", "tampered-deployment")
        manifest_file.write_text(tampered_content)
        
        from src.manifest import SignatureError
        
        # Should detect tampering
        with pytest.raises(SignatureError, match="Invalid signature"):
            orchestrator.import_manifest(tmp_usb_a, public_key)
    
    def test_evidence_tampering_detection(
        self,
        orchestrator,
        signed_usb_a,
        mock_linux_host,
        valid_key_pair
    ):
        """Test detection of tampered evidence."""
        usb_a_path, public_key = signed_usb_a
        private_key, _ = valid_key_pair
        
        # Normal workflow
        manifest = orchestrator.import_manifest(usb_a_path, public_key)
        results = orchestrator.deploy(manifest, [mock_linux_host])
        evidence = orchestrator.collect_evidence(results)
        signed_evidence = evidence.sign(private_key)
        
        # Tamper with evidence
        signed_evidence.status = "failure"
        
        from src.evidence import EvidenceVerifier
        
        verifier = EvidenceVerifier()
        
        # Should detect tampering
        with pytest.raises(Exception, match="signature"):
            verifier.verify_signature(signed_evidence, public_key)
    
    def test_audit_chain_integrity(
        self,
        orchestrator,
        signed_usb_a,
        tmp_usb_b,
        mock_linux_host,
        valid_key_pair
    ):
        """Test audit chain integrity throughout workflow."""
        usb_a_path, public_key = signed_usb_a
        private_key, _ = valid_key_pair
        
        # Full workflow with audit logging
        manifest = orchestrator.import_manifest(usb_a_path, public_key)
        results = orchestrator.deploy(manifest, [mock_linux_host])
        evidence = orchestrator.collect_evidence(results)
        
        # Add audit events
        evidence.add_custody_event("manifest_imported", "kiosk")
        evidence.add_custody_event("deployment_completed", "kiosk")
        evidence.add_custody_event("evidence_collected", "kiosk")
        
        signed_evidence = evidence.sign(private_key)
        report = orchestrator.generate_report(results, evidence)
        signed_report = report.sign(private_key)
        
        orchestrator.export_to_usb(tmp_usb_b, signed_report, signed_evidence)
        
        # Verify audit chain integrity
        from src.evidence import EvidenceVerifier
        
        verifier = EvidenceVerifier()
        assert verifier.verify_custody_chain(signed_evidence)
