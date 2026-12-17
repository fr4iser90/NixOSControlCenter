# GUI Engine — Usage

Qt / PySide6 kit for NCC domain pages. Domain **content** lives in each module’s `ui/gui/page.py`; this module owns the shared scaffold, theme, dialogs, and shell.

## Quick start

```python
from ncc_gui.scaffold import DomainPage

class ExamplePage(DomainPage):
    def __init__(self, parent=None):
        super().__init__("Example", "Short end-user sentence.", parent=parent)
```

## Docs

| Doc | Topic |
|-----|--------|
| [architecture.md](./architecture.md) | Nix wiring / registration channels / data flow |
| [gui-design.md](./gui-design.md) | Layout / chrome / document model |
| [page-template.md](./page-template.md) | Copy-paste page skeleton |
| [performance.md](./performance.md) | Cache / hot paths |
| [page-load.md](./page-load.md) | Nav load + Loading banner |

See also module [README.md](../README.md).
