#!/usr/bin/env python3
"""Validate that all policies in policies.yaml have required fields."""

import yaml
import sys

REQUIRED_FIELDS = [
    'id',
    'title',
    'description',
    'platform',
    'severity',
    'reversible',
    'check_type',
    'expected_state',
    'remediate_type',
    'post_reboot_required',
    'reference'
]

def validate_policies(yaml_file):
    """Validate all policies have required fields."""
    with open(yaml_file, 'r', encoding='utf-8') as f:
        policies = yaml.safe_load(f)
    
    if not isinstance(policies, list):
        print(f"Error: Expected a list of policies, got {type(policies)}")
        return False
    
    errors = []
    warnings = []
    linux_count = 0
    windows_count = 0
    
    for idx, policy in enumerate(policies):
        if not isinstance(policy, dict):
            errors.append(f"Policy at index {idx} is not a dictionary")
            continue
        
        policy_id = policy.get('id', f'[index {idx}]')
        
        # Count by platform
        platform = policy.get('platform', 'unknown')
        if platform == 'linux':
            linux_count += 1
        elif platform == 'windows':
            windows_count += 1
        
        # Check for missing required fields
        missing = []
        for field in REQUIRED_FIELDS:
            if field not in policy:
                missing.append(field)
        
        if missing:
            errors.append(f"Policy {policy_id}: Missing fields: {', '.join(missing)}")
        
        # Check specific field values
        if 'platform' in policy and policy['platform'] not in ['windows', 'linux']:
            warnings.append(f"Policy {policy_id}: Unknown platform '{policy['platform']}'")
        
        if 'severity' in policy and policy['severity'] not in ['low', 'medium', 'high', 'critical']:
            warnings.append(f"Policy {policy_id}: Unknown severity '{policy['severity']}'")
    
    print(f"\n=== Policy Validation Report ===")
    print(f"Total policies: {len(policies)}")
    print(f"Windows policies: {windows_count}")
    print(f"Linux policies: {linux_count}")
    print(f"\nErrors: {len(errors)}")
    print(f"Warnings: {len(warnings)}")
    
    if errors:
        print("\n=== ERRORS ===")
        for error in errors:
            print(f"  ❌ {error}")
    
    if warnings:
        print("\n=== WARNINGS ===")
        for warning in warnings:
            print(f"  ⚠️  {warning}")
    
    if not errors and not warnings:
        print("\n✅ All policies are valid!")
        return True
    elif not errors:
        print("\n✅ No errors found (only warnings)")
        return True
    else:
        print("\n❌ Validation failed")
        return False

if __name__ == '__main__':
    yaml_file = 'policies.yaml' if len(sys.argv) < 2 else sys.argv[1]
    success = validate_policies(yaml_file)
    sys.exit(0 if success else 1)
