"""
Database Manager Module

Handles SQLite database operations for tracking deployments and state.
"""

import logging
import sqlite3
from pathlib import Path
from typing import Dict, Any, List, Optional
from datetime import datetime

logger = logging.getLogger(__name__)


class DatabaseManager:
    """Manage SQLite database for kiosk operations"""
    
    def __init__(self, db_path: Path):
        """
        Initialize database manager.
        
        Args:
            db_path: Path to SQLite database file
        """
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        
        # Initialize database schema
        self._init_schema()
    
    def _init_schema(self) -> None:
        """Create database tables if they don't exist"""
        conn = self._get_connection()
        cursor = conn.cursor()
        
        # Deployments table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS deployments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                endpoint_name TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                status TEXT NOT NULL,
                package_count INTEGER,
                details TEXT,
                duration_seconds REAL
            )
        ''')
        
        # Endpoints status table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS endpoint_status (
                endpoint_name TEXT PRIMARY KEY,
                last_update TEXT,
                status TEXT,
                current_version TEXT,
                pending_updates INTEGER
            )
        ''')
        
        # Import history table
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS import_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                source_path TEXT NOT NULL,
                imported_count INTEGER,
                verified_count INTEGER,
                failed_count INTEGER
            )
        ''')
        
        conn.commit()
        conn.close()
        
        logger.debug("Database schema initialized")
    
    def _get_connection(self) -> sqlite3.Connection:
        """Get database connection"""
        return sqlite3.connect(str(self.db_path))
    
    def log_deployment(
        self,
        endpoint_name: str,
        status: str,
        details: Dict[str, Any],
        duration_seconds: float = 0.0
    ) -> bool:
        """
        Log deployment operation.
        
        Args:
            endpoint_name: Name of target endpoint
            status: Deployment status (success, failed, etc.)
            details: Additional deployment details
            duration_seconds: Deployment duration
        
        Returns:
            True if logged successfully
        """
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            
            timestamp = datetime.utcnow().isoformat()
            package_count = details.get('deployed_files', 0)
            details_str = str(details)
            
            cursor.execute('''
                INSERT INTO deployments 
                (endpoint_name, timestamp, status, package_count, details, duration_seconds)
                VALUES (?, ?, ?, ?, ?, ?)
            ''', (endpoint_name, timestamp, status, package_count, details_str, duration_seconds))
            
            conn.commit()
            conn.close()
            
            logger.debug(f"Logged deployment: {endpoint_name} - {status}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to log deployment: {e}")
            return False
    
    def update_deployment_status(
        self,
        endpoint_name: str,
        status: str,
        current_version: Optional[str] = None,
        pending_updates: int = 0
    ) -> bool:
        """
        Update endpoint status.
        
        Args:
            endpoint_name: Endpoint name
            status: Current status
            current_version: Installed version
            pending_updates: Number of pending updates
        
        Returns:
            True if updated successfully
        """
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            
            timestamp = datetime.utcnow().isoformat()
            
            cursor.execute('''
                INSERT OR REPLACE INTO endpoint_status
                (endpoint_name, last_update, status, current_version, pending_updates)
                VALUES (?, ?, ?, ?, ?)
            ''', (endpoint_name, timestamp, status, current_version, pending_updates))
            
            conn.commit()
            conn.close()
            
            return True
            
        except Exception as e:
            logger.error(f"Failed to update endpoint status: {e}")
            return False
    
    def get_endpoint_status(self, endpoint_name: str) -> Optional[Dict[str, Any]]:
        """
        Get status for specific endpoint.
        
        Args:
            endpoint_name: Endpoint name
        
        Returns:
            Status dictionary or None if not found
        """
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            
            cursor.execute('''
                SELECT last_update, status, current_version, pending_updates
                FROM endpoint_status
                WHERE endpoint_name = ?
            ''', (endpoint_name,))
            
            row = cursor.fetchone()
            conn.close()
            
            if row:
                return {
                    'endpoint_name': endpoint_name,
                    'last_update': row[0],
                    'status': row[1],
                    'current_version': row[2],
                    'pending_updates': row[3]
                }
            
            return None
            
        except Exception as e:
            logger.error(f"Failed to get endpoint status: {e}")
            return None
    
    def get_deployment_history(
        self,
        endpoint_name: Optional[str] = None,
        limit: int = 100
    ) -> List[Dict[str, Any]]:
        """
        Get deployment history.
        
        Args:
            endpoint_name: Filter by endpoint (optional)
            limit: Maximum number of records
        
        Returns:
            List of deployment records
        """
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            
            if endpoint_name:
                cursor.execute('''
                    SELECT id, endpoint_name, timestamp, status, package_count, 
                           details, duration_seconds
                    FROM deployments
                    WHERE endpoint_name = ?
                    ORDER BY timestamp DESC
                    LIMIT ?
                ''', (endpoint_name, limit))
            else:
                cursor.execute('''
                    SELECT id, endpoint_name, timestamp, status, package_count,
                           details, duration_seconds
                    FROM deployments
                    ORDER BY timestamp DESC
                    LIMIT ?
                ''', (limit,))
            
            rows = cursor.fetchall()
            conn.close()
            
            return [
                {
                    'id': row[0],
                    'endpoint_name': row[1],
                    'timestamp': row[2],
                    'status': row[3],
                    'package_count': row[4],
                    'details': row[5],
                    'duration_seconds': row[6]
                }
                for row in rows
            ]
            
        except Exception as e:
            logger.error(f"Failed to get deployment history: {e}")
            return []
    
    def log_import(
        self,
        source_path: str,
        imported_count: int,
        verified_count: int,
        failed_count: int
    ) -> bool:
        """
        Log USB import operation.
        
        Args:
            source_path: Source USB path
            imported_count: Number of packages imported
            verified_count: Number verified successfully
            failed_count: Number that failed
        
        Returns:
            True if logged successfully
        """
        try:
            conn = self._get_connection()
            cursor = conn.cursor()
            
            timestamp = datetime.utcnow().isoformat()
            
            cursor.execute('''
                INSERT INTO import_history
                (timestamp, source_path, imported_count, verified_count, failed_count)
                VALUES (?, ?, ?, ?, ?)
            ''', (timestamp, source_path, imported_count, verified_count, failed_count))
            
            conn.commit()
            conn.close()
            
            logger.debug(f"Logged import: {imported_count} packages from {source_path}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to log import: {e}")
            return False
