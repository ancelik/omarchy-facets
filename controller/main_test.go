package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"
)

func TestCycleOrderAndArchive(t *testing.T) {
	c := controller{state: t.TempDir()}
	items := []item{{ID: "a"}, {ID: "b", Archived: true}, {ID: "c"}}
	for _, tc := range []struct{ current, command, want string }{
		{"", "next", "a"}, {"main", "previous", "c"}, {"a", "next", "c"}, {"a", "previous", "main"}, {"c", "next", "main"},
	} {
		if tc.current != "" {
			if err := atomicWrite(filepath.Join(c.state, "current"), []byte(tc.current)); err != nil {
				t.Fatal(err)
			}
		}
		if got, err := c.cycle(tc.command, items); err != nil || got != tc.want {
			t.Fatal(tc, got, err)
		}
	}
	if got, err := c.cycle("next", nil); err != nil || got != "" {
		t.Fatal(got, err)
	}
}

func TestControllerPipe(t *testing.T) {
	tmp := t.TempDir()
	c := controller{home: tmp, state: tmp}
	dir := filepath.Join(tmp, ".local/share/omarchy-projects")
	if err := os.MkdirAll(dir, 0700); err != nil {
		t.Fatal(err)
	}
	if err := atomicWrite(filepath.Join(dir, ".initialized"), []byte("2\n")); err != nil {
		t.Fatal(err)
	}
	var out bytes.Buffer
	if err := c.serve(strings.NewReader("remove\nstop\n../etc\nnext\nmain"), &out); err != nil {
		t.Fatal(err)
	}
	decoder := json.NewDecoder(&out)
	for _, cmd := range []string{"remove", "stop", "../etc", "next"} {
		var r response
		if err := decoder.Decode(&r); err != nil || r.Command != cmd {
			t.Fatal(r, err)
		}
		if cmd == "next" {
			if r.Error != "" || r.Items == nil || len(r.Items) != 0 {
				t.Fatal(r)
			}
		} else if r.Error == "" {
			t.Fatal("unexpected accepted command", cmd)
		}
	}
	if decoder.Decode(&response{}) != io.EOF {
		t.Fatal("incomplete input executed")
	}
	if err := c.serve(strings.NewReader(strings.Repeat("a", 64)+"\nnext\n"), io.Discard); err == nil {
		t.Fatal("oversized request")
	}
	lock, err := os.Open(filepath.Join(c.state, "lock"))
	if err != nil {
		t.Fatal(err)
	}
	defer lock.Close()
	if err = syscall.Flock(int(lock.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		t.Fatal("lock held after reply")
	}
}

func TestSubprocessBound(t *testing.T) {
	data, err := runBounded(time.Second, 4, "/usr/bin/printf", "hello")
	if !errors.Is(err, errOversize) || len(data) > 4 {
		t.Fatal(data, err)
	}
}
