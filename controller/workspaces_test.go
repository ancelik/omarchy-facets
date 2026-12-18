package main

import (
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestWorkspaceLocation(t *testing.T) {
	for _, tc := range []struct {
		w    workspace
		id   string
		slot int
	}{
		{workspace{20, "20"}, "main", 10},
		{workspace{13, "13"}, "main", 3},
		{workspace{-1, "personal"}, "main", 1},
		{workspace{-1, "proj-a-1-10"}, "a", 10},
		{workspace{-1, "proj-1234567890abcdef-23-7"}, "1234567890abcdef", 7},
		{workspace{-1, "special:project-b-scratchpad"}, "b", 1},
		{workspace{-1, "special:project-c-qconsole"}, "c", 1},
		{workspace{-1, "proj-b-0-11"}, "main", 1},
		{workspace{-1, "proj-aa-0-1"}, "main", 1},
		{workspace{-1, "proj-c-0-2/extra"}, "main", 1},
	} {
		if id, slot := tc.w.location(); id != tc.id || slot != tc.slot {
			t.Errorf("%v mapped to %q slot %d", tc.w, id, slot)
		}
	}
}

const wsMain = `[
	{"name":"TEST-1","activeWorkspace":{"id":7,"name":"7"}},
	{"name":"TEST-2","focused":true,"activeWorkspace":{"id":13,"name":"13"}},
	{"name":"TEST-3","mirrorOf":"TEST-2"},
	{"name":"TEST-4","disabled":true}]`
const wsFacet = `[
	{"name":"TEST-2","activeWorkspace":{"name":"proj-a-1-10"}},
	{"name":"TEST-1","focused":true,"activeWorkspace":{"name":"proj-a-0-2"}}]`
const wsOpen = `/eval o.projects.show("a",{["TEST-1"]=2,["TEST-2"]=10},"TEST-2")`
const wsRollback = `/eval o.projects.show("main",{["TEST-1"]=7,["TEST-2"]=3},"TEST-2")`

// Use a scripted compositor so the tests never contact a running desktop.
func wsScript(t *testing.T, pairs ...string) compositor {
	t.Helper()
	t.Cleanup(func() {
		if len(pairs) != 0 {
			t.Errorf("missing compositor request %q", pairs[0])
		}
	})
	return func(request string, args ...string) ([]byte, error) {
		if len(pairs) < 2 || pairs[0] != request {
			t.Fatalf("unexpected compositor request %q", request)
		}
		if len(args) != 2 || (request == "j/monitors" && (args[0] != "monitors" || args[1] != "-j")) ||
			(request != "j/monitors" && (args[0] != "eval" || "/eval "+args[1] != request)) {
			t.Fatalf("unexpected fallback arguments %q", args)
		}
		reply := pairs[1]
		pairs = pairs[2:]
		if reply == "" {
			return nil, errors.New("lost reply")
		}
		return []byte(reply), nil
	}
}

func wsState(t *testing.T, views string) string {
	t.Helper()
	state := t.TempDir()
	if err := os.WriteFile(filepath.Join(state, "views.json"), []byte(views), 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(state, "current"), []byte("main"), 0600); err != nil {
		t.Fatal(err)
	}
	return state
}

func wsSelected(t *testing.T, state, want string) {
	t.Helper()
	if raw, err := os.ReadFile(filepath.Join(state, "current")); err != nil || string(raw) != want {
		t.Fatalf("selection = %q (%v), want %q", raw, err, want)
	}
}

func TestWorkspaceRoundTrip(t *testing.T) {
	state := wsState(t, `{"a": {"TEST-1": 2, "TEST-2": 10}}`)
	h := wsScript(t,
		"j/monitors", wsMain, wsOpen, "ok\n", "j/monitors", wsFacet,
		"j/monitors", wsFacet, `/eval o.projects.show("main",{["TEST-2"]=3,["TEST-1"]=7},"TEST-1")`, "ok", "j/monitors", wsMain)
	if err := h.switchView(state, "a"); err != nil {
		t.Fatal(err)
	}
	wsSelected(t, state, "a")
	path := filepath.Join(state, "views.json")
	before, err := os.Stat(path)
	if err != nil {
		t.Fatal(err)
	}
	if err := h.switchView(state, "main"); err != nil {
		t.Fatal(err)
	}
	wsSelected(t, state, "main")
	if after, err := os.Stat(path); err != nil || !os.SameFile(before, after) {
		t.Fatal("unchanged views were rewritten")
	}
}

func TestWorkspaceFirstVisit(t *testing.T) {
	state := t.TempDir()
	h := wsScript(t, "j/monitors", wsMain,
		`/eval o.projects.show("a",{["TEST-1"]=1,["TEST-2"]=1},"TEST-2")`, "ok",
		"j/monitors", `[{"name":"TEST-1","activeWorkspace":{"name":"proj-a-0-1"}},{"name":"TEST-2","activeWorkspace":{"name":"proj-a-1-1"}}]`)
	if err := h.switchView(state, "a"); err != nil {
		t.Fatal(err)
	}
	wsSelected(t, state, "a")
}

func TestWorkspaceRollback(t *testing.T) {
	for _, tc := range []struct {
		name, reply, readback string
	}{
		{"partial", "ok", strings.Replace(wsFacet, "proj-a-1-10", "13", 1)},
		{"lost readback", "ok", "invalid"},
		{"output removed", "ok", `[{"name":"TEST-1","activeWorkspace":{"name":"proj-a-0-2"}}]`},
		{"output replaced", "ok", strings.Replace(wsFacet, "TEST-1", "TEST-5", 1)},
		{"rejected", "failed", ""},
		{"lost acknowledgment", "", ""},
	} {
		t.Run(tc.name, func(t *testing.T) {
			state := wsState(t, `{"a":{"TEST-1":2,"TEST-2":10}}`)
			calls := []string{"j/monitors", wsMain, wsOpen, tc.reply}
			if tc.readback != "" {
				calls = append(calls, "j/monitors", tc.readback)
			}
			h := wsScript(t, append(calls, wsRollback, "ok")...)
			if h.switchView(state, "a") == nil {
				t.Fatal("accepted incomplete switch")
			}
			wsSelected(t, state, "main")
		})
	}
}

func TestWorkspaceMarkerFailureRollsBack(t *testing.T) {
	state := t.TempDir()
	// A directory at the marker path makes the final atomic rename fail.
	if err := os.Mkdir(filepath.Join(state, "current"), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(state, "views.json"), []byte(`{"a":{"TEST-1":2,"TEST-2":10}}`), 0600); err != nil {
		t.Fatal(err)
	}
	h := wsScript(t, "j/monitors", wsMain, wsOpen, "ok", "j/monitors", wsFacet, wsRollback, "ok")
	if h.switchView(state, "a") == nil {
		t.Fatal("accepted failed marker write")
	}
}

func TestWorkspaceValidation(t *testing.T) {
	if wsScript(t).switchView(t.TempDir(), `a")`) == nil {
		t.Fatal("accepted invalid ID")
	}
	for _, output := range []string{"", "[]", "{}", `[{"name":"TEST-1","activeWorkspace":{}}]`,
		strings.Replace(wsMain, "TEST-1", "TEST-2", 1),
		strings.Replace(wsMain, "TEST-1", `TEST-1\"]`, 1)} {
		if wsScript(t, "j/monitors", output).switchView(t.TempDir(), "a") == nil {
			t.Fatal("accepted invalid output")
		}
	}
	for _, views := range []string{"null", "{", `{"a":{"TEST-1":11}}`, `{"a":{"TEST-2":true}}`} {
		if wsScript(t, "j/monitors", wsMain).switchView(wsState(t, views), "a") == nil {
			t.Fatal("accepted invalid saved view")
		}
	}
}
