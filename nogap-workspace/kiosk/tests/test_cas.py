"""
Unit tests for cas.py (Content-Addressable Storage) module
Tests CAS storage, retrieval, verification, deduplication, and integrity checking
"""

import pytest
import os
import tempfile
import shutil
from pathlib import Path

# Import the CAS module
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from cas import CASStore, CASError, CASIntegrityError


# Fixtures

@pytest.fixture
def temp_dir():
    """Create a temporary directory for test files"""
    tmpdir = tempfile.mkdtemp()
    yield tmpdir
    shutil.rmtree(tmpdir)


@pytest.fixture
def cas_store(temp_dir):
    """Create a CASStore instance for testing"""
    base_path = Path(temp_dir) / "data" / "policy_packs"
    return CASStore(str(base_path), pack_id="test-pack", version="1.0.0")


@pytest.fixture
def sample_data():
    """Sample data for testing"""
    return {
        'text': b"Hello, World!",
        'json': b'{"key": "value", "number": 42}',
        'binary': bytes(range(256))
    }


# Test Cases

class TestCASStoreInitialization:
    """Tests for CASStore initialization"""
    
    def test_store_initialization(self, temp_dir):
        """Test that CASStore initializes correctly"""
        base_path = Path(temp_dir) / "data"
        store = CASStore(str(base_path), pack_id="init-test", version="2.0.0")
        
        assert store.pack_id == "init-test"
        assert store.version == "2.0.0"
        assert Path(store.objects_dir).exists()
    
    def test_store_creates_directories(self, temp_dir):
        """Test that CASStore creates necessary directories"""
        base_path = Path(temp_dir) / "nonexistent" / "path"
        store = CASStore(str(base_path), pack_id="dir-test", version="1.0.0")
        
        expected_path = base_path / "dir-test" / "1.0.0" / "objects"
        assert expected_path.exists()


class TestStoreObject:
    """Tests for store_object() method"""
    
    def test_store_object_basic(self, cas_store, sample_data):
        """Test storing a basic object"""
        obj_hash = cas_store.store_object(sample_data['text'])
        
        assert obj_hash is not None
        assert len(obj_hash) == 64  # SHA-256 hex
        
        # Verify object file exists
        obj_path = Path(cas_store.objects_dir) / obj_hash
        assert obj_path.exists()
    
    def test_store_object_with_expected_hash(self, cas_store, sample_data):
        """Test storing object with expected hash validation"""
        import hashlib
        
        # Compute expected hash
        expected_hash = hashlib.sha256(sample_data['text']).hexdigest()
        
        # Store with expected hash
        obj_hash = cas_store.store_object(sample_data['text'], expected_hash=expected_hash)
        
        assert obj_hash == expected_hash
    
    def test_store_object_hash_mismatch(self, cas_store, sample_data):
        """Test that hash mismatch raises error"""
        wrong_hash = 'a' * 64
        
        with pytest.raises(CASIntegrityError) as exc_info:
            cas_store.store_object(sample_data['text'], expected_hash=wrong_hash)
        
        assert 'mismatch' in str(exc_info.value).lower()
    
    def test_store_object_deduplication(self, cas_store, sample_data):
        """Test that storing same object twice uses deduplication"""
        # Store first time
        hash1 = cas_store.store_object(sample_data['text'])
        
        # Get initial file metadata
        obj_path = Path(cas_store.objects_dir) / hash1
        initial_mtime = obj_path.stat().st_mtime
        
        # Store again (should detect duplicate)
        hash2 = cas_store.store_object(sample_data['text'])
        
        assert hash1 == hash2
        
        # File should not be rewritten (mtime unchanged)
        final_mtime = obj_path.stat().st_mtime
        assert abs(final_mtime - initial_mtime) < 0.01  # Allow small timing difference


class TestRetrieveObject:
    """Tests for retrieve_object() method"""
    
    def test_retrieve_stored_object(self, cas_store, sample_data):
        """Test retrieving a stored object"""
        # Store object
        obj_hash = cas_store.store_object(sample_data['json'])
        
        # Retrieve object
        retrieved = cas_store.retrieve_object(obj_hash)
        
        assert retrieved == sample_data['json']
    
    def test_retrieve_with_verification(self, cas_store, sample_data):
        """Test retrieving object with integrity verification"""
        obj_hash = cas_store.store_object(sample_data['binary'])
        
        # Retrieve with verification
        retrieved = cas_store.retrieve_object(obj_hash, verify=True)
        
        assert retrieved == sample_data['binary']
    
    def test_retrieve_nonexistent_object(self, cas_store):
        """Test retrieving an object that doesn't exist"""
        fake_hash = 'b' * 64
        
        with pytest.raises(CASError) as exc_info:
            cas_store.retrieve_object(fake_hash)
        
        assert 'not found' in str(exc_info.value).lower()
    
    def test_retrieve_corrupted_object(self, cas_store, sample_data):
        """Test that corrupted object fails verification"""
        # Store object
        obj_hash = cas_store.store_object(sample_data['text'])
        
        # Corrupt the stored file
        obj_path = Path(cas_store.objects_dir) / obj_hash
        obj_path.write_bytes(b"corrupted data")
        
        # Retrieve without verification should work
        retrieved_no_verify = cas_store.retrieve_object(obj_hash, verify=False)
        assert retrieved_no_verify == b"corrupted data"
        
        # Retrieve with verification should fail
        with pytest.raises(CASIntegrityError) as exc_info:
            cas_store.retrieve_object(obj_hash, verify=True)
        
        assert 'integrity' in str(exc_info.value).lower()


class TestVerifyObject:
    """Tests for verify_object() method"""
    
    def test_verify_valid_object(self, cas_store, sample_data):
        """Test verifying a valid stored object"""
        obj_hash = cas_store.store_object(sample_data['text'])
        
        result = cas_store.verify_object(obj_hash)
        
        assert result is True
    
    def test_verify_corrupted_object(self, cas_store, sample_data):
        """Test verifying a corrupted object"""
        obj_hash = cas_store.store_object(sample_data['text'])
        
        # Corrupt the file
        obj_path = Path(cas_store.objects_dir) / obj_hash
        obj_path.write_bytes(b"corrupted")
        
        result = cas_store.verify_object(obj_hash)
        
        assert result is False
    
    def test_verify_nonexistent_object(self, cas_store):
        """Test verifying a non-existent object"""
        fake_hash = 'c' * 64
        
        with pytest.raises(CASError):
            cas_store.verify_object(fake_hash)


class TestStoreAndRetrieveFile:
    """Tests for store_file() and retrieve_to_file() methods"""
    
    def test_store_file(self, cas_store, temp_dir):
        """Test storing a file"""
        # Create source file
        source_file = Path(temp_dir) / "source.txt"
        source_file.write_text("Test file content")
        
        # Store file
        obj_hash = cas_store.store_file(str(source_file))
        
        assert obj_hash is not None
        assert len(obj_hash) == 64
    
    def test_retrieve_to_file(self, cas_store, temp_dir):
        """Test retrieving an object to a file"""
        # Create and store source file
        source_file = Path(temp_dir) / "source.txt"
        source_content = "Test file content for retrieval"
        source_file.write_text(source_content)
        
        obj_hash = cas_store.store_file(str(source_file))
        
        # Retrieve to new file
        dest_file = Path(temp_dir) / "retrieved.txt"
        cas_store.retrieve_to_file(obj_hash, str(dest_file))
        
        assert dest_file.exists()
        assert dest_file.read_text() == source_content
    
    def test_retrieve_to_file_with_verification(self, cas_store, temp_dir):
        """Test retrieving to file with integrity verification"""
        source_file = Path(temp_dir) / "source.bin"
        source_file.write_bytes(bytes(range(100)))
        
        obj_hash = cas_store.store_file(str(source_file))
        
        dest_file = Path(temp_dir) / "dest.bin"
        cas_store.retrieve_to_file(obj_hash, str(dest_file), verify=True)
        
        assert dest_file.read_bytes() == bytes(range(100))


class TestListObjects:
    """Tests for list_objects() method"""
    
    def test_list_empty_store(self, cas_store):
        """Test listing objects in an empty store"""
        objects = cas_store.list_objects()
        
        assert objects == []
    
    def test_list_multiple_objects(self, cas_store, sample_data):
        """Test listing multiple stored objects"""
        # Store multiple objects
        hash1 = cas_store.store_object(sample_data['text'])
        hash2 = cas_store.store_object(sample_data['json'])
        hash3 = cas_store.store_object(sample_data['binary'])
        
        objects = cas_store.list_objects()
        
        assert len(objects) == 3
        assert hash1 in objects
        assert hash2 in objects
        assert hash3 in objects


class TestVerifyAllObjects:
    """Tests for verify_all_objects() method"""
    
    def test_verify_all_valid(self, cas_store, sample_data):
        """Test verifying all objects when all are valid"""
        # Store multiple objects
        cas_store.store_object(sample_data['text'])
        cas_store.store_object(sample_data['json'])
        cas_store.store_object(sample_data['binary'])
        
        result = cas_store.verify_all_objects()
        
        assert result['total'] == 3
        assert result['valid'] == 3
        assert result['invalid'] == 0
        assert len(result['invalid_hashes']) == 0
    
    def test_verify_all_with_corruption(self, cas_store, sample_data):
        """Test verifying all objects when some are corrupted"""
        # Store objects
        hash1 = cas_store.store_object(sample_data['text'])
        hash2 = cas_store.store_object(sample_data['json'])
        cas_store.store_object(sample_data['binary'])
        
        # Corrupt one object
        obj_path = Path(cas_store.objects_dir) / hash1
        obj_path.write_bytes(b"corrupted")
        
        result = cas_store.verify_all_objects()
        
        assert result['total'] == 3
        assert result['valid'] == 2
        assert result['invalid'] == 1
        assert hash1 in result['invalid_hashes']


class TestDeleteOperations:
    """Tests for delete_object() and delete_all_objects() methods"""
    
    def test_delete_object(self, cas_store, sample_data):
        """Test deleting a single object"""
        obj_hash = cas_store.store_object(sample_data['text'])
        
        # Verify object exists
        assert cas_store.object_exists(obj_hash)
        
        # Delete object
        cas_store.delete_object(obj_hash)
        
        # Verify object no longer exists
        assert not cas_store.object_exists(obj_hash)
    
    def test_delete_nonexistent_object(self, cas_store):
        """Test deleting a non-existent object"""
        fake_hash = 'd' * 64
        
        with pytest.raises(CASError):
            cas_store.delete_object(fake_hash)
    
    def test_delete_all_objects(self, cas_store, sample_data):
        """Test deleting all objects"""
        # Store multiple objects
        cas_store.store_object(sample_data['text'])
        cas_store.store_object(sample_data['json'])
        cas_store.store_object(sample_data['binary'])
        
        # Delete all
        cas_store.delete_all_objects()
        
        # Verify store is empty
        assert cas_store.list_objects() == []


class TestMetadataOperations:
    """Tests for get_object_count() and get_total_size() methods"""
    
    def test_get_object_count(self, cas_store, sample_data):
        """Test getting the count of stored objects"""
        assert cas_store.get_object_count() == 0
        
        cas_store.store_object(sample_data['text'])
        assert cas_store.get_object_count() == 1
        
        cas_store.store_object(sample_data['json'])
        assert cas_store.get_object_count() == 2
    
    def test_get_total_size(self, cas_store, sample_data):
        """Test getting total size of stored objects"""
        initial_size = cas_store.get_total_size()
        assert initial_size == 0
        
        cas_store.store_object(sample_data['text'])
        cas_store.store_object(sample_data['json'])
        
        total_size = cas_store.get_total_size()
        expected_size = len(sample_data['text']) + len(sample_data['json'])
        
        assert total_size == expected_size


class TestObjectExists:
    """Tests for object_exists() method"""
    
    def test_object_exists_true(self, cas_store, sample_data):
        """Test checking if an object exists (true case)"""
        obj_hash = cas_store.store_object(sample_data['text'])
        
        assert cas_store.object_exists(obj_hash) is True
    
    def test_object_exists_false(self, cas_store):
        """Test checking if an object exists (false case)"""
        fake_hash = 'e' * 64
        
        assert cas_store.object_exists(fake_hash) is False


# Integration test combining multiple operations
class TestCASWorkflow:
    """Integration tests for complete CAS workflows"""
    
    def test_complete_cas_workflow(self, temp_dir, sample_data):
        """Test complete workflow: store, retrieve, verify, delete"""
        # 1. Initialize store
        base_path = Path(temp_dir) / "data"
        store = CASStore(str(base_path), pack_id="workflow-test", version="1.0.0")
        
        # 2. Store multiple objects
        hash1 = store.store_object(sample_data['text'])
        hash2 = store.store_object(sample_data['json'])
        hash3 = store.store_object(sample_data['binary'])
        
        # 3. Verify all objects
        verify_result = store.verify_all_objects()
        assert verify_result['valid'] == 3
        
        # 4. Retrieve and verify
        retrieved = store.retrieve_object(hash2, verify=True)
        assert retrieved == sample_data['json']
        
        # 5. Check metadata
        assert store.get_object_count() == 3
        
        # 6. Delete one object
        store.delete_object(hash1)
        assert store.get_object_count() == 2
        
        # 7. Verify remaining objects
        assert store.object_exists(hash2)
        assert store.object_exists(hash3)
        assert not store.object_exists(hash1)


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
