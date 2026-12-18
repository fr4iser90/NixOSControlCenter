# VM Manager - Usage Guide

## Basic Usage

### Enabling the Module

Enable the VM manager in your configuration
(`systemConfig/modules/infrastructure/vm/config.nix` — not `configs/`):

```nix
{
  enable = true;
}
```

Then rebuild so libvirtd/QEMU are installed:

```bash
sudo nixos-rebuild switch
# or: ncc system rebuild
```

## Common Use Cases

### Use Case 1: Basic VM Management

**Scenario**: Create and manage VMs
**Configuration**:
```nix
{
  enable = true;
}
```
**Result**: VM management capabilities enabled

### Use Case 2: VM with Storage Management

> **Note:** `storage.enable` is currently **declared but not wired** — it is
> accepted by the module but has no effect yet. See
> [`storage.enable`](#storageenable) below.

**Scenario**: VMs with dedicated storage
**Configuration**:
```nix
{
  enable = true;
  storage = {
    enable = true;
  };
}
```
**Result**: option accepted; no storage management is applied (inert placeholder)

### Use Case 3: Windows test VMs (win10 / win11)

Microsoft blocks anonymous ISO mirrors. Place an eval ISO first:

```bash
# Download from Microsoft Eval Center, then:
sudo cp ~/Downloads/Win11*.iso /var/lib/virt/testing/iso/win11.iso
# or for Win10:
sudo cp ~/Downloads/Win10*.iso /var/lib/virt/testing/iso/win10.iso

ncc vm test-win11-run
ncc vm test-win10-run

# Or pass a path:
VM_ISO=/path/to/Win11.iso ncc vm test-win11-run
```

Notes:
- **win10**: UEFI without Secure Boot (plain OVMF) + software TPM
- **win11**: UEFI Secure Boot (OVMFFull MS keys) + software TPM
- ISO boots via `bootindex` (not classic `-cdrom` / `-boot order`) so OVMF does not fall through to PXE
- **Network**: QEMU user/NAT (`-netdev user`). Windows uses `e1000` (in-box driver); Linux guests use `virtio-net`
- **Linux SSH**: `hostfwd` `127.0.0.1:2200+ → guest:22` (port printed at start).
- **QMP**: always enabled under `$XDG_RUNTIME_DIR/ncc-vm/<name>/qmp.sock` (ISO eject + screendump)

### Starting an existing libvirt domain

```bash
virsh list --all
virsh start win11          # your existing domain
virt-manager               # GUI
virt-viewer --connect qemu:///system win11
```

There is no bare `qemu` command — use `qemu-system-x86_64` or the wrappers above.

## Configuration Options

### `enable`

**Type**: `bool`
**Default**: `false`
**Description**: Enable VM manager
**Example**:
```nix
enable = true;
```

### `storage.enable`

> **Status: declared, not wired (inert).** The option exists so host configs
> can already carry it, but no module consumes it yet — setting it changes
> nothing. It is kept for forward compatibility; removing it would be a
> breaking config change.

**Type**: `bool`
**Default**: `false`
**Description**: Placeholder for future VM storage management (no effect currently)
**Example**:
```nix
storage.enable = true;
```

### `stateDir`

**Type**: `path`
**Default**: `"/var/lib/virt"`
**Description**: Base directory for virtualization state
**Example**:
```nix
stateDir = "/var/lib/virt";
```

## Advanced Topics

### VM Creation

VMs can be created and configured through the module:
- VM definitions in `machines/`
- Storage configuration
- Network configuration

### Storage Management

Planned (currently inert — gated behind the unwired `storage.enable` option):
- VM disk management
- Storage pool configuration
- Disk image handling

## Integration with Other Modules

### Integration with Hardware Module

The VM manager works with hardware configuration:
```nix
{
  enable = true;
}
```

## Troubleshooting

### Common Issues

**Issue**: VM not starting
**Symptoms**: VM fails to start
**Solution**: 
1. Check virtualization is enabled in BIOS
2. Verify QEMU/KVM is installed
3. Check VM configuration
**Prevention**: Ensure virtualization support is enabled

**Issue**: Storage issues
**Symptoms**: VM storage not working
**Solution**: 
1. Check storage configuration
2. Verify storage backend is available
3. Check permissions
**Prevention**: Configure storage correctly

## Performance Tips

- Use appropriate VM resources
- Optimize storage configuration
- Use hardware acceleration when available

## See Also

- [Architecture](./architecture.md) - System architecture
- [README.md](../README.md) - Module overview
