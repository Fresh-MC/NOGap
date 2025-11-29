"""
Deployment Orchestrator for NOGap Kiosk

This module provides parallel deployment orchestration with worker pool management,
retry logic, event tracking, and comprehensive error handling.

Author: NOGap Team
Stage: 6 - Parallel Execution Engine (Orchestrator & Worker Pool)
"""

import os
import json
import time
import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Dict, Optional, Any, Callable
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from queue import Queue
from enum import Enum

# Import Stage 5 runners
from .runners import SSHRunner, WinRMRunner, Runner
from .runners import (
    RunnerConnectionError, RunnerAuthenticationError,
    RunnerTimeoutError, RunnerExecutionError, RunnerFileTransferError
)

# Import Stage 7 staging helpers
from .stage import StagingHelper, StagingConfig, TransferMethod, PrivilegeMode

# Import Stage 8 evidence collection
from .evidence import EvidenceCollector, EvidenceConfig, VerificationMode

# Legacy imports for compatibility
from .config_loader import get_enabled_endpoints, get_endpoint_by_name

logger = logging.getLogger(__name__)


# ============================================================================
# Event System
# ============================================================================

class EventType(Enum):
    """Event types for deployment tracking"""
    DEPLOYMENT_STARTED = "deployment_started"
    DEPLOYMENT_COMPLETED = "deployment_completed"
    DEPLOYMENT_FAILED = "deployment_failed"
    
    HOST_STARTED = "host_started"
    HOST_COMPLETED = "host_completed"
    HOST_FAILED = "host_failed"
    HOST_RETRY = "host_retry"
    
    CONNECTIVITY_TEST = "connectivity_test"
    STAGING_PREPARED = "staging_prepared"
    FILES_COPIED = "files_copied"
    COMMAND_EXECUTED = "command_executed"
    RESULTS_FETCHED = "results_fetched"
    CLEANUP_COMPLETED = "cleanup_completed"
    
    # Stage 8: Evidence Collection
    EVIDENCE_COLLECTION = "evidence_collection"
    EVIDENCE_VERIFIED = "evidence_verified"
    EVIDENCE_VERIFICATION_FAILED = "evidence_verification_failed"
    
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


@dataclass
class DeploymentEvent:
    """Structured event for deployment tracking"""
    event_type: EventType
    timestamp: str
    hostname: str = ""
    policy_id: str = ""
    message: str = ""
    details: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization"""
        data = asdict(self)
        data['event_type'] = self.event_type.value
        return data
    
    def to_json(self) -> str:
        """Convert to JSON string"""
        return json.dumps(self.to_dict(), indent=2)


# ============================================================================
# Deployment Result
# ============================================================================

@dataclass
class DeploymentResult:
    """Result of a single host deployment"""
    hostname: str
    success: bool
    start_time: str
    end_time: str
    duration_seconds: float
    policy_id: str
    attempts: int = 1
    error_message: str = ""
    error_type: str = ""
    stdout: str = ""
    stderr: str = ""
    report_path: str = ""
    signature_path: str = ""
    events: List[DeploymentEvent] = field(default_factory=list)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary"""
        data = asdict(self)
        data['events'] = [e.to_dict() for e in self.events]
        return data
    
    def to_json(self) -> str:
        """Convert to JSON"""
        return json.dumps(self.to_dict(), indent=2)


# ============================================================================
# Orchestrator Configuration
# ============================================================================

@dataclass
class OrchestratorConfig:
    """Configuration for deployment orchestrator"""
    concurrency: int = 10
    per_host_timeout: int = 600  # seconds
    retries: int = 3
    retry_delay: float = 5.0  # seconds
    backoff_multiplier: float = 2.0  # exponential backoff
    max_retry_delay: float = 300.0  # max delay between retries
    
    # Paths
    output_dir: str = "data/tmp"
    reports_dir: str = "kiosk_reports"
    
    # CLI binary and manifest
    nogap_cli_binary: str = "nogap-cli"  # Path to nogap-cli binary
    
    # Event queue
    event_queue_size: int = 10000
    
    def validate(self):
        """Validate configuration"""
        if self.concurrency < 1:
            raise ValueError("concurrency must be >= 1")
        if self.per_host_timeout < 1:
            raise ValueError("per_host_timeout must be >= 1")
        if self.retries < 0:
            raise ValueError("retries must be >= 0")
        if self.retry_delay < 0:
            raise ValueError("retry_delay must be >= 0")
        if self.backoff_multiplier < 1.0:
            raise ValueError("backoff_multiplier must be >= 1.0")


# ============================================================================
# Deployment Worker
# ============================================================================

class DeploymentWorker:
    """Worker for deploying policy to a single host"""
    
    def __init__(self, host: Dict, policy_pack: Dict, config: OrchestratorConfig,
                 event_queue: Queue, ssh_key_path: str = None, 
                 winrm_password: str = None):
        """
        Initialize deployment worker.
        
        Args:
            host: Host dictionary from Stage 4 inventory
            policy_pack: Policy pack metadata with path
            config: Orchestrator configuration
            event_queue: Queue for emitting events
            ssh_key_path: SSH key path for SSH connections
            winrm_password: Password for WinRM connections
        """
        self.host = host
        self.policy_pack = policy_pack
        self.config = config
        self.event_queue = event_queue
        self.ssh_key_path = ssh_key_path
        self.winrm_password = winrm_password
        
        self.hostname = host.get('hostname', 'unknown')
        self.policy_id = policy_pack.get('id', 'unknown')
        
        # Create output directory for this host
        self.output_dir = Path(config.output_dir) / self.hostname
        self.output_dir.mkdir(parents=True, exist_ok=True)
        
        # Events for this deployment
        self.events: List[DeploymentEvent] = []
        
        # Create Stage 7 staging helper
        staging_config = StagingConfig(
            nogap_cli_binary=config.nogap_cli_binary,
            remote_staging_dir="/tmp/nogap_staging",  # OS-adjusted automatically
            transfer_method=TransferMethod.AUTO,
            privilege_mode=PrivilegeMode.NONE,
            cleanup_on_success=True,
            cleanup_on_failure=False,
            verify_binary=True,
            transfer_timeout=config.per_host_timeout // 2,
            execution_timeout=config.per_host_timeout
        )
        self.staging_helper = StagingHelper(staging_config)
        
        # Create Stage 8 evidence collector
        evidence_config = EvidenceConfig(
            kiosk_reports_dir=str(Path(config.output_dir).parent / "kiosk_reports"),
            verification_mode=VerificationMode.BOTH,
            host_keys_dir=str(Path(config.output_dir).parent / "host_keys"),
            ephemeral_keys_dir=str(Path(config.output_dir).parent / "ephemeral_keys"),
            db_path=str(Path(config.output_dir).parent / "kiosk_reports" / "evidence.db"),
            compute_score=True,
            verify_hash=True,
            verify_signature=True,
            collect_logs=True,
            fail_on_verification_error=False  # Non-fatal for deployment
        )
        self.evidence_collector = EvidenceCollector(evidence_config)
        
        self.logger = logging.getLogger(f"{__name__}.{self.hostname}")
    
    def _emit_event(self, event_type: EventType, message: str = "",
                    details: Dict = None, error: str = None):
        """Emit a deployment event"""
        event = DeploymentEvent(
            event_type=event_type,
            timestamp=datetime.utcnow().isoformat(),
            hostname=self.hostname,
            policy_id=self.policy_id,
            message=message,
            details=details or {},
            error=error
        )
        
        self.events.append(event)
        
        try:
            self.event_queue.put_nowait(event)
        except:
            # Queue full, log warning
            self.logger.warning("Event queue full, event dropped")
    
    def _create_runner(self) -> Runner:
        """Create appropriate runner based on connection type"""
        connection_type = self.host.get('connection_type', 'ssh').lower()
        
        if connection_type == 'ssh':
            return SSHRunner(
                self.host,
                timeout=self.config.per_host_timeout,
                ssh_key_path=self.ssh_key_path,
                verbose=False
            )
        elif connection_type == 'winrm':
            return WinRMRunner(
                self.host,
                timeout=self.config.per_host_timeout,
                password=self.winrm_password,
                use_ssl=True,
                verbose=False
            )
        else:
            raise ValueError(f"Unsupported connection type: {connection_type}")
    
    def _test_connectivity(self, runner: Runner) -> bool:
        """Test connectivity to host"""
        self._emit_event(
            EventType.CONNECTIVITY_TEST,
            f"Testing connectivity to {self.hostname}"
        )
        
        try:
            runner.connect()
            
            # Test with simple command
            result = runner.execute('echo "connectivity test"')
            
            if result.success:
                self._emit_event(
                    EventType.CONNECTIVITY_TEST,
                    f"Connectivity test passed for {self.hostname}",
                    details={'stdout': result.stdout}
                )
                return True
            else:
                self._emit_event(
                    EventType.ERROR,
                    f"Connectivity test failed for {self.hostname}",
                    error=result.stderr
                )
                return False
                
        except Exception as e:
            self._emit_event(
                EventType.ERROR,
                f"Connectivity test error for {self.hostname}",
                error=str(e)
            )
            return False
    
    def _prepare_staging(self, runner: Runner) -> Optional[str]:
        """Prepare remote staging directory"""
        self._emit_event(
            EventType.STAGING_PREPARED,
            f"Preparing staging directory on {self.hostname}"
        )
        
        try:
            result = runner.prepare_staging()
            
            if result.success:
                staging_path = result.metadata.get('staging_path')
                
                self._emit_event(
                    EventType.STAGING_PREPARED,
                    f"Staging prepared: {staging_path}",
                    details={'staging_path': staging_path}
                )
                
                return staging_path
            else:
                self._emit_event(
                    EventType.ERROR,
                    "Failed to prepare staging directory",
                    error=result.stderr
                )
                return None
                
        except Exception as e:
            self._emit_event(
                EventType.ERROR,
                "Error preparing staging directory",
                error=str(e)
            )
            return None
    
    def _copy_files(self, runner: Runner, staging_path: str) -> bool:
        """Copy nogap-cli binary and manifest to remote host"""
        self._emit_event(
            EventType.FILES_COPIED,
            f"Copying files to {self.hostname}"
        )
        
        try:
            # Get manifest path from policy pack
            policy_path = Path(self.policy_pack.get('path', ''))
            manifest_path = policy_path / 'manifest.yaml'
            
            if not manifest_path.exists():
                self._emit_event(
                    EventType.ERROR,
                    "Manifest file not found",
                    error=f"Path: {manifest_path}"
                )
                return False
            
            # Get nogap-cli binary path
            cli_binary = Path(self.config.nogap_cli_binary)
            if not cli_binary.exists():
                self._emit_event(
                    EventType.ERROR,
                    "nogap-cli binary not found",
                    error=f"Path: {cli_binary}"
                )
                return False
            
            # Copy files
            files_to_copy = [str(cli_binary), str(manifest_path)]
            result = runner.copy_files(files_to_copy, staging_path)
            
            if result.success:
                self._emit_event(
                    EventType.FILES_COPIED,
                    f"Files copied successfully",
                    details={
                        'files_copied': result.metadata.get('files_copied', 0),
                        'bytes_transferred': result.metadata.get('bytes_transferred', 0)
                    }
                )
                return True
            else:
                self._emit_event(
                    EventType.ERROR,
                    "Failed to copy files",
                    error=result.stderr
                )
                return False
                
        except Exception as e:
            self._emit_event(
                EventType.ERROR,
                "Error copying files",
                error=str(e)
            )
            return False
    
    def _execute_deployment(self, runner: Runner, staging_path: str) -> Optional[str]:
        """Execute nogap-cli apply command"""
        self._emit_event(
            EventType.COMMAND_EXECUTED,
            f"Executing deployment on {self.hostname}"
        )
        
        try:
            # Build command based on OS
            is_windows = self.host.get('os', 'linux').lower() == 'windows'
            
            if is_windows:
                cli_binary = f"{staging_path}\\nogap-cli.exe"
                manifest = f"{staging_path}\\manifest.yaml"
                command = f"{cli_binary} apply --auto --manifest {manifest}"
            else:
                cli_binary = f"{staging_path}/nogap-cli"
                manifest = f"{staging_path}/manifest.yaml"
                
                # Make binary executable
                chmod_result = runner.execute(f"chmod +x {cli_binary}")
                if not chmod_result.success:
                    self._emit_event(
                        EventType.WARNING,
                        "Failed to chmod nogap-cli binary",
                        error=chmod_result.stderr
                    )
                
                command = f"{cli_binary} apply --auto --manifest {manifest}"
            
            # Execute deployment
            result = runner.execute(command, timeout=self.config.per_host_timeout)
            
            # Save stdout/stderr to files
            stdout_file = self.output_dir / 'stdout.txt'
            stderr_file = self.output_dir / 'stderr.txt'
            
            stdout_file.write_text(result.stdout)
            stderr_file.write_text(result.stderr)
            
            if result.success:
                self._emit_event(
                    EventType.COMMAND_EXECUTED,
                    "Deployment command completed successfully",
                    details={
                        'exit_code': result.exit_code,
                        'stdout_path': str(stdout_file),
                        'stderr_path': str(stderr_file)
                    }
                )
                return result.stdout
            else:
                self._emit_event(
                    EventType.ERROR,
                    "Deployment command failed",
                    error=f"Exit code: {result.exit_code}",
                    details={
                        'stderr': result.stderr,
                        'stdout': result.stdout
                    }
                )
                return None
                
        except Exception as e:
            self._emit_event(
                EventType.ERROR,
                "Error executing deployment",
                error=str(e)
            )
            return None
    
    def _fetch_results(self, runner: Runner, staging_path: str) -> bool:
        """Fetch deployment report and signature"""
        self._emit_event(
            EventType.RESULTS_FETCHED,
            f"Fetching results from {self.hostname}"
        )
        
        try:
            # Determine remote paths based on OS
            is_windows = self.host.get('os', 'linux').lower() == 'windows'
            
            if is_windows:
                remote_report = "C:\\Temp\\nogap\\report.json"
                remote_sig = "C:\\Temp\\nogap\\report.sig"
            else:
                remote_report = "/tmp/nogap/report.json"
                remote_sig = "/tmp/nogap/report.sig"
            
            # Fetch files
            result = runner.fetch_files(
                [remote_report, remote_sig],
                str(self.output_dir)
            )
            
            if result.success:
                report_file = self.output_dir / 'report.json'
                sig_file = self.output_dir / 'report.sig'
                
                self._emit_event(
                    EventType.RESULTS_FETCHED,
                    "Results fetched successfully",
                    details={
                        'report_path': str(report_file),
                        'signature_path': str(sig_file),
                        'files_fetched': result.metadata.get('files_fetched', 0)
                    }
                )
                return True
            else:
                self._emit_event(
                    EventType.WARNING,
                    "Failed to fetch results (may not exist)",
                    error=result.stderr
                )
                return False
                
        except Exception as e:
            self._emit_event(
                EventType.WARNING,
                "Error fetching results",
                error=str(e)
            )
            return False
    
    def _collect_evidence(self, runner: Runner, staging_path: str):
        """Collect and verify evidence (Stage 8)"""
        self._emit_event(
            EventType.EVIDENCE_COLLECTION,
            f"Collecting evidence from {self.hostname}"
        )
        
        try:
            # Determine remote paths
            is_windows = self.host.get('os', 'linux').lower() == 'windows'
            
            if is_windows:
                remote_report = str(Path(staging_path) / "report.json")
                remote_sig = str(Path(staging_path) / "report.sig")
                remote_log = str(Path(staging_path) / "apply.log")
            else:
                remote_report = f"{staging_path}/report.json"
                remote_sig = f"{staging_path}/report.sig"
                remote_log = f"{staging_path}/apply.log"
            
            # Collect evidence
            evidence = self.evidence_collector.collect_evidence(
                hostname=self.hostname,
                remote_report_path=remote_report,
                remote_signature_path=remote_sig,
                remote_log_path=remote_log,
                runner=runner
            )
            
            # Emit event with results
            if evidence.is_valid():
                self._emit_event(
                    EventType.EVIDENCE_VERIFIED,
                    "Evidence collected and verified",
                    details={
                        'score': evidence.score,
                        'status': evidence.status.value,
                        'hash_valid': evidence.hash_valid,
                        'signature_valid': evidence.signature_valid
                    }
                )
            else:
                self._emit_event(
                    EventType.EVIDENCE_VERIFICATION_FAILED,
                    "Evidence verification failed",
                    error=', '.join(evidence.verification_errors),
                    details={
                        'score': evidence.score,
                        'hash_valid': evidence.hash_valid,
                        'signature_valid': evidence.signature_valid
                    }
                )
                
        except Exception as e:
            self._emit_event(
                EventType.WARNING,
                "Error collecting evidence (non-critical)",
                error=str(e)
            )
    
    def _cleanup(self, runner: Runner, staging_path: str):
        """Cleanup remote staging directory"""
        self._emit_event(
            EventType.CLEANUP_COMPLETED,
            f"Cleaning up staging on {self.hostname}"
        )
        
        try:
            result = runner.cleanup(staging_path)
            
            if result.success:
                self._emit_event(
                    EventType.CLEANUP_COMPLETED,
                    "Cleanup completed successfully"
                )
            else:
                self._emit_event(
                    EventType.WARNING,
                    "Cleanup failed (non-critical)",
                    error=result.stderr
                )
                
        except Exception as e:
            self._emit_event(
                EventType.WARNING,
                "Error during cleanup (non-critical)",
                error=str(e)
            )
    
    def deploy(self) -> DeploymentResult:
        """
        Execute full deployment workflow.
        
        Returns:
            DeploymentResult with deployment outcome
        """
        start_time = datetime.utcnow()
        start_time_str = start_time.isoformat()
        
        self._emit_event(
            EventType.HOST_STARTED,
            f"Starting deployment to {self.hostname}",
            details={'policy_id': self.policy_id}
        )
        
        runner = None
        staging_path = None
        
        try:
            # Create runner
            runner = self._create_runner()
            
            # Step 1: Test connectivity
            if not self._test_connectivity(runner):
                raise RunnerConnectionError("Connectivity test failed", host=self.host)
            
            # Step 2: Prepare staging
            staging_path = self._prepare_staging(runner)
            if not staging_path:
                raise RunnerExecutionError("Failed to prepare staging", host=self.host)
            
            # Step 3: Copy files
            if not self._copy_files(runner, staging_path):
                raise RunnerFileTransferError("Failed to copy files", host=self.host)
            
            # Step 4: Execute deployment
            stdout = self._execute_deployment(runner, staging_path)
            if stdout is None:
                raise RunnerExecutionError("Deployment command failed", host=self.host)
            
            # Step 5: Fetch results
            self._fetch_results(runner, staging_path)
            
            # Step 6: Collect evidence (Stage 8)
            self._collect_evidence(runner, staging_path)
            
            # Step 7: Cleanup
            if staging_path:
                self._cleanup(runner, staging_path)
            
            # Success
            end_time = datetime.utcnow()
            duration = (end_time - start_time).total_seconds()
            
            self._emit_event(
                EventType.HOST_COMPLETED,
                f"Deployment to {self.hostname} completed successfully",
                details={'duration_seconds': duration}
            )
            
            return DeploymentResult(
                hostname=self.hostname,
                success=True,
                start_time=start_time_str,
                end_time=end_time.isoformat(),
                duration_seconds=duration,
                policy_id=self.policy_id,
                stdout=stdout or "",
                report_path=str(self.output_dir / 'report.json'),
                signature_path=str(self.output_dir / 'report.sig'),
                events=self.events
            )
            
        except RunnerConnectionError as e:
            error_msg = f"Connection error: {e.message}"
            error_type = "RunnerConnectionError"
            
        except RunnerAuthenticationError as e:
            error_msg = f"Authentication error: {e.message}"
            error_type = "RunnerAuthenticationError"
            
        except RunnerTimeoutError as e:
            error_msg = f"Timeout error: {e.message}"
            error_type = "RunnerTimeoutError"
            
        except RunnerExecutionError as e:
            error_msg = f"Execution error: {e.message}"
            error_type = "RunnerExecutionError"
            
        except RunnerFileTransferError as e:
            error_msg = f"File transfer error: {e.message}"
            error_type = "RunnerFileTransferError"
            
        except Exception as e:
            error_msg = f"Unexpected error: {str(e)}"
            error_type = type(e).__name__
        
        # Failure path
        end_time = datetime.utcnow()
        duration = (end_time - start_time).total_seconds()
        
        self._emit_event(
            EventType.HOST_FAILED,
            f"Deployment to {self.hostname} failed",
            error=error_msg
        )
        
        # Try to cleanup even on failure
        if runner and staging_path:
            try:
                self._cleanup(runner, staging_path)
            except:
                pass
        
        # Close runner
        if runner:
            try:
                runner.disconnect()
            except:
                pass
        
        return DeploymentResult(
            hostname=self.hostname,
            success=False,
            start_time=start_time_str,
            end_time=end_time.isoformat(),
            duration_seconds=duration,
            policy_id=self.policy_id,
            error_message=error_msg,
            error_type=error_type,
            events=self.events
        )


# ============================================================================
# Deployment Orchestrator
# ============================================================================

class DeploymentOrchestrator:
    """
    Orchestrator for parallel policy deployment.
    
    Features:
    - ThreadPool-based parallel execution
    - Automatic retry with exponential backoff
    - Structured event emission
    - Per-host output capture
    - Progress tracking
    - Configurable concurrency and timeouts
    """
    
    def __init__(self, config: OrchestratorConfig = None,
                 ssh_key_path: str = None, winrm_password: str = None):
        """
        Initialize deployment orchestrator.
        
        Args:
            config: Orchestrator configuration
            ssh_key_path: SSH key path for SSH connections
            winrm_password: Password for WinRM connections
        """
        self.config = config or OrchestratorConfig()
        self.config.validate()
        
        self.ssh_key_path = ssh_key_path
        self.winrm_password = winrm_password
        
        # Event queue for real-time tracking
        self.event_queue = Queue(maxsize=self.config.event_queue_size)
        
        # In-memory state for web UI
        self.state = {
            'total_hosts': 0,
            'completed': 0,
            'failed': 0,
            'in_progress': 0,
            'results': {},  # hostname -> DeploymentResult
            'start_time': None,
            'end_time': None
        }
        self.state_lock = threading.Lock()
        
        # Create directories
        Path(self.config.output_dir).mkdir(parents=True, exist_ok=True)
        Path(self.config.reports_dir).mkdir(parents=True, exist_ok=True)
        
        self.logger = logging.getLogger(__name__)
    
    def _emit_event(self, event_type: EventType, message: str = "",
                    details: Dict = None):
        """Emit orchestrator-level event"""
        event = DeploymentEvent(
            event_type=event_type,
            timestamp=datetime.utcnow().isoformat(),
            message=message,
            details=details or {}
        )
        
        try:
            self.event_queue.put_nowait(event)
        except:
            self.logger.warning("Event queue full, event dropped")
    
    def _deploy_with_retry(self, host: Dict, policy_pack: Dict) -> DeploymentResult:
        """
        Deploy to single host with retry logic.
        
        Args:
            host: Host dictionary
            policy_pack: Policy pack metadata
            
        Returns:
            DeploymentResult
        """
        hostname = host.get('hostname', 'unknown')
        attempts = 0
        last_result = None
        
        while attempts < self.config.retries + 1:
            attempts += 1
            
            if attempts > 1:
                # Exponential backoff
                delay = min(
                    self.config.retry_delay * (self.config.backoff_multiplier ** (attempts - 2)),
                    self.config.max_retry_delay
                )
                
                self._emit_event(
                    EventType.HOST_RETRY,
                    f"Retrying {hostname} (attempt {attempts}/{self.config.retries + 1})",
                    details={'delay_seconds': delay, 'attempt': attempts}
                )
                
                self.logger.info(f"Retrying {hostname} after {delay}s (attempt {attempts})")
                time.sleep(delay)
            
            # Create worker and deploy
            worker = DeploymentWorker(
                host=host,
                policy_pack=policy_pack,
                config=self.config,
                event_queue=self.event_queue,
                ssh_key_path=self.ssh_key_path,
                winrm_password=self.winrm_password
            )
            
            result = worker.deploy()
            result.attempts = attempts
            last_result = result
            
            if result.success:
                return result
            
            self.logger.warning(
                f"Deployment to {hostname} failed (attempt {attempts}): {result.error_message}"
            )
        
        # All retries exhausted
        return last_result
    
    def _update_state(self, hostname: str, result: DeploymentResult, 
                     in_progress_delta: int = 0):
        """Update in-memory state"""
        with self.state_lock:
            self.state['results'][hostname] = result
            
            if result.success:
                self.state['completed'] += 1
            else:
                self.state['failed'] += 1
            
            self.state['in_progress'] += in_progress_delta
    
    def deploy(self, hosts: List[Dict], policy_pack: Dict) -> Dict[str, DeploymentResult]:
        """
        Deploy policy pack to multiple hosts in parallel.
        
        Args:
            hosts: List of host dictionaries from Stage 4 inventory
            policy_pack: Policy pack metadata with 'id', 'path', etc.
            
        Returns:
            Dictionary mapping hostname to DeploymentResult
        """
        if not hosts:
            self.logger.warning("No hosts provided for deployment")
            return {}
        
        start_time = datetime.utcnow()
        
        # Initialize state
        with self.state_lock:
            self.state['total_hosts'] = len(hosts)
            self.state['completed'] = 0
            self.state['failed'] = 0
            self.state['in_progress'] = 0
            self.state['results'] = {}
            self.state['start_time'] = start_time.isoformat()
            self.state['end_time'] = None
        
        # Emit deployment started event
        self._emit_event(
            EventType.DEPLOYMENT_STARTED,
            f"Starting deployment to {len(hosts)} hosts",
            details={
                'policy_id': policy_pack.get('id'),
                'total_hosts': len(hosts),
                'concurrency': self.config.concurrency
            }
        )
        
        self.logger.info(
            f"Starting deployment of policy {policy_pack.get('id')} "
            f"to {len(hosts)} hosts with concurrency={self.config.concurrency}"
        )
        
        results = {}
        
        # Execute deployments in parallel
        with ThreadPoolExecutor(max_workers=self.config.concurrency) as executor:
            # Submit all deployment tasks
            future_to_host = {
                executor.submit(self._deploy_with_retry, host, policy_pack): host
                for host in hosts
            }
            
            # Update in-progress count
            with self.state_lock:
                self.state['in_progress'] = len(future_to_host)
            
            # Process completed deployments
            for future in as_completed(future_to_host):
                host = future_to_host[future]
                hostname = host.get('hostname', 'unknown')
                
                try:
                    result = future.result()
                    results[hostname] = result
                    
                    # Update state
                    self._update_state(hostname, result, in_progress_delta=-1)
                    
                    if result.success:
                        self.logger.info(
                            f"✓ {hostname} deployed successfully "
                            f"(attempts={result.attempts}, duration={result.duration_seconds:.1f}s)"
                        )
                    else:
                        self.logger.error(
                            f"✗ {hostname} deployment failed after {result.attempts} attempts: "
                            f"{result.error_message}"
                        )
                        
                except Exception as e:
                    self.logger.error(f"Unexpected error deploying to {hostname}: {e}")
                    
                    # Create failure result
                    result = DeploymentResult(
                        hostname=hostname,
                        success=False,
                        start_time=start_time.isoformat(),
                        end_time=datetime.utcnow().isoformat(),
                        duration_seconds=0,
                        policy_id=policy_pack.get('id', 'unknown'),
                        error_message=str(e),
                        error_type=type(e).__name__
                    )
                    
                    results[hostname] = result
                    self._update_state(hostname, result, in_progress_delta=-1)
        
        # Finalize state
        end_time = datetime.utcnow()
        duration = (end_time - start_time).total_seconds()
        
        with self.state_lock:
            self.state['end_time'] = end_time.isoformat()
        
        # Emit deployment completed event
        success_count = sum(1 for r in results.values() if r.success)
        failed_count = len(results) - success_count
        
        self._emit_event(
            EventType.DEPLOYMENT_COMPLETED,
            f"Deployment completed: {success_count} succeeded, {failed_count} failed",
            details={
                'total_hosts': len(hosts),
                'succeeded': success_count,
                'failed': failed_count,
                'duration_seconds': duration
            }
        )
        
        self.logger.info(
            f"Deployment completed in {duration:.1f}s: "
            f"{success_count} succeeded, {failed_count} failed"
        )
        
        # Save summary report
        self._save_summary_report(results, policy_pack, duration)
        
        return results
    
    def _save_summary_report(self, results: Dict[str, DeploymentResult],
                            policy_pack: Dict, duration: float):
        """Save deployment summary report"""
        try:
            timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
            report_file = Path(self.config.reports_dir) / f"deployment_{timestamp}.json"
            
            summary = {
                'policy_id': policy_pack.get('id'),
                'policy_version': policy_pack.get('version'),
                'timestamp': datetime.utcnow().isoformat(),
                'duration_seconds': duration,
                'total_hosts': len(results),
                'succeeded': sum(1 for r in results.values() if r.success),
                'failed': sum(1 for r in results.values() if not r.success),
                'results': {
                    hostname: result.to_dict()
                    for hostname, result in results.items()
                }
            }
            
            report_file.write_text(json.dumps(summary, indent=2))
            
            self.logger.info(f"Summary report saved to {report_file}")
            
        except Exception as e:
            self.logger.error(f"Failed to save summary report: {e}")
    
    def get_state(self) -> Dict:
        """Get current deployment state (for web UI)"""
        with self.state_lock:
            return dict(self.state)
    
    def get_events(self, timeout: float = 0.1) -> List[DeploymentEvent]:
        """
        Get events from queue (non-blocking).
        
        Args:
            timeout: Timeout for getting events
            
        Returns:
            List of events
        """
        events = []
        
        while not self.event_queue.empty():
            try:
                event = self.event_queue.get(timeout=timeout)
                events.append(event)
            except:
                break
        
        return events


# ============================================================================
# Legacy KioskOrchestrator (Compatibility Layer)
# ============================================================================

class KioskOrchestrator:
    """Legacy orchestrator for backward compatibility (deprecated - use DeploymentOrchestrator)"""
    
    def __init__(
        self,
        config: Dict[str, Any],
        trusted_keys: Dict[str, Any],
        db_manager,
        package_dir: Path
    ):
        """
        Initialize legacy orchestrator.
        
        Args:
            config: Configuration dictionary
            trusted_keys: Trusted keys configuration
            db_manager: Database manager instance
            package_dir: Directory containing packages to deploy
        """
        self.config = config
        self.trusted_keys = trusted_keys
        self.db_manager = db_manager
        self.package_dir = Path(package_dir)
        self.deployment_config = config.get('deployment', {})
    
    def get_enabled_endpoints(self) -> List[Dict[str, Any]]:
        """Get list of enabled endpoints from configuration"""
        return get_enabled_endpoints(self.config)
    
    def select_strategy(self, endpoint: Dict[str, Any]) -> str:
        """
        Select deployment strategy based on endpoint platform.
        
        Args:
            endpoint: Endpoint configuration
        
        Returns:
            Strategy name ('ssh' or 'winrm')
        """
        protocol = endpoint.get('protocol', '').lower()
        platform = endpoint.get('platform', '').lower()
        
        if protocol == 'winrm' or platform == 'windows':
            return 'winrm'
        else:
            return 'ssh'
    
    def deploy_to_target(
        self,
        target_name: str,
        dry_run: bool = False
    ) -> Dict[str, Any]:
        """
        Deploy updates to specific target endpoint (legacy method).
        
        Args:
            target_name: Name of target endpoint
            dry_run: If True, simulate without deploying
        
        Returns:
            Deployment result dictionary
        """
        logger.info(f"Deploying to target: {target_name} (dry_run={dry_run})")
        
        # Find endpoint configuration
        endpoint = get_endpoint_by_name(self.config, target_name)
        if not endpoint:
            return {
                'success': False,
                'error': f'Endpoint not found: {target_name}'
            }
        
        if not endpoint.get('enabled', False):
            return {
                'success': False,
                'error': f'Endpoint disabled: {target_name}'
            }
        
        # Select and execute deployment strategy
        strategy = self.select_strategy(endpoint)
        
        try:
            if strategy == 'ssh':
                from .ssh_pusher import SSHPusher
                pusher = SSHPusher(endpoint, self.package_dir, self.config)
                result = pusher.deploy(dry_run=dry_run)
            elif strategy == 'winrm':
                from .winrm_pusher import WinRMPusher
                pusher = WinRMPusher(endpoint, self.package_dir, self.config)
                result = pusher.deploy(dry_run=dry_run)
            else:
                return {
                    'success': False,
                    'error': f'Unknown deployment strategy: {strategy}'
                }
            
            # Log deployment result
            self.db_manager.log_deployment(
                endpoint_name=target_name,
                status='success' if result.get('success') else 'failed',
                details=result
            )
            
            return result
            
        except Exception as e:
            logger.error(f"Deployment to {target_name} failed: {e}", exc_info=True)
            return {
                'success': False,
                'error': str(e)
            }
    
    def deploy_to_all(self, dry_run: bool = False) -> Dict[str, Any]:
        """
        Deploy updates to all enabled endpoints in parallel (legacy method).
        
        Args:
            dry_run: If True, simulate without deploying
        
        Returns:
            Deployment result summary
        """
        if dry_run:
            logger.info("Dry-run: Simulating deployment to all endpoints")
            return {
                'success': True,
                'dry_run': True,
                'succeeded_count': 0,
                'failed_count': 0
            }
        
        endpoints = self.get_enabled_endpoints()
        logger.info(f"Deploying to {len(endpoints)} endpoint(s)")
        
        max_parallel = self.deployment_config.get('max_parallel_deployments', 10)
        succeeded_count = 0
        failed_count = 0
        results = []
        
        with ThreadPoolExecutor(max_workers=max_parallel) as executor:
            # Submit all deployment tasks
            future_to_endpoint = {
                executor.submit(self.deploy_to_target, ep['name'], dry_run): ep
                for ep in endpoints
            }
            
            # Collect results
            for future in as_completed(future_to_endpoint):
                endpoint = future_to_endpoint[future]
                try:
                    result = future.result()
                    results.append({
                        'endpoint': endpoint['name'],
                        'result': result
                    })
                    
                    if result.get('success'):
                        succeeded_count += 1
                    else:
                        failed_count += 1
                        
                except Exception as e:
                    logger.error(f"Exception deploying to {endpoint['name']}: {e}")
                    failed_count += 1
        
        logger.info(f"Deployment complete: {succeeded_count} succeeded, {failed_count} failed")
        
        return {
            'success': failed_count == 0,
            'succeeded_count': succeeded_count,
            'failed_count': failed_count,
            'results': results
        }

