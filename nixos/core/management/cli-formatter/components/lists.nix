{ lib, colors }:

with lib;

let
  # nixpkgs lib has no `elemIndex` (verified: `hasAttr "elemIndex" lib` = false).
  # Index of the first occurrence of `value` in `list`; yields {-1} if absent.
  elemIndex = value: list:
    let
      go = i: rest:
        if rest == [] then -1
        else if builtins.head rest == value then i
        else go (i + 1) (builtins.tail rest);
    in
      go 0 list;
in
{
  listItems = color: items: 
    concatMapStrings (item: ''
      printf '%b\n' "${color}  - ${item}${colors.reset}"
    '') items;

  bulletList = items: concatMapStrings (item: ''
    printf '%b\n' "  • ${item}"
  '') items;

  numberList = items: concatMapStrings (item: let
    index = toString (elemIndex item items + 1);
  in ''
    printf '%b\n' "  ${index}. ${item}"
  '') items;

  checkList = items: checked: concatMapStrings (item: let
    index = elemIndex item items;
    mark = if builtins.elem index checked then "☒" else "☐";
  in ''
    printf '%b\n' "  ${mark} ${item}"
  '') items;

  # Unordered list with color support
  unordered = color: items: concatMapStrings (item: ''
    printf '%b\n' "${color}  • ${item}${colors.reset}"
  '') items;
}
