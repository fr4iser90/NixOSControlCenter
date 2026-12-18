# CLI Formatter - Usage Guide

## Basic Usage

### Accessing the API

```nix
# In other modules — discovery only (never config.core.management.*)
ui = getModuleApi "cli-formatter";
# ${ui.messages.info "…"} ${ui.messages.success "…"} ${ui.messages.error "…"}
# ${ui.boxes.infoBox { title = "Title"; content = "Content"; width = 40; }}
# (boxes.box takes ONE arg — content only; or ui.prompts / ui.tables / …)
```

### Available Functions

- **Text Formatting**: Colors, styles, alignment
- **Layouts**: Boxes, sections, columns
- **Interactive**: Menus, prompts, spinners
- **Components**: Progress bars, tables, lists
- **TUI Integration**: Advanced TUI components
- **Status**: `ui.messages.*` / `ui.badges.*` for user-facing CLI status

## Common Use Cases

### Use Case 1: Simple status messages

```nix
ui = getModuleApi "cli-formatter";
# In a writeShellScript:
# ${ui.messages.error "Something failed"}
# ${ui.messages.success "Done"}
```

### Use Case 2: Interactive Menu

```nix
ui = getModuleApi "cli-formatter";
# ${ui.menus.mainMenuTemplate {
#   title = "Select Option";
#   items = [
#     { key = "1"; name = "Option 1"; description = ""; action = "echo one"; }
#     { key = "2"; name = "Option 2"; description = ""; action = "echo two"; }
#   ];
#   searchEnabled = false;
# }}
# (items are { key, name, description?, action? } records — not plain strings)
```

### Use Case 3: Custom Component

User values live in systemConfig and are read with `getModuleConfig "cli-formatter"`
(merged with `template-config.nix`). Do not hardcode `config.core.management…`.

```nix
# In the module’s systemConfig fragment (short name / template shape):
components.custom-status = {
  enable = true;
  refreshInterval = 5;
  template = "...";
};
```

## Configuration Options

### `config`

**Type**: `attrs`
**Default**: `{}` (see `template-config.nix`)
**Description**: Theme / formatting knobs under the module’s systemConfig
**Example**:
```nix
config = {
  # theme = "dark";
  # enableUnicode = true;
  # tableStyle = "unicode";
};
```

### `components.<name>`

**Type**: `submodule`
**Description**: Custom component definition
**Example**:
```nix
components.custom = {
  enable = true;
  refreshInterval = 5;
  template = "...";
};
```

## Advanced Topics

### Component Templates

Components use templates with the formatter API (`ui = getModuleApi "cli-formatter"`):
```nix
template = ''
  ${ui.boxes.infoBox { title = "Status"; content = "System is running"; width = 40; }}
'';
```

### Integration with TUI Engine

The TUI engine provides the *binary/script build side*; interactive menus and
selection come from cli-formatter itself (`ui.menus.*`, `ui.fzf.*`,
`ui.prompts.*`). Real patterns:
```nix
ui = getModuleApi "cli-formatter";
# Gate TUI-backed features (e.g. core/base/network/commands.nix:7):
tuiOn = (getModuleApi "tui-engine").isEnabled getModuleConfig;
# tui-engine's config facet (createTuiScript/createTuiBinary),
# e.g. core/base/network/ui/tui/default.nix:9:
tuiEngine = (getModuleApi "tui-engine").fromConfig config;
```

## Integration with Other Modules

### Integration with CLI Registry

Register commands via the registry API (not hardcoded option paths):
```nix
cliRegistry = getModuleApi "cli-registry";
ui = getModuleApi "cli-formatter";
# cliRegistry.registerCommandsFor "my-module" [ { … script with ui.messages … } ]
```

## Troubleshooting

### Common Issues

**Issue**: Formatting not working
**Symptoms**: Output not formatted correctly
**Solution**: 
1. Check API access: `ui = getModuleApi "cli-formatter"`
2. Verify component configuration
3. Check template syntax
**Prevention**: Use correct API access pattern

**Issue**: Component not updating
**Symptoms**: Component not refreshing
**Solution**: 
1. Check refresh interval configuration
2. Verify component is enabled
3. Check template evaluation
**Prevention**: Configure refresh intervals correctly

## Performance Tips

- Use components efficiently (don't create too many)
- Cache formatted output when possible
- Use appropriate refresh intervals

## See Also

- [Architecture](./architecture.md) - System architecture
- [API Reference](./api.md) - Complete API documentation
- [README.md](../README.md) - Module overview
