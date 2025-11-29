"""
Unit tests for cryptographic signature verification
"""

import pytest
import base64
from pathlib import Path
import tempfile


@pytest.fixture
def test_keypair():
    """Generate a test Ed25519 keypair"""
    try:
        import nacl.signing
        import nacl.encoding
        
        # Generate signing key (private)
        signing_key = nacl.signing.SigningKey.generate()
        
        # Get verify key (public)
        verify_key = signing_key.verify_key
        
        return {
            'private': signing_key,
            'public': verify_key,
            'public_b64': verify_key.encode(encoder=nacl.encoding.Base64Encoder).decode()
        }
    except ImportError:
        pytest.skip("PyNaCl not installed")


@pytest.fixture
def test_data():
    """Sample data for signing"""
    return b"This is test data for signature verification"


@pytest.fixture
def signed_data(test_keypair, test_data):
    """Create signed test data"""
    import nacl.signing
    
    signing_key = test_keypair['private']
    signed = signing_key.sign(test_data)
    
    return {
        'data': test_data,
        'signature': signed.signature,
        'signed_message': signed
    }


@pytest.mark.unit
@pytest.mark.crypto
class TestCryptoVerify:
    """Test Ed25519 signature verification"""
    
    def test_verify_valid_signature(self, test_keypair, signed_data):
        """Test verification of valid signature"""
        from src.crypto_verify import verify_signature
        
        result = verify_signature(
            data=signed_data['data'],
            signature=signed_data['signature'],
            public_key=test_keypair['public_b64']
        )
        
        assert result is True
    
    def test_verify_invalid_signature(self, test_keypair, test_data):
        """Test verification of invalid signature"""
        from src.crypto_verify import verify_signature
        
        # Create bogus signature
        bogus_signature = b'\x00' * 64
        
        result = verify_signature(
            data=test_data,
            signature=bogus_signature,
            public_key=test_keypair['public_b64']
        )
        
        assert result is False
    
    def test_verify_tampered_data(self, test_keypair, signed_data):
        """Test verification with tampered data"""
        from src.crypto_verify import verify_signature
        
        # Tamper with data
        tampered_data = signed_data['data'] + b"TAMPERED"
        
        result = verify_signature(
            data=tampered_data,
            signature=signed_data['signature'],
            public_key=test_keypair['public_b64']
        )
        
        assert result is False
    
    def test_verify_wrong_public_key(self, signed_data):
        """Test verification with wrong public key"""
        from src.crypto_verify import verify_signature
        import nacl.signing
        import nacl.encoding
        
        # Generate different keypair
        wrong_key = nacl.signing.SigningKey.generate()
        wrong_public = wrong_key.verify_key.encode(
            encoder=nacl.encoding.Base64Encoder
        ).decode()
        
        result = verify_signature(
            data=signed_data['data'],
            signature=signed_data['signature'],
            public_key=wrong_public
        )
        
        assert result is False
    
    def test_verify_detached_signature_file(self, tmp_path, test_keypair, test_data):
        """Test verification of detached signature file"""
        from src.crypto_verify import verify_file_signature
        import nacl.signing
        
        # Create test file
        data_file = tmp_path / "test_package.tar.gz"
        data_file.write_bytes(test_data)
        
        # Create signature file
        signing_key = test_keypair['private']
        signed = signing_key.sign(test_data)
        
        sig_file = tmp_path / "test_package.tar.gz.sig"
        sig_file.write_bytes(signed.signature)
        
        # Verify
        result = verify_file_signature(
            file_path=str(data_file),
            public_key=test_keypair['public_b64']
        )
        
        assert result is True
    
    def test_verify_missing_signature_file(self, tmp_path, test_keypair, test_data):
        """Test verification when signature file is missing"""
        from src.crypto_verify import verify_file_signature
        
        # Create test file without signature
        data_file = tmp_path / "test_package.tar.gz"
        data_file.write_bytes(test_data)
        
        with pytest.raises(FileNotFoundError):
            verify_file_signature(
                file_path=str(data_file),
                public_key=test_keypair['public_b64']
            )
    
    def test_load_public_key_from_base64(self, test_keypair):
        """Test loading public key from base64 string"""
        from src.crypto_verify import load_public_key
        
        public_key = load_public_key(test_keypair['public_b64'])
        
        assert public_key is not None
        assert isinstance(public_key, bytes) or hasattr(public_key, 'verify')
    
    def test_load_public_key_invalid_base64(self):
        """Test loading invalid base64 public key"""
        from src.crypto_verify import load_public_key
        
        with pytest.raises(Exception):  # Could be ValueError or nacl exception
            load_public_key("invalid-base64-!@#$")
    
    def test_batch_verify_multiple_files(self, tmp_path, test_keypair):
        """Test batch verification of multiple files"""
        from src.crypto_verify import batch_verify_files
        import nacl.signing
        
        signing_key = test_keypair['private']
        files = []
        
        # Create multiple test files with signatures
        for i in range(3):
            data = f"Test data {i}".encode()
            data_file = tmp_path / f"package_{i}.tar.gz"
            data_file.write_bytes(data)
            
            signed = signing_key.sign(data)
            sig_file = tmp_path / f"package_{i}.tar.gz.sig"
            sig_file.write_bytes(signed.signature)
            
            files.append(str(data_file))
        
        # Batch verify
        results = batch_verify_files(
            file_paths=files,
            public_key=test_keypair['public_b64']
        )
        
        assert len(results) == 3
        assert all(r['verified'] for r in results)


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
