package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"
)

var (
	workspacePattern = regexp.MustCompile("^proj-([abc]|[0-9a-f]{16})-[0-9]+-([1-9]|10)$")
	specialPattern   = regexp.MustCompile("^special:project-([abc]|[0-9a-f]{16})-(scratchpad|qconsole)$")
	connectorPattern = regexp.MustCompile("^[A-Za-z0-9_.:-]{1,96}$")
)

type workspace struct {
	ID   int
	Name string
}

func (w workspace) location() (string, int) {
	if parts := workspacePattern.FindStringSubmatch(w.Name); parts != nil {
		slot, _ := strconv.Atoi(parts[2])
		return parts[1], slot
	}
	if parts := specialPattern.FindStringSubmatch(w.Name); parts != nil {
		return parts[1], 1
	}
	if w.ID > 0 {
		return "main", (w.ID-1)%10 + 1
	}
	return "main", 1
}

type monitor struct {
	Name, MirrorOf    string
	Focused, Disabled bool
	ActiveWorkspace   *workspace
}

type compositor func(request string, cli ...string) ([]byte, error)

func (c *controller) hypr(request string, cli ...string) ([]byte, error) {
	const limit = 1 << 20
	sig := os.Getenv("HYPRLAND_INSTANCE_SIGNATURE")
	if sig != "" && sig != "." && sig != ".." && !strings.Contains(sig, "/") {
		path := filepath.Join(c.runtime, "hypr", sig, ".socket.sock")
		reply, connected, err := exchange(path, []byte(request), limit, 0)
		// A request may already have run even if the reply timed out.
		if connected {
			return reply, err
		}
	}
	return runBounded(3*time.Second, limit, "/usr/bin/hyprctl", cli...)
}

func (h compositor) monitors() ([]monitor, error) {
	raw, err := h("j/monitors", "monitors", "-j")
	if err != nil {
		return nil, err
	}
	var all []monitor
	if err := json.Unmarshal(raw, &all); err != nil {
		return nil, err
	}
	active := all[:0]
	seen := make(map[string]bool)
	for _, m := range all {
		if m.Disabled || (m.MirrorOf != "" && m.MirrorOf != "none") {
			continue
		}
		if !connectorPattern.MatchString(m.Name) || seen[m.Name] {
			return nil, errors.New("invalid output")
		}
		if w := m.ActiveWorkspace; w == nil || (w.ID <= 0 && w.Name == "") {
			return nil, errors.New("missing active workspace")
		}
		seen[m.Name] = true
		active = append(active, m)
	}
	if len(active) == 0 {
		return nil, errors.New("no active output")
	}
	return active, nil
}

type slots map[string]int

func (s slots) slot(name string) int {
	if n, ok := s[name]; ok {
		return n
	}
	return 1
}

// Only validated facet IDs, monitor names and slot numbers may reach Lua.
func (h compositor) show(id string, outputs []monitor, view slots, focus string) error {
	fields := make([]string, 0, len(outputs))
	for _, m := range outputs {
		fields = append(fields, fmt.Sprintf("[%q]=%d", m.Name, view.slot(m.Name)))
	}
	expr := fmt.Sprintf("o.projects.show(%q,{%s},%q)", id, strings.Join(fields, ","), focus)
	reply, err := h("/eval "+expr, "eval", expr)
	if err != nil {
		return err
	}
	if string(bytes.TrimSpace(reply)) != "ok" {
		return errors.New("workspace change failed")
	}
	return nil
}

func (h compositor) verify(id string, outputs []monitor, view slots) error {
	current, err := h.monitors()
	if err != nil {
		return err
	}
	expected := make(slots)
	for _, m := range outputs {
		expected[m.Name] = view.slot(m.Name)
	}
	for _, m := range current {
		group, slot := m.ActiveWorkspace.location()
		if group != id || expected[m.Name] != slot {
			return errors.New("workspace change incomplete")
		}
		delete(expected, m.Name)
	}
	if len(expected) != 0 {
		return errors.New("output disappeared during switch")
	}
	return nil
}

func (c *controller) switchWorkspace(id string) error {
	return compositor(c.hypr).switchView(c.state, id)
}

func (h compositor) switchView(state, id string) error {
	if id != "main" && !validID(id) {
		return errors.New("invalid facet")
	}
	outputs, err := h.monitors()
	if err != nil {
		return err
	}
	path := filepath.Join(state, "views.json")
	views := make(map[string]slots)
	raw, err := readBounded(path, 1<<20)
	if err == nil {
		if json.Unmarshal(raw, &views) != nil || views == nil {
			return errors.New("invalid saved views")
		}
	} else if !errors.Is(err, os.ErrNotExist) {
		return err
	}

	// Keep each output's slot even after Hyprland removes an empty workspace.
	changed := false
	var previous, focus string
	for _, m := range outputs {
		group, slot := m.ActiveWorkspace.location()
		if focus == "" || m.Focused {
			previous, focus = group, m.Name
		}
		if views[group] == nil {
			views[group] = make(slots)
		}
		if views[group][m.Name] != slot {
			views[group][m.Name] = slot
			changed = true
		}
	}
	for _, m := range outputs {
		for _, view := range []slots{views[id], views[previous]} {
			if n := view.slot(m.Name); n < 1 || n > 10 {
				return errors.New("invalid workspace slot")
			}
		}
	}
	if changed {
		data, err := json.Marshal(views)
		if err != nil {
			return err
		}
		if err := atomicWrite(path, data); err != nil {
			return err
		}
	}

	// App launches consult the marker under the same lock. Publish it only
	// after every output has reached its destination.
	err = h.show(id, outputs, views[id], focus)
	if err == nil {
		err = h.verify(id, outputs, views[id])
	}
	if err == nil {
		err = atomicWrite(filepath.Join(state, "current"), []byte(id))
	}
	if err != nil && previous != id {
		return errors.Join(err, h.show(previous, outputs, views[previous], focus))
	}
	return err
}
