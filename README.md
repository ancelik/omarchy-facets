# Facets for Omarchy

Keep different work accounts signed in on the same Linux desktop. Pick a facet on the bar and every monitor switches to that facet's workspaces. Start Codex, Antigravity or Chrome from the Omarchy menu to use that facet's app data. Your files stay where they are.

<p align="center"><img src="preview.png" alt="Facets on the Omarchy bar with workspace 3 active and a dropdown of three example facets" width="460"></p>

- **One login and one set of files.** Facets share the home folder, mounted drives, clipboard and network. The same document is editable from every facet.
- **Separate app profiles.** Each facet has its own app settings, browser state, D-Bus session and keyring. Switching keeps apps open in the background.
- **Native workspaces.** Keep ten slots per monitor, the normal Super shortcuts and a single Omarchy bar. Each display remembers its last slot in each facet for the session.
- **Appearance.** Choose a name, color and optional local PNG, JPEG or WebP logo. Follow the system theme or set a per-facet shell palette and still wallpaper.

Facets helps prevent account mix-ups. **Use it with trusted apps only.** Every facet can change the same documents. Read [what is shared](#what-is-shared) before using it for work.

## Requirements

Facets requires Omarchy’s Lua-based Hyprland configuration, the stock Omarchy shell and per-monitor workspaces. It expects standard home, config and state paths and a regular `~/.config/hypr/bindings.lua` file. Setup refuses symlinked profile directories and conflicting launcher aliases.

| Component | Used for |
| --- | --- |
| Omarchy shell, Quickshell, Hyprland, UWSM | Bar, shortcuts, workspaces, main facet launchers |
| Python 3.13+, Bash, Bubblewrap with unprivileged user namespaces, D-Bus | Controller, app sessions, mounts and launcher integration |
| Foot, GTK 3's `gtk-launch`, GNOME Keyring, GDBus and `systemd-creds` with user-scoped host encryption | Terminals, desktop entries and private keyring auto-unlock |
| Folio, xdg-desktop-portal and its GTK fallback | File manager and portal-based file and folder selection |
| ImageMagick 7 | Validating and resizing facet logos |
| Optional apps | Google Chrome Stable for browser and web app shortcuts, Plain or Neovim for editing, Gum for the agent chooser, tmux and Herdr for their shortcuts |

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

3. Check the command used by Omarchy’s theme picker.

   ```sh
   bash -lc 'readlink -f "$(type -P omarchy-theme-set)"'
   ```

   It should resolve to `~/.config/omarchy/plugins/io.github.ancelik.facets/native/route.py`. If it resolves to the system setter, use the facet editor until `~/.local/bin` comes before the system directories in your login shell’s PATH.

4. Once the configuration check is clear, enable the widget. It replaces Omarchy’s built-in workspace row with the facet button and workspace numbers together.

   ```sh
   omarchy plugin enable io.github.ancelik.facets
   ```

The setup script backs up `bindings.lua` under `~/.local/state/omarchy-projects/backups/` and appends a marked include of [native/projects.lua](native/projects.lua). It creates links to the launcher router in `~/.local/state/omarchy-projects/bin/`, prepended to Hyprland's search path. Links for `uwsm-app`, `omarchy-launch-tui`, `omarchy-agent` and `omarchy-theme-set` also go in `~/.local/bin/` for login-shell menu launches. Main facet requests delegate to system commands. The script refuses to replace existing launchers. No setup command downloads applications or requires root.

## Usage

Click the facet name or arrow **before the workspace numbers** on either monitor. Pick a facet from the dropdown to switch both displays. A checkmark marks the current facet. A dot means the facet is running in the background. Choose **Main facet** to return to your original desktop.

Use the pencil to edit a facet’s name, initials color, logo or theme. **New facet** and **Archived facets** appear below the list. On a vertical bar, click the badge to open the same dropdown.

| Control | Action |
| --- | --- |
| Super + Page Down / Page Up | Next / previous facet on all monitors |
| Super + Ctrl + T | Pick a theme for the active facet |
| Super + Space | Start an app from the Omarchy menu |
| Super + Enter | Open a terminal in the shared `~/Work` folder |
| Super + Shift + B | Open the facet's Chrome profile |
| Super + 1 through 0 | Select a facet workspace on the focused display |
| Super + Shift + number | Move the focused window to that slot |
| Super + Tab or Super + wheel | Cycle workspaces in the current facet |
| Super + L | Cycle the layout |
| Super + S | Toggle the facet's scratchpad |

The facet shortcuts cycle through Main and all visible facets in menu order, opening them as needed. They wrap around and skip archived facets. On every Hyprland reload, Facets checks each shortcut and leaves occupied combinations alone.

For a different account, switch facets and start a **new** app from the menu. Menu labels depend on the apps you install. Complete sign-in using the facet's browser. The app and identity provider determine when a login expires.

**Super + Ctrl + T** opens Omarchy’s theme picker. A choice on Main changes the system theme. A choice in another facet pins the palette, a still wallpaper when available and supported app colors to that facet. Use the pencil and choose **Follow system theme** to follow Main again. The stock picker initially highlights Main’s theme. The facet editor shows the saved choice.

Chrome and Chromium use the facet’s browser color, including in Chrome web apps. This needs Bubblewrap with `--ro-overlay`, kernel support for unprivileged OverlayFS and Omarchy’s standard managed `color.json`. Facets overlays that single preference file inside the facet and asks already-running default browser profiles to refresh. It leaves the system files in place. With custom policy files or unavailable overlays, browsers keep the system policy.

Foot and Folio read the local palette. Qt apps using Omarchy’s Qt engine receive the facet’s color scheme. GTK and apps that follow the desktop appearance preference receive light or dark mode. Apps with their own themes, including editors, can keep their own settings. Some apps read colors only at launch. **After upgrading, save work and close and reopen each running facet once** to load the new app settings. Switching facets afterward keeps apps running.

Window borders and the separate background picker remain global. The host command `omarchy theme set` calls Omarchy directly and also changes Main. Use the picker or the facet editor for a local change.

**Switch** to keep a facet running. **Close facet** ends its processes after confirmation, so save work first. **Archive** hides a closed facet by changing its metadata. Restore it from **Archived facets**. Rebooting ends running processes. Saved app profiles persist.

## Keyrings and file dialogs

When a facet has no keyring, Facets generates a separate random unlock key and encrypts it with `systemd-creds --user --with-key=host`. It keeps only the encrypted file at `~/.local/share/omarchy-projects/<id>/keyring.cred` on Main. At startup the controller passes the key through a pipe to that facet’s private GNOME Keyring. Apps keep using their usual credential storage.

Keep this file with the facet data. **Auto-unlock depends on the original machine and Linux account.** A reinstall, a different user ID or a lost host encryption key can prevent recovery. Signing in again may be necessary. Processes running as your login on Main have the same access to the decryption service as Facets. Existing user-managed keyrings retain their passwords. If user-scoped encryption is unavailable during first setup, GNOME can still ask you to create a keyring.

On startup each facet without a custom portal preference gets Omarchy’s Folio chooser with GTK fallback. Apps that implement their own dialogs can still show another picker. After upgrading, already-running facets load these defaults the next time you close and reopen them. Save work before closing a facet.

## What is shared

- Main and facets see the same ordinary files, including hidden files in your repositories. Edits, moves and deletions affect every facet. Mounted storage under `/mnt`, `/media`, `/srv` and `/run/media/$USER` is available at startup. Close and reopen a facet if a newly connected drive does not appear.
- [session.py](session.py) binds the real home, then mounts private directories over selected paths such as `.config`, `.local`, `.cache`, `.codex`, `.gemini`, `.ssh` and `.gnupg`. First use can create empty mount-point directories on Main. Symlinked mount points are refused. Some existing standalone credential files are also masked. Tools that replace those files by renaming may fail. A new standalone file outside a private directory, shell startup scripts and secrets in a repository's `.env` can be shared.
- Facet settings and logos live under `~/.local/share/omarchy-projects/<id>/profile/` on Main. Private app data lives in the adjacent `home/` directory. Treat both as sensitive. Host processes can access these files.
- Facet routing covers supported new launches. Existing dock windows, custom scripts, host terminals, administrative tools, the global Agents account manager and system trays can still use host accounts. Some X11-only apps and apps needing desktop portals, audio devices or a host user service may not work. The Wayland display and clipboard are shared.

## Updates and removal

Before changing the integration, return to Main, save your work and close each running facet from its editor. Review changes with `omarchy plugin update io.github.ancelik.facets`. For updates, run the setup preview again, apply any new integration changes you accept and reload Hyprland.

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

Removing the active clone restores Omarchy’s stock workspace widget. If needed, run `omarchy plugin enable omarchy.workspaces`. Uninstall only removes the marked include and matching launcher links. It leaves backups, documents and facet profiles in place. Disabling the bar widget alone leaves the native integration active.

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

[MIT](LICENSE). The workspace indicator adapts [Omarchy's built-in Workspaces widget](https://github.com/omacom/omarchy/blob/main/shell/plugins/bar/widgets/Workspaces.qml). Its upstream MIT notice is included. The preview uses fictional company names.
