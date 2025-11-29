# Stage 6: Parallel Deployment Orchestrator

## Overview

Stage 6 implements a parallel execution engine for deploying policies to multiple hosts concurrently. Built on top of Stage 5 runners, it provides production-ready orchestration with retry logic, event tracking, and comprehensive error handling.

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                    Deployment Orchestrator                       │
│                                                                   │
│  ┌──────────────────┐    ┌──────────────────┐                  │
│  │  Configuration   │    │   Event Queue    │                  │
│  │  - Concurrency   │    │  - Real-time     │                  │
│  │  - Timeouts      │    │  - Structured    │                  │
│  │  - Retries       │    │  - Non-blocking  │                  │
│  └──────────────────┘    └──────────────────┘                  │
│                                                                   │
│  ┌─────────────────────────────────────────────────────────┐  │
│  │              ThreadPoolExecutor (Workers)                 │  │
│  │  ┌─────────┐  ┌─────────┐  ┌─────────┐  ┌─────────┐   │  │
│  │  │Worker 1 │  │Worker 2 │  │Worker 3 │  │Worker N │   │  │
│  │  └────┬────┘  └────┬────┘  └────┬────┘  └────┬────┘   │  │
│  └───────┼────────────┼────────────┼────────────┼─────────┘  │
└──────────┼────────────┼────────────┼────────────┼────────────┘
           │            │            │            │
           ▼            ▼            ▼            ▼
    ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐
    │SSHRunner │ │WinRMRunner│ │SSHRunner │ │WinRMRunner│
    └────┬─────┘ └────┬─────┘ └────┬─────┘ └────┬─────┘
         │            │            │            │
         ▼            ▼            ▼            ▼
    ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐
    │  Host 1  │ │  Host 2  │ │  Host 3  │ │  Host N  │
    └──────────┘ └──────────┘ └──────────┘ └──────────┘
```

## Key Components

### 1. DeploymentOrchestrator

Main orchestrator class that manages parallel deployment to multiple hosts.

**Features:**
- ThreadPool-based parallel execution
- Configurable concurrency (default: 10 workers)
- Automatic retry with exponential backoff
- Real-time event emission
- In-memory state for web UI integration
- Per-host output capture
- Comprehensive error handling

### 2. DeploymentWorker

Worker class that handles deployment to a single host.

**Workflow:**
1. Test connectivity
2. Prepare remote staging directory
3. Copy nogap-cli binary and manifest
4. Execute nogap-cli apply command
5. Fetch deployment report and signature
6. Cleanup remote staging

### 3. OrchestratorConfig

Configuration dataclass with validation.

**Parameters:**
- `concurrency`: Number of parallel deployments (default: 10)
- `per_host_timeout`: Timeout per host in seconds (default: 600)
- `retries`: Number of retry attempts (default: 3)
- `retry_delay`: Initial retry delay (default: 5.0s)
- `backoff_multiplier`: Exponential backoff multiplier (default: 2.0)
- `max_retry_delay`: Maximum retry delay (default: 300s)
- `output_dir`: Directory for per-host outputs (default: data/tmp)
- `reports_dir`: Directory for summary reports (default: kiosk_reports)
- `nogap_cli_binary`: Path to nogap-cli binary

### 4. Event System

Structured event tracking for deployment progress.

**Event Types:**
- `DEPLOYMENT_STARTED` / `COMPLETED` / `FAILED`
- `HOST_STARTED` / `COMPLETED` / `FAILED` / `RETRY`
- `CONNECTIVITY_TEST`, `STAGING_PREPARED`, `FILES_COPIED`
- `COMMAND_EXECUTED`, `RESULTS_FETCHED`, `CLEANUP_COMPLETED`
- `ERROR`, `WARNING`, `INFO`

### 5. DeploymentResult

Result object for each host deployment.

**Fields:**
- `hostname`, `success`, `start_time`, `end_time`, `duration_seconds`
- `policy_id`, `attempts`, `error_message`, `error_type`
- `stdout`, `stderr`, `report_path`, `signature_path`
- `events`: List of deployment events

## Usage

### Basic Usage

```python
from src.orchestrator import DeploymentOrchestrator, OrchestratorConfig

# Create configuration
config = OrchestratorConfig(
    concurrency=10,
    per_host_timeout=600,
    retries=3
)

# Create orchestrator
orchestrator = DeploymentOrchestrator(
    config=config,
    ssh_key_path='~/.ssh/id_rsa',
    winrm_password='password'
)

# Deploy to hosts
hosts = [
    {'hostname': 'web01', 'ip': '192.168.1.10', 'connection_type': 'ssh', ...},
    {'hostname': 'web02', 'ip': '192.168.1.11', 'connection_type': 'ssh', ...},
]

policy_pack = {
    'id': 'security-baseline-v1',
    'version': '1.0.0',
    'path': '/path/to/policy'
}

results = orchestrator.deploy(hosts, policy_pack)

# Check results
for hostname, result in results.items():
    if result.success:
        print(f"✓ {hostname}: Success ({result.duration_seconds:.1f}s)")
    else:
        print(f"✗ {hostname}: {result.error_message}")
```

### CLI Usage

```bash
# Push policy to all hosts
python run_kiosk.py --push --policy-id security-baseline-v1 --concurrency 10

# Push to specific group
python run_kiosk.py --push --policy-id security-baseline-v1 --group production

# With custom settings
python run_kiosk.py --push \
    --policy-id security-baseline-v1 \
    --concurrency 20 \
    --timeout 900 \
    --retries 5 \
    --ssh-key ~/.ssh/deploy_key

# Using environment variables for credentials
export NOGAP_SSH_KEY=~/.ssh/deploy_key
export NOGAP_WINRM_PASSWORD=SecurePassword
python run_kiosk.py --push --policy-id security-baseline-v1
```

### Event Monitoring

```python
# Get real-time events
orchestrator = DeploymentOrchestrator(config)

# Start deployment in background
import threading
def deploy_async():
    orchestrator.deploy(hosts, policy_pack)

thread = threading.Thread(target=deploy_async)
thread.start()

# Monitor events
while thread.is_alive():
    events = orchestrator.get_events(timeout=0.1)
    for event in events:
        print(f"[{event.timestamp}] {event.event_type.value}: {event.message}")
    time.sleep(1)

# Get final state
state = orchestrator.get_state()
print(f"Completed: {state['completed']}/{state['total_hosts']}")
```

## Retry Logic

### Exponential Backoff

The orchestrator implements exponential backoff for retries:

```
Attempt 1: No delay
Attempt 2: retry_delay (5.0s)
Attempt 3: retry_delay * backoff_multiplier (10.0s)
Attempt 4: retry_delay * backoff_multiplier² (20.0s)
...
Max delay: max_retry_delay (300s)
```

### Retry Behavior

- **Connection errors**: Retry immediately
- **Authentication errors**: No retry (fix credentials first)
- **Timeout errors**: Retry with backoff
- **Execution errors**: Retry with backoff
- **File transfer errors**: Retry with backoff

## Performance Characteristics

### Concurrency

- **Default**: 10 parallel deployments
- **Recommended**: CPU cores × 2 for I/O-bound operations
- **Maximum**: Limited by system resources and network bandwidth

### Throughput

**Per-host deployment time:**
- Connectivity test: 100-500ms
- Staging preparation: 200-1000ms
- File transfer: 1-5s (depends on file size)
- Command execution: 5-60s (depends on policy complexity)
- Result fetching: 1-2s
- Cleanup: 500-1000ms

**Total**: 8-70 seconds per host

**With concurrency=10:**
- 100 hosts: ~10-70 minutes (10 hosts/batch)
- 1000 hosts: ~100-700 minutes (10 hosts/batch)

### Resource Usage

- **Memory**: ~50MB base + 10MB per concurrent worker
- **CPU**: Minimal (mostly I/O-bound)
- **Network**: ~1-10 MB/s per worker (depends on policy size)
- **Disk**: Per-host outputs (~1-10 MB/host)

## Error Handling

### Error Types

1. **RunnerConnectionError**: Cannot connect to host
   - Check network connectivity
   - Verify firewall rules
   - Check SSH/WinRM service status

2. **RunnerAuthenticationError**: Authentication failed
   - Verify credentials
   - Check SSH keys
   - Verify WinRM configuration

3. **RunnerTimeoutError**: Operation timed out
   - Increase `per_host_timeout`
   - Check network latency
   - Verify host is not overloaded

4. **RunnerExecutionError**: Command execution failed
   - Check nogap-cli binary permissions
   - Verify manifest syntax
   - Check deployment logs

5. **RunnerFileTransferError**: File transfer failed
   - Check disk space
   - Verify staging directory permissions
   - Check network stability

### Recovery Strategies

```python
# Get failed hosts
failed_hosts = [
    host for host, result in results.items() 
    if not result.success
]

# Retry only failed hosts
retry_hosts = [
    h for h in hosts 
    if h['hostname'] in failed_hosts
]

results_retry = orchestrator.deploy(retry_hosts, policy_pack)
```

## Output Structure

### Per-Host Output

```
data/tmp/
├── host1/
│   ├── stdout.txt          # Command output
│   ├── stderr.txt          # Command errors
│   ├── report.json         # Deployment report
│   └── report.sig          # Signature
├── host2/
│   └── ...
└── host3/
    └── ...
```

### Summary Report

```
kiosk_reports/
└── deployment_20241129_143022.json
```

**Report Format:**
```json
{
  "policy_id": "security-baseline-v1",
  "policy_version": "1.0.0",
  "timestamp": "2024-11-29T14:30:22.123456",
  "duration_seconds": 125.5,
  "total_hosts": 10,
  "succeeded": 9,
  "failed": 1,
  "results": {
    "host1": {
      "hostname": "host1",
      "success": true,
      "duration_seconds": 12.3,
      "attempts": 1,
      ...
    },
    ...
  }
}
```

## Testing

### Run Tests

```bash
# Run Stage 6 tests
pytest tests/test_stage6_orchestrator.py -v

# Run with coverage
pytest tests/test_stage6_orchestrator.py -v --cov=src.orchestrator

# Run specific test
pytest tests/test_stage6_orchestrator.py::TestStage6Orchestrator::test_successful_deployment -v
```

### Test Coverage

- Successful deployment
- Parallel execution (concurrency)
- Retry logic with exponential backoff
- Event emission
- Error handling (connection, auth, timeout, execution)
- Configuration validation
- Empty hosts list
- Report generation

## Integration with Other Stages

### Stage 4: Host Inventory

```python
from src.hosts import HostManager

# Load hosts from inventory
host_manager = HostManager()
hosts = host_manager.list_hosts()

# Filter by group
production_hosts = [h for h in hosts if h.get('group') == 'production']

# Deploy to filtered hosts
results = orchestrator.deploy(production_hosts, policy_pack)
```

### Stage 5: Runners

The orchestrator automatically selects the appropriate runner based on `connection_type`:
- `ssh` → SSHRunner
- `winrm` → WinRMRunner

## Security Considerations

### Credential Management

**Best Practices:**
1. Use SSH keys instead of passwords
2. Store credentials in environment variables
3. Use vaults (HashiCorp Vault, AWS Secrets Manager)
4. Rotate credentials regularly
5. Use principle of least privilege

**Example with Vault:**
```python
import hvac

client = hvac.Client(url='https://vault.example.com')
client.token = os.environ['VAULT_TOKEN']

ssh_key = client.secrets.kv.v2.read_secret_version(
    path='nogap/ssh_key'
)['data']['data']['private_key']

winrm_password = client.secrets.kv.v2.read_secret_version(
    path='nogap/winrm_password'
)['data']['data']['password']

orchestrator = DeploymentOrchestrator(
    config=config,
    ssh_key_path=ssh_key,
    winrm_password=winrm_password
)
```

### Audit Logging

All deployment operations are logged with:
- Timestamp
- Policy ID
- Target hosts
- User/session
- Results (success/failure)
- Error messages

Check `kiosk_reports/` for audit trail.

## Troubleshooting

### Issue: Deployments are slow

**Solutions:**
1. Increase concurrency: `--concurrency 20`
2. Check network latency: `ping host`
3. Verify host is not overloaded
4. Use closer hosts (reduce latency)

### Issue: High failure rate

**Solutions:**
1. Check network connectivity
2. Verify credentials
3. Increase timeout: `--timeout 900`
4. Check host logs for errors
5. Test with single host first

### Issue: "No hosts in inventory"

**Solutions:**
```bash
# Import hosts from CSV
python run_kiosk.py --import-hosts data/hosts.csv

# Verify hosts
python run_kiosk.py --list-hosts
```

### Issue: "Policy pack not found"

**Solutions:**
```bash
# List available policies
python run_kiosk.py list

# Check policy directory
ls -la data/policies/

# Verify manifest exists
cat data/policies/security-baseline-v1/manifest.yaml
```

## Next Steps (Stage 7+)

1. **Web UI**: Real-time deployment dashboard
2. **Scheduling**: Cron-based automated deployments
3. **Rollback**: Revert failed deployments
4. **Health Checks**: Pre/post-deployment validation
5. **Notifications**: Email/Slack alerts
6. **Advanced Filtering**: Deploy by tags, labels, custom queries
7. **Dependency Management**: Deploy in order based on dependencies
8. **Canary Deployments**: Gradual rollout with automatic rollback

## Examples

### Example 1: Deploy to Production

```bash
# 1. Import production hosts
python run_kiosk.py --import-hosts production_hosts.csv

# 2. Test connectivity
python run_kiosk.py --test-hosts

# 3. Push policy
python run_kiosk.py --push \
    --policy-id security-baseline-v1 \
    --group production \
    --concurrency 20 \
    --timeout 900

# 4. Check status
python run_kiosk.py status
```

### Example 2: Gradual Rollout

```python
# Deploy to 10% first (canary)
canary_hosts = hosts[:len(hosts)//10]
results_canary = orchestrator.deploy(canary_hosts, policy_pack)

# Check success rate
success_rate = sum(1 for r in results_canary.values() if r.success) / len(results_canary)

if success_rate >= 0.95:
    # Deploy to remaining hosts
    remaining_hosts = hosts[len(hosts)//10:]
    results_full = orchestrator.deploy(remaining_hosts, policy_pack)
else:
    print(f"Canary failed ({success_rate*100:.1f}% success). Aborting rollout.")
```

### Example 3: Custom Error Handling

```python
results = orchestrator.deploy(hosts, policy_pack)

# Group by error type
errors_by_type = {}
for hostname, result in results.items():
    if not result.success:
        error_type = result.error_type
        if error_type not in errors_by_type:
            errors_by_type[error_type] = []
        errors_by_type[error_type].append(hostname)

# Print summary
for error_type, hosts in errors_by_type.items():
    print(f"{error_type}: {len(hosts)} hosts")
    for host in hosts[:5]:  # Show first 5
        print(f"  - {host}")
```

## Summary

Stage 6 provides production-ready parallel deployment orchestration with:

✅ **Features:**
- Parallel execution with ThreadPoolExecutor
- Automatic retry with exponential backoff
- Real-time event tracking
- Comprehensive error handling
- Per-host output capture
- CLI integration

✅ **Performance:**
- 10-20 concurrent deployments
- 8-70 seconds per host
- Minimal resource usage

✅ **Reliability:**
- Automatic retries (default: 3)
- Exponential backoff
- Detailed error reporting
- Audit logging

✅ **Flexibility:**
- Configurable concurrency, timeouts, retries
- Support for SSH and WinRM
- Group-based filtering
- Custom credentials

**Ready for production deployment at scale!**
