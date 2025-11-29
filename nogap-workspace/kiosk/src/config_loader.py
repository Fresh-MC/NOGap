"""
Configuration Loader Module

Handles loading and validation of YAML configuration files and JSON trusted keys.
"""

import yaml
import json
from pathlib import Path
from typing import Dict, Any, List, Tuple
import logging

logger = logging.getLogger(__name__)


def load_config(config_path: str) -> Dict[str, Any]:
    """
    Load YAML configuration file.
    
    Args:
        config_path: Path to kiosk.yaml
    
    Returns:
        Configuration dictionary
    
    Raises:
        FileNotFoundError: If config file doesn't exist
        yaml.YAMLError: If YAML is malformed
    """
    config_file = Path(config_path)
    
    if not config_file.exists():
        raise FileNotFoundError(f"Configuration file not found: {config_path}")
    
    logger.debug(f"Loading configuration from {config_path}")
    
    with open(config_file, 'r') as f:
        config = yaml.safe_load(f)
    
    logger.info(f"Configuration loaded successfully")
    return config


def load_trusted_keys(keys_path: str) -> Dict[str, Any]:
    """
    Load trusted Ed25519 public keys from JSON file.
    
    Args:
        keys_path: Path to trusted_keys.json
    
    Returns:
        Trusted keys dictionary
    
    Raises:
        FileNotFoundError: If keys file doesn't exist
        json.JSONDecodeError: If JSON is malformed
    """
    keys_file = Path(keys_path)
    
    if not keys_file.exists():
        raise FileNotFoundError(f"Trusted keys file not found: {keys_path}")
    
    logger.debug(f"Loading trusted keys from {keys_path}")
    
    with open(keys_file, 'r') as f:
        keys = json.load(f)
    
    enabled_count = sum(1 for k in keys.get('keys', []) if k.get('enabled', False))
    logger.info(f"Loaded {len(keys.get('keys', []))} keys ({enabled_count} enabled)")
    
    return keys


def validate_config(config: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """
    Validate configuration structure.
    
    Args:
        config: Configuration dictionary
    
    Returns:
        Tuple of (is_valid, list_of_errors)
    """
    errors = []
    
    # Check required top-level keys
    required_keys = ['kiosk', 'endpoints', 'deployment']
    for key in required_keys:
        if key not in config:
            errors.append(f"Missing required configuration section: {key}")
    
    # Validate endpoints
    if 'endpoints' in config:
        if not isinstance(config['endpoints'], list):
            errors.append("'endpoints' must be a list")
        else:
            for idx, endpoint in enumerate(config['endpoints']):
                if 'name' not in endpoint:
                    errors.append(f"Endpoint {idx} missing 'name'")
                if 'hostname' not in endpoint:
                    errors.append(f"Endpoint {idx} missing 'hostname'")
                if 'platform' not in endpoint:
                    errors.append(f"Endpoint {idx} missing 'platform'")
    
    is_valid = len(errors) == 0
    
    if is_valid:
        logger.debug("Configuration validation passed")
    else:
        logger.warning(f"Configuration validation failed: {errors}")
    
    return is_valid, errors


def get_enabled_endpoints(config: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Filter and return only enabled endpoints.
    
    Args:
        config: Configuration dictionary
    
    Returns:
        List of enabled endpoint configurations
    """
    endpoints = config.get('endpoints', [])
    enabled = [ep for ep in endpoints if ep.get('enabled', False)]
    
    logger.debug(f"Found {len(enabled)} enabled endpoints out of {len(endpoints)} total")
    return enabled


def get_endpoint_by_name(config: Dict[str, Any], name: str) -> Dict[str, Any]:
    """
    Find endpoint configuration by name.
    
    Args:
        config: Configuration dictionary
        name: Endpoint name
    
    Returns:
        Endpoint configuration or None if not found
    """
    endpoints = config.get('endpoints', [])
    for endpoint in endpoints:
        if endpoint.get('name') == name:
            return endpoint
    
    logger.warning(f"Endpoint '{name}' not found in configuration")
    return None
