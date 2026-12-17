# Lock Manager - Usage Guide

## Basic Usage

### Enabling the Module

Enable the lock manager in your configuration:

```nix
{
  enable = true;
  snapshotDir = "/var/lib/nixos-control-center/snapshots";
  scanners = {
    desktop = true;
    steam = true;
    browser = true;
    ide = true;
    credentials = true;
    packages = true;
  };
}
```

## Common Use Cases

### Use Case 1: Basic System Discovery

**Scenario**: Document system state
**Configuration**:
```nix
{
  enable = true;
  scanners = {
    desktop = true;
    packages = true;
  };
}
```
**Result**: System state documented

### Use Case 2: Full System Discovery with Encryption

**Scenario**: Complete system discovery with encrypted storage
**Configuration**:
```nix
{
  enable = true;
  scanners = {
    desktop = true;
    steam = true;
    browser = true;
    ide = true;
    credentials = true;
    packages = true;
  };
  encryption = {
    enable = true;
    method = "sops";
    sops = {
      ageKeyFile = "/path/to/age-key.txt";
    };
  };
}
```
**Result**: Encrypted system snapshots created

## Configuration Options

### `enable`

**Type**: `bool`
**Default**: `false`
**Description**: Enable lock manager
**Example**:
```nix
enable = true;
```

### `scanners`

**Type**: `submodule`
**Description**: Scanner configuration
**Example**:
```nix
scanners = {
  desktop = true;
  steam = true;
  browser = true;
  ide = true;
  credentials = true;
  packages = true;
};
```

### `encryption`

**Type**: `submodule`
**Description**: Encryption configuration
**Example**:
```nix
encryption = {
  enable = true;
  method = "sops";  # or "fido2" or "both"
  sops = {
    ageKeyFile = "/path/to/age-key.txt";
  };
};
```

## Advanced Topics

### Scanner Configuration

Each scanner can be individually enabled/disabled:
- **desktop**: Desktop settings (themes, wallpapers, etc.)
- **steam**: Steam game detection
- **browser**: Browser extensions, bookmarks, settings
- **ide**: IDE extensions, plugins, settings
- **credentials**: SSH/GPG key metadata (no private keys)
- **packages**: Installed packages (NixOS, Flatpak, etc.)

### Encryption Methods

#### SOPS Encryption

```nix
encryption = {
  enable = true;
  method = "sops";
  sops = {
    ageKeyFile = "/path/to/age-key.txt";
  };
};
```

#### FIDO2/YubiKey Encryption

```nix
encryption = {
  enable = true;
  method = "fido2";
  fido2 = {
    device = "/dev/hidraw0";  # Optional, auto-detected
  };
};
```

### GitHub Upload

```nix
github = {
  enable = true;
  repository = "your-username/your-repo";
  branch = "main";
  tokenFile = "/path/to/github-token.sops.yaml";
};
```

## Integration with Other Modules

### Integration with System Manager

The lock manager works with system management:
```nix
{
  enable = true;
}
```

## Commands

Available through ncc command-center:

- `ncc discover` - Create system snapshot
- `ncc fetch` - Fetch snapshots from GitHub
- `ncc restore` - Restore from snapshot

## Troubleshooting

### Common Issues

**Issue**: sops not found
**Symptoms**: Encryption fails
**Solution**: 
1. Install sops-nix module
2. Configure sops properly
3. Verify age key file exists
**Prevention**: Ensure sops is properly configured

**Issue**: FIDO2 not working
**Symptoms**: FIDO2 encryption fails
**Solution**: 
1. Install `age-plugin-yubikey`
2. Ensure YubiKey is plugged in
3. Check permissions: `sudo chmod 666 /dev/hidraw*`
4. Verify YubiKey: `age-plugin-yubikey -l`
**Prevention**: Ensure YubiKey is properly configured

**Issue**: GitHub upload fails
**Symptoms**: Cannot upload to GitHub
**Solution**: 
1. Check if token is valid
2. Ensure repository exists
3. Check token permissions (repo scope required)
4. Verify token file is properly decrypted
**Prevention**: Ensure GitHub token is correctly configured

## Performance Tips

- Enable only needed scanners
- Use appropriate encryption method
- Optimize snapshot storage
- Use differential snapshots for large systems

## Security Best Practices

- Use encryption for all snapshots
- Store encryption keys separately
- Use FIDO2/YubiKey for additional security
- Regularly verify snapshot integrity
- Keep encryption key backups separate

## Declared, Not Wired (Known Gaps)

Audit finding 2026-12-17 (`dead-option`): the options below are declared in
`options.nix` and mirrored in `template-config.nix`, but **no code reads
them** — not by name, not via generic `attrNames`/`getAttr`/serialization, and
not from any other module (no external consumer of
`systemConfig.modules.system.lock` exists). Setting them in a host config
today has **no effect**. Wiring them changes security-relevant behaviour
(encryption, credential scanning, backups), so connecting them is an explicit
owner decision — they are documented here rather than silently stubbed.

| Option | Actual behaviour today |
|---|---|
| `scanners.credentials.requireFIDO2` | FIDO2 use is decided **only** by `encryption.method`: the `ncc-discover` script passes `--method` (`config.nix`, `commands.nix`), which sets the bash-local `USE_FIDO2` in `handlers/encryption.nix` (L55–66, L116). The option itself is never read — even `includePrivateKeys = true` does not force FIDO2. |
| `audit.logFile` | No audit-logging implementation exists anywhere in the module. (Same for `audit.enable` and `audit.logLevel` — declared, never read.) |
| `retention.maxSnapshots` | Snapshots are created by the `ncc-discover` timer/service but **never deleted, pruned, or counted** anywhere. |
| `retention.maxAge` | Same as above — no age-based cleanup code exists. |
| `retention.compressOld` | Same as above — no compression code exists. |
| `compliance.requireEncryption` | No compliance checks exist. Encryption is controlled solely by `encryption.enable`; nothing "fails if encryption is disabled". |
| `compliance.requireGitHubBackup` | No compliance checks exist. Upload is controlled solely by `github.enable` + non-empty `github.repository`. |
| `compliance.dataClassification` | No compliance checks exist; the classification level is never evaluated. |
| `encryption.fido2.pin` (bonus, same class) | Declared, never read — `handlers/encryption.nix` drives `age-plugin-yubikey` interactively; no PIN argument is passed. |

Do not rely on these options in host configurations until they are wired or
removed. Removal is a breaking change for hosts that set them (AGENTS.md
Law 7) and requires an owner decision.

## See Also

- [Architecture](./architecture.md) - System architecture
- [Security](./security.md) - Security considerations
- [README.md](../README.md) - Module overview
