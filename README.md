# dots

Manage symlinks on Linux and macOS with one TOML file. Each entry creates one link.
The config and filesystem are the only state.

## Install

Use Python 3.11 or newer. No packages are required. From this checkout, run
the following with `~/.local/bin` on your `PATH`. The test suite runs in
temporary directories.

```sh
python3 -B -m unittest
mkdir -p "$HOME/.local/bin"
install -m 755 dots "$HOME/.local/bin/dots"
dots --help
```

## Configure

Save `links.toml` alongside your dotfiles, for example in `~/dotfiles`.

```toml
[links]
"nvim" = "~/.config/nvim"
"hypr" = "~/.config/hypr"
"kitty/kitty.conf" = "~/.config/kitty/kitty.conf"
"zshrc" = "~/.zshrc"
"gitconfig" = "~/.gitconfig"
```

Both paths are relative to the directory containing the resolved config file
unless absolute or expanded with `~`. Quote keys containing dots or slashes.
`~` resolves to your existing home directory, even if its path includes a
symlink. Destination parents below it must still be real directories.
New symlinks store absolute source paths.

- **Directory** — `~/.config/nvim` points to the entire `~/dotfiles/nvim`
  directory. Creating `~/.config/nvim/init.lua` writes into that source
  directory. The file survives unlinking.
- **File** — `~/.config/kitty` is a real directory. Only `kitty.conf` is
  linked. Other files there are left alone.

## Commands

By default, `dots` reads `./links.toml` and operates on all entries. Pass
one or more exact source keys to select entries.

```sh
cd ~/dotfiles
dots status
dots link --dry-run
dots link
dots status nvim zshrc
dots unlink --dry-run kitty/kitty.conf
dots unlink kitty/kitty.conf

# From anywhere
dots --config ~/dotfiles/links.toml link nvim zshrc
```

**Unlink before changing or removing a mapping.** For example, run
`dots unlink zshrc` while the old entry is still present. Deleting an entry
leaves its symlink in place.

## Safety and conflicts

- `link` creates missing parent directories and skips correct links. A missing
  source, existing file or directory (even empty), or different link blocks
  the operation. Inspect and move conflicting entries yourself before retrying.
- `unlink` skips absent destinations and removes only matching symlinks,
  including dangling ones. Parent directories stay in place. Relative targets
  are interpreted from the link's parent. The target path must match directly.
  A different path to the same inode does not count. A symlink target ending
  in `/` or `/.` matches only if the source can be verified as a directory.
- Destinations must be distinct and cannot contain one another or overlap
  any configured source tree. A source may be a symlink, but its path must
  never pass through a managed destination, even indirectly. These checks
  cover the entire config, even for selections.
- A single path lookup can follow up to 40 symlinks on Linux or 32 on macOS.
  `link` counts the new symlink as one hop during preflight.
- On macOS, overlap checks ignore case and equivalent Unicode spellings,
  even on case-sensitive volumes. Unlinking still requires the exact target
  path after resolving relative components.
- Destination parents must be real directories. Paths with `..`
  must cross only existing, real directories before the last `..`. On macOS,
  `dots` also needs read access to each destination parent.
- Both commands check the entire selection before writing. A conflict blocks
  all changes. `--dry-run` performs the same checks without writing.
  Avoid replacing destination entries while `dots` runs. Checking the
  symlink target and removing the link are separate operations.
- If a write fails, `dots` stops and reports how many planned symlink changes
  succeeded. Completed changes and any new parent directories stay in place.
  Fix the error and rerun the same command. It skips completed mappings.

`status` reports correctly linked, not linked, conflicting file, conflicting
directory, incorrect symlink, broken symlink, and missing source. A dangling
link can also have a missing source.

Exit codes are `0` for success (including a completed status report with
conflicts), `1` for blocked changes or filesystem errors, and `2` for usage,
selection, or configuration errors.

## Tests

Run `python3 -B -m unittest -v` from this checkout. Tests use temporary homes.
