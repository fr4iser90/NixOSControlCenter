{ lib, colors }:

# Nix hat keine string×int-Arithmetik: Balken via lib.replicate + lib.concatStrings.
let
  bar = char: n: lib.concatStrings (lib.replicate n char);
in
{
  progress = current: total: let
    width = 30;
    filled = width * current / total;
    empty = width - filled;
  in ''
    printf '%b\n' "[${colors.cyan}${bar "#" filled}${colors.dim}${bar "-" empty}${colors.reset}] ${toString (current * 100 / total)}%"
  '';

  progressBar = {
    simple = progress: total: let
      percentage = progress * 100 / total;
      width = 50;
      filled = width * progress / total;
      empty = width - filled;
    in ''
      printf '\r%b' "[${colors.cyan}${bar "#" filled}${colors.dim}${bar "-" empty}${colors.reset}] ${toString percentage}%"
    '';

    detailed = progress: total: text: let
      percentage = progress * 100 / total;
      width = 30;
      filled = width * progress / total;
      empty = width - filled;
    in ''
      printf '\r%b' "${text} [${colors.cyan}${bar "#" filled}${colors.dim}${bar "-" empty}${colors.reset}] ${toString percentage}% (${toString progress}/${toString total})"
    '';
  };

  spinner = phase: let
    frames = ["⠋" "⠙" "⠹" "⠸" "⠼" "⠴" "⠦" "⠧" "⠇" "⠏"];
    index = lib.mod phase (builtins.length frames);
  in ''
    printf '\r%b' "${builtins.elemAt frames index} "
  '';
}