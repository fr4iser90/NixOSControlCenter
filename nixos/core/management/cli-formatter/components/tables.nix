{ lib, colors }:

with lib;

let
  # Maximale Spaltenbreiten über Header + alle Zeilen.
  # (Frühere Fassung nutzte ein ungebundenes `column` und einen `foldl`-Akkumulator,
  # der `max` shadowte und als Funktion aufgerufen wurde.)
  columnWidthsOf = headers: rows:
    map
      (column: max
        (stringLength (builtins.elemAt headers column))
        (builtins.foldl'
          (acc: row: max acc (stringLength (builtins.elemAt row column)))
          0
          rows))
      (range 0 (builtins.length headers - 1));

  # nixpkgs lib has no `makeString`: padding via replicate+concatStrings.
  padCell = cell: width: cell + (concatStrings (replicate (width - (stringLength cell)) " "));
in
{
  # Key-Value Tabelle
  keyValue = key: value: ''
    printf '%b\n' "${colors.bold}${key}${colors.reset}: ${value}"
  '';

  # Einfache Tabelle
  simple = headers: rows: let
    columnWidths = columnWidthsOf headers rows;

    # Formatiere eine Zeile
    formatRow = cells: concatStringsSep " │ " (zipListsWith padCell cells columnWidths);

    # Trennlinie
    separator = concatStringsSep "─┼─" (map (width: concatStrings (replicate width "─")) columnWidths);
  in ''
    printf '%b\n' "${formatRow headers}"
    printf '%b\n' "${separator}"
    ${concatMapStrings (row: ''
      printf '%b\n' "${formatRow row}"
    '') rows}
  '';

  # Fancy Tabelle mit Farben und Rahmen
  fancy = headers: rows: let
    columnWidths = columnWidthsOf headers rows;

    # Formatiere eine Zeile
    formatRow = color: cells: let
      paddedCells = zipListsWith padCell cells columnWidths;
    in ''
      printf '%b\n' "${color}│ ${concatStringsSep " │ " paddedCells} │${colors.reset}"
    '';

    # Trennlinien
    topLine = "┌${concatStringsSep "┬" (map (width: concatStrings (replicate width "─")) columnWidths)}┐";
    midLine = "├${concatStringsSep "┼" (map (width: concatStrings (replicate width "─")) columnWidths)}┤";
    bottomLine = "└${concatStringsSep "┴" (map (width: concatStrings (replicate width "─")) columnWidths)}┘";
  in ''
    printf '%b\n' "${colors.cyan}${topLine}${colors.reset}"
    ${formatRow colors.cyan headers}
    printf '%b\n' "${colors.cyan}${midLine}${colors.reset}"
    ${concatMapStrings (row: formatRow colors.dim row) rows}
    printf '%b\n' "${colors.cyan}${bottomLine}${colors.reset}"
  '';

  # Kompakte Tabelle
  compact = headers: rows: let
    formatRow = cells: 
      concatStringsSep " " cells;
  in ''
    printf '%b\n' "${colors.bold}${formatRow headers}${colors.reset}"
    ${concatMapStrings (row: ''
      printf '%b\n' "${formatRow row}"
    '') rows}
  '';
}