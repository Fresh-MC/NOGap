// NoGap Core - Remediation Tracking Module
// Tracks remediation state for rollback support

use rusqlite::{params, Connection, Result};
use std::time::{SystemTime, UNIX_EPOCH};

/// Remediation state for a policy
#[derive(Debug, Clone)]
pub struct RemediationSnapshot {
    pub id: Option<i64>,
    pub policy_id: String,
    pub registry_path: String,
    pub value_name: String,
    pub value_type: String,
    pub previous_value: Option<String>,
    pub existed: bool,
    /// Whether the registry key itself was created during remediation
    pub key_created: bool,
    pub timestamp: i64,
}

/// Initialize remediation tracking schema in the database
pub fn init_remediation_schema(conn: &Connection) -> Result<()> {
    conn.execute(
        "CREATE TABLE IF NOT EXISTS remediation_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            policy_id TEXT NOT NULL,
            registry_path TEXT NOT NULL,
            value_name TEXT NOT NULL,
            value_type TEXT NOT NULL,
            previous_value TEXT,
            existed INTEGER NOT NULL,
            key_created INTEGER NOT NULL DEFAULT 0,
            timestamp INTEGER NOT NULL
        )",
        [],
    )?;
    
    // Migration: Add key_created column if it doesn't exist (for existing databases)
    let _ = conn.execute(
        "ALTER TABLE remediation_snapshots ADD COLUMN key_created INTEGER NOT NULL DEFAULT 0",
        [],
    );
    
    // Create index for fast lookups
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_remediation_policy 
         ON remediation_snapshots(policy_id)",
        [],
    )?;
    
    log::info!("[REMEDIATION] Remediation tracking schema initialized");
    Ok(())
}

/// Save remediation snapshot before modification
pub fn save_remediation_snapshot(
    conn: &Connection,
    snapshot: &RemediationSnapshot,
) -> Result<i64> {
    let ts = snapshot.timestamp;
    
    conn.execute(
        "INSERT INTO remediation_snapshots 
         (policy_id, registry_path, value_name, value_type, previous_value, existed, key_created, timestamp)
         VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8)",
        params![
            snapshot.policy_id,
            snapshot.registry_path,
            snapshot.value_name,
            snapshot.value_type,
            snapshot.previous_value,
            snapshot.existed as i32,
            snapshot.key_created as i32,
            ts
        ],
    )?;
    
    let id = conn.last_insert_rowid();
    log::info!(
        "[REMEDIATION] Saved snapshot for policy {} (id: {})",
        snapshot.policy_id,
        id
    );
    
    Ok(id)
}

/// Load the most recent remediation snapshot for a policy
pub fn load_remediation_snapshot(
    conn: &Connection,
    policy_id: &str,
) -> Result<Option<RemediationSnapshot>> {
    let mut stmt = conn.prepare(
        "SELECT id, policy_id, registry_path, value_name, value_type, 
                previous_value, existed, key_created, timestamp
         FROM remediation_snapshots
         WHERE policy_id = ?1
         ORDER BY timestamp DESC
         LIMIT 1",
    )?;
    
    let result = stmt.query_row(params![policy_id], |row| {
        Ok(RemediationSnapshot {
            id: Some(row.get(0)?),
            policy_id: row.get(1)?,
            registry_path: row.get(2)?,
            value_name: row.get(3)?,
            value_type: row.get(4)?,
            previous_value: row.get(5)?,
            existed: row.get::<_, i32>(6)? != 0,
            key_created: row.get::<_, i32>(7)? != 0,
            timestamp: row.get(8)?,
        })
    });
    
    match result {
        Ok(snapshot) => Ok(Some(snapshot)),
        Err(rusqlite::Error::QueryReturnedNoRows) => Ok(None),
        Err(e) => Err(e),
    }
}

/// Check if a policy has a rollback snapshot available
pub fn has_rollback_available(conn: &Connection, policy_id: &str) -> Result<bool> {
    let mut stmt = conn.prepare(
        "SELECT COUNT(*) FROM remediation_snapshots WHERE policy_id = ?1"
    )?;
    
    let count: i64 = stmt.query_row(params![policy_id], |row| row.get(0))?;
    Ok(count > 0)
}

/// Delete remediation snapshot after successful rollback
pub fn delete_remediation_snapshot(conn: &Connection, policy_id: &str) -> Result<()> {
    conn.execute(
        "DELETE FROM remediation_snapshots WHERE policy_id = ?1",
        params![policy_id],
    )?;
    
    log::info!("[REMEDIATION] Deleted snapshot for policy {}", policy_id);
    Ok(())
}

// ========== Path-based wrapper functions ==========

/// Save remediation snapshot using database path (convenience wrapper)
pub fn save_remediation_snapshot_by_path(
    db_path: &str,
    policy_id: &str,
    registry_path: &str,
    value_name: &str,
    value_type: &str,
    previous_value: Option<&str>,
    existed: bool,
    key_created: bool,
) -> Result<i64> {
    let conn = Connection::open(db_path)?;
    
    let timestamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_secs() as i64;
    
    let snapshot = RemediationSnapshot {
        id: None,
        policy_id: policy_id.to_string(),
        registry_path: registry_path.to_string(),
        value_name: value_name.to_string(),
        value_type: value_type.to_string(),
        previous_value: previous_value.map(|s| s.to_string()),
        existed,
        key_created,
        timestamp,
    };
    
    save_remediation_snapshot(&conn, &snapshot)
}

/// Load remediation snapshot using database path (convenience wrapper)
pub fn load_remediation_snapshot_by_path(
    db_path: &str,
    policy_id: &str,
) -> Result<Option<RemediationSnapshot>> {
    let conn = Connection::open(db_path)?;
    load_remediation_snapshot(&conn, policy_id)
}

/// Check if rollback is available using database path (convenience wrapper)
pub fn has_rollback_available_by_path(db_path: &str, policy_id: &str) -> Result<bool> {
    let conn = Connection::open(db_path)?;
    has_rollback_available(&conn, policy_id)
}

/// Delete remediation snapshot using database path (convenience wrapper)
pub fn delete_remediation_snapshot_by_path(db_path: &str, policy_id: &str) -> Result<()> {
    let conn = Connection::open(db_path)?;
    delete_remediation_snapshot(&conn, policy_id)
}

/// List all policies with rollback snapshots available
pub fn list_rollback_available(conn: &Connection) -> Result<Vec<String>> {
    let mut stmt = conn.prepare(
        "SELECT DISTINCT policy_id FROM remediation_snapshots ORDER BY timestamp DESC"
    )?;
    
    let policy_ids = stmt
        .query_map([], |row| row.get::<_, String>(0))?
        .collect::<Result<Vec<_>>>()?;
    
    Ok(policy_ids)
}

// ========== Service Remediation Snapshot Support ==========

/// Service state snapshot for rollback
#[derive(Debug, Clone)]
pub struct ServiceSnapshot {
    pub id: Option<i64>,
    pub policy_id: String,
    pub service_name: String,
    /// Service existed before remediation
    pub existed: bool,
    /// Previous Status (e.g., "Running", "Stopped")
    pub previous_status: Option<String>,
    /// Previous StartType (e.g., "Automatic", "Manual", "Disabled")
    pub previous_start_type: Option<String>,
    pub timestamp: i64,
}

/// Initialize service snapshot schema
pub fn init_service_snapshot_schema(conn: &Connection) -> Result<()> {
    conn.execute(
        "CREATE TABLE IF NOT EXISTS service_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            policy_id TEXT NOT NULL,
            service_name TEXT NOT NULL,
            existed INTEGER NOT NULL,
            previous_status TEXT,
            previous_start_type TEXT,
            timestamp INTEGER NOT NULL
        )",
        [],
    )?;
    
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_service_snapshot_policy 
         ON service_snapshots(policy_id)",
        [],
    )?;
    
    log::info!("[REMEDIATION] Service snapshot schema initialized");
    Ok(())
}

/// Save service snapshot before modification
pub fn save_service_snapshot(conn: &Connection, snapshot: &ServiceSnapshot) -> Result<i64> {
    conn.execute(
        "INSERT INTO service_snapshots 
         (policy_id, service_name, existed, previous_status, previous_start_type, timestamp)
         VALUES (?1, ?2, ?3, ?4, ?5, ?6)",
        params![
            snapshot.policy_id,
            snapshot.service_name,
            snapshot.existed as i32,
            snapshot.previous_status,
            snapshot.previous_start_type,
            snapshot.timestamp
        ],
    )?;
    
    let id = conn.last_insert_rowid();
    log::info!(
        "[REMEDIATION] Saved service snapshot for policy {} (id: {})",
        snapshot.policy_id,
        id
    );
    
    Ok(id)
}

/// Load the most recent service snapshot for a policy
pub fn load_service_snapshot(conn: &Connection, policy_id: &str) -> Result<Option<ServiceSnapshot>> {
    let mut stmt = conn.prepare(
        "SELECT id, policy_id, service_name, existed, previous_status, previous_start_type, timestamp
         FROM service_snapshots
         WHERE policy_id = ?1
         ORDER BY timestamp DESC
         LIMIT 1",
    )?;
    
    let result = stmt.query_row(params![policy_id], |row| {
        Ok(ServiceSnapshot {
            id: Some(row.get(0)?),
            policy_id: row.get(1)?,
            service_name: row.get(2)?,
            existed: row.get::<_, i32>(3)? != 0,
            previous_status: row.get(4)?,
            previous_start_type: row.get(5)?,
            timestamp: row.get(6)?,
        })
    });
    
    match result {
        Ok(snapshot) => Ok(Some(snapshot)),
        Err(rusqlite::Error::QueryReturnedNoRows) => Ok(None),
        Err(e) => Err(e),
    }
}

/// Check if a service rollback snapshot is available
pub fn has_service_rollback_available(conn: &Connection, policy_id: &str) -> Result<bool> {
    let mut stmt = conn.prepare(
        "SELECT COUNT(*) FROM service_snapshots WHERE policy_id = ?1"
    )?;
    
    let count: i64 = stmt.query_row(params![policy_id], |row| row.get(0))?;
    Ok(count > 0)
}

/// Delete service snapshot after successful rollback
pub fn delete_service_snapshot(conn: &Connection, policy_id: &str) -> Result<()> {
    conn.execute(
        "DELETE FROM service_snapshots WHERE policy_id = ?1",
        params![policy_id],
    )?;
    
    log::info!("[REMEDIATION] Deleted service snapshot for policy {}", policy_id);
    Ok(())
}

// Path-based wrappers for service snapshots

pub fn save_service_snapshot_by_path(
    db_path: &str,
    policy_id: &str,
    service_name: &str,
    existed: bool,
    previous_status: Option<&str>,
    previous_start_type: Option<&str>,
) -> Result<i64> {
    let conn = Connection::open(db_path)?;
    init_service_snapshot_schema(&conn)?;
    
    let timestamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_secs() as i64;
    
    let snapshot = ServiceSnapshot {
        id: None,
        policy_id: policy_id.to_string(),
        service_name: service_name.to_string(),
        existed,
        previous_status: previous_status.map(|s| s.to_string()),
        previous_start_type: previous_start_type.map(|s| s.to_string()),
        timestamp,
    };
    
    save_service_snapshot(&conn, &snapshot)
}

pub fn load_service_snapshot_by_path(
    db_path: &str,
    policy_id: &str,
) -> Result<Option<ServiceSnapshot>> {
    let conn = Connection::open(db_path)?;
    init_service_snapshot_schema(&conn)?;
    load_service_snapshot(&conn, policy_id)
}

pub fn has_service_rollback_available_by_path(db_path: &str, policy_id: &str) -> Result<bool> {
    let conn = Connection::open(db_path)?;
    init_service_snapshot_schema(&conn)?;
    has_service_rollback_available(&conn, policy_id)
}

pub fn delete_service_snapshot_by_path(db_path: &str, policy_id: &str) -> Result<()> {
    let conn = Connection::open(db_path)?;
    delete_service_snapshot(&conn, policy_id)
}

// ========== User Rights Snapshot Support ==========

/// User Rights Assignment snapshot for rollback
#[derive(Debug, Clone)]
pub struct UserRightsSnapshot {
    pub id: Option<i64>,
    pub policy_id: String,
    pub privilege_name: String,
    /// Previous SID list (comma-separated) or None if privilege was not assigned
    pub previous_sids: Option<String>,
    pub timestamp: i64,
}

/// Initialize user rights snapshot schema
pub fn init_user_rights_snapshot_schema(conn: &Connection) -> Result<()> {
    conn.execute(
        "CREATE TABLE IF NOT EXISTS user_rights_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            policy_id TEXT NOT NULL,
            privilege_name TEXT NOT NULL,
            previous_sids TEXT,
            timestamp INTEGER NOT NULL
        )",
        [],
    )?;
    
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_user_rights_snapshot_policy 
         ON user_rights_snapshots(policy_id)",
        [],
    )?;
    
    log::info!("[REMEDIATION] User rights snapshot schema initialized");
    Ok(())
}

/// Save user rights snapshot before modification
pub fn save_user_rights_snapshot(conn: &Connection, snapshot: &UserRightsSnapshot) -> Result<i64> {
    init_user_rights_snapshot_schema(conn)?;
    
    conn.execute(
        "INSERT INTO user_rights_snapshots 
         (policy_id, privilege_name, previous_sids, timestamp)
         VALUES (?1, ?2, ?3, ?4)",
        params![
            snapshot.policy_id,
            snapshot.privilege_name,
            snapshot.previous_sids,
            snapshot.timestamp
        ],
    )?;
    
    let id = conn.last_insert_rowid();
    log::info!(
        "[REMEDIATION] Saved user rights snapshot for policy {} (id: {})",
        snapshot.policy_id,
        id
    );
    
    Ok(id)
}

/// Load the most recent user rights snapshot for a policy
pub fn load_user_rights_snapshot(conn: &Connection, policy_id: &str) -> Result<Option<UserRightsSnapshot>> {
    init_user_rights_snapshot_schema(conn)?;
    
    let mut stmt = conn.prepare(
        "SELECT id, policy_id, privilege_name, previous_sids, timestamp
         FROM user_rights_snapshots
         WHERE policy_id = ?1
         ORDER BY timestamp DESC
         LIMIT 1",
    )?;
    
    let result = stmt.query_row(params![policy_id], |row| {
        Ok(UserRightsSnapshot {
            id: Some(row.get(0)?),
            policy_id: row.get(1)?,
            privilege_name: row.get(2)?,
            previous_sids: row.get(3)?,
            timestamp: row.get(4)?,
        })
    });
    
    match result {
        Ok(snapshot) => Ok(Some(snapshot)),
        Err(rusqlite::Error::QueryReturnedNoRows) => Ok(None),
        Err(e) => Err(e),
    }
}

/// Check if a user rights rollback snapshot is available
pub fn has_user_rights_rollback_available(conn: &Connection, policy_id: &str) -> Result<bool> {
    init_user_rights_snapshot_schema(conn)?;
    
    let mut stmt = conn.prepare(
        "SELECT COUNT(*) FROM user_rights_snapshots WHERE policy_id = ?1"
    )?;
    
    let count: i64 = stmt.query_row(params![policy_id], |row| row.get(0))?;
    Ok(count > 0)
}

/// Delete user rights snapshot after successful rollback
pub fn delete_user_rights_snapshot(conn: &Connection, policy_id: &str) -> Result<()> {
    conn.execute(
        "DELETE FROM user_rights_snapshots WHERE policy_id = ?1",
        params![policy_id],
    )?;
    
    log::info!("[REMEDIATION] Deleted user rights snapshot for policy {}", policy_id);
    Ok(())
}

// Path-based wrappers for user rights snapshots

pub fn save_user_rights_snapshot_by_path(
    db_path: &str,
    policy_id: &str,
    privilege_name: &str,
    previous_sids: Option<&str>,
) -> Result<i64> {
    let conn = Connection::open(db_path)?;
    init_user_rights_snapshot_schema(&conn)?;
    
    let timestamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_secs() as i64;
    
    let snapshot = UserRightsSnapshot {
        id: None,
        policy_id: policy_id.to_string(),
        privilege_name: privilege_name.to_string(),
        previous_sids: previous_sids.map(|s| s.to_string()),
        timestamp,
    };
    
    save_user_rights_snapshot(&conn, &snapshot)
}

pub fn load_user_rights_snapshot_by_path(
    db_path: &str,
    policy_id: &str,
) -> Result<Option<UserRightsSnapshot>> {
    let conn = Connection::open(db_path)?;
    init_user_rights_snapshot_schema(&conn)?;
    load_user_rights_snapshot(&conn, policy_id)
}

pub fn has_user_rights_rollback_available_by_path(db_path: &str, policy_id: &str) -> Result<bool> {
    let conn = Connection::open(db_path)?;
    init_user_rights_snapshot_schema(&conn)?;
    has_user_rights_rollback_available(&conn, policy_id)
}

pub fn delete_user_rights_snapshot_by_path(db_path: &str, policy_id: &str) -> Result<()> {
    let conn = Connection::open(db_path)?;
    delete_user_rights_snapshot(&conn, policy_id)
}

#[cfg(test)]
mod tests {
    use super::*;
    
    fn create_test_db() -> Connection {
        let conn = Connection::open_in_memory().unwrap();
        init_remediation_schema(&conn).unwrap();
        conn
    }
    
    #[test]
    fn test_save_and_load_snapshot() {
        let conn = create_test_db();
        let snapshot = RemediationSnapshot {
            id: None,
            policy_id: "TEST.001".to_string(),
            registry_path: "HKLM\\Test".to_string(),
            value_name: "TestValue".to_string(),
            value_type: "STRING".to_string(),
            previous_value: Some("OldValue".to_string()),
            existed: true,
            timestamp: SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_secs() as i64,
        };
        
        let id = save_remediation_snapshot(&conn, &snapshot).unwrap();
        assert!(id > 0);
        
        let loaded = load_remediation_snapshot(&conn, "TEST.001").unwrap();
        assert!(loaded.is_some());
        
        let loaded = loaded.unwrap();
        assert_eq!(loaded.policy_id, "TEST.001");
        assert_eq!(loaded.previous_value, Some("OldValue".to_string()));
        assert!(loaded.existed);
    }
    
    #[test]
    fn test_has_rollback_available() {
        let conn = create_test_db();
        
        assert!(!has_rollback_available(&conn, "TEST.001").unwrap());
        
        let snapshot = RemediationSnapshot {
            id: None,
            policy_id: "TEST.001".to_string(),
            registry_path: "HKLM\\Test".to_string(),
            value_name: "TestValue".to_string(),
            value_type: "STRING".to_string(),
            previous_value: None,
            existed: false,
            timestamp: SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .unwrap()
                .as_secs() as i64,
        };
        
        save_remediation_snapshot(&conn, &snapshot).unwrap();
        
        assert!(has_rollback_available(&conn, "TEST.001").unwrap());
    }
}
