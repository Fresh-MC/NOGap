"""
Reporter Module

Generates compliance reports and deployment status summaries.
"""

import logging
import json
from pathlib import Path
from typing import Dict, Any, List
from datetime import datetime

logger = logging.getLogger(__name__)


class KioskReporter:
    """Generate reports and status summaries"""
    
    def __init__(self, db_manager, report_dir: Path):
        """
        Initialize reporter.
        
        Args:
            db_manager: Database manager instance
            report_dir: Directory for generated reports
        """
        self.db_manager = db_manager
        self.report_dir = Path(report_dir)
        self.report_dir.mkdir(parents=True, exist_ok=True)
    
    def generate_compliance_report(self) -> str:
        """
        Generate comprehensive compliance report.
        
        Returns:
            Path to generated report file
        """
        logger.info("Generating compliance report")
        
        timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        report_file = self.report_dir / f"compliance_report_{timestamp}.json"
        
        # Gather data
        deployment_history = self.db_manager.get_deployment_history(limit=1000)
        
        # Compile report
        report = {
            'report_type': 'compliance',
            'generated_at': datetime.utcnow().isoformat(),
            'summary': {
                'total_deployments': len(deployment_history),
                'successful_deployments': sum(
                    1 for d in deployment_history if d['status'] == 'success'
                ),
                'failed_deployments': sum(
                    1 for d in deployment_history if d['status'] == 'failed'
                )
            },
            'deployments': deployment_history
        }
        
        # Write report
        with open(report_file, 'w') as f:
            json.dump(report, f, indent=2)
        
        logger.info(f"Report generated: {report_file}")
        return str(report_file)
    
    def get_deployment_status(self) -> Dict[str, Any]:
        """
        Get current deployment status summary.
        
        Returns:
            Status summary dictionary
        """
        logger.info("Retrieving deployment status")
        
        # Get recent deployment history
        recent_deployments = self.db_manager.get_deployment_history(limit=100)
        
        # Calculate statistics
        total_endpoints = len(set(d['endpoint_name'] for d in recent_deployments))
        
        # Get latest status for each endpoint
        endpoint_statuses = {}
        for deployment in recent_deployments:
            endpoint = deployment['endpoint_name']
            if endpoint not in endpoint_statuses:
                endpoint_statuses[endpoint] = deployment
        
        up_to_date = sum(
            1 for s in endpoint_statuses.values() if s['status'] == 'success'
        )
        failed = sum(
            1 for s in endpoint_statuses.values() if s['status'] == 'failed'
        )
        
        # Find last update time
        last_update_time = 'Never'
        if recent_deployments:
            last_update_time = recent_deployments[0]['timestamp']
        
        return {
            'total_endpoints': total_endpoints,
            'up_to_date': up_to_date,
            'pending_updates': 0,
            'failed': failed,
            'last_update_time': last_update_time
        }
    
    def generate_endpoint_report(self, endpoint_name: str) -> Dict[str, Any]:
        """
        Generate report for specific endpoint.
        
        Args:
            endpoint_name: Name of endpoint
        
        Returns:
            Endpoint report dictionary
        """
        logger.info(f"Generating report for endpoint: {endpoint_name}")
        
        # Get endpoint status
        status = self.db_manager.get_endpoint_status(endpoint_name)
        
        # Get deployment history
        history = self.db_manager.get_deployment_history(endpoint_name, limit=50)
        
        return {
            'endpoint_name': endpoint_name,
            'current_status': status,
            'deployment_history': history,
            'generated_at': datetime.utcnow().isoformat()
        }
