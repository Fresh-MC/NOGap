"""
Unit tests for Content-Addressed Storage (CAS).

Tests cover:
- Storing files and generating content hashes
- Retrieving files by content hash
- Deduplication
- Large file handling
- Concurrent access
- Cleanup operations
"""

import pytest
import hashlib
from pathlib import Path
import tempfile
import threading
import time

from src.cas import (
    ContentAddressedStorage,
    CASError,
    HashCollisionError,
    FileNotFoundError as CASFileNotFoundError
)


@pytest.fixture
def cas_store(tmp_path):
    """Create a CAS store in a temporary directory."""
    store_path = tmp_path / "cas"
    store_path.mkdir()
    return ContentAddressedStorage(store_path)


@pytest.fixture
def sample_file(tmp_path):
    """Create a sample file for testing."""
    test_file = tmp_path / "sample.txt"
    test_file.write_text("Hello, NOGap!")
    return test_file


@pytest.fixture
def large_file(tmp_path):
    """Create a large file (10 MB) for testing."""
    large_file = tmp_path / "large.bin"
    # Create 10 MB file
    with open(large_file, 'wb') as f:
        f.write(b'x' * (10 * 1024 * 1024))
    return large_file


class TestCASBasicOperations:
    """Test basic CAS operations."""
    
    def test_store_and_retrieve(self, cas_store, sample_file):
        """Test storing and retrieving files from CAS."""
        # Store file
        content_hash = cas_store.store(sample_file)
        
        assert content_hash.startswith("sha256:")
        
        # Retrieve file
        retrieved_path = cas_store.retrieve(content_hash)
        assert retrieved_path.exists()
        assert retrieved_path.read_text() == "Hello, NOGap!"
    
    def test_content_hash_correctness(self, cas_store, sample_file):
        """Test that content hash is correctly calculated."""
        content_hash = cas_store.store(sample_file)
        
        # Calculate expected hash
        with open(sample_file, 'rb') as f:
            expected_hash = hashlib.sha256(f.read()).hexdigest()
        
        assert content_hash == f"sha256:{expected_hash}"
    
    def test_store_returns_same_hash_for_same_content(self, cas_store, tmp_path):
        """Test that identical content produces same hash."""
        file1 = tmp_path / "file1.txt"
        file2 = tmp_path / "file2.txt"
        
        file1.write_text("identical content")
        file2.write_text("identical content")
        
        hash1 = cas_store.store(file1)
        hash2 = cas_store.store(file2)
        
        assert hash1 == hash2
    
    def test_retrieve_nonexistent_file(self, cas_store):
        """Test retrieving a file that doesn't exist."""
        with pytest.raises(CASFileNotFoundError):
            cas_store.retrieve("sha256:nonexistent")
    
    def test_store_preserves_file_content(self, cas_store, tmp_path):
        """Test that stored files preserve exact content."""
        # Create file with specific binary content
        test_file = tmp_path / "binary.dat"
        test_content = bytes(range(256))
        test_file.write_bytes(test_content)
        
        # Store and retrieve
        content_hash = cas_store.store(test_file)
        retrieved_path = cas_store.retrieve(content_hash)
        
        # Verify exact match
        assert retrieved_path.read_bytes() == test_content


class TestCASDeduplication:
    """Test CAS deduplication functionality."""
    
    def test_duplicate_content_not_stored_twice(self, cas_store, tmp_path):
        """Test that duplicate content is deduplicated."""
        file1 = tmp_path / "file1.txt"
        file2 = tmp_path / "file2.txt"
        
        file1.write_text("duplicate content")
        file2.write_text("duplicate content")
        
        hash1 = cas_store.store(file1)
        
        # Get initial storage size
        initial_size = cas_store.get_storage_size()
        
        hash2 = cas_store.store(file2)
        
        # Storage size should not increase
        final_size = cas_store.get_storage_size()
        assert final_size == initial_size
        
        # Both should reference same hash
        assert hash1 == hash2
    
    def test_reference_counting(self, cas_store, tmp_path):
        """Test that CAS maintains reference counts for deduplication."""
        file1 = tmp_path / "file1.txt"
        file1.write_text("content")
        
        hash1 = cas_store.store(file1, ref_id="ref1")
        hash2 = cas_store.store(file1, ref_id="ref2")
        
        assert hash1 == hash2
        
        # Should have 2 references
        assert cas_store.get_reference_count(hash1) == 2
        
        # Remove one reference
        cas_store.remove_reference(hash1, "ref1")
        assert cas_store.get_reference_count(hash1) == 1
        
        # Remove last reference
        cas_store.remove_reference(hash1, "ref2")
        
        # File should be eligible for cleanup
        assert cas_store.is_orphaned(hash1) is True


class TestCASLargeFiles:
    """Test CAS handling of large files."""
    
    def test_store_large_file(self, cas_store, large_file):
        """Test storing a large file."""
        content_hash = cas_store.store(large_file)
        
        assert content_hash.startswith("sha256:")
        
        # Retrieve and verify size
        retrieved_path = cas_store.retrieve(content_hash)
        assert retrieved_path.stat().st_size == large_file.stat().st_size
    
    def test_chunked_storage_for_large_files(self, cas_store, tmp_path):
        """Test that large files are stored in chunks."""
        # Create 50 MB file
        large_file = tmp_path / "very_large.bin"
        chunk_size = 5 * 1024 * 1024  # 5 MB chunks
        
        with open(large_file, 'wb') as f:
            for _ in range(10):
                f.write(b'y' * chunk_size)
        
        # Store with chunking enabled
        content_hash = cas_store.store(large_file, use_chunking=True)
        
        # Should create multiple chunk files
        chunks = cas_store.get_chunks(content_hash)
        assert len(chunks) > 1
        
        # Retrieve should reassemble chunks
        retrieved_path = cas_store.retrieve(content_hash)
        assert retrieved_path.stat().st_size == large_file.stat().st_size
    
    def test_partial_file_retrieval(self, cas_store, large_file):
        """Test retrieving partial content from large file."""
        content_hash = cas_store.store(large_file)
        
        # Retrieve only first 1 MB
        partial_content = cas_store.retrieve_partial(
            content_hash,
            offset=0,
            length=1024 * 1024
        )
        
        assert len(partial_content) == 1024 * 1024


class TestCASConcurrency:
    """Test CAS concurrent access."""
    
    def test_concurrent_stores(self, cas_store, tmp_path):
        """Test concurrent storing of files."""
        num_threads = 10
        files = []
        hashes = [None] * num_threads
        
        # Create test files
        for i in range(num_threads):
            test_file = tmp_path / f"file_{i}.txt"
            test_file.write_text(f"Content {i}")
            files.append(test_file)
        
        def store_file(index):
            hashes[index] = cas_store.store(files[index])
        
        # Store files concurrently
        threads = []
        for i in range(num_threads):
            thread = threading.Thread(target=store_file, args=(i,))
            threads.append(thread)
            thread.start()
        
        # Wait for all threads
        for thread in threads:
            thread.join()
        
        # Verify all files were stored
        assert all(h is not None for h in hashes)
        assert all(h.startswith("sha256:") for h in hashes)
    
    def test_concurrent_retrieve(self, cas_store, sample_file):
        """Test concurrent retrieval of same file."""
        content_hash = cas_store.store(sample_file)
        
        num_threads = 10
        results = [None] * num_threads
        
        def retrieve_file(index):
            results[index] = cas_store.retrieve(content_hash)
        
        # Retrieve concurrently
        threads = []
        for i in range(num_threads):
            thread = threading.Thread(target=retrieve_file, args=(i,))
            threads.append(thread)
            thread.start()
        
        for thread in threads:
            thread.join()
        
        # All retrievals should succeed
        assert all(r is not None for r in results)
        assert all(r.exists() for r in results)
    
    def test_thread_safe_reference_counting(self, cas_store, sample_file):
        """Test that reference counting is thread-safe."""
        content_hash = cas_store.store(sample_file)
        
        num_threads = 50
        
        def add_reference(index):
            cas_store.add_reference(content_hash, f"ref_{index}")
        
        threads = []
        for i in range(num_threads):
            thread = threading.Thread(target=add_reference, args=(i,))
            threads.append(thread)
            thread.start()
        
        for thread in threads:
            thread.join()
        
        # Should have exactly num_threads + 1 references (including initial store)
        assert cas_store.get_reference_count(content_hash) == num_threads + 1


class TestCASCleanup:
    """Test CAS cleanup operations."""
    
    def test_cleanup_orphaned_blobs(self, cas_store, tmp_path):
        """Test cleanup of orphaned blobs."""
        # Store and remove references
        file1 = tmp_path / "file1.txt"
        file1.write_text("content 1")
        
        hash1 = cas_store.store(file1, ref_id="ref1")
        cas_store.remove_reference(hash1, "ref1")
        
        # Run cleanup
        cleaned = cas_store.cleanup_orphaned()
        
        assert cleaned == 1
        
        # File should no longer be retrievable
        with pytest.raises(CASFileNotFoundError):
            cas_store.retrieve(hash1)
    
    def test_cleanup_preserves_referenced_blobs(self, cas_store, sample_file):
        """Test that cleanup preserves referenced blobs."""
        content_hash = cas_store.store(sample_file, ref_id="keep")
        
        # Run cleanup
        cleaned = cas_store.cleanup_orphaned()
        
        # Should not clean referenced blob
        assert cleaned == 0
        
        # File should still be retrievable
        retrieved = cas_store.retrieve(content_hash)
        assert retrieved.exists()
    
    def test_cleanup_old_blobs(self, cas_store, tmp_path):
        """Test cleanup of old unreferenced blobs."""
        file1 = tmp_path / "old_file.txt"
        file1.write_text("old content")
        
        hash1 = cas_store.store(file1, ref_id="old_ref")
        
        # Simulate old timestamp
        cas_store.set_blob_timestamp(hash1, time.time() - (90 * 24 * 3600))  # 90 days old
        
        # Remove reference
        cas_store.remove_reference(hash1, "old_ref")
        
        # Cleanup with age threshold
        cleaned = cas_store.cleanup_orphaned(max_age_days=30)
        
        assert cleaned == 1
    
    def test_get_storage_statistics(self, cas_store, tmp_path):
        """Test getting storage statistics."""
        # Store some files
        for i in range(5):
            test_file = tmp_path / f"file_{i}.txt"
            test_file.write_text(f"Content {i}")
            cas_store.store(test_file)
        
        stats = cas_store.get_statistics()
        
        assert stats['total_blobs'] == 5
        assert stats['total_size'] > 0
        assert stats['orphaned_blobs'] == 0


class TestCASVerification:
    """Test CAS integrity verification."""
    
    def test_verify_blob_integrity(self, cas_store, sample_file):
        """Test verification of stored blob integrity."""
        content_hash = cas_store.store(sample_file)
        
        # Verify integrity
        assert cas_store.verify_integrity(content_hash) is True
    
    def test_detect_corrupted_blob(self, cas_store, sample_file):
        """Test detection of corrupted blobs."""
        content_hash = cas_store.store(sample_file)
        
        # Corrupt the stored file
        blob_path = cas_store._get_blob_path(content_hash)
        with open(blob_path, 'ab') as f:
            f.write(b'corruption')
        
        # Verification should fail
        assert cas_store.verify_integrity(content_hash) is False
    
    def test_verify_all_blobs(self, cas_store, tmp_path):
        """Test verification of all stored blobs."""
        # Store multiple files
        hashes = []
        for i in range(3):
            test_file = tmp_path / f"file_{i}.txt"
            test_file.write_text(f"Content {i}")
            hashes.append(cas_store.store(test_file))
        
        # Verify all
        results = cas_store.verify_all()
        
        assert len(results) == 3
        assert all(r['valid'] for r in results)
    
    def test_repair_corrupted_blob(self, cas_store, sample_file):
        """Test repair of corrupted blob (if backup exists)."""
        content_hash = cas_store.store(sample_file)
        
        # Create backup
        cas_store.create_backup(content_hash)
        
        # Corrupt main blob
        blob_path = cas_store._get_blob_path(content_hash)
        blob_path.write_bytes(b'corrupted')
        
        # Repair from backup
        repaired = cas_store.repair_from_backup(content_hash)
        
        assert repaired is True
        assert cas_store.verify_integrity(content_hash) is True


class TestCASHashAlgorithms:
    """Test support for different hash algorithms."""
    
    def test_sha256_hash(self, tmp_path):
        """Test SHA-256 hashing (default)."""
        cas_store = ContentAddressedStorage(tmp_path, hash_algorithm='sha256')
        
        test_file = tmp_path / "test.txt"
        test_file.write_text("test content")
        
        content_hash = cas_store.store(test_file)
        assert content_hash.startswith("sha256:")
    
    def test_sha512_hash(self, tmp_path):
        """Test SHA-512 hashing."""
        cas_store = ContentAddressedStorage(tmp_path, hash_algorithm='sha512')
        
        test_file = tmp_path / "test.txt"
        test_file.write_text("test content")
        
        content_hash = cas_store.store(test_file)
        assert content_hash.startswith("sha512:")
    
    def test_blake2b_hash(self, tmp_path):
        """Test BLAKE2b hashing."""
        cas_store = ContentAddressedStorage(tmp_path, hash_algorithm='blake2b')
        
        test_file = tmp_path / "test.txt"
        test_file.write_text("test content")
        
        content_hash = cas_store.store(test_file)
        assert content_hash.startswith("blake2b:")


class TestCASExportImport:
    """Test CAS export and import functionality."""
    
    def test_export_blob(self, cas_store, sample_file, tmp_path):
        """Test exporting a blob to external location."""
        content_hash = cas_store.store(sample_file)
        
        export_path = tmp_path / "exported.txt"
        cas_store.export_blob(content_hash, export_path)
        
        assert export_path.exists()
        assert export_path.read_text() == "Hello, NOGap!"
    
    def test_import_blob(self, tmp_path):
        """Test importing a blob with known hash."""
        cas_store = ContentAddressedStorage(tmp_path / "cas")
        
        # Create external file
        external_file = tmp_path / "external.txt"
        external_file.write_text("imported content")
        
        # Import with expected hash
        with open(external_file, 'rb') as f:
            expected_hash = hashlib.sha256(f.read()).hexdigest()
        
        content_hash = cas_store.import_blob(
            external_file,
            expected_hash=f"sha256:{expected_hash}"
        )
        
        assert content_hash == f"sha256:{expected_hash}"
        
        # Should be retrievable
        retrieved = cas_store.retrieve(content_hash)
        assert retrieved.read_text() == "imported content"
    
    def test_import_rejects_hash_mismatch(self, tmp_path):
        """Test that import rejects hash mismatch."""
        cas_store = ContentAddressedStorage(tmp_path / "cas")
        
        external_file = tmp_path / "external.txt"
        external_file.write_text("content")
        
        with pytest.raises(CASError, match="hash mismatch"):
            cas_store.import_blob(
                external_file,
                expected_hash="sha256:wronghash"
            )


class TestCASMetadata:
    """Test CAS metadata tracking."""
    
    def test_store_with_metadata(self, cas_store, sample_file):
        """Test storing file with metadata."""
        metadata = {
            "source": "usb-a",
            "package": "nginx",
            "version": "1.24.0"
        }
        
        content_hash = cas_store.store(sample_file, metadata=metadata)
        
        # Retrieve metadata
        stored_metadata = cas_store.get_metadata(content_hash)
        
        assert stored_metadata['source'] == "usb-a"
        assert stored_metadata['package'] == "nginx"
        assert stored_metadata['version'] == "1.24.0"
    
    def test_update_metadata(self, cas_store, sample_file):
        """Test updating blob metadata."""
        content_hash = cas_store.store(sample_file)
        
        # Add metadata later
        cas_store.update_metadata(content_hash, {"deployed": True})
        
        metadata = cas_store.get_metadata(content_hash)
        assert metadata['deployed'] is True
    
    def test_search_by_metadata(self, cas_store, tmp_path):
        """Test searching blobs by metadata."""
        # Store files with different metadata
        for i in range(3):
            test_file = tmp_path / f"file_{i}.txt"
            test_file.write_text(f"Content {i}")
            metadata = {"package": "nginx" if i < 2 else "apache"}
            cas_store.store(test_file, metadata=metadata)
        
        # Search for nginx blobs
        results = cas_store.search_by_metadata({"package": "nginx"})
        
        assert len(results) == 2
