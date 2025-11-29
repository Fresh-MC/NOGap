"""
NOGap Kiosk Mode - Test Suite

This package contains unit and integration tests for the kiosk orchestrator.

Test Categories:
- Unit tests: Fast, isolated tests of individual components
- Integration tests: Tests involving multiple components or external resources
- Crypto tests: Ed25519 signature verification
- USB tests: Authority pack import
- Deployment tests: SSH/WinRM deployment operations
- Database tests: SQLite operations

Run all tests:
    pytest

Run specific test category:
    pytest -m unit
    pytest -m integration
    pytest -m crypto

Run with coverage:
    pytest --cov=src --cov-report=html

Run specific test file:
    pytest tests/test_config.py -v
"""

__version__ = "0.1.0"
