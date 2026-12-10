# Broforce Templates

Templates and tools for creating Broforce mods and custom bros.

If you're new to Broforce modding, start with the [getting started guide](ONBOARDING.md).

## broforce-tools

The `bt` commands are on the [`bt` page](https://github.com/alexneargarder/BroforceMods/wiki/Using-the-broforce-tools-Script) of the BroforceMods wiki, and build setup (the props file, building and project layout) is on [The Build System](https://github.com/alexneargarder/BroforceMods/wiki/The-Build-System) page.

### Installation

**Windows/Other (pipx):**
```bash
pipx install path/to/Broforce-Templates/Scripts
pipx ensurepath
```
Requires Python 3.9+. `pipx ensurepath` puts pipx's bin folder on your PATH, open a new shell afterwards. The templates directory is auto-detected from `repos_parent` config or `BROFORCE_TEMPLATES_DIR` env var.

**NixOS:**
```nix
# In flake.nix inputs
broforce-tools.url = "github:Broforce-Modding/Broforce-Templates?dir=Scripts";

# In your nixosSystem modules
broforce-tools.nixosModules.default

# Enable in configuration
programs.broforce-tools.enable = true;
```

Both methods install `bt` and `broforce-tools` commands globally.

### Updating

**pipx:**
```bash
pipx install --force path/to/Broforce-Templates/Scripts
```

**NixOS:** Rebuild after updating flake inputs.

## Optional Setup

### Tab Completion

After installation, enable shell completion:

```bash
# PowerShell
bt --install-completion powershell

# Bash
bt --install-completion bash

# Zsh
bt --install-completion zsh

# Fish
bt --install-completion fish
```

Restart your shell after installing completion.
