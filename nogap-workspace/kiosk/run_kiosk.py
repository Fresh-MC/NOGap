#!/usr/bin/env python3
"""
NOGap Kiosk Mode - Main Entrypoint Script

This script bootstraps the kiosk environment and orchestrates air-gapped
update deployment to LAN endpoints.

Responsibilities:
1. Load configuration from config/kiosk.yaml
2. Load trusted Ed25519 keys from config/trusted_keys.json
3. Initialize secure data directories with proper permissions
4. Parse command-line arguments
5. Execute requested operations (import, deploy, report, etc.)
6. Start orchestrator for deployment operations

Usage:
    python run_kiosk.py --import-usb /media/USB-A
    python run_kiosk.py --deploy-all
    python run_kiosk.py --deploy --target 192.168.1.100
    python run_kiosk.py --report
"""

import argparse
import logging
import os
import sys
from pathlib import Path
from typing import Optional

# Add src to Python path
KIOSK_ROOT = Path(__file__).parent.resolve()
sys.path.insert(0, str(KIOSK_ROOT / "src"))

from src.config_loader import load_config, load_trusted_keys
from src.orchestrator import KioskOrchestrator

# Import Stage 6 orchestration
from src.orchestrator import (
    DeploymentOrchestrator,
    OrchestratorConfig,
    DeploymentEvent,
    EventType
)

from src.reporter import KioskReporter
from src.db_manager import DatabaseManager

# Import Stage 3 USB import module
from src.usb_import import (
    USBImporter as AtomicUSBImporter,
    USBImportError,
    USBMountError,
    USBManifestNotFoundError,
    USBHashMismatchError,
    USBSignatureVerificationError,
    USBAlreadyImportedError
)

# Import Stage 4 host management module
from src.hosts import (
    HostManager,
    HostError,
    HostCSVImportError,
    HostDatabaseError,
    HostValidationError,
    HostConnectivityError
)

# Import Stage 8 evidence collection module
from src.evidence import (
    EvidenceCollector,
    EvidenceConfig,
    VerificationMode,
    generate_summary,
    verify_all_evidence
)

# Import Stage 9 evidence export module
from src.exporter import (
    EvidenceExporter,
    USBExporter,
    ExportConfig,
    CompressionFormat,
    SignatureAlgorithm
)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger("kiosk")


def ensure_secure_directories() -> None:
    """
    Create necessary directories with secure permissions.
    
    Ensures that:
    - data/ exists with 0700 permissions (owner only)
    - kiosk_reports/ exists with 0755 permissions
    - usb/ exists with 0755 permissions
    """
    secure_dirs = {
        KIOSK_ROOT / "data": 0o700,              # Strict: DB and sensitive data
        KIOSK_ROOT / "kiosk_reports": 0o755,     # Reports can be read by others
        KIOSK_ROOT / "usb": 0o755,               # Imported packages
    }
    
    for dir_path, mode in secure_dirs.items():
        dir_path.mkdir(parents=True, exist_ok=True)
        
        # Set permissions (Unix-like systems)
        if hasattr(os, 'chmod'):
            try:
                os.chmod(dir_path, mode)
                logger.debug(f"Set permissions {oct(mode)} on {dir_path}")
            except Exception as e:
                logger.warning(f"Could not set permissions on {dir_path}: {e}")
        else:
            logger.debug(f"Permission setting not supported on this platform for {dir_path}")


def setup_logging(verbose: bool = False) -> None:
    """
    Configure logging based on verbosity level.
    
    Args:
        verbose: If True, enable DEBUG level logging
    """
    level = logging.DEBUG if verbose else logging.INFO
    logger.setLevel(level)
    
    # Also update root logger
    logging.getLogger().setLevel(level)
    
    # Add file handler for persistent logging
    log_dir = KIOSK_ROOT / "kiosk_reports"
    log_dir.mkdir(exist_ok=True)
    
    log_file = log_dir / "kiosk.log"
    file_handler = logging.FileHandler(log_file)
    file_handler.setLevel(level)
    file_handler.setFormatter(
        logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
    )
    logger.addHandler(file_handler)
    
    logger.info("=" * 60)
    logger.info("NOGap Kiosk Mode Starting")
    logger.info("=" * 60)


def import_usb_authority(usb_path: str, config: dict, trusted_keys: dict, dry_run: bool = False) -> bool:
    """
    Import and verify authority pack from USB media using atomic verification.
    
    This function uses the new atomic USB import flow (Stage 3):
    1. Detect manifest.yaml and signature at mount path
    2. Copy files to temporary directory
    3. Compute and verify SHA-256 hash against manifest.root_hash
    4. Verify Ed25519 signature using trusted_keys.json
    5. Atomically move verified pack to data/policy_packs/<id>/<version>
    6. Update registry in SQLite database
    
    Args:
        usb_path: Path to USB mount point or drive
        config: Loaded configuration dictionary
        trusted_keys: Trusted Ed25519 public keys (not used - reads from config file)
        dry_run: If True, verify only without importing (not yet implemented)
    
    Returns:
        True if import successful, False otherwise
    """
    logger.info("=" * 60)
    logger.info(f"USB IMPORT: {usb_path}")
    logger.info("=" * 60)
    
    try:
        # Initialize atomic USB importer
        importer = AtomicUSBImporter(
            data_dir=str(KIOSK_ROOT / "data" / "policy_packs"),
            trusted_keys_path=str(KIOSK_ROOT / "config" / "trusted_keys.json"),
            db_path=str(KIOSK_ROOT / "data" / "registry.db"),
            verbose=logger.level <= logging.DEBUG
        )
        
        # Perform atomic import
        logger.info("Starting atomic import verification...")
        result = importer.import_from_usb(usb_path)
        
        # Log success
        logger.info("=" * 60)
        logger.info("✓ IMPORT SUCCESSFUL")
        logger.info("=" * 60)
        logger.info(f"  Pack ID:  {result['pack_id']}")
        logger.info(f"  Version:  {result['version']}")
        logger.info(f"  Location: {result['path']}")
        logger.info("=" * 60)
        
        print(f"\n✓ SUCCESS: {result['message']}")
        print(f"  Pack ID:  {result['pack_id']}")
        print(f"  Version:  {result['version']}")
        print(f"  Location: {result['path']}\n")
        
        return True
    
    except USBMountError as e:
        logger.error(f"✗ USB Mount Error: {e}")
        print(f"\n✗ USB MOUNT ERROR: {e}\n")
        print("Troubleshooting:")
        print("  - Verify USB drive is properly inserted")
        print("  - Check USB mount path is correct")
        print("  - Ensure you have read permissions\n")
        return False
    
    except USBManifestNotFoundError as e:
        logger.error(f"✗ Manifest Not Found: {e}")
        print(f"\n✗ MANIFEST NOT FOUND: {e}\n")
        print("Troubleshooting:")
        print("  - Ensure manifest.yaml exists at USB root")
        print("  - Ensure manifest.yaml.sig exists at USB root")
        print("  - Verify policy pack is properly prepared\n")
        return False
    
    except USBHashMismatchError as e:
        logger.error(f"✗ Hash Mismatch: {e}")
        print(f"\n✗ HASH VERIFICATION FAILED: {e}\n")
        print("SECURITY WARNING:")
        print("  - Policy pack contents do NOT match manifest")
        print("  - Pack may be corrupted or tampered with")
        print("  - DO NOT deploy this policy pack")
        print("  - Contact security team immediately\n")
        return False
    
    except (USBSignatureVerificationError, USBAlreadyImportedError) as e:
        error_type = "Signature Verification" if isinstance(e, USBSignatureVerificationError) else "Already Imported"
        logger.error(f"✗ {error_type} Error: {e}")
        print(f"\n✗ {error_type.upper()} ERROR: {e}\n")
        
        if isinstance(e, USBSignatureVerificationError):
            print("SECURITY WARNING:")
            print("  - Manifest signature is INVALID")
            print("  - Policy pack is NOT from a trusted source")
            print("  - DO NOT deploy this policy pack")
            print("  - Verify signer key is in trusted_keys.json\n")
        else:
            print("Note: This policy pack version is already in the system.\n")
        
        return False
    
    except USBImportError as e:
        logger.error(f"✗ Import Error: {e}")
        print(f"\n✗ IMPORT ERROR: {e}\n")
        return False
    
    except Exception as e:
        logger.error(f"✗ Unexpected Exception: {e}", exc_info=True)
        print(f"\n✗ UNEXPECTED ERROR: {e}\n")
        print("Please check kiosk.log for details.\n")
        return False


def deploy_updates(target: Optional[str], config: dict, trusted_keys: dict, dry_run: bool = False) -> bool:
    """
    Deploy updates to endpoint(s).
    
    Args:
        target: Specific target hostname/IP, or None for all endpoints
        config: Loaded configuration dictionary
        trusted_keys: Trusted Ed25519 public keys
        dry_run: If True, simulate deployment without applying changes
    
    Returns:
        True if deployment successful, False otherwise
    """
    logger.info(f"Deploying updates to: {target if target else 'all endpoints'}")
    
    try:
        # Initialize database
        db_manager = DatabaseManager(KIOSK_ROOT / "data" / "kiosk.db")
        
        # Create orchestrator
        orchestrator = KioskOrchestrator(
            config=config,
            trusted_keys=trusted_keys,
            db_manager=db_manager,
            package_dir=KIOSK_ROOT / "usb"
        )
        
        # Execute deployment
        if target:
            result = orchestrator.deploy_to_target(target, dry_run=dry_run)
        else:
            result = orchestrator.deploy_to_all(dry_run=dry_run)
        
        if result['success']:
            logger.info(f"✓ Deployment completed successfully")
            logger.info(f"  Succeeded: {result['succeeded_count']}")
            logger.info(f"  Failed: {result['failed_count']}")
            return True
        else:
            logger.error(f"✗ Deployment failed: {result.get('error', 'Unknown error')}")
            return False
            
    except Exception as e:
        logger.error(f"Exception during deployment: {e}", exc_info=True)
        return False


def generate_report(config: dict) -> bool:
    """
    Generate compliance and deployment status report.
    
    Args:
        config: Loaded configuration dictionary
    
    Returns:
        True if report generation successful, False otherwise
    """
    logger.info("Generating compliance report...")
    
    try:
        db_manager = DatabaseManager(KIOSK_ROOT / "data" / "kiosk.db")
        reporter = KioskReporter(
            db_manager=db_manager,
            report_dir=KIOSK_ROOT / "kiosk_reports"
        )
        
        report_path = reporter.generate_compliance_report()
        logger.info(f"✓ Report generated: {report_path}")
        return True
        
    except Exception as e:
        logger.error(f"Exception during report generation: {e}", exc_info=True)
        return False


def show_status(config: dict) -> bool:
    """
    Display current deployment status and statistics.
    
    Args:
        config: Loaded configuration dictionary
    
    Returns:
        True if status retrieved successfully, False otherwise
    """
    logger.info("Retrieving deployment status...")
    
    try:
        db_manager = DatabaseManager(KIOSK_ROOT / "data" / "kiosk.db")
        reporter = KioskReporter(
            db_manager=db_manager,
            report_dir=KIOSK_ROOT / "kiosk_reports"
        )
        
        status = reporter.get_deployment_status()
        
        print("\n" + "=" * 60)
        print("KIOSK DEPLOYMENT STATUS")
        print("=" * 60)
        print(f"Total Endpoints: {status['total_endpoints']}")
        print(f"Up-to-date: {status['up_to_date']}")
        print(f"Pending Updates: {status['pending_updates']}")
        print(f"Failed: {status['failed']}")
        print(f"Last Updated: {status['last_update_time']}")
        print("=" * 60 + "\n")
        
        return True
        
    except Exception as e:
        logger.error(f"Exception retrieving status: {e}", exc_info=True)
        return False


def import_hosts_from_csv(csv_file: str) -> bool:
    """
    Import hosts from CSV file (Stage 4).
    
    Args:
        csv_file: Path to CSV file
        
    Returns:
        True if import successful, False otherwise
    """
    logger.info("=" * 60)
    logger.info(f"HOST IMPORT: {csv_file}")
    logger.info("=" * 60)
    
    try:
        # Initialize host manager
        host_manager = HostManager(db_path=str(KIOSK_ROOT / "data" / "hosts.db"))
        
        # Import hosts from CSV
        logger.info("Starting CSV import...")
        imported_hosts = host_manager.import_hosts_csv(csv_file)
        
        # Log success
        logger.info("=" * 60)
        logger.info("✓ IMPORT SUCCESSFUL")
        logger.info("=" * 60)
        logger.info(f"  Imported: {len(imported_hosts)} hosts")
        logger.info("=" * 60)
        
        print(f"\n✓ SUCCESS: Imported {len(imported_hosts)} hosts\n")
        print("Imported hosts:")
        for host in imported_hosts:
            print(f"  • {host['hostname']:20} {host['ip']:15} {host['os']:10} "
                  f"{host['connection_type']:8} port {host['port']}")
        print(f"\nHosts saved to: data/hosts.db")
        print(f"\nNext steps:")
        print(f"  1. List hosts:  python run_kiosk.py --list-hosts")
        print(f"  2. Test hosts:  python run_kiosk.py --test-hosts\n")
        
        return True
    
    except HostCSVImportError as e:
        logger.error(f"✗ CSV Import Error: {e}")
        print(f"\n✗ CSV IMPORT ERROR: {e}\n")
        print("Troubleshooting:")
        print("  - Check CSV file exists and is readable")
        print("  - Verify CSV format (hostname,ip,os,connection-type,port,username,auth-method)")
        print("  - See docs/HOST_MANAGEMENT.md for details\n")
        return False
    
    except HostValidationError as e:
        logger.error(f"✗ Validation Error: {e}")
        print(f"\n✗ VALIDATION ERROR: {e}\n")
        print("Troubleshooting:")
        print("  - Check data format (IP addresses, port numbers)")
        print("  - Valid OS: linux, windows, macos, unix, other")
        print("  - Valid connection types: ssh, winrm, auto\n")
        return False
    
    except HostDatabaseError as e:
        logger.error(f"✗ Database Error: {e}")
        print(f"\n✗ DATABASE ERROR: {e}\n")
        print("Troubleshooting:")
        print("  - Check disk space and permissions")
        print("  - Verify data/ directory is writable\n")
        return False
    
    except Exception as e:
        logger.error(f"✗ Unexpected Exception: {e}", exc_info=True)
        print(f"\n✗ UNEXPECTED ERROR: {e}\n")
        return False


def list_all_hosts() -> bool:
    """
    List all hosts in inventory (Stage 4).
    
    Returns:
        True if successful, False otherwise
    """
    logger.info("Listing all hosts...")
    
    try:
        # Initialize host manager
        host_manager = HostManager(db_path=str(KIOSK_ROOT / "data" / "hosts.db"))
        
        # Get all hosts
        hosts = host_manager.get_hosts()
        
        if not hosts:
            print("\nNo hosts found in inventory.")
            print("Import hosts with: python run_kiosk.py --import-hosts <csv_file>\n")
            return True
        
        # Display hosts
        print(f"\n{'='*70}")
        print(f"  HOST INVENTORY")
        print(f"{'='*70}\n")
        print(f"Total hosts: {len(hosts)}\n")
        
        # Count by status
        reachable_count = sum(1 for h in hosts if h.get('reachable', 0) == 1)
        unreachable_count = len(hosts) - reachable_count
        
        print(f"Reachable:   {reachable_count}")
        print(f"Unreachable: {unreachable_count}\n")
        
        # Table header
        print(f"{'HOSTNAME':<20} {'IP ADDRESS':<15} {'OS':<10} {'TYPE':<8} {'PORT':<6} {'STATUS':<12}")
        print(f"{'-'*20} {'-'*15} {'-'*10} {'-'*8} {'-'*6} {'-'*12}")
        
        # Display hosts
        sorted_hosts = sorted(hosts, key=lambda h: h['hostname'])
        for host in sorted_hosts:
            hostname = host['hostname'][:20]
            ip = host['ip'][:15]
            os_type = host['os'][:10]
            conn_type = host['connection_type'][:8]
            port = str(host['port'])[:6]
            
            reachable = host.get('reachable', 0)
            status = "✓ Reachable" if reachable else "✗ Unknown"
            
            print(f"{hostname:<20} {ip:<15} {os_type:<10} {conn_type:<8} {port:<6} {status:<12}")
        
        print(f"\nDatabase: data/hosts.db\n")
        
        return True
    
    except HostDatabaseError as e:
        logger.error(f"Database error: {e}")
        print(f"\nDatabase error: {e}\n")
        return False
    
    except Exception as e:
        logger.error(f"Unexpected error: {e}", exc_info=True)
        print(f"\nUnexpected error: {e}\n")
        return False


def test_host_connectivity(deep_check: bool = False) -> bool:
    """
    Test connectivity to all hosts (Stage 4).
    
    Args:
        deep_check: Perform deep SSH/WinRM checks
        
    Returns:
        True if all hosts reachable, False otherwise
    """
    logger.info("=" * 60)
    logger.info(f"TESTING HOST CONNECTIVITY")
    logger.info("=" * 60)
    
    try:
        # Initialize host manager
        host_manager = HostManager(db_path=str(KIOSK_ROOT / "data" / "hosts.db"))
        
        # Get all hosts
        hosts = host_manager.get_hosts()
        
        if not hosts:
            print("\nNo hosts found in inventory.")
            print("Import hosts with: python run_kiosk.py --import-hosts <csv_file>\n")
            return True
        
        print(f"\n{'='*70}")
        print(f"  TESTING HOST CONNECTIVITY")
        print(f"{'='*70}\n")
        
        if deep_check:
            print("Mode: Deep check (SSH/WinRM authentication test)\n")
        else:
            print("Mode: TCP connectivity test\n")
        
        print(f"Testing {len(hosts)} hosts...\n")
        
        # Test all hosts
        results = host_manager.test_all_hosts(deep_check=deep_check)
        
        # Display results
        print(f"{'='*70}")
        print(f"  CONNECTIVITY TEST RESULTS")
        print(f"{'='*70}\n")
        
        reachable_count = 0
        unreachable_count = 0
        
        sorted_results = sorted(results.items(), key=lambda x: x[0])
        
        for hostname, (reachable, status, runner) in sorted_results:
            status_icon = "✓" if reachable else "✗"
            status_text = "REACHABLE" if reachable else "UNREACHABLE"
            
            if reachable:
                reachable_count += 1
                print(f"{status_icon} {hostname:<20} {status_text:<12} [{runner}]")
            else:
                unreachable_count += 1
                print(f"{status_icon} {hostname:<20} {status_text:<12}")
                print(f"   → {status}")
        
        # Summary
        print(f"\n{'='*70}")
        print(f"  SUMMARY")
        print(f"{'='*70}\n")
        print(f"Total hosts:      {len(hosts)}")
        print(f"Reachable:        {reachable_count}")
        print(f"Unreachable:      {unreachable_count}\n")
        
        if unreachable_count == 0:
            print("✓ All hosts are reachable!\n")
            logger.info("✓ All hosts reachable")
            return True
        else:
            print(f"⚠ {unreachable_count} host(s) unreachable. Check network connectivity.\n")
            logger.warning(f"{unreachable_count} host(s) unreachable")
            return False
    
    except HostDatabaseError as e:
        logger.error(f"Database error: {e}")
        print(f"\nDatabase error: {e}\n")
        return False
    
    except Exception as e:
        logger.error(f"Unexpected error: {e}", exc_info=True)
        print(f"\nUnexpected error: {e}\n")
        return False


def push_policy_parallel(args: argparse.Namespace) -> bool:
    """
    Push policy using Stage 6 parallel orchestrator.
    
    Args:
        args: Parsed command-line arguments
        
    Returns:
        True if deployment succeeded, False otherwise
    """
    logger.info("=" * 70)
    logger.info("Stage 6: Parallel Policy Deployment")
    logger.info("=" * 70)
    
    # Validate required arguments
    if not args.policy_id:
        logger.error("--push requires --policy-id to be specified")
        return False
    
    # Find policy pack
    policy_path = KIOSK_ROOT / "data" / "policies" / args.policy_id
    if not policy_path.exists():
        logger.error(f"Policy pack not found: {args.policy_id}")
        logger.error(f"  Searched in: {policy_path}")
        return False
    
    manifest_path = policy_path / "manifest.yaml"
    if not manifest_path.exists():
        logger.error(f"Manifest not found in policy pack: {manifest_path}")
        return False
    
    policy_pack = {
        'id': args.policy_id,
        'path': str(policy_path),
        'manifest': str(manifest_path)
    }
    
    logger.info(f"Policy Pack: {args.policy_id}")
    logger.info(f"  Path: {policy_pack['path']}")
    logger.info("")
    
    # Load hosts from inventory
    try:
        host_manager = HostManager()
        hosts = host_manager.list_hosts()
        
        if not hosts:
            logger.error("No hosts in inventory. Use --import-hosts to add hosts.")
            return False
        
        # Filter by group if specified
        if args.group:
            hosts = [h for h in hosts if h.get('group') == args.group]
            if not hosts:
                logger.error(f"No hosts found in group: {args.group}")
                return False
            logger.info(f"Filtered to group '{args.group}': {len(hosts)} host(s)")
        
        logger.info(f"Target Hosts: {len(hosts)}")
        for host in hosts[:10]:  # Show first 10
            logger.info(f"  - {host['hostname']} ({host.get('ip', 'N/A')})")
        if len(hosts) > 10:
            logger.info(f"  ... and {len(hosts) - 10} more")
        logger.info("")
        
    except Exception as e:
        logger.error(f"Failed to load hosts: {e}")
        return False
    
    # Create orchestrator configuration
    config = OrchestratorConfig(
        concurrency=args.concurrency,
        per_host_timeout=args.timeout,
        retries=args.retries,
        retry_delay=args.retry_delay,
        backoff_multiplier=2.0,
        output_dir=str(KIOSK_ROOT / "data" / "tmp"),
        reports_dir=str(KIOSK_ROOT / "kiosk_reports"),
        nogap_cli_binary=args.cli_binary
    )
    
    logger.info("Configuration:")
    logger.info(f"  Concurrency: {config.concurrency}")
    logger.info(f"  Per-host timeout: {config.per_host_timeout}s")
    logger.info(f"  Retries: {config.retries}")
    logger.info(f"  Retry delay: {config.retry_delay}s")
    logger.info(f"  Backoff multiplier: {config.backoff_multiplier}x")
    logger.info("")
    
    # Get credentials
    ssh_key_path = args.ssh_key or os.environ.get('NOGAP_SSH_KEY')
    winrm_password = args.winrm_password or os.environ.get('NOGAP_WINRM_PASSWORD')
    
    if not ssh_key_path:
        logger.warning("No SSH key specified (use --ssh-key or NOGAP_SSH_KEY)")
    
    if not winrm_password:
        logger.warning("No WinRM password specified (use --winrm-password or NOGAP_WINRM_PASSWORD)")
    
    logger.info("")
    
    # Create orchestrator
    orchestrator = DeploymentOrchestrator(
        config=config,
        ssh_key_path=ssh_key_path,
        winrm_password=winrm_password
    )
    
    # Start deployment
    logger.info("Starting parallel deployment...")
    logger.info("")
    
    try:
        results = orchestrator.deploy(hosts, policy_pack)
        
        # Print summary
        logger.info("")
        logger.info("=" * 70)
        logger.info("Deployment Summary")
        logger.info("=" * 70)
        
        success_count = sum(1 for r in results.values() if r.success)
        failed_count = len(results) - success_count
        
        logger.info(f"Total Hosts: {len(results)}")
        logger.info(f"Succeeded: {success_count}")
        logger.info(f"Failed: {failed_count}")
        logger.info("")
        
        # Print individual results
        for hostname, result in results.items():
            if result.success:
                logger.info(f"✓ {hostname}: SUCCESS ({result.duration_seconds:.1f}s, attempts={result.attempts})")
            else:
                logger.error(f"✗ {hostname}: FAILED - {result.error_message}")
        
        logger.info("")
        
        # Get final state
        state = orchestrator.get_state()
        logger.info(f"Final State: {state['completed']} completed, {state['failed']} failed")
        logger.info("")
        
        return failed_count == 0
        
    except KeyboardInterrupt:
        logger.warning("\nDeployment interrupted by user")
        return False
    except Exception as e:
        logger.error(f"Deployment failed: {e}", exc_info=True)
        return False


def verify_evidence_artifacts() -> bool:
    """
    Verify all collected evidence artifacts (Stage 8).
    
    Returns:
        True if all evidence is valid, False otherwise
    """
    logger.info("=" * 70)
    logger.info("Evidence Verification (Stage 8)")
    logger.info("=" * 70)
    
    kiosk_reports_dir = KIOSK_ROOT / "data" / "kiosk_reports"
    
    if not kiosk_reports_dir.exists():
        logger.error(f"Reports directory not found: {kiosk_reports_dir}")
        return False
    
    try:
        # Run verification
        all_valid, errors = verify_all_evidence(
            kiosk_reports_dir=str(kiosk_reports_dir)
        )
        
        # Print results
        logger.info("")
        if all_valid:
            logger.info("✅ All evidence verified successfully")
            logger.info("")
            return True
        else:
            logger.error(f"❌ Verification failed for {len(errors)} host(s):")
            for error in errors:
                logger.error(f"  - {error}")
            logger.info("")
            return False
            
    except Exception as e:
        logger.error(f"Evidence verification failed: {e}", exc_info=True)
        return False


def generate_evidence_summary() -> bool:
    """
    Generate evidence summary report (Stage 8).
    
    Returns:
        True if summary generated successfully, False otherwise
    """
    logger.info("=" * 70)
    logger.info("Evidence Summary Generation (Stage 8)")
    logger.info("=" * 70)
    
    kiosk_reports_dir = KIOSK_ROOT / "data" / "kiosk_reports"
    
    try:
        summary = generate_summary(
            kiosk_reports_dir=str(kiosk_reports_dir)
        )
        
        # Print summary
        logger.info("")
        logger.info("Summary Statistics:")
        logger.info(f"  Total Hosts: {summary.total_hosts}")
        logger.info(f"  Successful: {summary.successful}")
        logger.info(f"  Failed: {summary.failed}")
        logger.info(f"  Compliant: {summary.compliant}")
        logger.info(f"  Warning: {summary.warning}")
        logger.info(f"  Non-Compliant: {summary.non_compliant}")
        logger.info(f"  Average Score: {summary.average_score:.2f}")
        logger.info("")
        logger.info(f"Summary written to: {kiosk_reports_dir}/summary.json")
        logger.info("")
        
        return True
        
    except Exception as e:
        logger.error(f"Summary generation failed: {e}", exc_info=True)
        return False


def export_evidence_to_usb(usb_path: str, config: dict) -> bool:
    """
    Export evidence to USB-B device (Stage 9).
    
    Args:
        usb_path: Path to USB-B mount point (e.g., /media/USB-B)
        config: Kiosk configuration dictionary
        
    Returns:
        True if export succeeded, False otherwise
    """
    logger.info("=" * 70)
    logger.info("Evidence Export to USB-B (Stage 9)")
    logger.info("=" * 70)
    
    kiosk_reports_dir = KIOSK_ROOT / "data" / "kiosk_reports"
    output_dir = KIOSK_ROOT / "data" / "export_staging"
    
    # Create export config
    export_config = ExportConfig(
        source_dir=str(kiosk_reports_dir),
        output_dir=str(output_dir),
        kiosk_private_key=str(KIOSK_ROOT / "config" / "kiosk_private_key.pem"),
        kiosk_id=config.get("kiosk_id", "unknown-kiosk"),
        compression_level=3,
        verify_signatures=True
    )
    
    try:
        # Verify USB mount
        logger.info(f"Verifying USB-B mount: {usb_path}")
        usb_mount = Path(usb_path)
        if not usb_mount.exists():
            logger.error(f"USB mount not found: {usb_path}")
            return False
        
        # Create exporter
        exporter = EvidenceExporter(export_config)
        
        # Create evidence pack
        logger.info("Creating evidence pack...")
        result = exporter.create_evidence_pack()
        
        if not result.success:
            logger.error(f"Failed to create evidence pack: {result.error}")
            return False
        
        logger.info(f"Evidence pack created: {result.pack_path}")
        logger.info(f"  Size: {result.pack_size / (1024 * 1024):.2f} MB")
        logger.info(f"  Hash: {result.pack_hash}")
        logger.info(f"  Duration: {result.duration_seconds:.2f}s")
        
        # Write to USB
        logger.info(f"Writing to USB-B: {usb_path}")
        usb_result = exporter.export_to_usb(usb_path)
        
        if not usb_result.success:
            logger.error(f"Failed to write to USB: {usb_result.error}")
            return False
        
        logger.info("✅ Evidence successfully exported to USB-B")
        logger.info(f"  Pack: {usb_result.pack_path}")
        logger.info(f"  Signature: {usb_result.signature_path}")
        logger.info(f"  Manifest: {usb_result.manifest_path}")
        logger.info("")
        logger.info("⚠️  Please safely eject USB-B before removing")
        logger.info("")
        
        return True
        
    except Exception as e:
        logger.error(f"Evidence export failed: {e}", exc_info=True)
        return False


def parse_arguments() -> argparse.Namespace:
    """
    Parse command-line arguments.
    
    Returns:
        Parsed arguments namespace
    """
    parser = argparse.ArgumentParser(
        description="NOGap Kiosk Mode - Air-Gapped LAN Push Orchestrator",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Stage 3: USB Import
  python run_kiosk.py --import-usb /media/USB-A
  
  # Stage 4: Host Management
  python run_kiosk.py --import-hosts hosts.csv
  python run_kiosk.py --list-hosts
  python run_kiosk.py --test-hosts
  python run_kiosk.py --test-hosts --deep-check
  
  # Deployment
  python run_kiosk.py --deploy-all
  python run_kiosk.py --deploy --target 192.168.1.100
  
  # Stage 6: Parallel Deployment
  python run_kiosk.py --push --policy-id security-baseline-v1 --concurrency 10
  python run_kiosk.py --push --policy-id security-baseline-v1 --group production
  
  # Status & Reports
  python run_kiosk.py --report
  python run_kiosk.py --status
        """
    )
    
    # Stage 3: USB Import
    parser.add_argument(
        '--import-usb',
        metavar='PATH',
        help='Import authority pack from USB path'
    )
    
    # Stage 4: Host Management
    parser.add_argument(
        '--import-hosts',
        metavar='CSV_FILE',
        help='Import hosts from CSV file'
    )
    parser.add_argument(
        '--list-hosts',
        action='store_true',
        help='List all hosts in inventory'
    )
    parser.add_argument(
        '--test-hosts',
        action='store_true',
        help='Test connectivity to all hosts'
    )
    parser.add_argument(
        '--deep-check',
        action='store_true',
        help='Perform deep connectivity checks (SSH/WinRM authentication)'
    )
    
    # Deployment
    parser.add_argument(
        '--deploy-all',
        action='store_true',
        help='Deploy updates to all configured endpoints'
    )
    parser.add_argument(
        '--deploy',
        action='store_true',
        help='Deploy to specific endpoint (requires --target)'
    )
    parser.add_argument(
        '--target',
        metavar='HOST',
        help='Target hostname or IP address'
    )
    
    # Stage 6: Parallel Deployment (Orchestrator)
    parser.add_argument(
        '--push',
        action='store_true',
        help='Push policy to hosts using parallel orchestrator (Stage 6)'
    )
    parser.add_argument(
        '--policy-id',
        metavar='POLICY_ID',
        help='Policy pack ID to deploy (required for --push)'
    )
    parser.add_argument(
        '--concurrency',
        type=int,
        default=10,
        help='Number of parallel deployments (default: 10)'
    )
    parser.add_argument(
        '--group',
        metavar='GROUP',
        help='Deploy only to hosts in specified group'
    )
    parser.add_argument(
        '--retries',
        type=int,
        default=3,
        help='Number of retry attempts (default: 3)'
    )
    parser.add_argument(
        '--retry-delay',
        type=float,
        default=5.0,
        help='Initial retry delay in seconds (default: 5.0)'
    )
    parser.add_argument(
        '--timeout',
        type=int,
        default=600,
        help='Per-host timeout in seconds (default: 600)'
    )
    parser.add_argument(
        '--ssh-key',
        metavar='PATH',
        help='SSH private key path (or use NOGAP_SSH_KEY environment variable)'
    )
    parser.add_argument(
        '--winrm-password',
        metavar='PASSWORD',
        help='WinRM password (or use NOGAP_WINRM_PASSWORD environment variable)'
    )
    parser.add_argument(
        '--cli-binary',
        metavar='PATH',
        default='nogap-cli',
        help='Path to nogap-cli binary (default: nogap-cli)'
    )
    
    # Reports & Status
    parser.add_argument(
        '--report',
        action='store_true',
        help='Generate compliance report'
    )
    parser.add_argument(
        '--status',
        action='store_true',
        help='Show current deployment status'
    )
    
    # Stage 8: Evidence Verification
    parser.add_argument(
        '--verify-evidence',
        action='store_true',
        help='Verify all collected evidence artifacts (Stage 8)'
    )
    parser.add_argument(
        '--generate-summary',
        action='store_true',
        help='Generate evidence summary report (Stage 8)'
    )
    parser.add_argument(
        '--export-usb',
        metavar='USB_PATH',
        help='Export evidence to USB-B device (Stage 9)'
    )
    
    # Options
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='Simulate operations without making changes'
    )
    parser.add_argument(
        '--config',
        metavar='PATH',
        default=str(KIOSK_ROOT / "config" / "kiosk.yaml"),
        help='Path to kiosk.yaml (default: config/kiosk.yaml)'
    )
    parser.add_argument(
        '--verbose', '-v',
        action='store_true',
        help='Enable verbose logging'
    )
    
    return parser.parse_args()


def main() -> int:
    """
    Main entrypoint for kiosk orchestrator.
    
    Returns:
        Exit code (0 for success, 1 for failure)
    """
    args = parse_arguments()
    
    # Setup logging
    setup_logging(verbose=args.verbose)
    
    # Ensure secure directories exist
    ensure_secure_directories()
    
    # Load configuration
    try:
        config = load_config(args.config)
        logger.info(f"Loaded configuration from {args.config}")
    except Exception as e:
        logger.error(f"Failed to load configuration: {e}")
        return 1
    
    # Load trusted keys
    try:
        keys_path = KIOSK_ROOT / "config" / "trusted_keys.json"
        trusted_keys = load_trusted_keys(keys_path)
        logger.info(f"Loaded {len(trusted_keys.get('keys', []))} trusted key(s)")
    except Exception as e:
        logger.error(f"Failed to load trusted keys: {e}")
        return 1
    
    # Execute requested operation
    success = True
    
    # Stage 3: USB Import
    if args.import_usb:
        success = import_usb_authority(args.import_usb, config, trusted_keys, args.dry_run)
    
    # Stage 4: Host Management
    elif args.import_hosts:
        success = import_hosts_from_csv(args.import_hosts)
    
    elif args.list_hosts:
        success = list_all_hosts()
    
    elif args.test_hosts:
        success = test_host_connectivity(deep_check=args.deep_check)
    
    # Deployment
    elif args.deploy_all or args.deploy:
        if args.deploy and not args.target:
            logger.error("--deploy requires --target to be specified")
            return 1
        target = args.target if args.deploy else None
        success = deploy_updates(target, config, trusted_keys, args.dry_run)
    
    # Stage 6: Parallel deployment
    elif args.push:
        success = push_policy_parallel(args)
    
    # Reports & Status
    elif args.report:
        success = generate_report(config)
    
    elif args.status:
        success = show_status(config)
    
    # Stage 8: Evidence Verification
    elif args.verify_evidence:
        success = verify_evidence_artifacts()
    
    elif args.generate_summary:
        success = generate_evidence_summary()
    
    # Stage 9: Evidence Export
    elif args.export_usb:
        success = export_evidence_to_usb(args.export_usb, config)
    
    else:
        logger.error("No operation specified. Use --help for usage information.")
        return 1
    
    # Log completion status
    if success:
        logger.info("=" * 60)
        logger.info("Operation completed successfully")
        logger.info("=" * 60)
        return 0
    else:
        logger.error("=" * 60)
        logger.error("Operation failed")
        logger.error("=" * 60)
        return 1


if __name__ == "__main__":
    sys.exit(main())
