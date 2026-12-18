package main

import (
	"crypto/md5"
	"encoding/base64"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

// The marker survives shell restarts. Clear it only after Main's palette
// has actually been restored, so the next switch can recover from an outage.
func (c *controller) style(id, theme string) error {
	marker := filepath.Join(c.state, "pinned")
	current := filepath.Join(c.home, ".local/state/omarchy/current")
	palette, background := filepath.Join(current, "theme"), filepath.Join(current, "background")
	pinned := id != "main" && theme != ""
	if pinned {
		if !validID(id) {
			return errors.New("invalid theme owner")
		}
		if err := atomicWrite(marker, []byte(id)); err != nil {
			return err
		}
		palette = filepath.Join(c.state, id+".theme")
		wallpaper := filepath.Join(palette, "wallpaper")
		if info, err := os.Stat(wallpaper); err == nil && info.Mode().IsRegular() && info.Size() > 0 {
			background = wallpaper
		}
	} else {
		previous, err := readBounded(marker, 32)
		if errors.Is(err, os.ErrNotExist) {
			return nil
		}
		if err != nil || len(previous) == 0 {
			return err
		}
	}

	colors, shell := themePayload(palette, "colors.toml"), themePayload(palette, "shell.toml")
	if colors == "" || len(colors)+len(shell) > 120000 {
		return errors.New("invalid theme payload")
	}
	path, err := filepath.EvalSymlinks(background)
	if err == nil {
		err = reveal(c.themeSocket(), path, colors, shell, themeCLI)
	} else if errors.Is(err, os.ErrNotExist) {
		// A theme can have a palette but no usable wallpaper.
		err = themeCLI("shell", "applyTheme", colors, shell)
	}
	if err != nil || pinned {
		return err
	}
	return atomicWrite(marker, nil)
}

func paletteFile(palette, name string) []byte {
	path, err := filepath.EvalSymlinks(filepath.Join(palette, name))
	if err != nil {
		return nil
	}
	data, err := readBounded(path, 256<<10)
	if err != nil {
		return nil
	}
	return data
}

func themePayload(palette, name string) string {
	return base64.StdEncoding.EncodeToString(paletteFile(palette, name))
}

// Match the palette entries accepted by Omarchy's Color.loadColors.
var accentLine = regexp.MustCompile(`(?m)^[ \t]*(accent|color4)[ \t]*=[ \t]*("#[[:xdigit:]]{6}"|'#[[:xdigit:]]{6}'|#[[:xdigit:]]{6})[ \t]*(?:#.*)?\r?$`)

func paletteAccent(raw []byte) string {
	var accent, blue string
	for _, m := range accentLine.FindAllSubmatch(raw, -1) {
		color := strings.Trim(string(m[2]), `"'`)
		if string(m[1]) == "accent" {
			accent = color
		} else {
			blue = color
		}
	}
	if accent != "" {
		return accent
	}
	return blue
}

// Read each distinct palette once when listing, never on hover or switch.
// The empty theme follows Main even when a pinned facet owns the shell.
func (c *controller) menuAccents(items []item) map[string]string {
	system := filepath.Join(c.home, ".local/state/omarchy/current/theme")
	result := map[string]string{"": paletteAccent(paletteFile(system, "colors.toml"))}
	for _, r := range items {
		if _, seen := result[r.Theme]; seen || !profileTheme.MatchString(r.Theme) {
			continue
		}
		raw := paletteFile(filepath.Join(c.home, ".config/omarchy/themes", r.Theme), "colors.toml")
		if len(raw) == 0 {
			raw = paletteFile(filepath.Join("/usr/share/omarchy/themes", r.Theme), "colors.toml")
		}
		result[r.Theme] = paletteAccent(raw)
	}
	return result
}

// Mirror omarchy-shell's display-specific socket naming. MD5 is a name
// component in Omarchy's protocol, never an authentication mechanism.
func (c *controller) themeSocket() string {
	root, display := os.Getenv("OMARCHY_PATH"), os.Getenv("WAYLAND_DISPLAY")
	if root == "" || display == "" {
		return ""
	}
	digest := md5.Sum([]byte(root + "/shell\n" + display))
	return filepath.Join(c.runtime, fmt.Sprintf("omarchy-shell-%x.sock", digest[:8]))
}

var errUnsupportedTheme = errors.New("unsupported Omarchy theme method")

func themeCLI(args ...string) error {
	out, err := runBounded(4*time.Second, 4096, "/usr/bin/omarchy-shell", args...)
	message := strings.TrimSpace(string(out))
	if message == "Function not found." || message == "Target not found." ||
		strings.HasPrefix(message, "Too few arguments provided") || strings.HasPrefix(message, "Too many arguments provided") {
		return errUnsupportedTheme
	}
	return err
}

func reveal(socket, path, colors, shell string, cli func(...string) error) error {
	args := []string{"background", "themeTransition", "", path, path, colors, shell}
	// Omarchy's wire format has no escaping. Leave unusual filenames to
	// the CLI, which preserves argument boundaries through Quickshell.
	if socket != "" && !strings.ContainsAny(path, "\x1e\x1f") {
		request := strings.Join(args, "\x1f") + "\x1e"
		reply, connected, err := exchange(socket, []byte(request), 4096, '\x1e')
		if connected {
			// Only SKIP guarantees the shell ran nothing. Never repeat a
			// reveal after a dropped connection, timeout or malformed reply.
			if err != nil {
				return err
			}
			response := string(reply)
			if strings.HasPrefix(response, "OK\x1f") && strings.HasSuffix(response, "\x1e") {
				return nil
			}
			if response != "SKIP\x1e" {
				return errors.New("invalid Omarchy theme reply")
			}
		}
	}
	if err := cli(args...); !errors.Is(err, errUnsupportedTheme) {
		return err
	}
	// Older shells expose separate palette and background methods.
	if err := cli("shell", "applyTheme", colors, shell); err != nil {
		return err
	}
	return cli("background", "setInstant", path)
}
