# Facets for Omarchy

Keep different work accounts signed in on the same Linux desktop. Pick a project on the bar and every monitor switches to that project's workspaces. Start Codex, Antigravity or Chrome from the Omarchy menu to use that project's app data. Your files stay where they are.

<p align="center"><img src="preview.png" alt="Facets on the Omarchy bar with workspace 3 active and a menu of three example projects" width="460"></p>

- **One login and one set of files.** Projects share the home folder, mounted drives, clipboard and network. The same document is editable from every project.
- **Separate app profiles.** Each project has its own app settings, browser state, D-Bus session and keyring. Switching keeps apps open in the background.
- **Native workspaces.** Keep ten slots per monitor, the normal Super shortcuts and a single Omarchy bar. Each display remembers its last slot in each project for the session.
- **Project identity.** Choose a name, color and optional local PNG, JPEG or WebP logo. Follow the system theme or set a per-project shell palette and still wallpaper.

Facets helps prevent account mix-ups between trusted apps. **It is not a security boundary.** Every project can change the same documents. Read [what is shared](#what-is-shared) before using it for work.

## Requirements

Targeted at Omarchy 4.6 with its Lua-based Hyprland configuration, the stock Omarchy shell and per-monitor workspaces. Developed on Omarchy 4.6.1 and Hyprland 0.57.2. Requires the standard location for your home, regular `~/.config/hypr/bindings.lua` and standard Omarchy config and state paths. Symlinked profile directories and conflicting launcher aliases are refused.

| Component | Used for |
| --- | --- |
| Omarchy shell, Quickshell, Hyprland, UWSM | Bar, shortcuts, workspaces, main desktop launchers |
| Python 3.13+, Bash, Bubblewrap with unprivileged user namespaces, D-Bus | Controller, app sessions, mounts and launcher integration |
| Foot, GTK 3's `gtk-launch`, GNOME Keyring and its graphical prompt | Terminals, desktop entries and credential storage |
| ImageMagick 7 | Validating and resizing project logos |
| Optional apps | Google Chrome Stable for browser and web app shortcuts, Folio for files, Plain or Neovim for editing, Gum for the agent chooser, tmux and Herdr for their shortcuts |

Install the apps you use separately. The current launch mappings expect Omarchy’s `/usr/bin/codex` and `/usr/bin/codex-desktop` where available, and Google Antigravity at `~/.local/opt/antigravity/antigravity` or `/opt/antigravity/antigravity`. See [native/launch.py](native/launch.py) for supported commands and [native/route.py](native/route.py) for launcher aliases.

## Installation

**Manual setup is required.** Use one workspace switcher at a time. Disable other workspace replacements and resolve any conflicting shortcuts before installing. Run these commands as your normal desktop user.

1. Add the plugin. Decline the prompt to enable it for now. Review the code and preview the local integration.

   ```sh
   omarchy plugin add https://github.com/ancelik/omarchy-facets
   cd ~/.config/omarchy/plugins/io.github.ancelik.facets
   /usr/bin/python -EsB setup.py install
   ```

2. The preview lists the files it will change. If you agree, apply the integration, reload Hyprland and check for errors.

   ```sh
   /usr/bin/python -EsB setup.py install --apply
   hyprctl reload
   hyprctl configerrors
   ```

3. Once the configuration check is clear, enable the widget. It replaces Omarchy’s built-in workspace row with the project button and workspace numbers together.

   ```sh
   omarchy plugin enable io.github.ancelik.facets
   ```

The setup script backs up `bindings.lua` under `~/.local/state/omarchy-projects/backups/` and appends a marked include of [native/projects.lua](native/projects.lua). It creates links to the launcher router in `~/.local/state/omarchy-projects/bin/`, prepended to Hyprland's search path. Links for `uwsm-app`, `omarchy-launch-tui` and `omarchy-agent` also go in `~/.local/bin/` for login-shell menu launches. Main desktop requests delegate to system commands. The script refuses to replace existing launchers. No setup command downloads applications or requires root.

## Usage

Click the stack immediately before the numbers on either monitor. Edit the example projects with the pencil, or choose **New project**. Select a project and check its badge before signing in. **Main desktop** returns to your existing windows.

| Control | Action |
| --- | --- |
| Super + Space | Start an app from the Omarchy menu |
| Super + Enter | Open a terminal in the shared `~/Work` folder |
| Super + Shift + B | Open the project's Chrome profile |
| Super + 1 through 0 | Select a project workspace on the focused display |
| Super + Shift + number | Move the focused window to that slot |
| Super + Tab or Super + wheel | Cycle workspaces in the current project |
| Super + L | Cycle the layout |
| Super + S | Toggle the project's scratchpad |

For a different account, switch projects and start a **new** app from the menu. On the tested installation **Codex** starts the terminal agent and **ChatGPT** starts the Codex desktop client. Complete sign-in using the project's browser. The keyring may prompt for a password. The app and identity provider determine when a login expires.

A pinned theme changes the shell's palette, a still background when available and new Foot terminals. The main desktop's saved theme stays intact. Global preferences, window decorations and third-party app themes may still follow the system.

**Switch** to keep a project running. **Close desktop** ends its processes after confirmation, so save work first. **Archive** hides a closed project by changing its metadata. Restore it from **Archived projects**. Rebooting ends running processes. Saved app profiles persist.

## What is shared

- Main and projects see the same ordinary files, including hidden files in your repositories. Edits, moves and deletions affect every project. Mounted storage under `/mnt`, `/media`, `/srv` and `/run/media/$USER` is available at startup. Close and reopen a project if a newly connected drive does not appear.
- [session.py](session.py) binds the real home, then mounts private directories over selected paths such as `.config`, `.local`, `.cache`, `.codex`, `.gemini`, `.ssh` and `.gnupg`. First use can create empty mount-point directories on Main. Symlinked mount points are refused. Some existing standalone credential files are also masked. Tools that replace those files by renaming may fail. A new standalone file outside a private directory, shell startup scripts and secrets in a repository's `.env` can be shared.
- Project settings and logos live under `~/.local/share/omarchy-projects/<id>/profile/` on Main. Private app data lives in the adjacent `home/` directory. Treat both as sensitive. Host processes can access these files.
- Project routing covers supported new launches. Existing dock windows, custom scripts, host terminals, administrative tools, the global Agents account manager and system trays can still use host accounts. Some X11-only apps and apps needing desktop portals, audio devices or a host user service may not work. The Wayland display and clipboard are shared.

## Updates and removal

Before changing the integration, return to Main, save your work and close each running project from its editor. Review changes with `omarchy plugin update io.github.ancelik.facets`. For updates, run the setup preview again, apply any new integration changes you accept and reload Hyprland.

To remove Facets, run the uninstall preview while the plugin is still installed. If the plan is correct, apply it before removing the plugin itself.

```sh
cd ~/.config/omarchy/plugins/io.github.ancelik.facets
/usr/bin/python -EsB setup.py uninstall
/usr/bin/python -EsB setup.py uninstall --apply
hyprctl reload
hyprctl configerrors
cd ~
omarchy plugin remove io.github.ancelik.facets
```

Removing the active clone restores Omarchy’s stock workspace widget. If needed, run `omarchy plugin enable omarchy.workspaces`. Uninstall only removes the marked include and matching launcher links. It leaves backups, documents and project profiles in place. Disabling the bar widget alone leaves the native integration active.

## Troubleshooting and tests

Check `hyprctl configerrors` and `$XDG_RUNTIME_DIR/omarchy-projects/projects.log`. If launcher aliases are missing, inspect the setup preview. For a stale bar after a plugin update, use `omarchy restart shell`.

Run the checks on Omarchy from the repository root.

```sh
omarchy plugin validate .
omarchy agent look plugin .
env OMARCHY_PROJECTS_TEST_BWRAP=1 /usr/bin/python -EsB -m unittest discover -s tests
/usr/bin/python -EsB -m unittest native.test_launch native.test_server native.test_route
luac -p native/projects.lua
lua tests/workspaces.lua
```

## License

[MIT](LICENSE). The workspace indicator adapts [Omarchy's built-in Workspaces widget](https://github.com/omacom/omarchy/blob/main/shell/plugins/bar/widgets/Workspaces.qml). Its upstream MIT notice is included. The preview shows fictional projects.
