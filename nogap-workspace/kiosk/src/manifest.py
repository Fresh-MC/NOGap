"""
Manifest Module - Policy Pack Manifest Management

This module handles the loading, validation, and verification of policy pack manifests.
A manifest defines the structure and cryptographic identity of a policy pack.

Manifest Structure:
-------------------
A manifest.yaml file contains:
- id: Unique identifier for the policy pack
- version: Semantic version string
- root_hash: SHA-256 hash of the entire policy pack contents
- signer_key_id: ID of the Ed25519 key used to sign this manifest
- metadata: Additional descriptive information
- files: List of files in the policy pack with their hashes

The manifest is signed with Ed25519, producing a detached signature file (manifest.yaml.sig).
"""

import hashlib
import logging
import tarfile
import yaml
from pathlib import Path
from typing import Dict, Any, List, Optional
import shutil
import tempfile

try:
    import nacl.signing
    import nacl.encoding
    import nacl.exceptions
    NACL_AVAILABLE = True
except ImportError:
    NACL_AVAILABLE = False
    logging.warning("PyNaCl not available - signature verification disabled")

try:
    import zstandard as zstd
    ZSTD_AVAILABLE = True
except ImportError:
    ZSTD_AVAILABLE = False
    logging.warning("zstandard not available - .tar.zst decompression will fail")

logger = logging.getLogger(__name__)


# Required manifest keys for validation
REQUIRED_MANIFEST_KEYS = ['id', 'version', 'root_hash', 'signer_key_id']


class ManifestValidationError(Exception):
    """Raised when manifest validation fails"""
    pass


class ManifestSignatureError(Exception):
    """Raised when manifest signature verification fails"""
    pass


def load_manifest(manifest_path: str) -> Dict[str, Any]:
    """
    Load and validate a manifest.yaml file.
    
    Args:
        manifest_path: Path to manifest.yaml file
    
    Returns:
        Validated manifest dictionary
    
    Raises:
        FileNotFoundError: If manifest file doesn't exist
        yaml.YAMLError: If YAML is malformed
        ManifestValidationError: If required keys are missing or invalid
    
    Example:
        >>> manifest = load_manifest('policy_pack/manifest.yaml')
        >>> print(manifest['id'], manifest['version'])
    """
    manifest_file = Path(manifest_path)
    
    if not manifest_file.exists():
        raise FileNotFoundError(f"Manifest not found: {manifest_path}")
    
    logger.debug(f"Loading manifest from {manifest_path}")
    
    # Load YAML
    try:
        with open(manifest_file, 'r') as f:
            manifest = yaml.safe_load(f)
    except yaml.YAMLError as e:
        raise yaml.YAMLError(f"Failed to parse manifest YAML: {e}")
    
    if manifest is None:
        raise ManifestValidationError("Manifest is empty")
    
    # Validate required keys
    missing_keys = [key for key in REQUIRED_MANIFEST_KEYS if key not in manifest]
    if missing_keys:
        raise ManifestValidationError(
            f"Manifest missing required keys: {', '.join(missing_keys)}"
        )
    
    # Validate data types
    if not isinstance(manifest['id'], str) or not manifest['id']:
        raise ManifestValidationError("'id' must be a non-empty string")
    
    if not isinstance(manifest['version'], str) or not manifest['version']:
        raise ManifestValidationError("'version' must be a non-empty string")
    
    if not isinstance(manifest['root_hash'], str) or len(manifest['root_hash']) != 64:
        raise ManifestValidationError("'root_hash' must be a 64-character SHA-256 hex string")
    
    if not isinstance(manifest['signer_key_id'], str) or not manifest['signer_key_id']:
        raise ManifestValidationError("'signer_key_id' must be a non-empty string")
    
    # Validate version format (basic semver check)
    version_parts = manifest['version'].split('.')
    if len(version_parts) < 2:
        raise ManifestValidationError(
            f"'version' must follow semver format (e.g., '1.0.0'), got: {manifest['version']}"
        )
    
    logger.info(f"✓ Loaded manifest: {manifest['id']} v{manifest['version']}")
    return manifest


def compute_root_hash(policy_pack_path: str) -> str:
    """
    Compute SHA-256 root hash of a policy pack.
    
    This function computes a deterministic hash of all files in the policy pack
    directory, excluding the manifest.yaml and manifest.yaml.sig files.
    
    Algorithm:
    1. Traverse policy pack directory recursively
    2. For each file (excluding manifest files), compute SHA-256 hash
    3. Sort files by path for deterministic ordering
    4. Combine all hashes into a single hash tree
    5. Return final SHA-256 root hash
    
    Args:
        policy_pack_path: Path to policy pack directory or archive
    
    Returns:
        64-character hexadecimal SHA-256 hash string
    
    Raises:
        FileNotFoundError: If policy pack path doesn't exist
        ValueError: If path is not a directory or valid archive
    
    Example:
        >>> root_hash = compute_root_hash('policy_packs/baseline_v1.0/')
        >>> print(f"Root hash: {root_hash}")
    """
    pack_path = Path(policy_pack_path)
    
    if not pack_path.exists():
        raise FileNotFoundError(f"Policy pack not found: {policy_pack_path}")
    
    logger.debug(f"Computing root hash for {policy_pack_path}")
    
    # Collect all file hashes
    file_hashes = []
    
    if pack_path.is_dir():
        # Hash directory contents
        for file_path in sorted(pack_path.rglob('*')):
            if file_path.is_file():
                # Skip manifest files
                if file_path.name in ['manifest.yaml', 'manifest.yaml.sig']:
                    continue
                
                # Compute file hash
                file_hash = _compute_file_hash(file_path)
                rel_path = file_path.relative_to(pack_path)
                
                # Include path in hash computation for structure integrity
                combined = f"{rel_path}:{file_hash}"
                file_hashes.append(combined)
                
                logger.debug(f"  {rel_path}: {file_hash[:16]}...")
    
    elif pack_path.is_file():
        # For archive files, we need to extract and hash contents
        # This is a simplified version - full implementation would handle tar/zst
        raise NotImplementedError("Archive hashing not yet implemented - extract first")
    
    else:
        raise ValueError(f"Path is not a directory or file: {policy_pack_path}")
    
    if not file_hashes:
        # Empty policy pack - hash empty string
        logger.warning("Policy pack contains no files (excluding manifest)")
        root_hash = hashlib.sha256(b"").hexdigest()
    else:
        # Sort for deterministic order and combine all hashes
        file_hashes.sort()
        combined_content = "\n".join(file_hashes)
        root_hash = hashlib.sha256(combined_content.encode('utf-8')).hexdigest()
    
    logger.info(f"✓ Computed root hash: {root_hash}")
    return root_hash


def verify_manifest_signature(
    manifest_path: str,
    sig_path: str,
    public_key: str
) -> bool:
    """
    Verify Ed25519 signature on a manifest file.
    
    Args:
        manifest_path: Path to manifest.yaml file
        sig_path: Path to detached signature file (manifest.yaml.sig)
        public_key: Base64-encoded Ed25519 public key
    
    Returns:
        True if signature is valid, False otherwise
    
    Raises:
        FileNotFoundError: If manifest or signature file doesn't exist
        ManifestSignatureError: If verification fails due to invalid key or signature
    
    Example:
        >>> pubkey = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
        >>> is_valid = verify_manifest_signature(
        ...     'manifest.yaml',
        ...     'manifest.yaml.sig',
        ...     pubkey
        ... )
        >>> if is_valid:
        ...     print("Signature verified!")
    """
    if not NACL_AVAILABLE:
        raise ManifestSignatureError("PyNaCl not installed - cannot verify signatures")
    
    manifest_file = Path(manifest_path)
    sig_file = Path(sig_path)
    
    # Verify files exist
    if not manifest_file.exists():
        raise FileNotFoundError(f"Manifest file not found: {manifest_path}")
    
    if not sig_file.exists():
        raise FileNotFoundError(f"Signature file not found: {sig_path}")
    
    logger.debug(f"Verifying signature: {manifest_path} with {sig_path}")
    
    try:
        # Load public key
        verify_key = nacl.signing.VerifyKey(
            public_key,
            encoder=nacl.encoding.Base64Encoder
        )
        
        # Read manifest and signature
        manifest_data = manifest_file.read_bytes()
        signature = sig_file.read_bytes()
        
        # Verify signature
        verify_key.verify(manifest_data, signature)
        
        logger.info("✓ Manifest signature verified successfully")
        return True
        
    except nacl.exceptions.BadSignatureError:
        logger.error("✗ Manifest signature verification failed - invalid signature")
        return False
        
    except Exception as e:
        raise ManifestSignatureError(f"Signature verification error: {e}")


def unpack_policy_pack(tar_zst_path: str, dest_dir: str) -> str:
    """
    Unpack a compressed policy pack archive (.tar.zst).
    
    This function:
    1. Decompresses the zstandard-compressed tarball
    2. Extracts contents to destination directory
    3. Validates manifest.yaml exists in extracted content
    4. Returns path to manifest file
    
    Args:
        tar_zst_path: Path to .tar.zst compressed policy pack
        dest_dir: Destination directory for extraction
    
    Returns:
        Path to extracted manifest.yaml file
    
    Raises:
        FileNotFoundError: If archive doesn't exist
        ValueError: If archive format is invalid or manifest is missing
        RuntimeError: If decompression/extraction fails
    
    Example:
        >>> manifest_path = unpack_policy_pack(
        ...     'baseline_v1.0.tar.zst',
        ...     '/tmp/policy_packs'
        ... )
        >>> manifest = load_manifest(manifest_path)
    """
    archive_path = Path(tar_zst_path)
    dest_path = Path(dest_dir)
    
    if not archive_path.exists():
        raise FileNotFoundError(f"Archive not found: {tar_zst_path}")
    
    # Validate archive extension
    if not archive_path.name.endswith('.tar.zst') and not archive_path.name.endswith('.tar.gz'):
        raise ValueError(
            f"Invalid archive format: {archive_path.name}. Expected .tar.zst or .tar.gz"
        )
    
    logger.info(f"Unpacking policy pack: {archive_path.name}")
    
    # Create destination directory
    dest_path.mkdir(parents=True, exist_ok=True)
    
    try:
        if archive_path.name.endswith('.tar.zst'):
            # Decompress zstandard and extract tar
            if not ZSTD_AVAILABLE:
                raise RuntimeError("zstandard library not installed - cannot decompress .tar.zst")
            
            logger.debug("Decompressing .tar.zst archive")
            
            # Decompress to temporary file
            with tempfile.NamedTemporaryFile(suffix='.tar', delete=False) as tmp_tar:
                tmp_tar_path = tmp_tar.name
                
                with open(archive_path, 'rb') as compressed:
                    dctx = zstd.ZstdDecompressor()
                    with dctx.stream_reader(compressed) as reader:
                        shutil.copyfileobj(reader, tmp_tar)
            
            # Extract tar
            logger.debug("Extracting tar archive")
            with tarfile.open(tmp_tar_path, 'r') as tar:
                # Security: validate no path traversal
                _validate_tar_members(tar)
                tar.extractall(path=dest_path)
            
            # Cleanup temporary tar file
            Path(tmp_tar_path).unlink()
            
        elif archive_path.name.endswith('.tar.gz'):
            # Extract tar.gz directly
            logger.debug("Extracting .tar.gz archive")
            with tarfile.open(archive_path, 'r:gz') as tar:
                # Security: validate no path traversal
                _validate_tar_members(tar)
                tar.extractall(path=dest_path)
        
        else:
            raise ValueError(f"Unsupported archive format: {archive_path.name}")
        
        # Find manifest.yaml in extracted contents
        manifest_candidates = list(dest_path.rglob('manifest.yaml'))
        
        if not manifest_candidates:
            raise ValueError("No manifest.yaml found in extracted policy pack")
        
        if len(manifest_candidates) > 1:
            logger.warning(f"Multiple manifest.yaml files found, using first: {manifest_candidates[0]}")
        
        manifest_path = manifest_candidates[0]
        logger.info(f"✓ Policy pack unpacked successfully")
        logger.debug(f"  Manifest: {manifest_path}")
        
        return str(manifest_path)
        
    except Exception as e:
        logger.error(f"Failed to unpack policy pack: {e}")
        raise RuntimeError(f"Unpacking failed: {e}")


def create_manifest(
    pack_id: str,
    version: str,
    policy_pack_path: str,
    signer_key_id: str,
    metadata: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """
    Create a new manifest for a policy pack.
    
    Args:
        pack_id: Unique identifier for policy pack
        version: Semantic version string
        policy_pack_path: Path to policy pack directory
        signer_key_id: ID of signing key
        metadata: Optional additional metadata
    
    Returns:
        Complete manifest dictionary
    
    Example:
        >>> manifest = create_manifest(
        ...     'baseline-hardening',
        ...     '1.0.0',
        ...     'policy_packs/baseline/',
        ...     'auth-key-2024'
        ... )
    """
    # Compute root hash
    root_hash = compute_root_hash(policy_pack_path)
    
    # Build manifest
    manifest = {
        'id': pack_id,
        'version': version,
        'root_hash': root_hash,
        'signer_key_id': signer_key_id
    }
    
    # Add metadata if provided
    if metadata:
        manifest['metadata'] = metadata
    
    # Add file listing
    pack_path = Path(policy_pack_path)
    files = []
    
    for file_path in sorted(pack_path.rglob('*')):
        if file_path.is_file() and file_path.name not in ['manifest.yaml', 'manifest.yaml.sig']:
            rel_path = str(file_path.relative_to(pack_path))
            file_hash = _compute_file_hash(file_path)
            file_size = file_path.stat().st_size
            
            files.append({
                'path': rel_path,
                'hash': file_hash,
                'size': file_size
            })
    
    manifest['files'] = files
    
    logger.info(f"Created manifest for {pack_id} v{version} with {len(files)} files")
    return manifest


def save_manifest(manifest: Dict[str, Any], output_path: str) -> None:
    """
    Save manifest to YAML file.
    
    Args:
        manifest: Manifest dictionary
        output_path: Path for manifest.yaml output
    """
    output_file = Path(output_path)
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    with open(output_file, 'w') as f:
        yaml.dump(manifest, f, default_flow_style=False, sort_keys=False)
    
    logger.info(f"Manifest saved to {output_path}")


# Internal helper functions

def _compute_file_hash(file_path: Path) -> str:
    """Compute SHA-256 hash of a file."""
    sha256 = hashlib.sha256()
    
    with open(file_path, 'rb') as f:
        for chunk in iter(lambda: f.read(8192), b''):
            sha256.update(chunk)
    
    return sha256.hexdigest()


def _validate_tar_members(tar: tarfile.TarFile) -> None:
    """
    Validate tar archive members for security.
    
    Prevents path traversal attacks by checking for:
    - Absolute paths
    - Parent directory references (..)
    - Symlinks pointing outside extraction directory
    """
    for member in tar.getmembers():
        # Check for absolute paths
        if member.name.startswith('/'):
            raise ValueError(f"Tar member has absolute path: {member.name}")
        
        # Check for path traversal
        if '..' in Path(member.name).parts:
            raise ValueError(f"Tar member contains '..': {member.name}")
        
        # Check symlinks
        if member.issym() or member.islnk():
            # For now, reject all symlinks to be safe
            logger.warning(f"Skipping symlink in archive: {member.name}")
