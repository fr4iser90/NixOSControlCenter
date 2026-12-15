# Homelab Manager - Usage Guide

## Basic Usage

### Enabling the Module

Enable the module in your configuration:

```nix
{
  enable = true;
  stacks = [
    {
      name = "my-stack";
      compose = "/path/to/docker-compose.yml";
      env = "/path/to/.env";
    }
  ];
}
```

## Common Use Cases

### Use Case 1: Single-Server Homelab

**Scenario**: Single server with Docker Compose stacks
**Configuration**:
```nix
{
  enable = true;
  stacks = [
    {
      name = "web-services";
      compose = "/etc/nixos/homelab/web-services/docker-compose.yml";
    }
  ];
}
```
**Result**: Docker Compose stacks managed on single server

### Use Case 2: Docker Swarm Setup

**Scenario**: Multi-node Docker Swarm cluster
**Configuration**:
```nix
{
  enable = true;
  # Swarm mode auto-detected
  stacks = [
    {
      name = "swarm-stack";
      compose = "/etc/nixos/homelab/swarm/docker-compose.yml";
    }
  ];
}
```
**Result**: Docker Swarm stacks deployed across cluster

## Configuration Options

### `enable`

**Type**: `bool`
**Default**: `false`
**Description**: Enable homelab manager
**Example**:
```nix
enable = true;
```

### `stacks`

**Type**: `listOf stackType`
**Default**: `[]`
**Description**: List of Docker Compose stacks
**Example**:
```nix
stacks = [
  {
    name = "my-stack";
    compose = "/path/to/docker-compose.yml";
    env = "/path/to/.env";
  };
];
```

## Advanced Topics

### Container Health Watch

`stack-manager.watch` runs a background health watch over the Docker containers
(tray icon + desktop notifications), so problems reach you instead of you
checking the server:

```nix
watch = {
  enable = true;
  interval = "5m"; # Ns / Nm / Nh
  notify = true;   # notification on unhealthy/stopped/recovered transitions
  tray = true;     # tray icon; click opens the Stacks GUI
  hosts = [ "docker@192.168.178.33" ];  # remote Docker hosts over SSH
  show = "all";    # tray menu lists: "all" | "running" | "problems"
};
```

- The watcher polls `docker inspect` for state + healthcheck status and
  notifies **only on transitions**: a running container turns unhealthy or
  stops, the Docker daemon disappears, or a problem recovers. One-shot jobs
  and containers that were already stopped at baseline stay silent — no
  polling spam, and the first run only records a baseline.
- One-shot job containers opt into finished handling with the label
  `com.ncc.health.oneoff=true` (e.g. SimpleSecCheck scan containers). Such a
  container that exits with code 0 is reported as *finished* — one normal
  notification per transition (`✓ name — finished (exit 0)`), the tray stays
  green, and a stack of only finished jobs shows `○ … finished (n)`. An exit
  code ≠ 0 pages critically as `JOB FAILED (exit N)`. Undeclared containers
  keep the classic behavior (exit = stopped problem); stopped ones now carry
  their exit code in the message.
- Tray menu filtering and reachability: the `show` setting (`all`, `running`,
  `problems`) narrows the stack menu to stacks with running containers or to
  problem stacks — a display preference only, notifications still cover every
  transition. Stack lines carry the stack's Traefik domains or, when it has
  none, its published ports (`localhost:8080` for loopback binds, max two
  then `+n`). The Stacks GUI's **Watch settings…** dialog edits the same
  config: the user layer (`~/.config/ncc/stack-health-watch.json`) overrides
  the Nix `/etc` layer per key, and the tray applies changes on its next
  poll — no restart needed.
- Tray icon: green = all healthy, yellow = starting, red = unhealthy/stopped/
  daemon down. A click opens `ncc stacks --gui`; the right-click menu lists
  every compose stack per host (grouped by host, problem stacks first) with
  its Traefik domains and a verdict, e.g.
  `✓ onprem — ai.fr4iser.com — healthy (2/2)`,
  `✗ simpleseccheck — scan.fr4iser.com — 1/5 unhealthy: SimpleSecCheck_worker (unhealthy)`,
  `○ immich — photos.fr4iser.com — stopped (2)` — plus Refresh and the
  unhealthy list. Stacks group by the `com.docker.compose.project` label;
  domains come from Traefik router labels.
- `ncc stacks status --json` carries the same facts without SSH: a
  `containers` array (name, state, health, restarts, exit code) plus an
  `unhealthy` name list.
- Health verdicts come from the compose files: a service without a
  `healthcheck:` block only reports running/stopped, never "up but broken".
  Add healthchecks in the NCC-Stacks catalog for full coverage.
- Service: `systemctl --user status ncc-stacks-health-watch`.
  Config override: `~/.config/ncc/stack-health-watch.json`
  (host defaults: `/etc/ncc/stack-health-watch.json`).
- One-shot check for scripts: `ncc-stacks-health-watch --once`
  (prints `{"status": …, "reports": {host: …}}`, exit 0 = ok/starting/empty,
  1 = problem).
- Remote hosts (`watch.hosts`, `user@host`) are polled over non-interactive
  SSH (`BatchMode=yes`; keys and known_hosts must work for the watching
  user). Notification and menu lines from a remote host carry its label,
  e.g. `✗ [192.168.178.33] onprem-api — UNHEALTHY (healthcheck)`; an
  unreachable host reports as a problem of its own, not of the local one.
- A host without a baseline records one on its first poll: during that cycle
  it reports *Recording baseline* (yellow) instead of a problem verdict.
  Daemon unreachability counts as a problem even without a baseline.
- The state cache (`~/.cache/ncc/stack-health-state.json`) keeps per-host
  fingerprints; flat v1 states (local only) migrate automatically.

### Docker Swarm Mode

The module automatically detects Docker Swarm mode:
- **Single-Server**: Uses Docker Compose
- **Swarm Mode**: Uses Docker Swarm stack deployment
- **Auto-Detection**: No manual configuration needed

### User-Based Access Control

Docker access is controlled by user roles:
- **Virtualization Role**: Full Docker access
- **Admin Role**: Full Docker access
- **Other Roles**: No Docker access

## Integration with Other Modules

### Integration with Packages Module

The homelab manager works with Docker packages:
```nix
{
  enable = true;
}
```

## Commands

Available through ncc command-center:

- `ncc stacks --gui` — Domain GUI (overview, containers, ports, domains, stacks)
- `ncc stacks status [--json]` — Docker/Swarm status, container health, domain, email, virt user
- `ncc stacks list-containers` — `name|status|image|ports`
- `ncc stacks list-ports` — published `container|proto|host_ip|host_port|container_port`
- `ncc stacks list-domains` — config domain plus Traefik/`VIRTUAL_HOST` discoveries
- `ncc stacks list-stacks` / `init-swarm` / `manager`
- Packages (outside this CLI): `homelab-create`, `homelab-fetch`, `ncc homelab-minimize`

## Troubleshooting

### Common Issues

**Issue**: Docker not accessible
**Symptoms**: Cannot access Docker commands
**Solution**: 
1. Check user role (needs virtualization or admin)
2. Verify Docker is installed
3. Check Docker service is running
**Prevention**: Ensure user has correct role

**Issue**: Swarm mode not detected
**Symptoms**: Swarm features not working
**Solution**: 
1. Check Docker Swarm is initialized
2. Verify Swarm mode is active
3. Check Docker service status
**Prevention**: Initialize Swarm before enabling module

## Performance Tips

- Use Swarm mode for multi-node setups
- Optimize Docker Compose configurations
- Monitor resource usage

## See Also

- [setup-flow.md](./setup-flow.md) - Two-phase setup ADR, NCC ↔ NCC-Stacks contract, phased tasks
- [Architecture](./architecture.md) - System architecture
- [README.md](../README.md) - Module overview
