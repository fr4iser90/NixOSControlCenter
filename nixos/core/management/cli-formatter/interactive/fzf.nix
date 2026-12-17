{ lib, colors, ... }:

let
  # fzf binary path - wird zur Runtime aufgelöst
  fzfBin = "fzf";

  # badges/messages sind Attrset-Importe — ein Pfad ist keine Funktion,
  # `${../status/badges.nix {…}}` war daher nie aufrufbar (Eval-Fehler).
  badges = import ../status/badges.nix { inherit lib colors; };
  messages = import ../status/messages.nix { inherit lib colors; };
in
{
  # Multi-Select für mehrere Module
  multiSelect = {title, items, prompt, preview}: ''
    ${badges.info title}
    ${messages.info prompt}

    selected=$(${fzfBin} \
      --prompt="${prompt} " \
      --multi \
      --height=50% \
      --border \
      ${if preview != null then "--preview='${preview}' --preview-window=right:40%" else ""} \
      <<< "${items}")

    echo "$selected"
  '';

  # Single-Select für ein Modul
  singleSelect = {title, items, prompt, preview}: ''
    ${badges.info title}

    selected=$(${fzfBin} \
      --prompt="${prompt} " \
      --height=50% \
      --border \
      ${if preview != null then "--preview='${preview}' --preview-window=right:40%" else ""} \
      <<< "${items}")

    echo "$selected"
  '';

  # Mit Info-Box
  withPreview = {mainContent, previewContent, layout}: ''
    ${mainContent} | ${fzfBin} \
      --preview="${previewContent}" \
      --preview-window="${layout}:border-rounded"
  '';

  # Such-Interface
  searchInterface = {placeholder, items, preview}: ''
    ${fzfBin} \
      --prompt="${placeholder} " \
      --height=50% \
      --border \
      ${if preview != null then "--preview='${preview}' --preview-window=right:40%" else ""} \
      <<< "${items}"
  '';
}