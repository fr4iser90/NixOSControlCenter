# Install-wizard v1.1.0 → v1.2.0
# Drop the 0-byte gira-home host blueprint (empty since 2026-08-10) and its
# "Gira Personal Desktop" mapping in scripts/core/init.nix. The fzf blueprint
# browser iterates host-blueprints/, so selecting the empty file would have
# waved apply_install_template through on 0 bytes with default fallbacks
# (latent mis-install). The profile name was not offered in the UI.
# Paths are relative to this module root (parent of migrations/).
{ lib }:

{
  id = "install-wizard-1.1.0-to-1.2.0";
  from = "1.1.0";
  to = "1.2.0";
  description = "Remove 0-byte gira-home host blueprint (latent mis-install path)";
  removeRelativePaths = [
    "scripts/setup/modes/host-blueprints/gira-home"
  ];
}