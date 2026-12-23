# Security Policy — Bee Convert

## Built-in Security Protections (v1.1.0+)
- **100% Offline Processing:** Files never leave your computer; no telemetry, no remote servers, no open ports.
- **No Command Injection:** All external tools run with `shell=False`. Office COM automation receives file paths strictly through isolated environment variables rather than interpolated script strings.
- **Office Macros Force-Disabled:** Word and PowerPoint COM automation runs with `AutomationSecurity = 3` (`msoAutomationSecurityForceDisable`) and `ReadOnly = True`.
- **Resource & Bomb Limits:** Image pixel cap (`89.4M px`), file size ceilings, PDF page caps, and strict subprocess timeouts prevent hangs and memory exhaustion.
- **Path & Symlink Validation:** Symbolic links, path traversal attempts, and watching Windows system directories are blocked.

## Verifying Your Download (SHA-256)
Every official release includes a `SHA256SUMS.txt` file. On Windows PowerShell, verify your download matches before running:
```powershell
Get-FileHash ".\Bee Convert.exe" -Algorithm SHA256
```

## Maintainer Checklist Before Publishing
1. Enable **Two-Factor Authentication (2FA)** on your GitHub account.
2. Enable **Branch Protection** on `main`.
3. Upload the release `.exe` to [VirusTotal](https://www.virustotal.com/) and link the scan report in your GitHub Release notes.
