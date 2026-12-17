# Module-manager v1.0.0 → v1.0.1
# Dead gum-based TUI script removed from the module tree (audit wave 16,
# dead-cluster verdict on ui/tui/scripts/main-tui.nix + ui/tui/actions.nix).
# Paths are relative to this module root (parent of migrations/).
{ lib }:

{
  id = "module-manager-1.0.0-to-1.0.1";
  from = "1.0.0";
  to = "1.0.1";
  description = "Remove dead ui/tui/scripts/main-tui.nix (never imported; superseded by module-manager-tui.nix)";
  removeRelativePaths = [
    "ui/tui/scripts/main-tui.nix"
  ];
}