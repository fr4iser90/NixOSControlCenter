{
  enable = false;
  _version = "2.0.0";

  swarm = null; # "manager" | "worker" | null

  catalog = {
    repoUrl = "https://github.com/fr4iser90/NCC-Stacks.git";
    ref = "main";
    installRoot = "";
  };

  # Examples: [ "homelab-core" ] or [ "compute-llm-arm" ]
  profiles = [];

  stacks = [];

  # Container health watch (tray + desktop notifications)
  watch = {
    enable = false;
    interval = "5m"; # Ns / Nm / Nh
    notify = true;
    tray = true;
    hosts = [ ]; # remote Docker hosts over SSH, e.g. [ "docker@192.168.178.33" ]
    show = "all"; # tray menu lists: "all" | "running" | "problems"
  };

  # Declarative fleet labels (creds key user@host) — merged with GUI cockpit tags
  fleetTags = {};

  dns = {
    enable = false;
    provider = "cloudflare";
    cloudflare = {
      apiEmail = "";
      apiToken = "";
    };
  };
}
