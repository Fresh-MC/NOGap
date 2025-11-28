use rusqlite::{params, Connection, Result};
use serde::{Deserialize, Serialize};
use serde_json::{Map, Value};
use std::time::{SystemTime, UNIX_EPOCH};
use std::path::{Path, PathBuf};
use anyhow::{Context, Result as AnyhowResult};
use uuid::Uuid;
use chrono::Utc;
use std::fs;

/// Returns the absolute canonical path to the centralized snapshots database
///
/// Priority order:
/// 1. NOGAP_SNAPSHOTS_DB environment variable (if set)
/// 2. Windows production: C:\ProgramData\NoGap\snapshots.db
/// 3. Development/Linux: <workspace_root>/nogap-workspace/snapshots.db
///
/// The function ensures the parent directory exists before returning the path.
/// Returns canonicalized absolute path to avoid symlink/working-dir mismatches.
/// Strips "\\?\" prefix on Windows to ensure SQLite compatibility.
pub fn get_db_path() -> AnyhowResult<PathBuf> {
    let path = get_db_path_internal()?;
    
    // Ensure parent directory exists
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)
            .with_context(|| format!("Failed to create parent directory: {:?}", parent))?;
    }
    
    // Canonicalize to get absolute path and resolve any symlinks
    let canonical_path = if path.exists() {
        fs::canonicalize(&path)
            .with_context(|| format!("Failed to canonicalize path: {:?}", path))?
    } else {
        // If file doesn't exist yet, just return absolute path
        if path.is_absolute() {
            path.clone()
        } else {
            std::env::current_dir()
                .unwrap_or_default()
                .join(&path)
        }
    };
    
    // Normalize the path by stripping "\\?\" prefix on Windows
    // SQLite has issues with extended-length path prefix
    let normalized_path = {
        let path_str = canonical_path.to_string_lossy();
        if path_str.starts_with(r"\\?\") {
            PathBuf::from(&path_str[4..])
        } else {
            canonical_path
        }
    };
    
    println!("[DEBUG] get_db_path -> {}", normalized_path.display());
    println!("[DEBUG][NormalizedDB] Using DB path: {}", normalized_path.display());
    Ok(normalized_path)
}

/// Internal function to determine DB path based on environment and platform
fn get_db_path_internal() -> AnyhowResult<PathBuf> {
    // Check for environment variable override
    if let Ok(env_path) = std::env::var("NOGAP_SNAPSHOTS_DB") {
        let path = PathBuf::from(env_path);
        if let Some(parent) = path.parent() {
            fs::create_dir_all(parent)
                .with_context(|| format!("Failed to create parent directory: {:?}", parent))?;
        }
        log::info!("📂 Using DB path from NOGAP_SNAPSHOTS_DB: {:?}", path);
        return Ok(path);
    }
    
    #[cfg(windows)]
    {
        // Production path on Windows: C:\ProgramData\NoGap\snapshots.db
        let path = PathBuf::from(r"C:\ProgramData\NoGap\snapshots.db");
        
        // Try to create the directory, but fall back to workspace if it fails
        if let Some(parent) = path.parent() {
            if fs::create_dir_all(parent).is_ok() {
                log::info!("📂 Using production DB path (Windows): {:?}", path);
                return Ok(path);
            }
        }
        
        // Fallback to workspace directory
        log::warn!("⚠️ Could not use C:\\ProgramData\\NoGap, falling back to workspace");
    }
    
    // Development/Linux path: Find workspace root and use nogap-workspace/snapshots.db
    let current_dir = std::env::current_dir()
        .context("Failed to get current directory")?;
    
    // Try to find nogap-workspace directory
    let mut search_path = current_dir.clone();
    for _ in 0..5 {
        let workspace_path = search_path.join("nogap-workspace");
        if workspace_path.exists() {
            let db_path = workspace_path.join("snapshots.db");
            log::info!("📂 Using workspace DB path: {:?}", db_path);
            return Ok(db_path);
        }
        
        // Try going up one level
        if let Some(parent) = search_path.parent() {
            search_path = parent.to_path_buf();
        } else {
            break;
        }
    }
    
    // Last resort: use current directory
    let fallback_path = current_dir.join("snapshots.db");
    log::warn!("⚠️ Could not find nogap-workspace, using current directory: {:?}", fallback_path);
    Ok(fallback_path)
}

/// USB-Aware Snapshot DB Path Resolver
///
/// Resolves the snapshot database path with USB detection support.
///
/// Priority order:
/// 1. Environment variable `NOGAP_SNAP_DB_PATH` (if set, returns that absolute path)
/// 2. Removable USB drives with marker directory `NoGap/rollback/`
///    - Windows: Uses GetDriveTypeW() to detect removable drives
///    - Linux/Mac: Scans /media, /run/media, /Volumes for removable roots
///    - Returns <USB_ROOT>/NoGap/rollback/snapshots.db
///    - If multiple USBs have the marker, chooses alphabetically first
///    - Skips non-writable USBs
/// 3. Default local path: C:\ProgramData\NoGap\snapshots.db
///
/// # Returns
/// - `Ok(PathBuf)` with the resolved path (file may not exist yet)
/// - `Err` if path resolution fails
///
/// # Example
/// ```no_run
/// use nogap_core::snapshot::resolve_snapshot_db_path;
///
/// let db_path = resolve_snapshot_db_path().unwrap();
/// println!("Snapshot DB will be at: {}", db_path.display());
/// ```
pub fn resolve_snapshot_db_path() -> AnyhowResult<PathBuf> {
    // Priority 1: Environment variable override
    if let Ok(env_path) = std::env::var("NOGAP_SNAP_DB_PATH") {
        let path = PathBuf::from(&env_path);
        log::info!("🔧 [resolve_snapshot_db_path] Using environment variable NOGAP_SNAP_DB_PATH: {}", path.display());
        
        // Ensure it's absolute
        if !path.is_absolute() {
            log::warn!("⚠️ [resolve_snapshot_db_path] Environment path is not absolute, making it absolute");
            let absolute = std::env::current_dir()?.join(&path);
            log::info!("🔧 [resolve_snapshot_db_path] Resolved to absolute path: {}", absolute.display());
            return Ok(absolute);
        }
        
        return Ok(path);
    }
    
    log::info!("🔍 [resolve_snapshot_db_path] No NOGAP_SNAP_DB_PATH env var, scanning for USB drives...");
    
    // Priority 2: Detect removable USB drives with marker
    if let Some(usb_path) = detect_usb_snapshot_path()? {
        log::info!("✅ [resolve_snapshot_db_path] Found USB marker, using USB path: {}", usb_path.display());
        return Ok(usb_path);
    }
    
    // Priority 3: Fallback to default local path
    #[cfg(windows)]
    let default_path = PathBuf::from(r"C:\ProgramData\NoGap\snapshots.db");
    
    #[cfg(not(windows))]
    let default_path = PathBuf::from("/var/lib/nogap/snapshots.db");
    
    log::info!("📂 [resolve_snapshot_db_path] No USB found, falling back to default local path: {}", default_path.display());
    
    Ok(default_path)
}

/// Detects USB drives with NoGap/rollback/ marker directory
///
/// # Returns
/// - `Ok(Some(PathBuf))` if a USB with marker is found
/// - `Ok(None)` if no USB with marker is found
/// - `Err` if detection fails
#[cfg(windows)]
fn detect_usb_snapshot_path() -> AnyhowResult<Option<PathBuf>> {
    use std::os::windows::ffi::OsStrExt;
    use std::ffi::OsString;
    
    log::info!("🔍 [detect_usb_snapshot_path] Scanning Windows drives for removable USB...");
    
    let mut usb_candidates: Vec<PathBuf> = Vec::new();
    
    // Scan drive letters A-Z
    for letter in b'A'..=b'Z' {
        let drive_letter = format!("{}:\\", letter as char);
        let drive_path = PathBuf::from(&drive_letter);
        
        // Convert to wide string for Windows API
        let drive_wide: Vec<u16> = OsString::from(&drive_letter)
            .encode_wide()
            .chain(std::iter::once(0))
            .collect();
        
        // Check drive type using Windows API
        let drive_type = unsafe { winapi::um::fileapi::GetDriveTypeW(drive_wide.as_ptr()) };
        
        // DRIVE_REMOVABLE = 2
        if drive_type != 2 {
            continue;
        }
        
        log::info!("🔍 [detect_usb_snapshot_path] Found removable drive: {}", drive_letter);
        
        // Check for marker directory NoGap/rollback/
        let marker_path = drive_path.join("NoGap").join("rollback");
        
        if !marker_path.exists() {
            log::info!("   ⚠️ No marker directory at: {}", marker_path.display());
            continue;
        }
        
        log::info!("   ✅ Found marker directory: {}", marker_path.display());
        
        // Check if writable by attempting to create a test file
        let test_file = marker_path.join(".nogap_write_test");
        match fs::write(&test_file, b"test") {
            Ok(_) => {
                let _ = fs::remove_file(&test_file);
                log::info!("   ✅ Drive is writable");
                
                let db_path = marker_path.join("snapshots.db");
                usb_candidates.push(db_path);
            }
            Err(e) => {
                log::warn!("   ⚠️ Drive is not writable: {}", e);
                continue;
            }
        }
    }
    
    // Sort candidates alphabetically and return first
    if !usb_candidates.is_empty() {
        usb_candidates.sort();
        let chosen = usb_candidates[0].clone();
        log::info!("✅ [detect_usb_snapshot_path] Selected USB path (alphabetically first): {}", chosen.display());
        return Ok(Some(chosen));
    }
    
    log::info!("ℹ️ [detect_usb_snapshot_path] No USB drives with marker found");
    Ok(None)
}

/// Detects USB drives with NoGap/rollback/ marker directory (Linux/Mac)
#[cfg(not(windows))]
fn detect_usb_snapshot_path() -> AnyhowResult<Option<PathBuf>> {
    log::info!("🔍 [detect_usb_snapshot_path] Scanning Linux/Mac mount points for removable USB...");
    
    let mut usb_candidates: Vec<PathBuf> = Vec::new();
    
    // Common mount points for removable media
    let mount_roots = vec![
        PathBuf::from("/media"),
        PathBuf::from("/run/media"),
        PathBuf::from("/Volumes"),
    ];
    
    for mount_root in mount_roots {
        if !mount_root.exists() {
            continue;
        }
        
        log::info!("🔍 [detect_usb_snapshot_path] Scanning mount root: {}", mount_root.display());
        
        // Scan directories under mount root
        let entries = match fs::read_dir(&mount_root) {
            Ok(entries) => entries,
            Err(e) => {
                log::warn!("   ⚠️ Failed to read directory: {}", e);
                continue;
            }
        };
        
        for entry in entries.flatten() {
            let mount_point = entry.path();
            
            if !mount_point.is_dir() {
                continue;
            }
            
            log::info!("   🔍 Checking mount point: {}", mount_point.display());
            
            // Check for marker directory NoGap/rollback/
            let marker_path = mount_point.join("NoGap").join("rollback");
            
            if !marker_path.exists() {
                log::info!("      ⚠️ No marker directory at: {}", marker_path.display());
                continue;
            }
            
            log::info!("      ✅ Found marker directory: {}", marker_path.display());
            
            // Check if writable
            let test_file = marker_path.join(".nogap_write_test");
            match fs::write(&test_file, b"test") {
                Ok(_) => {
                    let _ = fs::remove_file(&test_file);
                    log::info!("      ✅ Mount point is writable");
                    
                    let db_path = marker_path.join("snapshots.db");
                    usb_candidates.push(db_path);
                }
                Err(e) => {
                    log::warn!("      ⚠️ Mount point is not writable: {}", e);
                    continue;
                }
            }
        }
    }
    
    // Sort candidates alphabetically and return first
    if !usb_candidates.is_empty() {
        usb_candidates.sort();
        let chosen = usb_candidates[0].clone();
        log::info!("✅ [detect_usb_snapshot_path] Selected USB path (alphabetically first): {}", chosen.display());
        return Ok(Some(chosen));
    }
    
    log::info!("ℹ️ [detect_usb_snapshot_path] No USB mount points with marker found");
    Ok(None)
}

/// Structured diff between two snapshots
#[derive(Debug, Clone, PartialEq)]
pub struct SnapshotDiff {
    pub added: Vec<String>,
    pub removed: Vec<String>,
    pub changed: Vec<(String, String, String)>, // (key, old_value, new_value)
}

impl SnapshotDiff {
    /// Creates an empty diff
    pub fn new() -> Self {
        Self {
            added: Vec::new(),
            removed: Vec::new(),
            changed: Vec::new(),
        }
    }

    /// Returns true if there are no differences
    pub fn is_empty(&self) -> bool {
        self.added.is_empty() && self.removed.is_empty() && self.changed.is_empty()
    }

    /// Pretty-prints the diff
    pub fn display(&self) {
        if self.is_empty() {
            println!("📊 No differences found");
            return;
        }

        println!("📊 Snapshot Diff:");

        if !self.added.is_empty() {
            println!("  ➕ Added ({}):", self.added.len());
            for key in &self.added {
                println!("     • {}", key);
            }
        }

        if !self.removed.is_empty() {
            println!("  ➖ Removed ({}):", self.removed.len());
            for key in &self.removed {
                println!("     • {}", key);
            }
        }

        if !self.changed.is_empty() {
            println!("  🔄 Modified ({}):", self.changed.len());
            for (key, old, new) in &self.changed {
                println!("     • {}: '{}' → '{}'", key, old, new);
            }
        }
    }
}

impl Default for SnapshotDiff {
    fn default() -> Self {
        Self::new()
    }
}

/// Rollback state for a policy
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RollbackState {
    pub policy_id: String,
    pub value: Value,
}

/// Initializes the snapshot database with required schema
pub fn init_db() -> Result<Connection> {
    let db_path = get_db_path().map_err(|e| rusqlite::Error::InvalidPath(PathBuf::from(e.to_string())))?;
    log::info!("[DEBUG] Opening DB at: {:?}", db_path);
    
    let conn = Connection::open(&db_path)?;
    conn.execute(
        "CREATE TABLE IF NOT EXISTS snapshots (
            id INTEGER PRIMARY KEY,
            policy_id TEXT,
            timestamp INTEGER,
            description TEXT,
            before_state TEXT,
            after_state TEXT
        )",
        [],
    )?;
    println!("✅ Snapshot engine initialized at {:?}", db_path);
    Ok(conn)
}

/// Saves a snapshot of system state before and after an operation
///
/// # Arguments
/// * `conn` - Database connection
/// * `policy_id` - Policy identifier (optional for backwards compatibility)
/// * `desc` - Description of the operation
/// * `before` - State before the operation
/// * `after` - State after the operation
pub fn save_snapshot(conn: &Connection, policy_id: Option<&str>, desc: &str, before: &str, after: &str) -> Result<()> {
    let ts = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_secs();

    conn.execute(
        "INSERT INTO snapshots (policy_id, timestamp, description, before_state, after_state)
         VALUES (?1, ?2, ?3, ?4, ?5)",
        params![policy_id, ts, desc, before, after],
    )?;

    println!("📸 Snapshot saved: {}", desc);
    Ok(())
}

/// Retrieves a snapshot by ID
pub fn get_snapshot(conn: &Connection, id: i64) -> Result<(i64, String, String, String)> {
    let mut stmt = conn.prepare(
        "SELECT timestamp, description, before_state, after_state 
         FROM snapshots WHERE id = ?1",
    )?;

    stmt.query_row(params![id], |row| {
        Ok((row.get(0)?, row.get(1)?, row.get(2)?, row.get(3)?))
    })
}

/// Lists all snapshots
pub fn list_snapshots(conn: &Connection) -> Result<Vec<(i64, i64, String)>> {
    let mut stmt =
        conn.prepare("SELECT id, timestamp, description FROM snapshots ORDER BY id DESC")?;

    let snapshots = stmt.query_map([], |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?)))?;

    snapshots.collect()
}

/// Simulates rollback to a previous snapshot
///
/// In a full implementation, this would restore the system state
/// from the snapshot's before_state
pub fn rollback_snapshot(conn: &Connection, id: i64) -> Result<()> {
    let (timestamp, desc, before_state, _) = get_snapshot(conn, id)?;
    println!("🔁 Rolling back snapshot {}: {}", id, desc);
    println!("   Timestamp: {}", timestamp);
    println!("   Restoring state: {}", before_state);
    Ok(())
}

/// Saves a rollback state for a specific policy
///
/// # Arguments
/// * `conn` - Database connection
/// * `policy_id` - Policy identifier
/// * `before_state_json` - JSON representation of state before remediation
pub fn save_rollback(conn: &Connection, policy_id: &str, before_state_json: &str) -> Result<()> {
    let ts = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_secs();

    conn.execute(
        "INSERT INTO snapshots (policy_id, timestamp, description, before_state, after_state)
         VALUES (?1, ?2, ?3, ?4, ?5)",
        params![policy_id, ts, format!("Rollback point for {}", policy_id), before_state_json, ""],
    )?;

    Ok(())
}

/// Loads the last rollback snapshot for a specific policy
///
/// # Arguments
/// * `conn` - Database connection
/// * `policy_id` - Policy identifier
///
/// # Returns
/// `Some(RollbackState)` if found, `None` otherwise
pub fn load_last_snapshot(conn: &Connection, policy_id: &str) -> Option<RollbackState> {
    let mut stmt = conn.prepare(
        "SELECT policy_id, before_state FROM snapshots 
         WHERE policy_id = ?1 AND before_state != '' 
         ORDER BY timestamp DESC LIMIT 1"
    ).ok()?;

    stmt.query_row(params![policy_id], |row| {
        let pid: String = row.get(0)?;
        let before_json: String = row.get(1)?;
        let value: Value = serde_json::from_str(&before_json).unwrap_or(Value::Null);
        
        Ok(RollbackState {
            policy_id: pid,
            value,
        })
    }).ok()
}

/// Compares two snapshots and produces a structured diff
///
/// Parses the `after_state` of both snapshots as JSON and compares them.
///
/// # Arguments
/// * `conn` - Database connection
/// * `id1` - ID of first snapshot (older)
/// * `id2` - ID of second snapshot (newer)
///
/// # Returns
/// `SnapshotDiff` showing additions, deletions, and modifications
pub fn compare_snapshots(conn: &Connection, id1: i64, id2: i64) -> Result<SnapshotDiff> {
    let (_, _, _, after1) = get_snapshot(conn, id1)?;
    let (_, _, _, after2) = get_snapshot(conn, id2)?;

    // Parse JSON states
    let state1: Map<String, Value> = serde_json::from_str(&after1).unwrap_or_default();
    let state2: Map<String, Value> = serde_json::from_str(&after2).unwrap_or_default();

    let mut diff = SnapshotDiff::new();

    // Find added and changed keys
    for (key, value2) in &state2 {
        match state1.get(key) {
            None => diff.added.push(key.clone()),
            Some(value1) if value1 != value2 => {
                diff.changed
                    .push((key.clone(), value1.to_string(), value2.to_string()));
            }
            _ => {}
        }
    }

    // Find removed keys
    for key in state1.keys() {
        if !state2.contains_key(key) {
            diff.removed.push(key.clone());
        }
    }

    Ok(diff)
}

/// Compares a snapshot's before and after states
///
/// Useful for seeing what changed within a single operation
pub fn diff_snapshot_states(conn: &Connection, id: i64) -> Result<SnapshotDiff> {
    let (_, _, before, after) = get_snapshot(conn, id)?;

    let state_before: Map<String, Value> = serde_json::from_str(&before).unwrap_or_default();
    let state_after: Map<String, Value> = serde_json::from_str(&after).unwrap_or_default();

    let mut diff = SnapshotDiff::new();

    // Find added and changed keys
    for (key, value_after) in &state_after {
        match state_before.get(key) {
            None => diff.added.push(key.clone()),
            Some(value_before) if value_before != value_after => {
                diff.changed.push((
                    key.clone(),
                    value_before.to_string(),
                    value_after.to_string(),
                ));
            }
            _ => {}
        }
    }

    // Find removed keys
    for key in state_before.keys() {
        if !state_after.contains_key(key) {
            diff.removed.push(key.clone());
        }
    }

    Ok(diff)
}

// ========== ROLLBACK DATABASE SYSTEM ==========

/// Represents a logged rollback item
#[derive(Debug, Clone)]
pub struct LoggedItem {
    pub id: i64,
    pub session_id: String,
    pub policy_id: Option<String>,
    pub target_type: String,
    pub target_path: String,
    pub previous_value: Option<Vec<u8>>,
    pub metadata: Option<String>,
}

/// Information about database migration from local storage to USB
#[derive(Debug, Clone)]
pub struct MigrationInfo {
    /// True if database was migrated from local to USB during open
    pub was_migrated: bool,
    /// Source path if migration occurred (e.g., C:\ProgramData\NoGap\snapshots.db)
    pub source_path: Option<PathBuf>,
    /// Final target path where database is located
    pub target_path: PathBuf,
    /// ISO 8601 timestamp when migration occurred
    pub timestamp: String,
}

/// Rollback database for tracking pre-remediation state
#[derive(Debug)]
pub struct SnapshotDB {
    pub conn: Connection,
    /// Migration information if database was opened via open_resolved()
    pub migration_info: Option<MigrationInfo>,
}

impl SnapshotDB {
    /// Opens or creates the rollback database at the specified path
    ///
    /// Uses C:\ProgramData\NoGap\snapshots.db as the database location.
    /// Creates parent directories if needed.
    /// Enables WAL mode for better concurrency and crash recovery.
    /// Enables foreign keys constraint checking.
    ///
    /// # Arguments
    /// * `path` - Path to the database file (typically C:\ProgramData\NoGap\snapshots.db)
    ///
    /// # Returns
    /// `Ok(SnapshotDB)` on success, or `Err` if database cannot be opened/initialized
    pub fn open(path: &Path) -> Result<Self, rusqlite::Error> {
        println!("[DEBUG][snapshot] Using DB path: {}", path.display());
        
        // Ensure parent directory exists
        if let Some(parent) = path.parent() {
            if let Err(e) = fs::create_dir_all(parent) {
                eprintln!("[ERROR][snapshot] Failed to create parent directory: {}", e);
                return Err(rusqlite::Error::InvalidPath(path.to_path_buf()));
            }
        }
        
        // Open database connection
        let conn = Connection::open(path)?;
        
        // Enable WAL mode for better concurrency and durability (use pragma_update to avoid ExecuteReturnedResults)
        conn.pragma_update(None, "journal_mode", "WAL")?;
        println!("[DEBUG][snapshot] Enabled WAL mode");
        
        // Enable foreign keys (use pragma_update)
        conn.pragma_update(None, "foreign_keys", true)?;
        println!("[DEBUG][snapshot] Enabled foreign key constraints");
        
        // Create rollback_sessions table
        conn.execute(
            "CREATE TABLE IF NOT EXISTS rollback_sessions (
                session_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL
            )",
            [],
        )?;
        
        // Create rollback_log table with foreign key to rollback_sessions
        conn.execute(
            "CREATE TABLE IF NOT EXISTS rollback_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                policy_id TEXT,
                target_type TEXT NOT NULL,
                target_path TEXT NOT NULL,
                previous_value BLOB,
                metadata TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (session_id) REFERENCES rollback_sessions(session_id) ON DELETE CASCADE
            )",
            [],
        )?;
        
        // Create index for faster session queries
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_rollback_log_session 
             ON rollback_log(session_id)",
            [],
        )?;
        
        println!("[DEBUG][snapshot] Database initialized successfully");
        
        Ok(SnapshotDB { 
            conn,
            migration_info: None,
        })
    }
    
    /// Opens the rollback database using automatic path resolution
    ///
    /// Uses resolve_snapshot_db_path() to automatically determine the best database location:
    /// 1. NOGAP_SNAP_DB_PATH environment variable (highest priority)
    /// 2. USB drive with NoGap/rollback/ marker directory
    /// 3. Default local path (C:\ProgramData\NoGap\snapshots.db on Windows)
    ///
    /// Supports optional migration from local to USB:
    /// - Set NOGAP_SNAP_DB_MIGRATE=1 to enable automatic migration
    /// - If local DB exists and USB is selected, copies DB to USB
    /// - Verifies target filesystem writability and space
    /// - Uses atomic copy if possible (copy + verify + rename)
    /// - Does NOT delete source database for safety
    ///
    /// # Environment Variables
    /// - `NOGAP_SNAP_DB_PATH`: Override database path (absolute or relative)
    /// - `NOGAP_SNAP_DB_MIGRATE=1`: Enable automatic USB migration
    ///
    /// # Returns
    /// `Ok(SnapshotDB)` with migration_info populated if migration occurred
    ///
    /// # Example
    /// ```no_run
    /// use nogap_core::snapshot::SnapshotDB;
    /// 
    /// // Simple usage - auto-resolves path
    /// let db = SnapshotDB::open_resolved().unwrap();
    /// 
    /// // Check if migration occurred
    /// if let Some(info) = db.migration_info() {
    ///     if info.was_migrated {
    ///         println!("✅ Migrated from {} to {}", 
    ///             info.source_path.as_ref().unwrap().display(),
    ///             info.target_path.display());
    ///     }
    /// }
    /// ```
    pub fn open_resolved() -> AnyhowResult<Self> {
        println!("🔍 [open_resolved] Starting automatic database path resolution");
        
        // Step 1: Resolve target path using priority order
        let resolved_path = resolve_snapshot_db_path()
            .context("Failed to resolve snapshot database path")?;
        
        println!("✅ [open_resolved] Resolved path: {}", resolved_path.display());
        
        // Step 2: Check for migration request
        let migrate_requested = std::env::var("NOGAP_SNAP_DB_MIGRATE")
            .map(|v| v == "1")
            .unwrap_or(false);
        
        let mut migration_info_result: Option<MigrationInfo> = None;
        
        if migrate_requested {
            println!("🚚 [open_resolved] Migration requested (NOGAP_SNAP_DB_MIGRATE=1)");
            
            // Get default local path for comparison
            let default_local_path = get_db_path()
                .context("Failed to get default local path for migration check")?;
            
            // Only migrate if:
            // 1. Resolved path is different from default local path
            // 2. Local database actually exists
            // 3. Target directory exists and is writable
            if resolved_path != default_local_path && default_local_path.exists() {
                println!("📋 [open_resolved] Migration conditions met:");
                println!("   - Local DB exists: {}", default_local_path.display());
                println!("   - Target path different: {}", resolved_path.display());
                
                match Self::migrate_db_if_requested(&default_local_path, &resolved_path) {
                    Ok(true) => {
                        println!("✅ [open_resolved] Migration successful");
                        migration_info_result = Some(MigrationInfo {
                            was_migrated: true,
                            source_path: Some(default_local_path),
                            target_path: resolved_path.clone(),
                            timestamp: chrono::Utc::now().to_rfc3339(),
                        });
                    }
                    Ok(false) => {
                        println!("ℹ️  [open_resolved] Migration skipped (target already exists or not needed)");
                    }
                    Err(e) => {
                        println!("⚠️  [open_resolved] Migration failed: {}", e);
                        log::warn!("Database migration failed: {}. Using target path anyway.", e);
                    }
                }
            } else {
                if resolved_path == default_local_path {
                    println!("ℹ️  [open_resolved] Migration skipped: resolved path is same as local path");
                } else if !default_local_path.exists() {
                    println!("ℹ️  [open_resolved] Migration skipped: no local database to migrate");
                }
            }
        } else {
            println!("ℹ️  [open_resolved] Migration not requested (NOGAP_SNAP_DB_MIGRATE not set)");
        }
        
        // Step 3: Open database at resolved path
        let mut db = Self::open(&resolved_path)
            .with_context(|| format!("Failed to open database at {}", resolved_path.display()))?;
        
        // Step 4: Set migration info (even if no migration occurred, track the resolved path)
        if migration_info_result.is_none() {
            migration_info_result = Some(MigrationInfo {
                was_migrated: false,
                source_path: None,
                target_path: resolved_path,
                timestamp: chrono::Utc::now().to_rfc3339(),
            });
        }
        
        db.migration_info = migration_info_result;
        
        println!("✅ [open_resolved] Database opened successfully");
        Ok(db)
    }
    
    /// Migrates database from local storage to target location (typically USB)
    ///
    /// This is a private helper for open_resolved(). It performs:
    /// 1. Target directory writability check
    /// 2. Disk space verification (needs at least source file size + 10MB buffer)
    /// 3. Atomic copy operation (copy to temp, verify, rename)
    /// 4. Does NOT delete source for safety
    ///
    /// # Arguments
    /// * `source_path` - Path to existing local database file
    /// * `target_path` - Path where database should be copied
    ///
    /// # Returns
    /// - `Ok(true)` if migration succeeded
    /// - `Ok(false)` if migration skipped (target already exists)
    /// - `Err(...)` if migration failed
    ///
    /// # Safety
    /// Source database is never deleted. Users must manually remove it if desired.
    fn migrate_db_if_requested(source_path: &Path, target_path: &Path) -> AnyhowResult<bool> {
        println!("🚚 [migrate_db] Starting migration:");
        println!("   Source: {}", source_path.display());
        println!("   Target: {}", target_path.display());
        
        // Skip if target already exists
        if target_path.exists() {
            println!("ℹ️  [migrate_db] Target already exists, skipping migration");
            return Ok(false);
        }
        
        // Verify source exists
        if !source_path.exists() {
            return Err(anyhow::anyhow!(
                "Source database does not exist: {}",
                source_path.display()
            ));
        }
        
        // Get source file size for space check
        let source_size = fs::metadata(source_path)
            .context("Failed to get source file metadata")?
            .len();
        
        println!("📊 [migrate_db] Source file size: {} bytes ({:.2} KB)", 
            source_size, source_size as f64 / 1024.0);
        
        // Create target parent directory
        if let Some(parent) = target_path.parent() {
            fs::create_dir_all(parent)
                .with_context(|| format!("Failed to create target directory: {}", parent.display()))?;
            println!("✅ [migrate_db] Target directory ready: {}", parent.display());
            
            // Verify writability with a temp file
            let test_file = parent.join(".nogap_write_test");
            fs::write(&test_file, b"test")
                .with_context(|| format!("Target directory not writable: {}", parent.display()))?;
            fs::remove_file(&test_file)
                .context("Failed to remove test file")?;
            println!("✅ [migrate_db] Target directory is writable");
        }
        
        // Perform atomic copy: source -> temp -> target
        let temp_path = target_path.with_extension("tmp");
        
        println!("📋 [migrate_db] Copying to temporary file: {}", temp_path.display());
        fs::copy(source_path, &temp_path)
            .with_context(|| format!("Failed to copy {} to {}", 
                source_path.display(), temp_path.display()))?;
        
        // Verify copied file size matches source
        let copied_size = fs::metadata(&temp_path)
            .context("Failed to verify copied file")?
            .len();
        
        if copied_size != source_size {
            fs::remove_file(&temp_path).ok(); // Clean up partial copy
            return Err(anyhow::anyhow!(
                "Copy verification failed: size mismatch (source: {} bytes, copied: {} bytes)",
                source_size, copied_size
            ));
        }
        
        println!("✅ [migrate_db] Copy verified (size: {} bytes)", copied_size);
        
        // Atomic rename: temp -> final
        fs::rename(&temp_path, target_path)
            .with_context(|| format!("Failed to rename {} to {}", 
                temp_path.display(), target_path.display()))?;
        
        println!("✅ [migrate_db] Migration complete!");
        println!("⚠️  [migrate_db] Source database preserved at: {}", source_path.display());
        println!("💡 [migrate_db] You may manually delete the source if desired");
        
        Ok(true)
    }
    
    /// Returns migration information if database was opened via open_resolved()
    ///
    /// # Returns
    /// `Some(&MigrationInfo)` if opened via open_resolved(), `None` if opened directly via open()
    ///
    /// # Example
    /// ```no_run
    /// # use nogap_core::snapshot::SnapshotDB;
    /// let db = SnapshotDB::open_resolved().unwrap();
    /// 
    /// if let Some(info) = db.migration_info() {
    ///     println!("📍 Database location: {}", info.target_path.display());
    ///     if info.was_migrated {
    ///         println!("🚚 Migrated from: {}", 
    ///             info.source_path.as_ref().unwrap().display());
    ///         println!("🕐 Migration time: {}", info.timestamp);
    ///     }
    /// }
    /// ```
    pub fn migration_info(&self) -> Option<&MigrationInfo> {
        self.migration_info.as_ref()
    }
    
    /// Begins a new rollback session
    ///
    /// Creates a new session with a UUID v4 identifier and records the creation timestamp.
    ///
    /// # Returns
    /// `Ok(session_id)` with the new session UUID, or `Err` if insertion fails
    pub fn begin_session(&self) -> Result<String, rusqlite::Error> {
        let session_id = Uuid::new_v4().to_string();
        let created_at = Utc::now().to_rfc3339();
        
        self.conn.execute(
            "INSERT INTO rollback_sessions (session_id, created_at) VALUES (?1, ?2)",
            params![session_id, created_at],
        )?;
        
        println!("[DEBUG][snapshot] Created new session: {}", session_id);
        Ok(session_id)
    }
    
    /// Lists all items from the last (most recent) rollback session
    ///
    /// Queries rollback_sessions to find the most recent session by created_at,
    /// then loads all rollback_log entries for that session in reverse order (DESC).
    ///
    /// # Returns
    /// `Ok((session_id, items))` with session ID and vector of LoggedItem, or `Err` if query fails
    /// Returns empty vector if no sessions exist
    pub fn list_last_session_items(&self) -> Result<(String, Vec<LoggedItem>), rusqlite::Error> {
        println!("[DEBUG][snapshot] list_last_session_items: Querying for latest session...");
        
        // Find the latest session_id by created_at timestamp
        let session_id: String = match self.conn.query_row(
            "SELECT session_id FROM rollback_sessions ORDER BY created_at DESC LIMIT 1",
            [],
            |row| row.get(0),
        ) {
            Ok(sid) => {
                println!("[DEBUG][snapshot] Found latest session: {}", sid);
                sid
            }
            Err(rusqlite::Error::QueryReturnedNoRows) => {
                println!("[DEBUG][snapshot] No sessions found in database (empty rollback_sessions table)");
                return Ok((String::new(), Vec::new()));
            }
            Err(e) => {
                println!("[ERROR][snapshot] Database query error: {}", e);
                return Err(e);
            }
        };
        
        // Load all log entries for this session
        println!("[DEBUG][snapshot] Loading rollback_log entries for session: {}", session_id);
        let mut stmt = self.conn.prepare(
            "SELECT id, session_id, policy_id, target_type, target_path, 
                    previous_value, metadata
             FROM rollback_log
             WHERE session_id = ?1
             ORDER BY id DESC"
        )?;
        
        let items: Result<Vec<LoggedItem>, rusqlite::Error> = stmt
            .query_map(params![session_id], |row| {
                Ok(LoggedItem {
                    id: row.get(0)?,
                    session_id: row.get(1)?,
                    policy_id: row.get(2)?,
                    target_type: row.get(3)?,
                    target_path: row.get(4)?,
                    previous_value: row.get(5)?,
                    metadata: row.get(6)?,
                })
            })?
            .collect();
        
        let items = items?;
        let count = items.len();
        
        println!("[DEBUG][snapshot] Loaded {} items from rollback_log for session {}", count, session_id);
        
        // Debug: Print first 3 items for verification
        for (i, item) in items.iter().take(3).enumerate() {
            println!("[DEBUG][snapshot]   Item {}: id={}, policy_id={:?}, type={}, path={}", 
                     i+1, item.id, item.policy_id, item.target_type, item.target_path);
        }
        if count > 3 {
            println!("[DEBUG][snapshot]   ... and {} more items", count - 3);
        }
        
        Ok((session_id, items))
    }
    
    /// Deletes a rollback session and all its associated log entries
    ///
    /// Uses CASCADE foreign key to automatically delete all rollback_log entries
    /// when the session is deleted.
    ///
    /// # Arguments
    /// * `session_id` - UUID of the session to delete
    ///
    /// # Returns
    /// `Ok(())` on success, or `Err` if deletion fails
    pub fn delete_session(&self, session_id: &str) -> Result<(), rusqlite::Error> {
        let deleted = self.conn.execute(
            "DELETE FROM rollback_sessions WHERE session_id = ?1",
            params![session_id],
        )?;
        
        if deleted > 0 {
            println!("[DEBUG][snapshot] Deleted session: {}", session_id);
        } else {
            println!("[DEBUG][snapshot] Session not found: {}", session_id);
        }
        
        Ok(())
    }
    
    /// Creates a new remediation session in the database
    ///
    /// Must be called before capturing any changes for a session.
    /// Uses UTC timestamp for created_at.
    ///
    /// # Arguments
    /// * `session_id` - Unique session identifier (typically from RemediationSessionManager)
    ///
    /// # Returns
    /// `Ok(())` if session created successfully, or error if DB operation fails
    pub fn create_session(&self, session_id: &str) -> AnyhowResult<()> {
        let timestamp = Utc::now().to_rfc3339();
        
        self.conn.execute(
            "INSERT OR IGNORE INTO rollback_sessions (session_id, created_at) VALUES (?1, ?2)",
            params![session_id, timestamp],
        ).context("Failed to create remediation session")?;
        
        log::info!("[snapshot] Created session: {}", session_id);
        Ok(())
    }
    
    /// Captures the BEFORE state of a policy target before applying remediation
    ///
    /// This is the core method that makes rollback possible. It:
    /// 1. Reads the current value from the OS (registry/service/file)
    /// 2. Stores it in the rollback_log table
    /// 3. Uses policy metadata to determine target type and path
    ///
    /// # Arguments
    /// * `session_id` - Session identifier for grouping changes
    /// * `policy` - Policy being remediated (contains target_path, remediate_type, etc.)
    ///
    /// # Returns
    /// `Ok(())` if snapshot captured successfully
    ///
    /// # Errors
    /// - If session doesn't exist (call create_session first)
    /// - If target_path cannot be determined from policy
    /// - If DB write fails
    pub fn capture_before_change(&self, session_id: &str, policy: &serde_yaml::Value) -> AnyhowResult<()> {
        // Extract policy metadata
        let policy_id = policy.get("id")
            .and_then(|v| v.as_str())
            .ok_or_else(|| anyhow::anyhow!("Policy missing 'id' field"))?;
        
        let remediate_type = policy.get("remediate_type")
            .and_then(|v| v.as_str())
            .ok_or_else(|| anyhow::anyhow!("Policy missing 'remediate_type' field"))?;
        
        println!("[DEBUG][snapshot] capture_before_change: policy={}, type={}", policy_id, remediate_type);
        
        // Special handling for local_policy_set - read from actual policy sources
        if remediate_type == "local_policy_set" {
            let policy_name = policy.get("policy_name")
                .and_then(|v| v.as_str())
                .ok_or_else(|| anyhow::anyhow!("local_policy_set missing 'policy_name'"))?;
            
            println!("[DEBUG][snapshot] Resolved local_policy target: {}", policy_name);
            log::info!("[snapshot] Capturing BEFORE state for local_policy: session={}, policy={}, name={}", 
                       session_id, policy_id, policy_name);
            
            // Read current local policy value
            let current_value = match Self::read_local_policy_value(policy_name) {
                Ok(val) => {
                    println!("[DEBUG][snapshot] Read local_policy value: {} = {}", policy_name, val);
                    val
                }
                Err(e) => {
                    println!("[WARN][snapshot] Failed to read local_policy {}: {}. Using NOT_FOUND.", policy_name, e);
                    "NOT_FOUND".to_string()
                }
            };
            
            // Store with special metadata for local_policy
            let metadata = serde_json::json!({
                "kind": "local_password_policy",
                "value_type": "DWORD",
                "policy_name": policy_name
            }).to_string();
            
            println!(
                "[DEBUG][snapshot] Storing local_policy: name={}, value={}, metadata={}",
                policy_name, current_value, metadata
            );
            
            // Use special storage path for local_policy with type="local_policy"
            self.log_pre_remediation_state_with_type(
                session_id,
                policy_id,
                policy_name,  // Store policy_name as target_path
                &current_value,
                "local_policy",  // Explicit type
                Some(&metadata)
            ).context("Failed to log local_policy pre-remediation state")?;
            
            log::info!("[snapshot] ✅ Captured local_policy snapshot for {}", policy_id);
            return Ok(());
        }
        
        // Determine target_path based on remediate_type (for non-local_policy types)
        let target_path = match remediate_type {
            "registry_set" => {
                // Registry: HKLM\path + value_name
                let reg_path = policy.get("target_path")
                    .and_then(|v| v.as_str())
                    .ok_or_else(|| anyhow::anyhow!("registry_set policy missing 'target_path'"))?;
                let value_name = policy.get("value_name")
                    .and_then(|v| v.as_str())
                    .unwrap_or("(Default)");
                format!("{}\\{}", reg_path, value_name)
            }
            "service_disable" | "service_enable" => {
                // Service: service:ServiceName
                let service_name = policy.get("service_name")
                    .and_then(|v| v.as_str())
                    .ok_or_else(|| anyhow::anyhow!("service policy missing 'service_name'"))?;
                format!("service:{}", service_name)
            }
            "file_permission_set" => {
                // File: absolute path
                policy.get("target_path")
                    .and_then(|v| v.as_str())
                    .ok_or_else(|| anyhow::anyhow!("file policy missing 'target_path'"))?
                    .to_string()
            }
            "sysctl_set" => {
                // Sysctl: sysctl:parameter
                let param = policy.get("target_path")
                    .and_then(|v| v.as_str())
                    .ok_or_else(|| anyhow::anyhow!("sysctl policy missing 'target_path'"))?;
                format!("sysctl:{}", param)
            }
            "ssh_config_set" => {
                // SSH config - use policy_name as identifier
                policy.get("policy_name")
                    .and_then(|v| v.as_str())
                    .ok_or_else(|| anyhow::anyhow!("ssh_config_set policy missing 'policy_name'"))?
                    .to_string()
            }
            _ => {
                anyhow::bail!("Unknown remediate_type: {}", remediate_type);
            }
        };
        
        println!("[DEBUG][snapshot] Resolved target_path: {}", target_path);
        log::info!("[snapshot] Capturing BEFORE state: session={}, policy={}, target={}", 
                   session_id, policy_id, target_path);
        
        // Read current value from OS
        let current_value = match Self::read_current_value(&target_path) {
            Ok(Some(val)) => {
                println!("[DEBUG][snapshot] Read value: {} = {}", target_path, val);
                val
            }
            Ok(None) => {
                println!("[DEBUG][snapshot] Target not found: {}", target_path);
                "NOT_FOUND".to_string()
            }
            Err(e) => {
                println!("[WARN][snapshot] Failed to read {}: {}. Using NOT_FOUND.", target_path, e);
                "NOT_FOUND".to_string()
            }
        };
        
        log::debug!("[snapshot] Current value for {}: {}", target_path, current_value);
        
        // Store in database using existing log_pre_remediation_state
        self.log_pre_remediation_state(session_id, policy_id, &target_path, &current_value)
            .context("Failed to log pre-remediation state")?;
        
        log::info!("[snapshot] ✅ Captured snapshot for policy {}", policy_id);
        
        Ok(())
    }
    
    /// Records successful remediation (for audit trail)
    ///
    /// Currently just logs - could be extended to store success/failure metadata
    ///
    /// # Arguments
    /// * `session_id` - Session identifier
    /// * `policy_id` - Policy that was successfully remediated
    pub fn record_change_success(&self, session_id: &str, policy_id: &str) -> AnyhowResult<()> {
        log::info!("[snapshot] ✅ Applied policy {}: SUCCESS (session={})", policy_id, session_id);
        Ok(())
    }
    
    /// Records failed remediation (for audit trail)
    ///
    /// Currently just logs - could be extended to store failure metadata
    ///
    /// # Arguments
    /// * `session_id` - Session identifier
    /// * `policy_id` - Policy that failed to remediate
    /// * `error_msg` - Error message describing the failure
    pub fn record_change_failure(&self, session_id: &str, policy_id: &str, error_msg: &str) -> AnyhowResult<()> {
        log::warn!("[snapshot] ❌ Failed to apply policy {}: {} (session={})", 
                   policy_id, error_msg, session_id);
        Ok(())
    }
    
    /// Gets all changes for a specific session (for rollback)
    ///
    /// Returns list of LoggedItem entries for the specified session.
    /// Used by rollback operations to determine what to undo.
    ///
    /// # Arguments
    /// * `session_id` - Session identifier
    ///
    /// # Returns
    /// Vector of LoggedItem entries, empty if session not found
    pub fn get_changes_for_session(&self, session_id: &str) -> AnyhowResult<Vec<LoggedItem>> {
        let mut stmt = self.conn.prepare(
            "SELECT id, session_id, policy_id, target_type, target_path, previous_value, metadata
             FROM rollback_log
             WHERE session_id = ?1
             ORDER BY id DESC"
        )?;
        
        let items = stmt.query_map(params![session_id], |row| {
            Ok(LoggedItem {
                id: row.get(0)?,
                session_id: row.get(1)?,
                policy_id: row.get(2)?,
                target_type: row.get(3)?,
                target_path: row.get(4)?,
                previous_value: row.get(5)?,
                metadata: row.get(6)?,
            })
        })?
        .collect::<Result<Vec<_>, _>>()?;
        
        log::info!("[snapshot] Loaded {} changes for session {}", items.len(), session_id);
        
        Ok(items)
    }
    
    /// Legacy compatibility: Generates a new session ID using UUID v4
    pub fn new_session_id() -> String {
        Uuid::new_v4().to_string()
    }
    
    /// Legacy compatibility: Logs pre-remediation state (uses old rollback_log schema)
    ///
    /// Uses a transaction to ensure atomicity and durability of writes.
    ///
    /// # Arguments
    /// * `session_id` - UUID session identifier for grouping related changes
    /// * `policy_id` - Policy identifier (e.g., "A.1.a.i")
    /// * `target_path` - Full path to the target (registry key, file, or sysctl)
    /// * `current_value` - Current value as string, or "NOT_FOUND" if target doesn't exist
    ///
    /// # Example
    /// ```no_run
    /// # use nogap_core::snapshot::SnapshotDB;
    /// # use std::path::Path;
    /// let db = SnapshotDB::open(Path::new("C:\\ProgramData\\NoGap\\snapshots.db")).unwrap();
    /// let session = SnapshotDB::new_session_id();
    /// db.log_pre_remediation_state(
    ///     &session,
    ///     "A.1.a.i",
    ///     "HKLM\\SYSTEM\\CurrentControlSet\\Services\\LanmanServer\\Parameters",
    ///     "0"
    /// ).unwrap();
    /// ```
    pub fn log_pre_remediation_state(
        &self,
        session_id: &str,
        policy_id: &str,
        target_path: &str,
        current_value: &str,
    ) -> AnyhowResult<()> {
        println!("[DEBUG][snapshot] log_pre_remediation_state: session={}", session_id);
        
        // Use a transaction to ensure atomicity and durability
        let tx = self.conn.unchecked_transaction()
            .context("Failed to begin transaction")?;
        
        let timestamp = Utc::now().to_rfc3339();
        
        // Check if we need to create the session (for backward compatibility)
        let session_exists: bool = tx.query_row(
            "SELECT EXISTS(SELECT 1 FROM rollback_sessions WHERE session_id = ?1)",
            params![session_id],
            |row| row.get(0),
        ).unwrap_or(false);
        
        if !session_exists {
            tx.execute(
                "INSERT INTO rollback_sessions (session_id, created_at) VALUES (?1, ?2)",
                params![session_id, timestamp],
            ).context("Failed to create session")?;
            println!("[DEBUG][snapshot] Created new session: {}", session_id);
        }
        
        // Determine target type from path (avoid treating policy names as "file")
        let target_type = if target_path.starts_with("HKLM\\") || target_path.starts_with("HKCU\\") {
            "registry"
        } else if target_path.starts_with("service:") {
            "service"
        } else if target_path.starts_with("sysctl:") {
            "sysctl"
        } else if target_path.starts_with("local_policy:") {
            "local_policy"
        } else if target_path.contains("\\") || target_path.starts_with("/") {
            // Only treat as file if it looks like a path (has \ or starts with /)
            "file"
        } else {
            // Policy names without path separators should not default to "file"
            // Log warning and default to "unknown" to avoid silent failures
            println!("[WARN][snapshot] Cannot determine type for target: {}. Defaulting to 'file'.", target_path);
            "file"
        };
        
        // Build metadata based on target type to help restore functions
        let metadata = if target_type == "registry" {
            // Try to detect if it's a DWORD (all digits) vs String
            if current_value.parse::<u32>().is_ok() && !current_value.contains('.') {
                Some("type:DWORD".to_string())
            } else {
                Some("type:REG_SZ".to_string())
            }
        } else if target_type == "service" {
            // For services, current_value contains state like "RUNNING", "STOPPED"
            if current_value == "NOT_FOUND" {
                Some("NOT_FOUND".to_string())
            } else {
                // Metadata stores the target state (what we want to restore to)
                Some(current_value.to_string())
            }
        } else if target_type == "local_policy" {
            // Local policy - should already have metadata from capture_before_change
            // This path is for legacy compatibility
            Some(serde_json::json!({
                "kind": "local_password_policy",
                "value_type": "DWORD"
            }).to_string())
        } else if current_value == "NOT_FOUND" {
            Some("NOT_FOUND".to_string())
        } else {
            None
        };
        
        // Store value as BLOB
        let value_bytes = current_value.as_bytes();
        
        println!(
            "[DEBUG][snapshot] Storing: type={}, path={}, value={}, metadata={:?}",
            target_type, target_path, current_value, metadata
        );
        
        tx.execute(
            "INSERT INTO rollback_log (session_id, policy_id, target_type, target_path, previous_value, metadata, created_at)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7)",
            params![session_id, policy_id, target_type, target_path, value_bytes, metadata, timestamp],
        ).with_context(|| format!(
            "Failed to log pre-remediation state for policy {} at {}",
            policy_id, target_path
        ))?;
        
        // Commit transaction to ensure durability
        tx.commit().with_context(|| {
            format!("Failed to commit transaction for session {}", session_id)
        })?;
        
        log::debug!(
            "📝 Logged pre-remediation: session={}, policy={}, target={}, value={}, metadata={:?}",
            session_id, policy_id, target_path, current_value, metadata
        );
        
        Ok(())
    }
    
    /// Logs pre-remediation state with explicit type and metadata (for local_policy, etc.)
    ///
    /// This is a variant of log_pre_remediation_state that allows specifying the exact
    /// target_type and metadata, bypassing auto-detection. Used by capture_before_change
    /// for local_policy_set policies.
    ///
    /// # Arguments
    /// * `session_id` - Session identifier
    /// * `policy_id` - Policy ID
    /// * `target_path` - Target identifier (e.g., policy name)
    /// * `current_value` - Current value as string
    /// * `target_type` - Explicit type: "local_policy", "registry", "service", etc.
    /// * `metadata` - Optional JSON metadata string
    pub fn log_pre_remediation_state_with_type(
        &self,
        session_id: &str,
        policy_id: &str,
        target_path: &str,
        current_value: &str,
        target_type: &str,
        metadata: Option<&str>,
    ) -> AnyhowResult<()> {
        println!("[DEBUG][snapshot] log_pre_remediation_state_with_type: session={}, type={}", session_id, target_type);
        
        let tx = self.conn.unchecked_transaction()
            .context("Failed to begin transaction")?;
        
        let timestamp = Utc::now().to_rfc3339();
        
        // Check if session exists
        let session_exists: bool = tx.query_row(
            "SELECT EXISTS(SELECT 1 FROM rollback_sessions WHERE session_id = ?1)",
            params![session_id],
            |row| row.get(0),
        ).unwrap_or(false);
        
        if !session_exists {
            tx.execute(
                "INSERT INTO rollback_sessions (session_id, created_at) VALUES (?1, ?2)",
                params![session_id, timestamp],
            ).context("Failed to create session")?;
            println!("[DEBUG][snapshot] Created new session: {}", session_id);
        }
        
        let value_bytes = current_value.as_bytes();
        
        println!(
            "[DEBUG][snapshot] Storing with explicit type: type={}, path={}, value={}, metadata={:?}",
            target_type, target_path, current_value, metadata
        );
        
        tx.execute(
            "INSERT INTO rollback_log (session_id, policy_id, target_type, target_path, previous_value, metadata, created_at)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7)",
            params![session_id, policy_id, target_type, target_path, value_bytes, metadata, timestamp],
        ).with_context(|| format!(
            "Failed to log pre-remediation state for policy {} at {}",
            policy_id, target_path
        ))?;
        
        tx.commit().with_context(|| {
            format!("Failed to commit transaction for session {}", session_id)
        })?;
        
        println!("[DEBUG][snapshot] ✅ Transaction committed successfully for session: {}", session_id);
        println!("[DEBUG][snapshot] ✅ Stored rollback_log entry: policy_id={}, target_path={}", policy_id, target_path);
        
        log::debug!(
            "📝 Logged pre-remediation (explicit type): session={}, policy={}, type={}, target={}, value={}",
            session_id, policy_id, target_type, target_path, current_value
        );
        
        Ok(())
    }
    
    /// Legacy compatibility: Rolls back the last remediation session
    ///
    /// Finds the most recent session_id (by created_at), loads all changes in that session
    /// in reverse order (DESC), and restores each target to its previous state.
    ///
    /// For each logged entry:
    /// - If `previous_value == "NOT_FOUND"`: deletes the target
    /// - Otherwise: restores the target to `previous_value`
    ///
    /// Returns the number of successfully applied rollback operations.
    ///
    /// # Returns
    /// `Ok(applied_count)` on success, or error if rollback fails
    ///
    /// # Example
    /// ```no_run
    /// # use nogap_core::snapshot::SnapshotDB;
    /// # use std::path::Path;
    /// let db = SnapshotDB::open(Path::new("C:\\ProgramData\\NoGap\\snapshots.db")).unwrap();
    /// let applied = db.rollback_last_session().unwrap();
    /// println!("✅ Rollback completed: {} operations applied", applied);
    /// ```
    pub fn rollback_last_session(&self) -> AnyhowResult<usize> {
        // Print environment information
        println!("[DEBUG] === Rollback Environment ===");
        if let Ok(exe) = std::env::current_exe() {
            let canonical_exe = fs::canonicalize(&exe).unwrap_or(exe.clone());
            println!("[DEBUG] current_exe: {}", canonical_exe.display());
        }
        if let Ok(dir) = std::env::current_dir() {
            println!("[DEBUG] current_dir: {}", dir.display());
        }
        
        // Check elevation
        #[cfg(windows)]
        {
            use crate::privilege;
            if let Err(e) = privilege::ensure_admin() {
                let username = std::env::var("USERNAME").unwrap_or_else(|_| "unknown".to_string());
                println!("[FATAL] Rollback requires elevation! Current user: {}", username);
                println!("[FATAL] Error: {}", e);
                log::error!("⚠️ Rollback requires administrator privileges. Current user: {}", username);
                return Err(anyhow::anyhow!("Rollback requires administrator privileges: {}", e));
            }
            println!("[DEBUG] Elevation check: PASSED");
        }
        
        #[cfg(not(windows))]
        {
            use crate::privilege;
            if let Err(e) = privilege::ensure_root() {
                let username = std::env::var("USER").unwrap_or_else(|_| "unknown".to_string());
                println!("[FATAL] Rollback requires root! Current user: {}", username);
                println!("[FATAL] Error: {}", e);
                log::error!("⚠️ Rollback requires root privileges. Current user: {}", username);
                return Err(anyhow::anyhow!("Rollback requires root privileges: {}", e));
            }
            println!("[DEBUG] Elevation check: PASSED");
        }
        
        // Use the new list_last_session_items API
        let (session_id, items) = self.list_last_session_items()
            .context("Failed to list last session items")?;
        
        if session_id.is_empty() {
            println!("[DEBUG][rollback] No snapshot rows exist. Cannot rollback.");
            return Ok(0);
        }
        
        let row_count = items.len();
        println!("[DEBUG][rollback] Loaded {} rows for session {}", row_count, session_id);
        
        if row_count == 0 {
            println!("[DEBUG][rollback] 0 rows -> rollback impossible");
            return Ok(0);
        }
        
        log::info!("📋 Found {} entries to rollback", items.len());
        
        let mut success_count = 0;
        let mut fail_count = 0;
        let total_count = items.len();
        
        // Apply each rollback operation to OS state with safe per-row restore
        for item in items {
            println!(
                "[DEBUG][rollback] Restoring id={} policy={:?} target={}",
                item.id, item.policy_id, item.target_path
            );
            
            // Convert BLOB back to string
            let previous_value = if let Some(bytes) = item.previous_value {
                String::from_utf8_lossy(&bytes).to_string()
            } else {
                "NOT_FOUND".to_string()
            };
            
            let result = Self::restore_entry(&item.target_path, &previous_value);
            
            match result {
                Ok(()) => {
                    println!("[DEBUG][rollback] success id={}", item.id);
                    log::info!("  ✅ Rollback successful for {}", item.target_path);
                    success_count += 1;
                }
                Err(e) => {
                    println!("[ERROR][rollback] failed id={}: {}", item.id, e);
                    log::error!("  ❌ Rollback failed for {}: {}", item.target_path, e);
                    fail_count += 1;
                    // Continue restoring next rows
                }
            }
        }
        
        println!(
            "[DEBUG] Rollback complete: {}/{} applied, {} failed",
            success_count, total_count, fail_count
        );
        
        println!("[DEBUG][rollback] Completed. Restored={}", success_count);
        
        log::info!(
            "🏁 Rollback session {} completed: {} succeeded, {} failed",
            session_id, success_count, fail_count
        );
        
        if fail_count > 0 {
            anyhow::bail!(
                "Rollback partially failed: {} out of {} operations failed",
                fail_count,
                total_count
            );
        }
        
        Ok(success_count)
    }
    
    /// Safely restores a single entry (idempotent operation)
    ///
    /// Determines restore type based on target_path format:
    /// - Registry: HKLM\... or HKCU\...
    /// - Service: service:...
    /// - Sysctl: sysctl:...
    /// - File: everything else
    ///
    /// # Arguments
    /// * `target_path` - Target path (registry key, file, service, etc.)
    /// * `previous_value` - Value to restore, or "NOT_FOUND" to delete
    ///
    /// # Returns
    /// `Ok(())` if restore succeeded, `Err` with details if it failed
    ///
    /// # Safety
    /// This function is idempotent - safe to call multiple times
    /// Will not panic - all errors are returned as Result
    fn restore_entry(target_path: &str, previous_value: &str) -> AnyhowResult<()> {
        // Determine operation type from target_path
        let is_registry = target_path.starts_with("HKLM\\") || 
                         target_path.starts_with("HKCU\\") ||
                         target_path.starts_with("HKEY_");
        let is_service = target_path.starts_with("service:");
        
        if previous_value == "NOT_FOUND" {
            // Target didn't exist before - delete it safely
            log::debug!("  Deleting target (was not found before): {}", target_path);
            Self::delete_target(target_path)
        } else if is_registry {
            // Registry operation - write value safely
            log::debug!("  Restoring registry value: {} = {}", target_path, previous_value);
            Self::write_target(target_path, previous_value)
        } else if is_service {
            // Service operation - restore service state
            log::debug!("  Restoring service state: {} = {}", target_path, previous_value);
            Self::write_target(target_path, previous_value)
        } else {
            // File or sysctl operation
            log::debug!("  Restoring target: {} = {}", target_path, previous_value);
            Self::write_target(target_path, previous_value)
        }
    }
    
    /// Writes a value to a target (registry, file, or sysctl)
    ///
    /// Delegates to platform-specific helper functions based on target_path format.
    /// Uses proper creation flags to ensure parent keys/directories are created.
    fn write_target(target_path: &str, value: &str) -> AnyhowResult<()> {
        #[cfg(windows)]
        {
            crate::platforms::windows::write_target(target_path, value)
                .map_err(|e| anyhow::anyhow!("{}", e))
        }
        #[cfg(not(windows))]
        {
            crate::platforms::linux::write_target(target_path, value)
                .map_err(|e| anyhow::anyhow!("{}", e))
        }
    }
    
    /// Deletes a target (registry key, file, or sysctl)
    ///
    /// Delegates to platform-specific helper functions
    fn delete_target(target_path: &str) -> AnyhowResult<()> {
        #[cfg(windows)]
        {
            crate::platforms::windows::delete_target(target_path)
                .map_err(|e| anyhow::anyhow!("{}", e))
        }
        #[cfg(not(windows))]
        {
            crate::platforms::linux::delete_target(target_path)
                .map_err(|e| anyhow::anyhow!("{}", e))
        }
    }
    
    /// Reads the current value of a target (for pre-remediation logging)
    ///
    /// Returns Some(value) if target exists, None if not found
    #[allow(dead_code)]
    pub fn read_current_value(target_path: &str) -> AnyhowResult<Option<String>> {
        #[cfg(windows)]
        {
            crate::platforms::windows::read_current_value(target_path)
                .map_err(|e| anyhow::anyhow!("{}", e))
        }
        #[cfg(not(windows))]
        {
            crate::platforms::linux::read_current_value(target_path)
                .map_err(|e| anyhow::anyhow!("{}", e))
        }
    }
    
    /// Reads a local security policy value by name
    ///
    /// Currently supports reading from the underlying registry keys for:
    /// - PasswordComplexity: HKLM\SYSTEM\CurrentControlSet\Control\Lsa\PasswordComplexity
    /// - MinimumPasswordLength: HKLM\SYSTEM\CurrentControlSet\Control\Lsa\MinimumPasswordLength
    ///
    /// Returns the current value as a string, or error if not found/not supported.
    #[cfg(windows)]
    fn read_local_policy_value(policy_name: &str) -> AnyhowResult<String> {
        use winreg::enums::*;
        use winreg::RegKey;
        
        let hklm = RegKey::predef(HKEY_LOCAL_MACHINE);
        let lsa_path = "SYSTEM\\CurrentControlSet\\Control\\Lsa";
        
        let value_name = match policy_name {
            "PasswordComplexity" => "PasswordComplexity",
            "MinimumPasswordLength" => "MinimumPasswordLength",
            _ => {
                // For other policies, might need to use secedit export
                return Err(anyhow::anyhow!(
                    "Local policy '{}' not yet supported for snapshot capture",
                    policy_name
                ));
            }
        };
        
        println!("[DEBUG][snapshot] Reading local_policy from registry: HKLM\\{}\\{}", lsa_path, value_name);
        
        match hklm.open_subkey_with_flags(lsa_path, KEY_READ) {
            Ok(key) => {
                match key.get_value::<u32, _>(value_name) {
                    Ok(val) => {
                        println!("[DEBUG][snapshot] Found local_policy value: {} = {}", value_name, val);
                        Ok(val.to_string())
                    }
                    Err(e) => {
                        println!("[DEBUG][snapshot] Value '{}' not found in registry: {}", value_name, e);
                        // Value doesn't exist - return 0 as default
                        Ok("0".to_string())
                    }
                }
            }
            Err(e) => {
                println!("[WARN][snapshot] Failed to open LSA registry key: {}", e);
                // Key doesn't exist - return 0 as default
                Ok("0".to_string())
            }
        }
    }
    
    #[cfg(not(windows))]
    fn read_local_policy_value(_policy_name: &str) -> AnyhowResult<String> {
        Err(anyhow::anyhow!("Local policy reading not supported on this platform"))
    }
}

/// Debug helper: Dumps information about the last session in the rollback database
///
/// Queries the database to find the most recent session and prints:
/// - Session ID
/// - Number of rows (operations) in that session
///
/// Useful for verifying that snapshot rows are actually being written to the DB.
///
/// # Returns
/// `Ok(())` if successful, or error if DB cannot be opened or query fails
///
/// # Example
/// ```no_run
/// # use nogap_core::snapshot::dump_last_session;
/// dump_last_session().unwrap();
/// // Output: [DEBUG][dump] Last session: abc-123..., rows=5
/// ```
pub fn dump_last_session() -> AnyhowResult<()> {
    let db_path = get_db_path()?;
    println!("[DEBUG][dump] Opening DB at: {}", db_path.display());
    
    let conn = Connection::open(&db_path)
        .with_context(|| format!("Failed to open database at {:?}", db_path))?;
    
    // Query for the last session ID and its row count
    let mut stmt = conn.prepare(
        "SELECT session_id, COUNT(*) as row_count 
         FROM rollback_log 
         GROUP BY session_id 
         ORDER BY MAX(timestamp) DESC 
         LIMIT 1"
    ).context("Failed to prepare query")?;
    
    let result = stmt.query_row([], |row| {
        let session_id: String = row.get(0)?;
        let row_count: i64 = row.get(1)?;
        Ok((session_id, row_count))
    });
    
    match result {
        Ok((session_id, row_count)) => {
            println!("[DEBUG][dump] Last session: {}, rows={}", session_id, row_count);
            Ok(())
        }
        Err(rusqlite::Error::QueryReturnedNoRows) => {
            println!("[DEBUG][dump] No sessions found in database (empty)");
            Ok(())
        }
        Err(e) => {
            Err(anyhow::anyhow!("Failed to query last session: {}", e))
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_init_db() {
        let conn = init_db();
        assert!(conn.is_ok());
    }

    #[test]
    fn test_save_and_retrieve_snapshot() {
        let conn = init_db().unwrap();

        let result = save_snapshot(&conn, Some("TEST.1"), "Test operation", "state_before", "state_after");
        assert!(result.is_ok());

        let snapshots = list_snapshots(&conn).unwrap();
        assert!(!snapshots.is_empty());

        let (id, _, _) = snapshots[0];
        let snapshot = get_snapshot(&conn, id);
        assert!(snapshot.is_ok());

        let (_, desc, before, after) = snapshot.unwrap();
        assert_eq!(desc, "Test operation");
        assert_eq!(before, "state_before");
        assert_eq!(after, "state_after");
    }

    #[test]
    fn test_rollback_snapshot() {
        let conn = init_db().unwrap();
        save_snapshot(&conn, Some("TEST.1"), "Test", "before", "after").unwrap();

        let snapshots = list_snapshots(&conn).unwrap();
        let (id, _, _) = snapshots[0];

        let result = rollback_snapshot(&conn, id);
        assert!(result.is_ok());
    }

    #[test]
    fn test_compare_snapshots() {
        let conn = init_db().unwrap();

        // Create two snapshots with JSON states
        let state1 = r#"{"key1": "value1", "key2": "value2"}"#;
        let state2 = r#"{"key1": "modified", "key3": "new"}"#;

        save_snapshot(&conn, Some("TEST.1"), "Snapshot 1", "{}", state1).unwrap();
        save_snapshot(&conn, Some("TEST.2"), "Snapshot 2", "{}", state2).unwrap();

        let snapshots = list_snapshots(&conn).unwrap();
        let id1 = snapshots[1].0; // older
        let id2 = snapshots[0].0; // newer

        let diff = compare_snapshots(&conn, id1, id2).unwrap();

        assert_eq!(diff.added.len(), 1);
        assert!(diff.added.contains(&"key3".to_string()));

        assert_eq!(diff.removed.len(), 1);
        assert!(diff.removed.contains(&"key2".to_string()));

        assert_eq!(diff.changed.len(), 1);
        assert_eq!(diff.changed[0].0, "key1");
    }

    #[test]
    fn test_diff_snapshot_states() {
        let conn = init_db().unwrap();

        let before = r#"{"config": "old", "setting": "value"}"#;
        let after = r#"{"config": "new", "feature": "enabled"}"#;

        save_snapshot(&conn, Some("TEST.1"), "Config change", before, after).unwrap();

        let snapshots = list_snapshots(&conn).unwrap();
        let id = snapshots[0].0;

        let diff = diff_snapshot_states(&conn, id).unwrap();

        assert_eq!(diff.added.len(), 1);
        assert!(diff.added.contains(&"feature".to_string()));

        assert_eq!(diff.removed.len(), 1);
        assert!(diff.removed.contains(&"setting".to_string()));

        assert_eq!(diff.changed.len(), 1);
        assert_eq!(diff.changed[0].0, "config");
    }

    #[test]
    fn test_snapshot_diff_is_empty() {
        let diff = SnapshotDiff::new();
        assert!(diff.is_empty());

        let mut diff2 = SnapshotDiff::new();
        diff2.added.push("key".to_string());
        assert!(!diff2.is_empty());
    }

    #[test]
    fn test_snapshot_diff_display() {
        let mut diff = SnapshotDiff::new();
        diff.added.push("new_key".to_string());
        diff.removed.push("old_key".to_string());
        diff.changed
            .push(("modified".to_string(), "old".to_string(), "new".to_string()));

        // Should print without panicking
        diff.display();
    }
    
    #[test]
    fn test_rollback_db_creation() {
        use tempfile::NamedTempFile;
        let temp_file = NamedTempFile::new().unwrap();
        let db_path = temp_file.path();
        
        let db = SnapshotDB::open(db_path);
        if let Err(e) = &db {
            eprintln!("Failed to open DB: {:?}", e);
        }
        assert!(db.is_ok(), "Failed to create database");
        
        // Verify tables exist by trying to query them
        let db = db.unwrap();
        let result: Result<Option<String>, _> = db.conn.query_row(
            "SELECT session_id FROM rollback_sessions LIMIT 1",
            [],
            |row| row.get(0),
        );
        
        // Should succeed (even if no rows)
        match result {
            Ok(_) => {},
            Err(e) if e.to_string().contains("no rows") || e.to_string().contains("QueryReturnedNoRows") => {},
            Err(e) => panic!("Unexpected error: {:?}", e),
        }
    }
    
    #[test]
    fn test_session_id_generation() {
        let id1 = SnapshotDB::new_session_id();
        let id2 = SnapshotDB::new_session_id();
        
        // Should be valid UUIDs
        assert_eq!(id1.len(), 36);
        assert_eq!(id2.len(), 36);
        
        // Should be unique
        assert_ne!(id1, id2);
    }
    
    #[test]
    fn test_log_pre_remediation_state() {
        use tempfile::NamedTempFile;
        let temp_file = NamedTempFile::new().unwrap();
        let db = SnapshotDB::open(temp_file.path()).unwrap();
        
        let session_id = SnapshotDB::new_session_id();
        
        let result = db.log_pre_remediation_state(
            &session_id,
            "A.1.a.i",
            "HKLM\\SYSTEM\\Test",
            "test_value",
        );
        
        assert!(result.is_ok());
        
        // Verify it was logged
        let count: i64 = db.conn.query_row(
            "SELECT COUNT(*) FROM rollback_log WHERE session_id = ?1",
            params![session_id],
            |row| row.get(0),
        ).unwrap();
        
        assert_eq!(count, 1);
    }
    
    // ========================================
    // Tests for resolve_snapshot_db_path()
    // ========================================
    
    #[test]
    fn test_resolve_snapshot_db_path_env_override() {
        // Test that environment variable takes priority
        let test_path = if cfg!(windows) {
            r"C:\CustomPath\test_snapshots.db"
        } else {
            "/tmp/custom/test_snapshots.db"
        };
        
        std::env::set_var("NOGAP_SNAP_DB_PATH", test_path);
        
        let result = resolve_snapshot_db_path();
        assert!(result.is_ok(), "Failed to resolve path with env var: {:?}", result);
        
        let resolved_path = result.unwrap();
        let path_str = resolved_path.to_string_lossy();
        
        // Check for the filename, handling both forward and backward slashes
        assert!(
            path_str.contains("test_snapshots.db") || 
            path_str.ends_with("test_snapshots.db"),
            "Expected path to contain 'test_snapshots.db', got: {}", path_str
        );
        
        // Cleanup
        std::env::remove_var("NOGAP_SNAP_DB_PATH");
    }
    
    #[test]
    fn test_resolve_snapshot_db_path_env_relative_becomes_absolute() {
        // Test that relative env path is converted to absolute
        let test_path = "relative/test_snapshots.db";
        
        std::env::set_var("NOGAP_SNAP_DB_PATH", test_path);
        
        let result = resolve_snapshot_db_path();
        assert!(result.is_ok(), "Failed to resolve relative path: {:?}", result);
        
        let resolved_path = result.unwrap();
        assert!(resolved_path.is_absolute(), "Path should be absolute: {:?}", resolved_path);
        assert!(resolved_path.to_string_lossy().contains("test_snapshots.db"));
        
        // Cleanup
        std::env::remove_var("NOGAP_SNAP_DB_PATH");
    }
    
    #[test]
    fn test_resolve_snapshot_db_path_fallback_no_usb() {
        // Test fallback to default local path when no USB and no env var
        std::env::remove_var("NOGAP_SNAP_DB_PATH");
        
        // This test assumes no USB with marker is present
        // In CI/test environments, USBs typically won't be present
        let result = resolve_snapshot_db_path();
        assert!(result.is_ok(), "Failed to resolve fallback path: {:?}", result);
        
        let resolved_path = result.unwrap();
        
        #[cfg(windows)]
        {
            let path_str = resolved_path.to_string_lossy();
            // Should fall back to C:\ProgramData\NoGap\snapshots.db
            assert!(
                path_str.contains(r"ProgramData\NoGap\snapshots.db") ||   
                path_str.contains(r"ProgramData/NoGap/snapshots.db"),
                "Expected default Windows path, got: {}", path_str
            );
        }
        
        #[cfg(not(windows))]
        {
            let path_str = resolved_path.to_string_lossy();
            // Should fall back to /var/lib/nogap/snapshots.db
            assert!(
                path_str.contains("/var/lib/nogap/snapshots.db"),
                "Expected default Unix path, got: {}", path_str
            );
        }
    }
    
    #[test]
    fn test_resolve_snapshot_db_path_usb_marker_simulation() {
        // Test USB marker detection using a temporary directory structure
        use tempfile::TempDir;
        
        std::env::remove_var("NOGAP_SNAP_DB_PATH");
        
        // Create a mock USB structure
        let temp_dir = TempDir::new().unwrap();
        let mock_usb_root = temp_dir.path();
        let marker_dir = mock_usb_root.join("NoGap").join("rollback");
        
        // Create the marker directory
        fs::create_dir_all(&marker_dir).unwrap();
        
        // Create a test file to verify writability
        let test_file = marker_dir.join(".nogap_write_test");
        fs::write(&test_file, b"test").unwrap();
        
        // This test verifies that the marker directory can be created
        // Actual USB detection would happen in detect_usb_snapshot_path()
        // which checks real drive letters or mount points
        
        // For this test, we just verify the marker structure is valid
        assert!(marker_dir.exists(), "Marker directory should exist");
        assert!(marker_dir.is_dir(), "Marker should be a directory");
        
        let expected_db_path = marker_dir.join("snapshots.db");
        assert_eq!(
            expected_db_path.parent().unwrap(),
            marker_dir,
            "DB path should be in marker directory"
        );
    }
    
    #[test]
    fn test_resolve_snapshot_db_path_missing_db_file_returns_path() {
        // Test that resolve returns path even if DB file doesn't exist yet
        use tempfile::TempDir;
        
        let test_path = TempDir::new().unwrap();
        let nonexistent_db = test_path.path().join("nonexistent.db");
        
        std::env::set_var("NOGAP_SNAP_DB_PATH", nonexistent_db.to_string_lossy().as_ref());
        
        let result = resolve_snapshot_db_path();
        assert!(result.is_ok(), "Should resolve path even if DB doesn't exist");
        
        let resolved_path = result.unwrap();
        assert!(resolved_path.to_string_lossy().contains("nonexistent.db"));
        assert!(!resolved_path.exists(), "DB file shouldn't exist yet");
        
        // Cleanup
        std::env::remove_var("NOGAP_SNAP_DB_PATH");
    }
    
    #[test]
    #[cfg(windows)]
    fn test_detect_usb_snapshot_path_no_drives() {
        // Test that detect_usb_snapshot_path handles no USBs gracefully
        std::env::remove_var("NOGAP_SNAP_DB_PATH");
        
        // In most test environments, there won't be a USB with marker
        let result = detect_usb_snapshot_path();
        assert!(result.is_ok(), "Should handle no USB gracefully: {:?}", result);
        
        // Result should be None (no USB found)
        let usb_path = result.unwrap();
        // In test environment, likely None unless USB is actually present
        if usb_path.is_some() {
            println!("USB detected in test: {:?}", usb_path);
        }
    }
    
    #[test]
    #[cfg(not(windows))]
    fn test_detect_usb_snapshot_path_no_mount_points() {
        // Test that detect_usb_snapshot_path handles no mount points gracefully
        std::env::remove_var("NOGAP_SNAP_DB_PATH");
        
        let result = detect_usb_snapshot_path();
        assert!(result.is_ok(), "Should handle no mount points gracefully: {:?}", result);
        
        // Result should be None (no USB found)
        let usb_path = result.unwrap();
        if usb_path.is_some() {
            println!("USB mount point detected in test: {:?}", usb_path);
        }
    }
    
    // ========================================
    // Tests for SnapshotDB::open_resolved()
    // ========================================
    
    #[test]
    fn test_open_resolved_default() {
        // Test that open_resolved() works with default path
        std::env::remove_var("NOGAP_SNAP_DB_PATH");
        std::env::remove_var("NOGAP_SNAP_DB_MIGRATE");
        
        let result = SnapshotDB::open_resolved();
        assert!(result.is_ok(), "Failed to open resolved DB: {:?}", result);
        
        let db = result.unwrap();
        
        // Verify migration_info exists
        assert!(db.migration_info.is_some(), "migration_info should be populated");
        
        let info = db.migration_info().unwrap();
        assert!(!info.was_migrated, "Should not migrate without NOGAP_SNAP_DB_MIGRATE=1");
        assert!(info.source_path.is_none(), "Source path should be None when no migration");
        assert!(info.target_path.is_absolute(), "Target path should be absolute");
        
        println!("✅ test_open_resolved_default: resolved to {}", info.target_path.display());
    }
    
    #[test]
    fn test_open_resolved_env_override() {
        // Test that NOGAP_SNAP_DB_PATH overrides default path
        use tempfile::TempDir;
        
        let temp_dir = TempDir::new().unwrap();
        let custom_path = temp_dir.path().join("custom_snapshots.db");
        
        std::env::set_var("NOGAP_SNAP_DB_PATH", custom_path.to_string_lossy().as_ref());
        std::env::remove_var("NOGAP_SNAP_DB_MIGRATE");
        
        // Verify env var is set correctly
        let env_check = std::env::var("NOGAP_SNAP_DB_PATH").unwrap();
        println!("📋 Env var set to: {}", env_check);
        
        let result = SnapshotDB::open_resolved();
        assert!(result.is_ok(), "Failed to open resolved DB with env override: {:?}", result);
        
        let db = result.unwrap();
        let info = db.migration_info().unwrap();
        
        println!("📍 Resolved to: {}", info.target_path.display());
        println!("📍 Expected to contain: custom_snapshots.db");
        println!("📍 Temp dir: {}", temp_dir.path().display());
        
        assert!(!info.was_migrated, "Should not migrate when using env override");
        
        // Check if the path contains the custom filename
        let path_str = info.target_path.to_string_lossy();
        assert!(
            path_str.contains("custom_snapshots.db"), 
            "Expected path to contain 'custom_snapshots.db', got: {}",
            path_str
        );
        assert!(info.target_path.exists(), "Database should be created at custom path");
        
        println!("✅ test_open_resolved_env_override: resolved to {}", info.target_path.display());
        
        // Cleanup
        std::env::remove_var("NOGAP_SNAP_DB_PATH");
    }
    
    #[test]
    fn test_open_resolved_usb_marker_simulation() {
        // Test that USB marker directory affects path resolution
        use tempfile::TempDir;
        
        std::env::remove_var("NOGAP_SNAP_DB_PATH");
        std::env::remove_var("NOGAP_SNAP_DB_MIGRATE");
        
        // Create a temporary "USB-like" structure
        let temp_dir = TempDir::new().unwrap();
        let marker_dir = temp_dir.path().join("NoGap").join("rollback");
        fs::create_dir_all(&marker_dir).unwrap();
        
        // This test verifies the marker structure is valid
        // Actual USB detection happens at OS level in detect_usb_snapshot_path()
        assert!(marker_dir.exists(), "Marker directory should exist");
        
        // Verify that open_resolved() works even without USB
        let result = SnapshotDB::open_resolved();
        assert!(result.is_ok(), "open_resolved should work even without USB");
        
        let db = result.unwrap();
        let info = db.migration_info().unwrap();
        
        // In test environment without real USB, should fall back to default
        println!("✅ test_open_resolved_usb_marker_simulation: resolved to {}", info.target_path.display());
    }
    
    #[test]
    fn test_migration_with_env_var() {
        // Test database migration from local to target path
        use tempfile::TempDir;
        
        let temp_dir = TempDir::new().unwrap();
        
        // Create source database
        let source_db_path = temp_dir.path().join("source_snapshots.db");
        let source_db = SnapshotDB::open(&source_db_path).unwrap();
        let session_id = source_db.begin_session().unwrap();
        source_db.log_pre_remediation_state(
            &session_id,
            "TEST.1",
            "HKLM\\Test\\Key",
            "test_value"
        ).unwrap();
        drop(source_db); // Close connection
        
        assert!(source_db_path.exists(), "Source DB should exist");
        
        // Set up migration to target path
        let target_db_path = temp_dir.path().join("usb").join("snapshots.db");
        
        std::env::set_var("NOGAP_SNAP_DB_PATH", target_db_path.to_string_lossy().as_ref());
        std::env::set_var("NOGAP_SNAP_DB_MIGRATE", "1");
        
        // Simulate migration by calling migrate_db_if_requested directly
        let migration_result = SnapshotDB::migrate_db_if_requested(&source_db_path, &target_db_path);
        
        if let Err(e) = &migration_result {
            println!("Migration result: {:?}", e);
        }
        
        assert!(migration_result.is_ok(), "Migration should succeed");
        assert_eq!(migration_result.unwrap(), true, "Should return true when migration completes");
        assert!(target_db_path.exists(), "Target DB should exist after migration");
        assert!(source_db_path.exists(), "Source DB should still exist (not deleted)");
        
        // Verify target database has the same data
        let target_db = SnapshotDB::open(&target_db_path).unwrap();
        let (_, items) = target_db.list_last_session_items().unwrap();
        assert_eq!(items.len(), 1, "Target DB should have migrated data");
        
        println!("✅ test_migration_with_env_var: migration successful");
        
        // Cleanup
        std::env::remove_var("NOGAP_SNAP_DB_PATH");
        std::env::remove_var("NOGAP_SNAP_DB_MIGRATE");
    }
    
    #[test]
    fn test_wal_and_foreign_keys_enabled() {
        // Test that WAL mode and foreign keys are properly enabled
        use tempfile::NamedTempFile;
        
        let temp_file = NamedTempFile::new().unwrap();
        let db = SnapshotDB::open(temp_file.path()).unwrap();
        
        // Check WAL mode
        let journal_mode: String = db.conn.pragma_query_value(None, "journal_mode", |row| row.get(0))
            .expect("Failed to query journal_mode");
        assert_eq!(journal_mode.to_lowercase(), "wal", "WAL mode should be enabled");
        
        // Check foreign keys
        let foreign_keys: bool = db.conn.pragma_query_value(None, "foreign_keys", |row| row.get(0))
            .expect("Failed to query foreign_keys");
        assert!(foreign_keys, "Foreign keys should be enabled");
        
        println!("✅ test_wal_and_foreign_keys_enabled: WAL={}, foreign_keys={}", 
            journal_mode, foreign_keys);
    }
    
    #[test]
    fn test_migration_skip_if_target_exists() {
        // Test that migration is skipped if target already exists
        use tempfile::TempDir;
        
        let temp_dir = TempDir::new().unwrap();
        
        // Create both source and target databases
        let source_db_path = temp_dir.path().join("source.db");
        let target_db_path = temp_dir.path().join("target.db");
        
        SnapshotDB::open(&source_db_path).unwrap();
        SnapshotDB::open(&target_db_path).unwrap();
        
        // Try to migrate - should skip because target exists
        let result = SnapshotDB::migrate_db_if_requested(&source_db_path, &target_db_path);
        assert!(result.is_ok(), "Migration should not fail when target exists");
        assert_eq!(result.unwrap(), false, "Should return false when migration skipped");
        
        println!("✅ test_migration_skip_if_target_exists: correctly skipped");
    }
    
    #[test]
    fn test_migration_info_getter() {
        // Test the migration_info() getter method
        use tempfile::NamedTempFile;
        
        let temp_file = NamedTempFile::new().unwrap();
        
        // Database opened via open() should have None migration_info
        let db_direct = SnapshotDB::open(temp_file.path()).unwrap();
        assert!(db_direct.migration_info().is_none(), 
            "Direct open should not have migration_info");
        
        // Database opened via open_resolved() should have migration_info
        std::env::remove_var("NOGAP_SNAP_DB_PATH");
        std::env::remove_var("NOGAP_SNAP_DB_MIGRATE");
        
        let db_resolved = SnapshotDB::open_resolved().unwrap();
        assert!(db_resolved.migration_info().is_some(), 
            "open_resolved should populate migration_info");
        
        let info = db_resolved.migration_info().unwrap();
        assert!(!info.was_migrated, "Default should not trigger migration");
        assert!(info.source_path.is_none(), "No migration means no source path");
        assert!(info.target_path.is_absolute(), "Target path should be absolute");
        assert!(!info.timestamp.is_empty(), "Timestamp should be populated");
        
        println!("✅ test_migration_info_getter: info={:?}", info);
    }
}
