"""
Runner Interfaces for NOGap Kiosk

This package provides abstract and concrete runner implementations for
executing remote operations on deployment endpoints.

Author: NOGap Team
Stage: 5 - Runner Interfaces & Abstract Worker Contract
"""

from .runner_base import (
    Runner,
    RunnerResult,
    RunnerError,
    RunnerConnectionError,
    RunnerAuthenticationError,
    RunnerTimeoutError,
    RunnerExecutionError,
    RunnerFileTransferError
)

from .ssh_runner import SSHRunner
from .winrm_runner import WinRMRunner

__all__ = [
    # Abstract base
    'Runner',
    'RunnerResult',
    
    # Exceptions
    'RunnerError',
    'RunnerConnectionError',
    'RunnerAuthenticationError',
    'RunnerTimeoutError',
    'RunnerExecutionError',
    'RunnerFileTransferError',
    
    # Concrete implementations
    'SSHRunner',
    'WinRMRunner'
]
