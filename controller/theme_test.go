package main

import (
	"bufio"
	"errors"
	"net"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"
)

// Answer exactly one request, then check both its framing and all fields.
func themeServer(t *testing.T, socket, reply string, args ...string) {
	t.Helper()
	listener, err := net.ListenUnix("unix", &net.UnixAddr{Name: socket, Net: "unix"})
	if err != nil {
		t.Fatal(err)
	}
	done := make(chan error, 1)
	go func() {
		conn, err := listener.Accept()
		listener.Close() // The next request binds a fresh test socket.
		if err == nil {
			defer conn.Close()
			conn.SetDeadline(time.Now().Add(2 * time.Second))
			var request string
			request, err = bufio.NewReader(conn).ReadString('\x1e')
			if err == nil && request != strings.Join(args, "\x1f")+"\x1e" {
				err = errors.New("unexpected theme request: " + request)
			}
			if err == nil {
				_, err = conn.Write([]byte(reply))
			}
		}
		done <- err
	}()
	t.Cleanup(func() {
		listener.Close()
		if err := <-done; err != nil {
			t.Error(err)
		}
	})
}

func TestThemeSwitch(t *testing.T) {
	tmp := t.TempDir()
	c := controller{runtime: tmp, home: tmp, state: tmp}
	t.Setenv("OMARCHY_PATH", "/usr/share/omarchy")
	t.Setenv("XDG_RUNTIME_DIR", tmp)
	t.Setenv("WAYLAND_DISPLAY", "wayland-0")
	socket := filepath.Join(tmp, "omarchy-shell-ef8befff1aa75053.sock")
	if c.themeSocket() != socket {
		t.Fatal("socket name disagrees with omarchy-shell")
	}
	current := filepath.Join(tmp, ".local/state/omarchy/current")
	pinned := filepath.Join(tmp, "a.theme")
	check := func(err error) {
		t.Helper()
		if err != nil {
			t.Fatal(err)
		}
	}
	check(os.MkdirAll(filepath.Join(current, "theme"), 0700))
	check(os.Mkdir(pinned, 0700))
	photo := filepath.Join(tmp, "Main photo.jpg")
	check(os.WriteFile(photo, []byte("main"), 0600))
	check(os.Symlink(photo, filepath.Join(current, "background")))
	check(os.Symlink(photo, filepath.Join(current, "theme/colors.toml")))
	check(os.WriteFile(filepath.Join(pinned, "colors.toml"), []byte("a"), 0600))
	check(os.WriteFile(filepath.Join(pinned, "shell.toml"), []byte("b"), 0600))
	check(c.style("main", ""))
	check(c.style("b", ""))

	marker := filepath.Join(tmp, "pinned")
	verify := func(expected string) {
		t.Helper()
		if b, err := os.ReadFile(marker); err != nil || string(b) != expected {
			t.Fatalf("expected pinned marker %q, got %q (%v)", expected, b, err)
		}
	}
	// A missing facet wallpaper keeps Main's image with the custom colors.
	themeServer(t, socket, "OK\x1f\x1e", "background", "themeTransition", "", photo, photo, "YQ==", "Yg==")
	check(c.style("a", "sample"))
	verify("a")
	background := filepath.Join(pinned, "wallpaper")
	check(os.WriteFile(background, []byte("pinned"), 0600))
	themeServer(t, socket, "OK\x1f\x1e", "background", "themeTransition", "", background, background, "YQ==", "Yg==")
	check(c.style("a", "sample"))

	// An incomplete reply cannot clear the marker. The next unpinned
	// selection restores Main's settings before switching to inheritance.
	themeServer(t, socket, "OK\x1f", "background", "themeTransition", "", photo, photo, "bWFpbg==", "")
	if err := c.style("main", ""); err == nil {
		t.Fatal("accepted partial response")
	}
	verify("a")
	themeServer(t, socket, "OK\x1fok\x1e", "background", "themeTransition", "", photo, photo, "bWFpbg==", "")
	check(c.style("b", ""))
	verify("")
	check(c.style("main", ""))
}

func TestThemeFallback(t *testing.T) {
	for _, tt := range []struct {
		name, path, reply string
		cliErr            error
		fail              bool
		methods           []string
	}{
		{"missing socket", "wall", "", nil, false, []string{"themeTransition"}},
		{"separator", "wall\x1fphoto", "", nil, false, []string{"themeTransition"}},
		{"skipped", "wall", "SKIP\x1e", errUnsupportedTheme, false, []string{"themeTransition", "applyTheme", "setInstant"}},
		{"truncated", "wall", "OK\x1f", nil, true, nil},
		{"bad reply", "wall", "unknown\x1e", nil, true, nil},
		{"CLI timeout", "wall", "", os.ErrDeadlineExceeded, true, []string{"themeTransition"}},
	} {
		t.Run(tt.name, func(t *testing.T) {
			sock := filepath.Join(t.TempDir(), "test.sock")
			if tt.reply != "" {
				themeServer(t, sock, tt.reply, "background", "themeTransition", "", tt.path, tt.path, "colors", "shell")
			}
			var got []string
			err := reveal(sock, tt.path, "colors", "shell", func(args ...string) error {
				got = append(got, args[1])
				if args[1] == "themeTransition" {
					if args[3] != tt.path || args[4] != tt.path {
						t.Fatal("unexpected path")
					}
					return tt.cliErr
				}
				return nil
			})
			if (err != nil) != tt.fail || !slices.Equal(got, tt.methods) {
				t.Fatalf("unexpected error %v or commands %v", err, got)
			}
		})
	}
}

func TestMenuAccents(t *testing.T) {
	c := controller{home: t.TempDir()}
	write := func(dir, text string) {
		t.Helper()
		path := filepath.Join(c.home, dir)
		if err := os.MkdirAll(path, 0700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(path, "colors.toml"), []byte(text), 0600); err != nil {
			t.Fatal(err)
		}
	}
	const main = ".local/state/omarchy/current/theme"
	const themes = ".config/omarchy/themes/"
	write(main, "color4 = '#aA1111' # legacy\r\n")
	write(themes+"example", "accent = #001122\n  accent = \"#663399\" # pinned\ncolor4 = '#ff0000'")
	write(themes+"malformed", "accent = \"#123456\" trailing text\ncolor4 = 'invalid'")
	items := []item{{}, {Theme: "example"}, {Theme: "example"}, {Theme: "malformed"}, {Theme: "../unsafe"}}
	accents := c.menuAccents(items)
	if len(accents) != 3 || accents[""] != "#aA1111" || accents["example"] != "#663399" || accents["malformed"] != "" {
		t.Fatalf("unexpected palette entries %v", accents)
	}
	write(main, "accent = '#008866'")
	if got := c.menuAccents(items)[""]; got != "#008866" {
		t.Fatalf("stale system accent %q", got)
	}
}
