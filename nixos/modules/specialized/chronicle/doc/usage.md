# Chronicle - Usage Guide

## Basic Usage

### Enabling the Module

Enable chronicle in your configuration:

```nix
{
  enable = true;
  outputDir = "$HOME/.local/share/chronicle";
  format = "html";
  mode = "automatic";
}
```

## Common Use Cases

### Use Case 1: Basic Logging

**Scenario**: Enable basic system logging
**Configuration**:
```nix
{
  enable = true;
  outputDir = "$HOME/.local/share/chronicle";
  format = "html";
  mode = "automatic";
}
```
**Result**: Automatic system logging enabled

## Configuration Options

### `enable`

**Type**: `bool`
**Default**: `false`
**Description**: Enable chronicle module
**Example**:
```nix
enable = true;
```

### `outputDir`

**Type**: `string`
**Default**: `"$HOME/.local/share/chronicle"`
**Description**: Output directory for chronicle logs
**Example**:
```nix
outputDir = "$HOME/.local/share/chronicle";
```

### `format`

**Type**: `string`
**Default**: `"html"`
**Description**: Output format (html, json, etc.)
**Example**:
```nix
format = "html";
```

### `mode`

**Type**: `string`
**Default**: `"automatic"`
**Description**: Logging mode (automatic, manual, etc.)
**Example**:
```nix
mode = "automatic";
```

## Options Declared But Not Yet Wired

Audit `dead-option` (2026-12): the options below are declared in
`options.nix` and set by `template-config.nix`, but **no code reads them** —
setting them today has no effect. They come from the v1.1–v3.0 feature
import: `doc/roadmap.md` marks the matching features ✅ because the library
scaffolding exists, but the scaffolding is not consumed by the wired
recorder. The wired code reads only `enable`, `mode`, `outputDir`, `format`,
`privacy.*`, `recording.{maxSteps,screenshotQuality,enableVideo,enableAudio,enableKeyboard}`
(package selection), `gui.{enableQt,enableTray}`, `service.*` gating, the
`api.*` values listed below, and the integration/cloud/email/analysis enable
flags in `config.nix`.

The options stay declared because removing them would break existing host
configurations (Law 7); wiring, keeping them as roadmap goals, or removing
them with a migration is an open product decision.

| Option | Evidence |
|--------|----------|
| `recording.videoQuality` | `lib/video-recording.nix` hardcodes `-framerate 30` (medium); the lib is never consumed by the recorder |
| `recording.audioBitrate` | `lib/audio-commentary.nix` hardcodes `-b:a 64k` (= default); the lib is never consumed |
| `performance.enableOptimization` | `lib/performance.nix` offers `optimizeScreenshot`, but nothing calls it |
| `performance.enableThumbnails` | `lib/performance.nix` offers `generateThumbnails`, but nothing calls it; no thumbnail path in the wired recorder |
| `performance.maxSessionAgeDays` | `chronicle cleanup` exists in `scripts/main.nix` but hardcodes `> 30 days` (the default); `lib/performance.nix` `cleanupOldSessions` is unconsumed |
| `performance.enableResourceMonitoring` | no resource monitoring in the wired recorder |
| `gui.enableGtk` | intentionally dead — the GTK GUI was removed; only the Qt GUI/tray remain (the option description marks it deprecated) |
| `theme.enableDarkMode` | `lib/dark-mode.nix` provides CSS only; there is no wired report/export pipeline to consume it |
| `theme.autoDetectTheme` | same — no wired report pipeline |
| `theme.defaultTheme` | same — no wired report pipeline |
| `theme.customTheme` | `lib/themes.nix` ships the 5 matching builtin themes plus a `chronicle-themes` CLI, but the script is never added to the package set and the lib reads no config |
| `theme.enableCustomThemes` | same as `theme.customTheme` |
| `api.enableAuth` | `api/server.nix` always enforces JWT/API-key auth; the flag is never read — wiring `false` would disable auth (security-relevant, owner decision) |
| `api.enableWebhooks` | the server's webhook manager is always on; the flag is never read |

### Known Namespace Drift (not yet fixed)

`lib/themes.nix`, `lib/smart-detection.nix`, `lib/step-editing.nix` and
`lib/annotations.nix` read `config.services.nixos-control-center.chronicle`,
a namespace that no module in this repository declares. `lib/default.nix`
already passes the correct config to these files (`importWithCfg` →
`getModuleConfig "chronicle"`), but the files ignore it and shadow the
binding with the wrong reference. Today this is harmless — three of the four
files never use the binding at all, and `smart-detection.nix`'s output has no
consumer, so Nix never forces the bad reference — but the drift must be
fixed before any of these libraries is wired into the recorder.

## Advanced Topics

### Output Formats

Chronicle supports multiple output formats:
- **HTML**: Human-readable HTML output
- **JSON**: Machine-readable JSON output
- **Other**: Custom formatters can be added

### Analysis Tools

Chronicle provides analysis capabilities:
- Pattern recognition
- Anomaly detection
- LLM-based analysis

## Integration with Other Modules

### Integration with System Manager

The chronicle module works with system management:
```nix
{
  enable = true;
}
```

## Troubleshooting

### Common Issues

**Issue**: Logs not being generated
**Symptoms**: No output files created
**Solution**: 
1. Check output directory permissions
2. Verify module is enabled
3. Check mode configuration
**Prevention**: Ensure output directory is writable

## Performance Tips

- Use appropriate output format
- Optimize analysis tools
- Monitor resource usage

## Security Best Practices

- Use privacy-focused logging
- Secure output directory
- Control access to logs

## See Also

- [Architecture](./architecture.md) - System architecture
- [API Documentation](../api/README.md) - API reference
- [README.md](../README.md) - Module overview
