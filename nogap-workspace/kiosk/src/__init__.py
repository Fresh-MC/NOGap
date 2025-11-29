"""
NOGap Kiosk Mode - Source Modules

This package contains the core implementation modules for the kiosk orchestrator.

Modules:
- config_loader: YAML/JSON configuration parsing
- crypto_verify: Ed25519 signature verification
- usb_importer: USB authority pack import and validation
- orchestrator: Main deployment orchestration logic
- ssh_pusher: SSH-based deployment for Linux/macOS
- winrm_pusher: WinRM-based deployment for Windows
- db_manager: SQLite database operations
- reporter: Report generation and compliance tracking
"""

__version__ = "0.1.0"
__author__ = "NOGap Team"
