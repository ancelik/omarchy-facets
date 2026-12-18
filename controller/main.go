// Facets' private stdin controller serves the bar and keyboard on every monitor.
// It never listens for commands on the network or a public socket.
package main

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
	"syscall"
	"time"
)

type response struct {
	Command string            `json:"command"`
	Items   []item            `json:"items"`
	Themes  *[]string         `json:"themes,omitempty"`
	Accents map[string]string `json:"accents,omitempty"`
	Error   string            `json:"error,omitempty"`
}

func (c *controller) logFailure(message string) {
	f, err := os.OpenFile(filepath.Join(c.state, "projects.log"), os.O_APPEND|os.O_CREATE|os.O_WRONLY|syscall.O_NOFOLLOW, 0600)
	if err == nil {
		defer f.Close()
		fmt.Fprintln(f, message)
	}
}

func (c *controller) choices() (*[]string, error) {
	data, err := runBounded(3*time.Second, 1<<20, "/usr/share/omarchy/bin/omarchy-theme-list", "--folders")
	if err != nil {
		return nil, err
	}
	themes := []string{}
	for _, name := range strings.Split(string(data), "\n") {
		if !profileTheme.MatchString(name) {
			continue
		}
		for _, root := range []string{filepath.Join(c.home, ".config/omarchy/themes"), "/usr/share/omarchy/themes"} {
			if info, err := os.Stat(filepath.Join(root, name, "colors.toml")); err == nil && info.Mode().IsRegular() {
				themes = append(themes, name)
				break
			}
		}
	}
	return &themes, nil
}

// Pass the very same locked descriptor across exec. The existing session helper
// owns keyring setup and Bubblewrap. It never dispatches a workspace change.
func (c *controller) prepare(lock *os.File, id string) error {
	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, "/usr/bin/python", "-EsB", filepath.Join(c.plugin, "projects.py"), "prepare", id)
	cmd.ExtraFiles = []*os.File{lock}
	return cmd.Run()
}

func (c *controller) initialize(lock *os.File) error {
	marker := filepath.Join(c.home, ".local/share/omarchy-projects/.initialized")
	b, err := readBounded(marker, 16)
	if os.IsNotExist(err) || (err == nil && string(b) == "1\n") {
		return c.prepare(lock, "")
	}
	if err != nil {
		return err
	}
	if string(b) != "2\n" {
		return errors.New("unknown registry format")
	}
	return nil
}

func (c *controller) cycle(command string, items []item) (string, error) {
	order := []string{"main"}
	for _, r := range items {
		if !r.Archived {
			order = append(order, r.ID)
		}
	}
	if len(order) == 1 {
		return "", nil
	}
	current, err := readBounded(filepath.Join(c.state, "current"), 64)
	if os.IsNotExist(err) {
		current = []byte("main")
	} else if err != nil {
		return "", err
	}
	i := slices.Index(order, strings.TrimSpace(string(current)))
	if i < 0 {
		return "", errors.New("unknown active facet")
	}
	if command == "previous" {
		i += len(order) - 1
	} else {
		i++
	}
	return order[i%len(order)], nil
}

func (c *controller) navigate(command string, reply *response) error {
	if command != "list" && command != "main" && command != "next" && command != "previous" && !validID(command) {
		return errors.New("unknown request")
	}
	lock, err := os.OpenFile(filepath.Join(c.state, "lock"), os.O_CREATE|os.O_WRONLY|os.O_APPEND|syscall.O_NOFOLLOW, 0600)
	if err != nil {
		return err
	}
	defer lock.Close()
	if err = syscall.Flock(int(lock.Fd()), syscall.LOCK_EX); err != nil {
		return err
	}
	if err = c.initialize(lock); err != nil {
		return err
	}
	items, err := c.records()
	if err != nil {
		return err
	}

	target := command
	switch command {
	case "list":
		reply.Accents = c.menuAccents(items)
		// A problem listing installed themes must not hide saved facets.
		if reply.Themes, err = c.choices(); err != nil {
			c.logFailure("Could not list themes.")
		}
		target = ""
	case "next", "previous":
		target, err = c.cycle(command, items)
		if err != nil {
			return err
		}
	}

	var theme string
	if target != "" && target != "main" {
		i := slices.IndexFunc(items, func(r item) bool { return !r.Archived && r.ID == target })
		if i < 0 {
			return errors.New("unavailable facet")
		}
		if !items[i].Running {
			if err = c.prepare(lock, target); err != nil {
				return err
			}
		}
		if err = c.ping(target); err != nil {
			return err
		}
		items[i].Running = true
		theme = items[i].Theme
	}
	if target != "" {
		if err = c.switchWorkspace(target); err != nil {
			return err
		}
		// A failed reveal must not turn a successful selection into a retry.
		if err = c.style(target, theme); err != nil {
			c.logFailure("Could not refresh the shell theme.")
		}
	}
	reply.Items = items
	return nil
}

func (c *controller) handle(command string) response {
	reply := response{Command: command}
	if err := c.navigate(command, &reply); err != nil {
		c.logFailure("Could not process a Facets request.")
		reply.Error = "error"
		if command == "list" {
			reply.Error = "failed"
		}
	}
	return reply
}

func (c *controller) serve(input io.Reader, output io.Writer) error {
	rd := bufio.NewReaderSize(input, 32)
	enc := json.NewEncoder(output)
	for {
		line, err := rd.ReadSlice('\n')
		if err == io.EOF {
			return nil
		}
		if err != nil {
			return err
		}
		if err = enc.Encode(c.handle(string(line[:len(line)-1]))); err != nil {
			return err
		}
	}
}

func run() error {
	syscall.Umask(0077)
	home, err := os.UserHomeDir()
	if err != nil {
		return err
	}
	runtime := os.Getenv("XDG_RUNTIME_DIR")
	executable, err := os.Executable()
	if err != nil {
		return err
	}
	if len(os.Args) != 2 || !filepath.IsAbs(home) || !filepath.IsAbs(runtime) {
		return errors.New("missing environment or command")
	}
	c := controller{home: home, runtime: runtime, state: filepath.Join(runtime, "omarchy-projects"), plugin: filepath.Dir(filepath.Dir(executable))}
	if err = os.MkdirAll(c.state, 0700); err != nil {
		return err
	}
	if !privateDir(c.state) {
		return errors.New("unsafe runtime directory")
	}
	command := os.Args[1]
	if command == "serve" {
		return c.serve(os.Stdin, os.Stdout)
	}
	reply := c.handle(command)
	if err = json.NewEncoder(os.Stdout).Encode(reply); err != nil {
		return err
	}
	if reply.Error != "" {
		if command == "next" || command == "previous" {
			_, _ = runBounded(5*time.Second, 4096, "/usr/bin/omarchy-notification-send", "Facets", "Couldn’t switch facets. Check the Facets log.")
		}
		return errors.New("request failed")
	}
	return nil
}

func main() {
	if err := run(); err != nil {
		os.Exit(1)
	}
}
