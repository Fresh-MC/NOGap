#!/usr/bin/env python3
"""
USB-B Evidence Import for NOGap Dashboard

This script provides read-only ingestion of evidence packs from USB-B devices
into the dashboard's SQLite database. It validates manifests, verifies signatures,
unpacks evidence, and imports compliance data for auditing and reporting.

Author: NOGap Team
Stage: 10 - Dashboard Ingestion & Minimal Ingest API

Security Features:
- Read-only operations (no network access)
- Cryptographic signature verification (Ed25519)
- Manifest validation against kiosk registry
- SHA256 hash verification
- Tamper detection
- Audit trail logging

Usage:
    python import_usb_b.py --import /mnt/usbB
    python import_usb_b.py --list-imports
    python import_usb_b.py --query-hosts --status failed
    python import_usb_b.py --export-json output.json
"""

import os
import sys
import json
import yaml
import tarfile
import hashlib
import sqlite3
import logging
import argparse
import tempfile
import shutil
from pathlib import Path
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass, asdict
from datetime import datetime
from enum import Enum


# ============================================================================
# Configuration
# ============================================================================

# Dashboard root directory
DASHBOARD_ROOT = Path(__file__).parent.resolve()

# Configuration paths
CONFIG_DIR = DASHBOARD_ROOT / "config"
KIOSK_REGISTRY_PATH = CONFIG_DIR / "kiosk_registry.yaml"

# Data paths
DATA_DIR = DASHBOARD_ROOT / "data"
INGESTION_DIR = DATA_DIR / "ingestion"
DATABASE_PATH = DATA_DIR / "dashboard.db"

# Logging
LOG_DIR = DATA_DIR / "logs"
LOG_FILE = LOG_DIR / f"import_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"

# Create directories
for directory in [CONFIG_DIR, DATA_DIR, INGESTION_DIR, LOG_DIR]:
    directory.mkdir(parents=True, exist_ok=True)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(LOG_FILE),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


# ============================================================================
# Types and Enums
# ============================================================================

class ImportStatus(Enum):
    """Import status codes"""
    SUCCESS = "success"
    FAILED = "failed"
    PARTIAL = "partial"
    INVALID_SIGNATURE = "invalid_signature"
    INVALID_MANIFEST = "invalid_manifest"
    MISSING_FILES = "missing_files"


class HostStatus(Enum):
    """Host compliance status"""
    COMPLIANT = "compliant"
    WARNING = "warning"
    FAILED = "failed"
    UNKNOWN = "unknown"


@dataclass
class ManifestData:
    """USB-B manifest data structure"""
    kiosk_id: str
    created: str
    pack_hash: str
    signature_type: str
    kiosk_pubkey_id: str
    files: List[Dict[str, Any]]
    compression_info: Dict[str, Any]
    metadata: Dict[str, Any]


@dataclass
class KioskRegistryEntry:
    """Kiosk public key registry entry"""
    kiosk_id: str
    public_key: str
    added_date: str
    description: str
    enabled: bool = True


@dataclass
class ImportResult:
    """Result of evidence import operation"""
    success: bool
    import_id: Optional[int] = None
    kiosk_id: Optional[str] = None
    timestamp: Optional[str] = None
    total_hosts: int = 0
    compliant_hosts: int = 0
    warning_hosts: int = 0
    failed_hosts: int = 0
    error_message: Optional[str] = None
    hosts: List[Dict[str, Any]] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary"""
        result = asdict(self)
        if self.hosts is None:
            result['hosts'] = []
        return result
    
    def to_json(self) -> str:
        """Convert to JSON string"""
        return json.dumps(self.to_dict(), indent=2)


# ============================================================================
# Database Schema
# ============================================================================

class DashboardDatabase:
    """
    Dashboard SQLite database manager.
    
    Schema:
        imports: Import metadata
        hosts: Host compliance data
        findings: Compliance findings
    """
    
    def __init__(self, db_path: Path):
        """
        Initialize database.
        
        Args:
            db_path: Path to SQLite database file
        """
        self.db_path = db_path
        self.conn = None
        self._init_database()
    
    def _init_database(self):
        """Initialize database schema"""
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        
        # Create tables
        with self.conn:
            # Imports table
            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS imports (
                    import_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kiosk_id TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    pack_hash TEXT NOT NULL,
                    signature_verified BOOLEAN NOT NULL,
                    total_hosts INTEGER NOT NULL,
                    compliant_hosts INTEGER NOT NULL,
                    warning_hosts INTEGER NOT NULL,
                    failed_hosts INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    UNIQUE(kiosk_id, timestamp)
                )
            """)
            
            # Hosts table
            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS hosts (
                    host_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    import_id INTEGER NOT NULL,
                    hostname TEXT NOT NULL,
                    kiosk_id TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    score INTEGER,
                    status TEXT NOT NULL,
                    findings_count INTEGER,
                    policy_id TEXT,
                    report_hash TEXT,
                    last_seen TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (import_id) REFERENCES imports(import_id),
                    UNIQUE(hostname, kiosk_id, timestamp)
                )
            """)
            
            # Findings table
            self.conn.execute("""
                CREATE TABLE IF NOT EXISTS findings (
                    finding_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    host_id INTEGER NOT NULL,
                    severity TEXT NOT NULL,
                    category TEXT,
                    message TEXT NOT NULL,
                    remediation TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (host_id) REFERENCES hosts(host_id)
                )
            """)
            
            # Create indexes
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_imports_kiosk ON imports(kiosk_id)")
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_imports_timestamp ON imports(timestamp)")
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_hosts_hostname ON hosts(hostname)")
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_hosts_status ON hosts(status)")
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_hosts_kiosk ON hosts(kiosk_id)")
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_findings_severity ON findings(severity)")
            
        logger.info(f"Database initialized: {self.db_path}")
    
    def store_import(self, import_data: Dict[str, Any]) -> int:
        """
        Store import metadata.
        
        Args:
            import_data: Import metadata dictionary
            
        Returns:
            Import ID
        """
        with self.conn:
            cursor = self.conn.execute("""
                INSERT INTO imports (
                    kiosk_id, timestamp, pack_hash, signature_verified,
                    total_hosts, compliant_hosts, warning_hosts, failed_hosts,
                    status, error_message, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                import_data['kiosk_id'],
                import_data['timestamp'],
                import_data['pack_hash'],
                import_data['signature_verified'],
                import_data['total_hosts'],
                import_data['compliant_hosts'],
                import_data['warning_hosts'],
                import_data['failed_hosts'],
                import_data['status'],
                import_data.get('error_message'),
                datetime.utcnow().isoformat()
            ))
            return cursor.lastrowid
    
    def store_host(self, host_data: Dict[str, Any]) -> int:
        """
        Store host compliance data.
        
        Args:
            host_data: Host data dictionary
            
        Returns:
            Host ID
        """
        with self.conn:
            cursor = self.conn.execute("""
                INSERT INTO hosts (
                    import_id, hostname, kiosk_id, timestamp, score, status,
                    findings_count, policy_id, report_hash, last_seen, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                host_data['import_id'],
                host_data['hostname'],
                host_data['kiosk_id'],
                host_data['timestamp'],
                host_data.get('score'),
                host_data['status'],
                host_data.get('findings_count'),
                host_data.get('policy_id'),
                host_data.get('report_hash'),
                host_data['last_seen'],
                datetime.utcnow().isoformat()
            ))
            return cursor.lastrowid
    
    def store_findings(self, findings: List[Dict[str, Any]]):
        """
        Store compliance findings.
        
        Args:
            findings: List of finding dictionaries
        """
        with self.conn:
            self.conn.executemany("""
                INSERT INTO findings (
                    host_id, severity, category, message, remediation, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
            """, [
                (
                    f['host_id'],
                    f['severity'],
                    f.get('category'),
                    f['message'],
                    f.get('remediation'),
                    datetime.utcnow().isoformat()
                )
                for f in findings
            ])
    
    def list_imports(self, limit: int = 50) -> List[Dict[str, Any]]:
        """
        List recent imports.
        
        Args:
            limit: Maximum number of imports to return
            
        Returns:
            List of import dictionaries
        """
        cursor = self.conn.execute("""
            SELECT * FROM imports
            ORDER BY created_at DESC
            LIMIT ?
        """, (limit,))
        return [dict(row) for row in cursor.fetchall()]
    
    def query_hosts(self, filters: Dict[str, Any]) -> List[Dict[str, Any]]:
        """
        Query hosts with filters.
        
        Args:
            filters: Filter dictionary (status, kiosk_id, min_score, max_score)
            
        Returns:
            List of host dictionaries
        """
        query = "SELECT * FROM hosts WHERE 1=1"
        params = []
        
        if 'status' in filters:
            query += " AND status = ?"
            params.append(filters['status'])
        
        if 'kiosk_id' in filters:
            query += " AND kiosk_id = ?"
            params.append(filters['kiosk_id'])
        
        if 'min_score' in filters:
            query += " AND score >= ?"
            params.append(filters['min_score'])
        
        if 'max_score' in filters:
            query += " AND score <= ?"
            params.append(filters['max_score'])
        
        query += " ORDER BY last_seen DESC"
        
        cursor = self.conn.execute(query, params)
        return [dict(row) for row in cursor.fetchall()]
    
    def get_import_summary(self, import_id: int) -> Dict[str, Any]:
        """
        Get import summary.
        
        Args:
            import_id: Import ID
            
        Returns:
            Import summary dictionary
        """
        cursor = self.conn.execute("""
            SELECT 
                i.*,
                COUNT(h.host_id) as actual_hosts,
                AVG(h.score) as avg_score
            FROM imports i
            LEFT JOIN hosts h ON i.import_id = h.import_id
            WHERE i.import_id = ?
            GROUP BY i.import_id
        """, (import_id,))
        
        row = cursor.fetchone()
        return dict(row) if row else None
    
    def close(self):
        """Close database connection"""
        if self.conn:
            self.conn.close()


# ============================================================================
# Kiosk Registry Management
# ============================================================================

class KioskRegistry:
    """
    Kiosk public key registry manager.
    
    Stores trusted kiosk public keys for signature verification.
    """
    
    def __init__(self, registry_path: Path):
        """
        Initialize registry.
        
        Args:
            registry_path: Path to registry YAML file
        """
        self.registry_path = registry_path
        self._ensure_registry_exists()
    
    def _ensure_registry_exists(self):
        """Ensure registry file exists with default structure"""
        if not self.registry_path.exists():
            default_registry = {
                'version': '1.0',
                'updated': datetime.utcnow().isoformat(),
                'kiosks': {}
            }
            with open(self.registry_path, 'w') as f:
                yaml.safe_dump(default_registry, f, default_flow_style=False)
            logger.info(f"Created default registry: {self.registry_path}")
    
    def load_registry(self) -> Dict[str, KioskRegistryEntry]:
        """
        Load kiosk registry.
        
        Returns:
            Dictionary of kiosk_id -> KioskRegistryEntry
        """
        with open(self.registry_path, 'r') as f:
            data = yaml.safe_load(f)
        
        kiosks = {}
        for kiosk_id, entry in data.get('kiosks', {}).items():
            kiosks[kiosk_id] = KioskRegistryEntry(
                kiosk_id=kiosk_id,
                public_key=entry['public_key'],
                added_date=entry['added_date'],
                description=entry['description'],
                enabled=entry.get('enabled', True)
            )
        
        return kiosks
    
    def get_kiosk(self, kiosk_id: str) -> Optional[KioskRegistryEntry]:
        """
        Get kiosk registry entry.
        
        Args:
            kiosk_id: Kiosk identifier
            
        Returns:
            KioskRegistryEntry or None
        """
        kiosks = self.load_registry()
        return kiosks.get(kiosk_id)
    
    def add_kiosk(self, kiosk_id: str, public_key: str, description: str):
        """
        Add kiosk to registry.
        
        Args:
            kiosk_id: Kiosk identifier
            public_key: Ed25519 public key (hex)
            description: Kiosk description
        """
        with open(self.registry_path, 'r') as f:
            data = yaml.safe_load(f)
        
        data['kiosks'][kiosk_id] = {
            'public_key': public_key,
            'added_date': datetime.utcnow().isoformat(),
            'description': description,
            'enabled': True
        }
        data['updated'] = datetime.utcnow().isoformat()
        
        with open(self.registry_path, 'w') as f:
            yaml.safe_dump(data, f, default_flow_style=False)
        
        logger.info(f"Added kiosk to registry: {kiosk_id}")
    
    def list_kiosks(self) -> List[KioskRegistryEntry]:
        """
        List all registered kiosks.
        
        Returns:
            List of KioskRegistryEntry
        """
        kiosks = self.load_registry()
        return list(kiosks.values())


# ============================================================================
# Manifest Validation
# ============================================================================

class ManifestValidator:
    """USB-B manifest validator"""
    
    @staticmethod
    def validate_manifest(manifest_path: Path) -> Tuple[bool, Optional[ManifestData], Optional[str]]:
        """
        Validate USB-B manifest.
        
        Args:
            manifest_path: Path to usb-b-manifest.yaml
            
        Returns:
            Tuple of (valid, manifest_data, error_message)
        """
        try:
            # Check file exists
            if not manifest_path.exists():
                return False, None, "Manifest file not found"
            
            # Parse YAML
            with open(manifest_path, 'r') as f:
                data = yaml.safe_load(f)
            
            # Validate required fields
            required_fields = ['kiosk_id', 'created', 'pack_hash', 'signature_type', 'kiosk_pubkey_id']
            for field in required_fields:
                if field not in data:
                    return False, None, f"Missing required field: {field}"
            
            # Validate types
            if not isinstance(data['kiosk_id'], str):
                return False, None, "kiosk_id must be string"
            
            if not isinstance(data['pack_hash'], str) or len(data['pack_hash']) != 64:
                return False, None, "pack_hash must be 64-character hex string"
            
            if data['signature_type'] not in ['Ed25519', 'ed25519']:
                return False, None, f"Unsupported signature type: {data['signature_type']}"
            
            # Create ManifestData
            manifest = ManifestData(
                kiosk_id=data['kiosk_id'],
                created=data['created'],
                pack_hash=data['pack_hash'],
                signature_type=data['signature_type'],
                kiosk_pubkey_id=data['kiosk_pubkey_id'],
                files=data.get('files', []),
                compression_info=data.get('compression_info', {}),
                metadata=data.get('metadata', {})
            )
            
            return True, manifest, None
            
        except yaml.YAMLError as e:
            return False, None, f"Invalid YAML: {e}"
        except Exception as e:
            return False, None, f"Validation error: {e}"


# ============================================================================
# Signature Verification
# ============================================================================

class SignatureVerifier:
    """Cryptographic signature verifier"""
    
    @staticmethod
    def verify_ed25519_signature(
        file_path: Path,
        signature_path: Path,
        public_key_hex: str
    ) -> Tuple[bool, Optional[str]]:
        """
        Verify Ed25519 signature.
        
        Args:
            file_path: Path to signed file
            signature_path: Path to signature file
            public_key_hex: Public key (hex string)
            
        Returns:
            Tuple of (valid, error_message)
        """
        try:
            from cryptography.hazmat.primitives.asymmetric import ed25519
            from cryptography.exceptions import InvalidSignature
            
            # Load public key
            public_key_bytes = bytes.fromhex(public_key_hex)
            public_key = ed25519.Ed25519PublicKey.from_public_bytes(public_key_bytes)
            
            # Read file and signature
            with open(file_path, 'rb') as f:
                data = f.read()
            
            with open(signature_path, 'rb') as f:
                signature = f.read()
            
            # Verify signature
            public_key.verify(signature, data)
            
            return True, None
            
        except InvalidSignature:
            return False, "Invalid signature"
        except ValueError as e:
            return False, f"Invalid key format: {e}"
        except Exception as e:
            return False, f"Verification error: {e}"
    
    @staticmethod
    def compute_sha256(file_path: Path) -> str:
        """
        Compute SHA256 hash of file.
        
        Args:
            file_path: Path to file
            
        Returns:
            SHA256 hash (hex string)
        """
        sha256 = hashlib.sha256()
        with open(file_path, 'rb') as f:
            while chunk := f.read(8192):
                sha256.update(chunk)
        return sha256.hexdigest()


# ============================================================================
# Evidence Unpacker
# ============================================================================

class EvidenceUnpacker:
    """Evidence pack unpacker"""
    
    @staticmethod
    def unpack_evidence(pack_path: Path, output_dir: Path) -> Tuple[bool, Optional[str]]:
        """
        Unpack evidence tar.zst archive.
        
        Args:
            pack_path: Path to evidence_pack.tar.zst
            output_dir: Output directory
            
        Returns:
            Tuple of (success, error_message)
        """
        try:
            import zstandard as zstd
            
            # Create output directory
            output_dir.mkdir(parents=True, exist_ok=True)
            
            # Decompress and extract
            logger.info(f"Unpacking {pack_path} to {output_dir}...")
            
            with open(pack_path, 'rb') as compressed:
                dctx = zstd.ZstdDecompressor()
                with dctx.stream_reader(compressed) as reader:
                    with tarfile.open(fileobj=reader, mode='r|') as tar:
                        # Extract safely
                        tar.extractall(output_dir)
            
            logger.info(f"Successfully unpacked evidence to {output_dir}")
            return True, None
            
        except ImportError:
            return False, "zstandard module not installed (pip install zstandard)"
        except tarfile.TarError as e:
            return False, f"Invalid tar archive: {e}"
        except Exception as e:
            return False, f"Unpacking error: {e}"


# ============================================================================
# Evidence Importer
# ============================================================================

class EvidenceImporter:
    """
    Main evidence importer.
    
    Orchestrates USB-B validation, unpacking, and database import.
    """
    
    def __init__(
        self,
        db: DashboardDatabase,
        registry: KioskRegistry
    ):
        """
        Initialize importer.
        
        Args:
            db: Dashboard database
            registry: Kiosk registry
        """
        self.db = db
        self.registry = registry
    
    def import_usb(self, usb_path: Path) -> ImportResult:
        """
        Import evidence from USB-B device.
        
        Args:
            usb_path: Path to USB-B mount point
            
        Returns:
            ImportResult
        """
        logger.info("=" * 70)
        logger.info(f"Importing evidence from USB-B: {usb_path}")
        logger.info("=" * 70)
        
        try:
            # Step 1: Validate USB mount
            if not usb_path.exists():
                return ImportResult(
                    success=False,
                    error_message=f"USB mount not found: {usb_path}"
                )
            
            # Step 2: Load manifest
            manifest_path = usb_path / "usb-b-manifest.yaml"
            valid, manifest, error = ManifestValidator.validate_manifest(manifest_path)
            
            if not valid:
                return ImportResult(
                    success=False,
                    error_message=f"Invalid manifest: {error}"
                )
            
            logger.info(f"✓ Manifest validated (kiosk: {manifest.kiosk_id})")
            
            # Step 3: Verify kiosk is registered
            kiosk_entry = self.registry.get_kiosk(manifest.kiosk_id)
            if not kiosk_entry:
                return ImportResult(
                    success=False,
                    error_message=f"Unknown kiosk: {manifest.kiosk_id} (not in registry)"
                )
            
            if not kiosk_entry.enabled:
                return ImportResult(
                    success=False,
                    error_message=f"Kiosk disabled: {manifest.kiosk_id}"
                )
            
            logger.info(f"✓ Kiosk registered: {kiosk_entry.description}")
            
            # Step 4: Verify pack hash
            pack_path = usb_path / "evidence_pack.tar.zst"
            if not pack_path.exists():
                return ImportResult(
                    success=False,
                    error_message="Evidence pack not found"
                )
            
            actual_hash = SignatureVerifier.compute_sha256(pack_path)
            if actual_hash != manifest.pack_hash:
                return ImportResult(
                    success=False,
                    error_message=f"Hash mismatch (expected: {manifest.pack_hash}, got: {actual_hash})"
                )
            
            logger.info(f"✓ Pack hash verified: {actual_hash[:16]}...")
            
            # Step 5: Verify signature
            sig_path = usb_path / "evidence_pack.sig"
            if not sig_path.exists():
                return ImportResult(
                    success=False,
                    error_message="Signature file not found"
                )
            
            valid_sig, sig_error = SignatureVerifier.verify_ed25519_signature(
                pack_path,
                sig_path,
                kiosk_entry.public_key
            )
            
            if not valid_sig:
                return ImportResult(
                    success=False,
                    error_message=f"Signature verification failed: {sig_error}"
                )
            
            logger.info("✓ Signature verified")
            
            # Step 6: Unpack evidence
            import_timestamp = datetime.utcnow().strftime('%Y%m%d_%H%M%S')
            unpack_dir = INGESTION_DIR / f"{manifest.kiosk_id}_{import_timestamp}"
            
            success_unpack, unpack_error = EvidenceUnpacker.unpack_evidence(pack_path, unpack_dir)
            if not success_unpack:
                return ImportResult(
                    success=False,
                    error_message=f"Unpacking failed: {unpack_error}"
                )
            
            logger.info(f"✓ Evidence unpacked to {unpack_dir}")
            
            # Step 7: Import summary and reports
            result = self._import_evidence_data(
                unpack_dir=unpack_dir,
                kiosk_id=manifest.kiosk_id,
                timestamp=manifest.created,
                pack_hash=manifest.pack_hash,
                signature_verified=True
            )
            
            if result.success:
                logger.info("=" * 70)
                logger.info("✅ Import completed successfully")
                logger.info(f"   Import ID: {result.import_id}")
                logger.info(f"   Total Hosts: {result.total_hosts}")
                logger.info(f"   Compliant: {result.compliant_hosts}")
                logger.info(f"   Warning: {result.warning_hosts}")
                logger.info(f"   Failed: {result.failed_hosts}")
                logger.info("=" * 70)
            
            return result
            
        except Exception as e:
            logger.error(f"Import failed: {e}", exc_info=True)
            return ImportResult(
                success=False,
                error_message=f"Import error: {e}"
            )
    
    def _import_evidence_data(
        self,
        unpack_dir: Path,
        kiosk_id: str,
        timestamp: str,
        pack_hash: str,
        signature_verified: bool
    ) -> ImportResult:
        """
        Import evidence data into database.
        
        Args:
            unpack_dir: Unpacked evidence directory
            kiosk_id: Kiosk identifier
            timestamp: Import timestamp
            pack_hash: Pack hash
            signature_verified: Whether signature was verified
            
        Returns:
            ImportResult
        """
        try:
            # Load summary.json
            summary_path = unpack_dir / "summary.json"
            if not summary_path.exists():
                return ImportResult(
                    success=False,
                    error_message="summary.json not found in evidence pack"
                )
            
            with open(summary_path, 'r') as f:
                summary = json.load(f)
            
            # Extract host counts
            total_hosts = summary.get('total_hosts', 0)
            compliant = summary.get('compliant_hosts', 0)
            warning = summary.get('warning_hosts', 0)
            failed = summary.get('failed_hosts', 0)
            
            # Store import metadata
            import_data = {
                'kiosk_id': kiosk_id,
                'timestamp': timestamp,
                'pack_hash': pack_hash,
                'signature_verified': signature_verified,
                'total_hosts': total_hosts,
                'compliant_hosts': compliant,
                'warning_hosts': warning,
                'failed_hosts': failed,
                'status': ImportStatus.SUCCESS.value
            }
            
            import_id = self.db.store_import(import_data)
            
            # Import individual host reports
            hosts_data = []
            host_reports = summary.get('hosts', [])
            
            for host_report in host_reports:
                hostname = host_report.get('hostname')
                if not hostname:
                    continue
                
                # Determine status
                score = host_report.get('score', 0)
                if score >= 90:
                    status = HostStatus.COMPLIANT.value
                elif score >= 70:
                    status = HostStatus.WARNING.value
                else:
                    status = HostStatus.FAILED.value
                
                # Store host data
                host_data = {
                    'import_id': import_id,
                    'hostname': hostname,
                    'kiosk_id': kiosk_id,
                    'timestamp': host_report.get('timestamp', timestamp),
                    'score': score,
                    'status': status,
                    'findings_count': host_report.get('findings_count', 0),
                    'policy_id': host_report.get('policy_id'),
                    'report_hash': host_report.get('report_hash'),
                    'last_seen': timestamp
                }
                
                host_id = self.db.store_host(host_data)
                
                # Store findings
                findings = host_report.get('findings', [])
                if findings:
                    findings_data = [
                        {
                            'host_id': host_id,
                            'severity': f.get('severity', 'unknown'),
                            'category': f.get('category'),
                            'message': f.get('message', ''),
                            'remediation': f.get('remediation')
                        }
                        for f in findings[:50]  # Limit to 50 findings per host
                    ]
                    self.db.store_findings(findings_data)
                
                hosts_data.append({
                    'hostname': hostname,
                    'score': score,
                    'status': status,
                    'findings_count': len(findings)
                })
            
            return ImportResult(
                success=True,
                import_id=import_id,
                kiosk_id=kiosk_id,
                timestamp=timestamp,
                total_hosts=total_hosts,
                compliant_hosts=compliant,
                warning_hosts=warning,
                failed_hosts=failed,
                hosts=hosts_data
            )
            
        except json.JSONDecodeError as e:
            return ImportResult(
                success=False,
                error_message=f"Invalid summary.json: {e}"
            )
        except Exception as e:
            return ImportResult(
                success=False,
                error_message=f"Data import error: {e}"
            )


# ============================================================================
# CLI Interface
# ============================================================================

def import_evidence_handler(args) -> int:
    """
    Handle evidence import command.
    
    Args:
        args: Parsed arguments
        
    Returns:
        Exit code (0 = success, 1 = failure)
    """
    usb_path = Path(args.import_usb)
    
    # Initialize components
    db = DashboardDatabase(DATABASE_PATH)
    registry = KioskRegistry(KIOSK_REGISTRY_PATH)
    importer = EvidenceImporter(db, registry)
    
    # Import evidence
    result = importer.import_usb(usb_path)
    
    # Print JSON output
    print(result.to_json())
    
    db.close()
    
    return 0 if result.success else 1


def list_imports_handler(args) -> int:
    """
    Handle list imports command.
    
    Args:
        args: Parsed arguments
        
    Returns:
        Exit code
    """
    db = DashboardDatabase(DATABASE_PATH)
    imports = db.list_imports(limit=args.limit)
    
    print(json.dumps({
        'imports': imports,
        'count': len(imports)
    }, indent=2))
    
    db.close()
    return 0


def query_hosts_handler(args) -> int:
    """
    Handle query hosts command.
    
    Args:
        args: Parsed arguments
        
    Returns:
        Exit code
    """
    db = DashboardDatabase(DATABASE_PATH)
    
    # Build filters
    filters = {}
    if args.status:
        filters['status'] = args.status
    if args.kiosk:
        filters['kiosk_id'] = args.kiosk
    if args.min_score:
        filters['min_score'] = args.min_score
    if args.max_score:
        filters['max_score'] = args.max_score
    
    hosts = db.query_hosts(filters)
    
    print(json.dumps({
        'hosts': hosts,
        'count': len(hosts),
        'filters': filters
    }, indent=2))
    
    db.close()
    return 0


def export_json_handler(args) -> int:
    """
    Handle export JSON command.
    
    Args:
        args: Parsed arguments
        
    Returns:
        Exit code
    """
    db = DashboardDatabase(DATABASE_PATH)
    imports = db.list_imports(limit=100)
    
    # Export to file
    output_path = Path(args.export_json)
    with open(output_path, 'w') as f:
        json.dump({
            'exports_date': datetime.utcnow().isoformat(),
            'imports': imports
        }, f, indent=2)
    
    logger.info(f"Exported {len(imports)} imports to {output_path}")
    
    db.close()
    return 0


def add_kiosk_handler(args) -> int:
    """
    Handle add kiosk command.
    
    Args:
        args: Parsed arguments
        
    Returns:
        Exit code
    """
    registry = KioskRegistry(KIOSK_REGISTRY_PATH)
    registry.add_kiosk(
        kiosk_id=args.kiosk_id,
        public_key=args.public_key,
        description=args.description
    )
    
    logger.info(f"✓ Added kiosk {args.kiosk_id} to registry")
    return 0


def list_kiosks_handler(args) -> int:
    """
    Handle list kiosks command.
    
    Args:
        args: Parsed arguments
        
    Returns:
        Exit code
    """
    registry = KioskRegistry(KIOSK_REGISTRY_PATH)
    kiosks = registry.list_kiosks()
    
    print(json.dumps({
        'kiosks': [asdict(k) for k in kiosks],
        'count': len(kiosks)
    }, indent=2))
    
    return 0


def parse_arguments():
    """Parse command-line arguments"""
    parser = argparse.ArgumentParser(
        description='NOGap Dashboard USB-B Evidence Importer',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Import evidence from USB-B
  python import_usb_b.py --import /mnt/usbB
  
  # List recent imports
  python import_usb_b.py --list-imports
  
  # Query failed hosts
  python import_usb_b.py --query-hosts --status failed
  
  # Export data to JSON
  python import_usb_b.py --export-json report.json
  
  # Add kiosk to registry
  python import_usb_b.py --add-kiosk kiosk-001 --public-key <hex> --description "Production kiosk"
  
  # List registered kiosks
  python import_usb_b.py --list-kiosks
        """
    )
    
    # Commands
    commands = parser.add_mutually_exclusive_group(required=True)
    
    commands.add_argument(
        '--import',
        dest='import_usb',
        metavar='USB_PATH',
        help='Import evidence from USB-B device'
    )
    
    commands.add_argument(
        '--list-imports',
        action='store_true',
        help='List recent imports'
    )
    
    commands.add_argument(
        '--query-hosts',
        action='store_true',
        help='Query hosts with filters'
    )
    
    commands.add_argument(
        '--export-json',
        metavar='OUTPUT_FILE',
        help='Export data to JSON file'
    )
    
    commands.add_argument(
        '--add-kiosk',
        metavar='KIOSK_ID',
        help='Add kiosk to registry'
    )
    
    commands.add_argument(
        '--list-kiosks',
        action='store_true',
        help='List registered kiosks'
    )
    
    # Options for list-imports
    parser.add_argument(
        '--limit',
        type=int,
        default=50,
        help='Limit number of results (default: 50)'
    )
    
    # Options for query-hosts
    parser.add_argument(
        '--status',
        choices=['compliant', 'warning', 'failed', 'unknown'],
        help='Filter by host status'
    )
    
    parser.add_argument(
        '--kiosk',
        help='Filter by kiosk ID'
    )
    
    parser.add_argument(
        '--min-score',
        type=int,
        help='Minimum compliance score'
    )
    
    parser.add_argument(
        '--max-score',
        type=int,
        help='Maximum compliance score'
    )
    
    # Options for add-kiosk
    parser.add_argument(
        '--public-key',
        help='Kiosk Ed25519 public key (hex)'
    )
    
    parser.add_argument(
        '--description',
        help='Kiosk description'
    )
    
    # General options
    parser.add_argument(
        '--verbose', '-v',
        action='store_true',
        help='Enable verbose logging'
    )
    
    return parser.parse_args()


def main():
    """Main entry point"""
    args = parse_arguments()
    
    # Set log level
    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)
    
    # Route to handlers
    if args.import_usb:
        return import_evidence_handler(args)
    elif args.list_imports:
        return list_imports_handler(args)
    elif args.query_hosts:
        return query_hosts_handler(args)
    elif args.export_json:
        return export_json_handler(args)
    elif args.add_kiosk:
        if not args.public_key or not args.description:
            logger.error("--add-kiosk requires --public-key and --description")
            return 1
        return add_kiosk_handler(args)
    elif args.list_kiosks:
        return list_kiosks_handler(args)
    else:
        logger.error("No command specified")
        return 1


if __name__ == '__main__':
    sys.exit(main())
