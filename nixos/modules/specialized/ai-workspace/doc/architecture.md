# AI Workspace - Architecture

## Overview

High-level architecture description of the AI Workspace module.

## Components

### Module Structure

```
ai-workspace/
├── README.md                    # Module overview
├── default.nix                  # Main module entry point
├── options.nix                  # Configuration options
├── template-config.nix          # Default configuration template
├── llm/                         # LLM integration (REST-API: llm/api/rest)
├── containers/                  # Container configurations (ollama, databases, training)
└── schemas/                     # Database schemas (vector; postgres init.sql)
```

## Cleanup note (2026-12-17, audit item `ai-workspace/empty-source-file`)

Twelve 0-byte scaffold files were removed after verifying that nothing references
them (module entry `default.nix`, `containers/`, `schemas/`, `llm/`, and the
explicit REST-API file list in `llm/api/rest/default.nix` were all checked):

- `services/huggingface.nix`, `services/ollama.nix` — the actually delivered
  services live elsewhere: Ollama runs via `containers/ollama/`, HuggingFace via
  the training containers (`containers/training/`, `huggingface_hub` + cache mount).
- `llm/api/rest/middleware/auth.nix`, `llm/api/rest/middleware/logging.nix`,
  `llm/api/rest/services/huggingface.nix`, `llm/api/rest/services/ollama.nix` —
  not part of the REST-API file list; `service.py`/`routers.py` do not import them.
- `llm/training/config/*.py` (2), `llm/training/pipeline/*.py` (3) — an abandoned
  parallel skeleton; the working training pipeline is `containers/training/`
  (`trainer.py` et al., imported via `containers/default.nix`).
- `schemas/postgres/default.nix` — the commented-out `# ./postgres` import in
  `schemas/default.nix` remains the future option; re-enabling it requires writing
  a real module file (an empty `.nix` file cannot parse, so it could never be
  uncommented as-is). `schemas/postgres/init.sql` stays — it is mounted into the
  postgres container by `containers/databases/postgres/default.nix`.

## Design Decisions

### Decision 1: Modular AI Components

**Context**: Need various AI capabilities
**Decision**: Modular structure with separate components
**Rationale**: Flexible, extensible, maintainable
**Alternatives**: Monolithic structure (rejected - too complex)

## Data Flow

```
AI Services → LLM Integration → Training → Deployment
```

## Dependencies

### Internal Dependencies
- `core.base.packages` - Package management

### External Dependencies
- `nixpkgs.python3` - Python for AI workloads
- `nixpkgs.docker` - Container support

## Extension Points

How other modules can extend this module:
- Custom AI services can be added
- LLM integrations can be extended
- Training environments can be customized

## Performance Considerations

- AI workload performance
- Training efficiency
- Resource management

## Security Considerations

- AI model security
- Data privacy
- Service isolation
