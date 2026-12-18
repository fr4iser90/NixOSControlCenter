# System Manager - Usage Guide

## Basic Usage

### System Updates

```bash
# Update configuration from remote repository
ncc system-update

# Update from local directory
ncc system-update --local /path/to/nixos

# Update channels (flake inputs)
ncc system-update --channels
```

### System Checks

```bash
# Run system health checks
ncc system-checks

# Check system configuration
ncc system-checks --config
```

### Backups

Backups are automatically created:
- Before system updates
- Before configuration migrations
- On system activation (if configured)

## Common Use Cases

### Use Case 1: System Update from Remote

**Scenario**: Update system from Git repository
**Command**:
```bash
ncc system-update
```
**Result**: System updated from remote repository

### Use Case 2: System Update from Local

**Scenario**: Update system from local directory
**Command**:
```bash
ncc system-update --local /path/to/nixos
```
**Result**: System updated from local directory

### Use Case 3: Health Checks

**Scenario**: Check system health
**Command**:
```bash
ncc system-checks
```
**Result**: System health report

## Configuration Options

### `enableVersionChecker`

**Type**: `bool`
**Default**: `true`
**Status**: declared, **not wired** — no code reads this option, so setting
it (including `false`) changes nothing. Version checking is always available
in Core: `ncc system check-versions` and `ncc system update-modules` are
registered unconditionally (commands.nix imports
`module-manager/handlers/module-version-check.nix` directly), and
`ncc system check-release` comes from channel-manager. Wiring the option as
a real switch, or removing it, is an open owner decision.

### `enableDeprecationWarnings`

**Type**: `bool`
**Default**: `true`
**Description**: Enable deprecation warnings
**Example**:
```nix
enableDeprecationWarnings = true;
```

### `enableUpdates`

**Type**: `bool`
**Default**: `false`
**Status**: legacy, **not wired** — no code reads this option; update tools
are always available instead: `ncc system update` (handlers/system-update.nix),
`update-channels` / `check-release` (channel-manager), and the
`components.updateWatcher.*` switches (see below). Removal is an open owner
decision; until then treat this option as inert.

### `autoBuild`

**Type**: `bool`  
**Default**: `false`  
**Where**: `systemConfig` → **`system-manager`** (not nixos-control-center)  
**Effect**: After `ncc system update` finishes syncing, run build+switch and skip the build `y/n` prompt.  
**Per run**: `--auto-build`. Pair with `-y` / `dangerousIgnore` to skip the earlier dangerous prompt too.

```nix
system-manager = {
  autoBuild = true;
};
```

Legacy name `auto-build` was renamed to `autoBuild`.

### System-update watch

When the desktop starts, and again on a schedule, NCC checks whether **this PC's NixOS** has an update on the channel it already uses. The tray icon appears only then, with the text **NixOS update available**. While the system is up to date, the icon stays hidden.

The channel is the one the last system update installed:

| What the PC is on | Tray text when an update exists |
| --- | --- |
| Stable (`main`) | NixOS update available |
| Development (`develop`) | NixOS update available (Development) |
| Experimental | NixOS update available (Experimental) |

A PC on Development is not offered Stable updates, and the other way around. The channel changes when a system update installs that channel.

That is separate from a new NixOS release number (`nixos-25.05`, `nixos-26.05`). That check is `ncc system check-release`.

**Update now** runs a system update for this PC's channel. If this PC and that channel have diverged, the tray says the update was not started. A failed check does not show the icon. A clock time such as `09:00` still runs after the machine wakes, once that time has passed and today's check has not.

The icon uses the session that is running: a Wayland socket on Hyprland, Sway, Plasma, and GNOME, or an X11 socket on Plasma X11, XFCE, and i3. It shows up in that desktop's tray (waybar, a Plasma panel, xfce4-panel, polybar).

Host defaults (`systemConfig` → `system-manager`):

```nix
components.updateWatcher = {
  enable = true;
  checkAtStartup = true;
  checkInterval = "daily"; # hourly | daily | weekly | off | "09:00"
  checkGithub = true;
  notify = true;
  tray.enable = true;
  branch = "main";
};
```

The System page gear writes the same switches for this user to `~/.config/ncc/update-watch.json`. That file wins over the host defaults and applies the next time the desktop starts.

```bash
ncc system update-check
ncc system check-release
```

Exit `10` from `update-check` means a NixOS update is available on this PC's channel, or the channel and this PC differ. Exit `1` means the check failed. The installed channel and version are stored in `/var/lib/ncc/source-rev` by system update. Until that file exists, the check does not show the tray.

### `enableChecks`

**Type**: `bool`
**Default**: `true`
**Description**: Enable system health checks component
**Example**:
```nix
enableChecks = true;
```

## Advanced Topics

### Update System

The update system supports:
- **Remote Updates**: From Git repository
- **Local Updates**: From local directory
- **Channel Updates**: Flake input updates
- **Automatic Backups**: Before updates

### Backup System

The backup system:
- Creates backups in `/var/backup/nixos/`
- Keeps last N backups (configurable)
- Automatic cleanup of old backups
- Timestamped backup names

### Health Checks

System checks include:
- Hardware detection
- Configuration validation
- Service status
- System health metrics

### System-Logging Collectors

`system-report.nix --list-collectors` lists ten collectors, but only four
are wired: the runtime handler (`handlers/system-logging.nix`) imports
exactly `profile`, `bootloader`, `bootentries` and `packages` (activation
report — silent by default; full dump via `ncc system report` or
`NCC_SYSTEM_REPORT=1` before a switch).

The other five files under `components/system-logging/collectors/`
(`desktop`, `network`, `services`, `sound`, `virtualization`) are
**intentional 0-byte placeholders** (owner decision 2026-12-18): they
appear in the list above but nothing imports them. Filling them is the
deferred ten-collector feature question (see
`docs/roadmap/deferred.md`, item `system-manager/empty-source-file`) —
they are a documented gap, not dead scaffold to delete silently. The fifth
non-empty collector, `system-config.nix`, is likewise not part of the
handler's `availableCollectors`.

## Integration with Other Modules

### Integration with Module Manager

The system manager works with module management:
```nix
{
  system-manager = {
    enableChecks = true;  # System health checks
  };
  module-manager = {
    # Module discovery and management
  };
}
```

## Troubleshooting

### Common Issues

**Issue**: Update failed
**Symptoms**: System update not working
**Solution**: 
1. Check network connection (for remote updates)
2. Verify update source is accessible
3. Check backup was created
**Prevention**: Ensure update source is accessible

**Issue**: Backup not created
**Symptoms**: No backup before update
**Solution**: 
1. Check backup directory permissions
2. Verify backup helpers are working
3. Check disk space
**Prevention**: Ensure backup directory is writable

**Issue**: Health checks failing
**Symptoms**: System health checks not working
**Solution**: 
1. Check health check components are enabled
2. Verify system-checks component is working
3. Review health check configuration
**Prevention**: Keep health check components enabled

## Performance Tips

- Use automatic backups (safety first)
- Keep backups organized (automatic cleanup)
- Use health checks regularly
- Optimize update process

## See Also

- [Architecture](./architecture.md) - System architecture
- [API Reference](./api.md) - Complete API documentation
- [README.md](../README.md) - Module overview
