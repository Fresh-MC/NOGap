"""
Unit tests for configuration loading
"""

import pytest
import tempfile
import os
from pathlib import Path
import yaml
import json


@pytest.fixture
def temp_config_dir(tmp_path):
    """Create temporary config directory"""
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    return config_dir


@pytest.fixture
def sample_config(temp_config_dir):
    """Create sample kiosk.yaml"""
    config_data = {
        'kiosk': {
            'name': 'test-kiosk',
            'description': 'Test kiosk'
        },
        'logging': {
            'level': 'DEBUG'
        },
        'endpoints': [
            {
                'name': 'test-endpoint',
                'hostname': '192.168.1.10',
                'platform': 'linux',
                'protocol': 'ssh',
                'enabled': True
            }
        ]
    }
    
    config_file = temp_config_dir / "kiosk.yaml"
    with open(config_file, 'w') as f:
        yaml.dump(config_data, f)
    
    return config_file


@pytest.fixture
def sample_trusted_keys(temp_config_dir):
    """Create sample trusted_keys.json"""
    keys_data = {
        'keys': [
            {
                'name': 'Test Key',
                'key_id': 'test-key-001',
                'public_key': 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=',
                'algorithm': 'Ed25519',
                'enabled': True
            }
        ]
    }
    
    keys_file = temp_config_dir / "trusted_keys.json"
    with open(keys_file, 'w') as f:
        json.dump(keys_data, f)
    
    return keys_file


@pytest.mark.unit
class TestConfigLoader:
    """Test configuration loading functionality"""
    
    def test_load_config_success(self, sample_config):
        """Test successful config loading"""
        from src.config_loader import load_config
        
        config = load_config(str(sample_config))
        
        assert config is not None
        assert config['kiosk']['name'] == 'test-kiosk'
        assert len(config['endpoints']) == 1
        assert config['endpoints'][0]['hostname'] == '192.168.1.10'
    
    def test_load_config_file_not_found(self):
        """Test config loading with non-existent file"""
        from src.config_loader import load_config
        
        with pytest.raises(FileNotFoundError):
            load_config('/nonexistent/config.yaml')
    
    def test_load_config_invalid_yaml(self, temp_config_dir):
        """Test config loading with invalid YAML"""
        from src.config_loader import load_config
        
        invalid_config = temp_config_dir / "invalid.yaml"
        with open(invalid_config, 'w') as f:
            f.write("invalid: yaml: content: [")
        
        with pytest.raises(yaml.YAMLError):
            load_config(str(invalid_config))
    
    def test_load_trusted_keys_success(self, sample_trusted_keys):
        """Test successful trusted keys loading"""
        from src.config_loader import load_trusted_keys
        
        keys = load_trusted_keys(str(sample_trusted_keys))
        
        assert keys is not None
        assert len(keys['keys']) == 1
        assert keys['keys'][0]['key_id'] == 'test-key-001'
        assert keys['keys'][0]['enabled'] is True
    
    def test_load_trusted_keys_file_not_found(self):
        """Test trusted keys loading with non-existent file"""
        from src.config_loader import load_trusted_keys
        
        with pytest.raises(FileNotFoundError):
            load_trusted_keys('/nonexistent/keys.json')
    
    def test_load_trusted_keys_invalid_json(self, temp_config_dir):
        """Test trusted keys loading with invalid JSON"""
        from src.config_loader import load_trusted_keys
        
        invalid_keys = temp_config_dir / "invalid.json"
        with open(invalid_keys, 'w') as f:
            f.write("{invalid json")
        
        with pytest.raises(json.JSONDecodeError):
            load_trusted_keys(str(invalid_keys))
    
    def test_validate_config_structure(self, sample_config):
        """Test config structure validation"""
        from src.config_loader import load_config, validate_config
        
        config = load_config(str(sample_config))
        is_valid, errors = validate_config(config)
        
        assert is_valid is True
        assert len(errors) == 0
    
    def test_filter_enabled_endpoints(self, sample_config):
        """Test filtering of enabled endpoints"""
        from src.config_loader import load_config, get_enabled_endpoints
        
        config = load_config(str(sample_config))
        enabled = get_enabled_endpoints(config)
        
        assert len(enabled) == 1
        assert enabled[0]['name'] == 'test-endpoint'


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
