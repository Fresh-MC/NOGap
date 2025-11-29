"""
Cryptographic Signature Verification Module

Handles Ed25519 signature verification for authority packages.
"""

import base64
import logging
from pathlib import Path
from typing import Dict, Any, List

try:
    import nacl.signing
    import nacl.encoding
    import nacl.exceptions
    NACL_AVAILABLE = True
except ImportError:
    NACL_AVAILABLE = False
    logging.warning("PyNaCl not available - signature verification disabled")

logger = logging.getLogger(__name__)


def verify_signature(data: bytes, signature: bytes, public_key: str) -> bool:
    """
    Verify Ed25519 signature on data.
    
    Args:
        data: Raw data bytes
        signature: Signature bytes (64 bytes for Ed25519)
        public_key: Base64-encoded public key
    
    Returns:
        True if signature is valid, False otherwise
    """
    if not NACL_AVAILABLE:
        logger.error("Cannot verify signature - PyNaCl not installed")
        return False
    
    try:
        # Decode public key from base64
        verify_key = nacl.signing.VerifyKey(
            public_key,
            encoder=nacl.encoding.Base64Encoder
        )
        
        # Verify signature
        verify_key.verify(data, signature)
        logger.debug("Signature verification successful")
        return True
        
    except nacl.exceptions.BadSignatureError:
        logger.warning("Signature verification failed - invalid signature")
        return False
    except Exception as e:
        logger.error(f"Signature verification error: {e}")
        return False


def verify_file_signature(file_path: str, public_key: str) -> bool:
    """
    Verify detached signature file for a data file.
    
    Expected structure:
    - data_file.tar.gz
    - data_file.tar.gz.sig (contains 64-byte signature)
    
    Args:
        file_path: Path to data file
        public_key: Base64-encoded public key
    
    Returns:
        True if signature is valid, False otherwise
    
    Raises:
        FileNotFoundError: If signature file is missing
    """
    if not NACL_AVAILABLE:
        logger.error("Cannot verify signature - PyNaCl not installed")
        return False
    
    data_file = Path(file_path)
    sig_file = Path(str(file_path) + '.sig')
    
    if not data_file.exists():
        raise FileNotFoundError(f"Data file not found: {file_path}")
    
    if not sig_file.exists():
        raise FileNotFoundError(f"Signature file not found: {sig_file}")
    
    # Read data and signature
    logger.debug(f"Verifying signature for {data_file.name}")
    data = data_file.read_bytes()
    signature = sig_file.read_bytes()
    
    return verify_signature(data, signature, public_key)


def load_public_key(public_key_b64: str):
    """
    Load Ed25519 public key from base64 string.
    
    Args:
        public_key_b64: Base64-encoded public key
    
    Returns:
        VerifyKey object
    
    Raises:
        ValueError: If key is invalid
    """
    if not NACL_AVAILABLE:
        raise ImportError("PyNaCl not installed")
    
    try:
        verify_key = nacl.signing.VerifyKey(
            public_key_b64,
            encoder=nacl.encoding.Base64Encoder
        )
        return verify_key
    except Exception as e:
        raise ValueError(f"Invalid public key: {e}")


def batch_verify_files(
    file_paths: List[str],
    public_key: str
) -> List[Dict[str, Any]]:
    """
    Verify multiple files in batch.
    
    Args:
        file_paths: List of file paths to verify
        public_key: Base64-encoded public key
    
    Returns:
        List of verification results with structure:
        [{'file': path, 'verified': bool, 'error': str}, ...]
    """
    results = []
    
    for file_path in file_paths:
        try:
            verified = verify_file_signature(file_path, public_key)
            results.append({
                'file': file_path,
                'verified': verified,
                'error': None if verified else 'Signature verification failed'
            })
        except Exception as e:
            results.append({
                'file': file_path,
                'verified': False,
                'error': str(e)
            })
    
    verified_count = sum(1 for r in results if r['verified'])
    logger.info(f"Batch verification: {verified_count}/{len(file_paths)} files verified")
    
    return results


def get_enabled_keys(trusted_keys: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Filter and return only enabled trusted keys.
    
    Args:
        trusted_keys: Trusted keys configuration
    
    Returns:
        List of enabled key configurations
    """
    keys = trusted_keys.get('keys', [])
    enabled = [k for k in keys if k.get('enabled', False)]
    
    logger.debug(f"Found {len(enabled)} enabled keys out of {len(keys)} total")
    return enabled


def try_verify_with_any_key(
    data: bytes,
    signature: bytes,
    trusted_keys: Dict[str, Any]
) -> bool:
    """
    Try to verify signature with any enabled trusted key.
    
    Args:
        data: Data bytes
        signature: Signature bytes
        trusted_keys: Trusted keys configuration
    
    Returns:
        True if verification succeeds with any key, False otherwise
    """
    enabled_keys = get_enabled_keys(trusted_keys)
    
    if not enabled_keys:
        logger.error("No enabled trusted keys available")
        return False
    
    for key_config in enabled_keys:
        public_key = key_config.get('public_key')
        key_id = key_config.get('key_id', 'unknown')
        
        logger.debug(f"Trying verification with key: {key_id}")
        
        if verify_signature(data, signature, public_key):
            logger.info(f"✓ Signature verified with key: {key_id}")
            return True
    
    logger.warning("✗ Signature verification failed with all trusted keys")
    return False
