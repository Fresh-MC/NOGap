use std::fs;
use std::path::{Path, PathBuf};
use std::io::{Result, Error, ErrorKind};

fn main() -> Result<()> {
    println!("╔════════════════════════════════════════════════════════╗");
    println!("║     NoGap System Installer - Full Environment         ║");
    println!("║     Dashboard + CLI + Configs + Local Repository      ║");
    println!("╚════════════════════════════════════════════════════════╝\n");

    // Detect OS and set installation paths
    let install_base = if cfg!(target_os = "windows") {
        r"C:\Program Files\NoGap"
    } else {
        "/opt/nogap"
    };

    println!("Detected OS: {}", std::env::consts::OS);
    println!("Installation directory: {}\n", install_base);

    // Create directory structure
    println!("▶ Creating directory structure...");
    create_directories(install_base)?;

    // Copy binaries
    println!("\n▶ Copying binaries...");
    copy_binaries(install_base)?;

    // Copy configuration files
    println!("\n▶ Copying configuration files...");
    copy_configs(install_base)?;

    // Copy local repository template
    println!("\n▶ Setting up local repository...");
    copy_local_repo_template(install_base)?;

    // Set permissions on Unix-like systems only
    #[cfg(unix)]
    {
        println!("\n▶ Setting Unix permissions...");
        set_unix_permissions(install_base)?;
    }

    // Create symlinks on Unix-like systems only
    #[cfg(unix)]
    {
        println!("\n▶ Creating symlinks...");
        create_unix_symlinks(install_base)?;
    }

    println!("\n╔════════════════════════════════════════════════════════╗");
    println!("║              [OK] Installation complete!              ║");
    println!("╚════════════════════════════════════════════════════════╝\n");

    print_post_install_instructions(install_base);

    Ok(())
}

fn create_directories(base: &str) -> Result<()> {
    let separator = if cfg!(target_os = "windows") { "\\" } else { "/" };
    
    let directories = vec![
        format!("{}{separator}dashboard", base),
        format!("{}{separator}cli", base),
        format!("{}{separator}local_repo{separator}objects", base),
        format!("{}{separator}local_repo{separator}refs", base),
        format!("{}{separator}configs", base),
    ];

    for dir in directories {
        fs::create_dir_all(&dir)?;
        println!("  [OK] Created directory: {}", dir);
    }

    Ok(())
}

fn get_binary_extension() -> &'static str {
    if cfg!(target_os = "windows") {
        ".exe"
    } else {
        ""
    }
}

fn copy_binaries(base: &str) -> Result<()> {
    let separator = if cfg!(target_os = "windows") { "\\" } else { "/" };
    let ext = get_binary_extension();

    // Dashboard binary - check multiple possible locations
    // On Linux: nogap-dashboard, on Windows: nogap-dashboard.exe or nogap_dashboard.exe
    let dashboard_names = if cfg!(target_os = "windows") {
        vec!["nogap-dashboard.exe", "nogap_dashboard.exe"]
    } else {
        vec!["nogap-dashboard", "nogap_dashboard"]
    };

    let mut dashboard_locations = Vec::new();
    for name in &dashboard_names {
        dashboard_locations.push(format!("target{separator}release{separator}{}", name));
        dashboard_locations.push(format!("..{separator}nogap_dashboard{separator}target{separator}release{separator}{}", name));
        dashboard_locations.push(format!("nogap_dashboard{separator}target{separator}release{separator}{}", name));
        dashboard_locations.push(format!("..{separator}target{separator}release{separator}{}", name));
    }

    let dashboard_dest = format!("{}{separator}dashboard{separator}nogap-dashboard{}", base, ext);
    let mut dashboard_copied = false;

    for dashboard_src in &dashboard_locations {
        if Path::new(dashboard_src).exists() {
            fs::copy(dashboard_src, &dashboard_dest)?;
            println!("  [OK] Copied nogap-dashboard from {}", dashboard_src);
            dashboard_copied = true;
            break;
        }
    }

    if !dashboard_copied {
        eprintln!("  [WARN] Dashboard binary not found in any of these locations:");
        for loc in &dashboard_locations {
            eprintln!("         - {}", loc);
        }
        if cfg!(unix) {
            eprintln!("         Build it first: cd nogap_dashboard && cargo build --release");
            eprintln!("         Expected binary name: nogap-dashboard (no extension)");
        } else {
            eprintln!("         Build it first: cd nogap_dashboard && cargo build --release");
            eprintln!("         Expected binary name: nogap-dashboard.exe");
        }
    }

    // CLI binary - check multiple possible locations
    // On Linux: nogap-cli, on Windows: nogap-cli.exe or nogap_cli.exe
    let cli_names = if cfg!(target_os = "windows") {
        vec!["nogap-cli.exe", "nogap_cli.exe"]
    } else {
        vec!["nogap-cli", "nogap_cli"]
    };

    let mut cli_locations = Vec::new();
    for name in &cli_names {
        cli_locations.push(format!("target{separator}release{separator}{}", name));
        cli_locations.push(format!("..{separator}nogap_cli{separator}target{separator}release{separator}{}", name));
        cli_locations.push(format!("nogap_cli{separator}target{separator}release{separator}{}", name));
        cli_locations.push(format!("..{separator}target{separator}release{separator}{}", name));
    }

    let cli_dest = format!("{}{separator}cli{separator}nogap-cli{}", base, ext);
    let mut cli_copied = false;

    for cli_src in &cli_locations {
        if Path::new(cli_src).exists() {
            fs::copy(cli_src, &cli_dest)?;
            println!("  [OK] Copied nogap-cli from {}", cli_src);
            cli_copied = true;
            break;
        }
    }

    if !cli_copied {
        eprintln!("  [WARN] CLI binary not found in any of these locations:");
        for loc in &cli_locations {
            eprintln!("         - {}", loc);
        }
        if cfg!(unix) {
            eprintln!("         Build it first: cd nogap_cli && cargo build --release");
            eprintln!("         Expected binary name: nogap-cli (no extension)");
        } else {
            eprintln!("         Build it first: cd nogap_cli && cargo build --release");
            eprintln!("         Expected binary name: nogap-cli.exe");
        }
    }

    // Copy WebView2Loader.dll for dashboard (Windows only)
    #[cfg(target_os = "windows")]
    {
        let webview_locations = vec![
            format!("target{separator}release{separator}WebView2Loader.dll"),
            format!("target{separator}debug{separator}WebView2Loader.dll"),
            format!("..{separator}target{separator}release{separator}WebView2Loader.dll"),
            format!("..{separator}target{separator}debug{separator}WebView2Loader.dll"),
        ];

        let webview_dest = format!("{}{separator}dashboard{separator}WebView2Loader.dll", base);
        let mut webview_copied = false;

        for webview_src in &webview_locations {
            if Path::new(webview_src).exists() {
                match fs::copy(webview_src, &webview_dest) {
                    Ok(_) => {
                        println!("  [OK] Copied WebView2Loader.dll from {}", webview_src);
                        webview_copied = true;
                        break;
                    }
                    Err(_) => continue,
                }
            }
        }

        if !webview_copied {
            eprintln!("  [WARN] WebView2Loader.dll not found");
            eprintln!("         Dashboard may fail to launch without this file");
            eprintln!("         Install WebView2 Runtime from: https://developer.microsoft.com/microsoft-edge/webview2/");
        }
    }

    Ok(())
}

fn copy_configs(base: &str) -> Result<()> {
    let separator = if cfg!(target_os = "windows") { "\\" } else { "/" };
    
    let configs = vec![
        ("configs/policies.yaml", format!("{}{separator}configs{separator}policies.yaml", base)),
        ("configs/trusted_keys.json", format!("{}{separator}configs{separator}trusted_keys.json", base)),
    ];

    for (src, dest) in configs {
        if Path::new(src).exists() {
            fs::copy(src, &dest)?;
            println!("  [OK] Copied {}", src);
        } else {
            eprintln!("  [WARN] Config file not found: {}", src);
            eprintln!("         Ensure configs/ directory exists with required files");
        }
    }

    Ok(())
}

fn copy_local_repo_template(base: &str) -> Result<()> {
    let separator = if cfg!(target_os = "windows") { "\\" } else { "/" };
    let template_path = format!("assets{separator}local_repo_template");
    
    if !Path::new(&template_path).exists() {
        eprintln!("  [WARN] Local repo template not found at {}", template_path);
        eprintln!("         Continuing with empty local_repo structure");
        return Ok(());
    }

    // Copy all files from template to local_repo
    let local_repo_dest = format!("{}{separator}local_repo", base);
    
    match copy_dir_all(&template_path, &local_repo_dest) {
        Ok(_) => println!("  [OK] Copied local repository template"),
        Err(e) => {
            eprintln!("  [WARN] Failed to copy local_repo_template: {}", e);
            eprintln!("         Continuing with empty local_repo structure");
        }
    }

    Ok(())
}

fn copy_dir_all(src: impl AsRef<Path>, dst: impl AsRef<Path>) -> Result<()> {
    fs::create_dir_all(&dst)?;
    
    for entry in fs::read_dir(src)? {
        let entry = entry?;
        let ty = entry.file_type()?;
        let src_path = entry.path();
        let dst_path = dst.as_ref().join(entry.file_name());

        if ty.is_dir() {
            copy_dir_all(&src_path, &dst_path)?;
        } else {
            fs::copy(&src_path, &dst_path)?;
        }
    }
    
    Ok(())
}

/// Set Unix file permissions (700 for local_repo, 600 for config files)
/// This function is only compiled on Unix-like systems
#[cfg(unix)]
fn set_unix_permissions(base: &str) -> Result<()> {
    use std::os::unix::fs::PermissionsExt;

    // Set permissions on local_repo directory (700 = rwx------)
    let local_repo_path = format!("{}/local_repo", base);
    if Path::new(&local_repo_path).exists() {
        let mut perms = fs::metadata(&local_repo_path)?.permissions();
        perms.set_mode(0o700);
        fs::set_permissions(&local_repo_path, perms)?;
        println!("  [OK] Set permissions 700 (rwx------) on local_repo");
    }

    // Recursively set permissions on local_repo subdirectories
    set_recursive_permissions(&local_repo_path, 0o700, 0o600)?;

    // Set permissions on config files (600 = rw-------)
    let configs = vec![
        format!("{}/configs/policies.yaml", base),
        format!("{}/configs/trusted_keys.json", base),
    ];

    for config_path in configs {
        if Path::new(&config_path).exists() {
            let mut perms = fs::metadata(&config_path)?.permissions();
            perms.set_mode(0o600);
            fs::set_permissions(&config_path, perms)?;
            println!("  [OK] Set permissions 600 (rw-------) on {}", config_path);
        }
    }

    Ok(())
}

#[cfg(unix)]
fn set_recursive_permissions(path: &str, dir_mode: u32, file_mode: u32) -> Result<()> {
    use std::os::unix::fs::PermissionsExt;

    if !Path::new(path).exists() {
        return Ok(());
    }

    for entry in fs::read_dir(path)? {
        let entry = entry?;
        let entry_path = entry.path();
        let metadata = entry.metadata()?;

        if metadata.is_dir() {
            let mut perms = metadata.permissions();
            perms.set_mode(dir_mode);
            fs::set_permissions(&entry_path, perms)?;
            set_recursive_permissions(entry_path.to_str().unwrap(), dir_mode, file_mode)?;
        } else {
            let mut perms = metadata.permissions();
            perms.set_mode(file_mode);
            fs::set_permissions(&entry_path, perms)?;
        }
    }

    Ok(())
}

/// Create symlinks in /usr/local/bin for easy access
/// This function is only compiled on Unix-like systems
#[cfg(unix)]
fn create_unix_symlinks(base: &str) -> Result<()> {
    use std::os::unix::fs::symlink;

    let symlinks = vec![
        (
            format!("{}/cli/nogap-cli", base),
            "/usr/local/bin/nogap-cli".to_string(),
        ),
        (
            format!("{}/dashboard/nogap-dashboard", base),
            "/usr/local/bin/nogap-dashboard".to_string(),
        ),
    ];

    for (target, link) in symlinks {
        // Check if target exists
        if !Path::new(&target).exists() {
            eprintln!("  [WARN] Target binary not found: {}", target);
            continue;
        }

        // Remove existing symlink if present
        if Path::new(&link).exists() {
            let _ = fs::remove_file(&link);
        }

        match symlink(&target, &link) {
            Ok(_) => println!("  [OK] Created symlink: {} -> {}", link, target),
            Err(e) => eprintln!("  [WARN] Failed to create symlink {}: {}", link, e),
        }
    }

    Ok(())
}

fn print_post_install_instructions(base: &str) {
    if cfg!(unix) {
        println!("\n┌─────────────────────────────────────────────────────────┐");
        println!("│         POST-INSTALLATION (Ubuntu/CentOS/Linux)         │");
        println!("└─────────────────────────────────────────────────────────┘");
        println!("  ✓ Binaries installed to {}", base);
        println!("  ✓ Symlinks created in /usr/local/bin/");
        println!("\n  Run from anywhere:");
        println!("    $ nogap-cli");
        println!("    $ nogap-dashboard");
        println!("\n  Configuration:");
        println!("    • Policies:      {}/configs/policies.yaml", base);
        println!("    • Trusted keys:  {}/configs/trusted_keys.json", base);
        println!("    • Local repo:    {}/local_repo/", base);
        println!("\n  Permissions:");
        println!("    • local_repo: 700 (rwx------) for security");
        println!("    • configs:    600 (rw-------) for sensitive data");
        println!("\n  Binary format:");
        println!("    • Linux native ELF executables (no .exe extension)");
        println!("    • Compatible with Ubuntu 18.04+, CentOS 7+, RHEL 7+");
        println!("\n  Service integration (optional):");
        println!("    • Create systemd service: /etc/systemd/system/nogap.service");
        println!("    • Run on startup: sudo systemctl enable nogap");
    } else if cfg!(target_os = "windows") {
        println!("\n┌─────────────────────────────────────────────────────────┐");
        println!("│              POST-INSTALLATION (Windows)                │");
        println!("└─────────────────────────────────────────────────────────┘");
        println!("  ✓ Binaries installed to {}", base);
        println!("\n  TO ADD TO PATH:");
        println!("    1. Open 'System Properties' → 'Environment Variables'");
        println!("    2. Edit 'Path' variable under 'System variables'");
        println!("    3. Add these two directories:");
        println!("       • {}\\cli", base);
        println!("       • {}\\dashboard", base);
        println!("    4. Click OK and restart your terminal");
        println!("\n  OR RUN DIRECTLY:");
        println!("    > {}\\cli\\nogap-cli.exe", base);
        println!("    > {}\\dashboard\\nogap-dashboard.exe", base);
        println!("\n  Configuration:");
        println!("    • Policies:      {}\\configs\\policies.yaml", base);
        println!("    • Trusted keys:  {}\\configs\\trusted_keys.json", base);
        println!("    • Local repo:    {}\\local_repo\\", base);
        println!("\n  QUICK PATH SETUP (PowerShell Admin):");
        println!("    [System.Environment]::SetEnvironmentVariable('Path',");
        println!("      $env:Path + ';{}\\cli;{}\\dashboard',", base, base);
        println!("      [System.EnvironmentVariableTarget]::Machine)");
    }
}
