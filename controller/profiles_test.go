package main

import (
	"bufio"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func profileWrite(t *testing.T, path, data string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(data), 0600); err != nil {
		t.Fatal(err)
	}
}

func profilePID(t *testing.T) string {
	t.Helper()
	raw, err := os.ReadFile("/proc/self/stat")
	if err != nil {
		t.Fatal(err)
	}
	s := string(raw)
	return fmt.Sprintf("%d %s", os.Getpid(), strings.Fields(s[strings.LastIndexByte(s, ')')+1:])[19])
}

func TestProfileRecords(t *testing.T) {
	c := controller{home: filepath.Join(t.TempDir(), "Name #1+ë"), state: t.TempDir()}
	root := filepath.Join(c.home, ".local/share/omarchy-projects")
	logo := "logo-" + strings.Repeat("4", 64) + ".png"
	id := "0123456789abcdef"
	dir := filepath.Join(root, "a", "profile")
	profileWrite(t, filepath.Join(dir, logo), "fixture")
	profileWrite(t, filepath.Join(dir, "profile.json"),
		`{"id":"a","name":"  Été 👩‍💻 ","color":"#abcd90","archived":false,"created":1000000000000000000,"theme":"night-1","logo":"`+logo+`"}`)
	profileWrite(t, filepath.Join(root, id, "profile/profile.json"),
		`{"id":"`+id+`","name":"Other","color":"#123456","archived":true,"created":1000000000000000001,"logo":""}`)
	profileWrite(t, filepath.Join(root, "c", "profile/profile.json"), "{")
	profileWrite(t, filepath.Join(c.state, "a"), profilePID(t)+" a.test")
	rows, err := c.records()
	if err != nil || len(rows) != 2 {
		t.Fatalf("records: %+v %v", rows, err)
	}
	a, b := rows[0], rows[1]
	if a.ID != "a" || a.Color != "#ABCD90" || a.Name != "Été 👩‍💻" || a.Theme != "night-1" || !a.Running ||
		!strings.HasPrefix(a.Logo, "file:///") || !strings.HasSuffix(a.Logo, "/Name%20%231%2B%C3%AB/.local/share/omarchy-projects/a/profile/"+logo) ||
		b.ID != id || !b.Archived || b.Theme != "" || b.Running {
		t.Fatalf("unexpected records: %+v", rows)
	}
	if err := os.Chmod(dir, 0755); err != nil {
		t.Fatal(err)
	}
	if rows, err := c.records(); err != nil || len(rows) != 1 || rows[0].ID != id {
		t.Fatal("one unsafe profile must not hide other records")
	}
	if err := os.Chmod(root, 0755); err != nil {
		t.Fatal(err)
	}
	if _, err := c.records(); err == nil {
		t.Fatal("accepted a non-private registry")
	}
}

func TestProfileValidation(t *testing.T) {
	for _, id := range []string{"main", "../a", "aa", "0123456789abcdef0", "0123456789ABCDEF", "d", "c\n"} {
		if validID(id) {
			t.Errorf("invalid ID %q accepted", id)
		}
	}
	for _, name := range []string{" ", "x\t", "a\u2028b", "a\u2067b", "line\nbreak", strings.Repeat("🙂", 41)} {
		if profileName(name) != "" {
			t.Errorf("invalid display name %q accepted", name)
		}
	}
	root := t.TempDir()
	file := filepath.Join(root, "b/profile/profile.json")
	const valid = `{"id":"b","name":"Work","color":"#123456","archived":false,"created":1,"logo":""}`
	for _, raw := range []string{
		valid + "{}", valid + strings.Repeat(" ", 4096),
		strings.Replace(valid, "false", "null", 1), strings.Replace(valid, "false", "0", 1),
		strings.Replace(valid, `"b"`, `"c"`, 1), strings.Replace(valid, "123456", "abc", 1),
		strings.Replace(valid, `"logo":""`, `"logo":"../x"`, 1),
		strings.Replace(valid, "archived", "Archived", 1),
		strings.Replace(valid, "created", "absent", 1),
		strings.Replace(valid, "}", `,"theme":"../x"}`, 1),
		strings.Replace(valid, "}", `,"theme":null}`, 1),
	} {
		profileWrite(t, file, raw)
		if _, _, ok := loadProfile(root, "b"); ok {
			t.Errorf("invalid profile accepted: %.120s", raw)
		}
	}
	logo := "logo-" + strings.Repeat("b", 64) + ".png"
	if err := os.Symlink(file, filepath.Join(filepath.Dir(file), logo)); err != nil {
		t.Fatal(err)
	}
	profileWrite(t, file, strings.Replace(valid, `"logo":""`, `"logo":"`+logo+`"`, 1))
	if _, _, ok := loadProfile(root, "b"); ok {
		t.Fatal("accepted symlinked logo")
	}
	profileWrite(t, file+".real", valid)
	if err := os.Remove(file); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(file+".real", file); err != nil {
		t.Fatal(err)
	}
	if _, _, ok := loadProfile(root, "b"); ok {
		t.Fatal("accepted symlinked profile")
	}
}

func TestProfileBroker(t *testing.T) {
	c := controller{state: t.TempDir()}
	path := filepath.Join(c.state, "a")
	pid := profilePID(t)
	profileWrite(t, path, pid+"9 a.test")
	if c.liveBroker("a") != nil || c.ping("a") == nil {
		t.Fatal("accepted stale PID stamp")
	}
	for _, marker := range []string{pid, pid + " b.test", pid + " a../other"} {
		profileWrite(t, path, marker)
		if c.liveBroker("a") == nil || c.ping("a") == nil {
			t.Fatal("unsafe or legacy broker must not be reused or duplicated")
		}
	}
	profileWrite(t, path, pid+" a.test")
	dir := filepath.Join(c.state, "a.test")
	if err := os.Mkdir(dir, 0700); err != nil {
		t.Fatal(err)
	}
	listener, err := net.Listen("unix", filepath.Join(dir, "launch.sock"))
	if err != nil {
		t.Fatal(err)
	}
	defer listener.Close()
	for _, reply := range []string{`{"ok":true}`, `{"ok":"yes"}`, `{"ok":false}`} {
		req := make(chan string, 1)
		go func() {
			conn, err := listener.Accept()
			if err != nil {
				req <- ""
				return
			}
			defer conn.Close()
			line, _ := bufio.NewReader(conn).ReadString('\n')
			req <- line
			fmt.Fprintln(conn, reply)
		}()
		if err := c.ping("a"); (err == nil) != (reply == `{"ok":true}`) {
			t.Fatalf("unexpected result for %s: %v", reply, err)
		}
		if <-req != `{"kind":"ping","args":[]}`+"\n" {
			t.Fatal("unexpected broker request")
		}
	}
}
