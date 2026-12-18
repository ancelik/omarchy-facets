package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"syscall"
	"unicode"
	"unicode/utf8"
)

// The writer in registry.py owns profile edits and NFC normalization.
type item struct {
	ID       string `json:"id"`
	Name     string `json:"name"`
	Color    string `json:"color"`
	Theme    string `json:"theme"`
	Logo     string `json:"logo"`
	Archived bool   `json:"archived"`
	Running  bool   `json:"running"`
}

var (
	profileID    = regexp.MustCompile(`^([abc]|[0-9a-f]{16})$`)
	profileColor = regexp.MustCompile(`^#[0-9A-Fa-f]{6}$`)
	profileTheme = regexp.MustCompile(`^[a-z0-9][a-z0-9_-]{0,63}$`)
	profileLogo  = regexp.MustCompile(`^logo-[0-9a-f]{64}\.png$`)
	brokerSuffix = regexp.MustCompile(`^[a-z0-9_]+$`)
)

func validID(id string) bool { return profileID.MatchString(id) }

func privateDir(path string) bool {
	info, err := os.Lstat(path)
	return err == nil && info.IsDir() && info.Mode().Perm()&0077 == 0 &&
		info.Sys().(*syscall.Stat_t).Uid == uint32(os.Getuid())
}

func profileName(s string) string {
	for _, r := range s {
		if r != '\u200c' && r != '\u200d' && unicode.In(r, unicode.Cc, unicode.Cf, unicode.Cs, unicode.Zl, unicode.Zp) {
			return ""
		}
	}
	s = strings.TrimSpace(s)
	if utf8.RuneCountInString(s) > 40 {
		return ""
	}
	return s
}

func loadProfile(root, id string) (item, int64, bool) {
	dir := filepath.Join(root, id, "profile")
	if !validID(id) || !privateDir(filepath.Dir(dir)) || !privateDir(dir) {
		return item{}, 0, false
	}
	raw, err := readBounded(filepath.Join(dir, "profile.json"), 4096)
	if err != nil || !utf8.Valid(raw) {
		return item{}, 0, false
	}
	// Match exact field names and retain nanosecond creation order.
	var obj map[string]any
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	if dec.Decode(&obj) != nil || len(bytes.TrimSpace(raw[dec.InputOffset():])) != 0 || obj["id"] != id {
		return item{}, 0, false
	}
	number, _ := obj["created"].(json.Number)
	created, err := number.Int64()
	archived, hasArchived := obj["archived"].(bool)
	logo, hasLogo := obj["logo"].(string)
	name, _ := obj["name"].(string)
	color, _ := obj["color"].(string)
	name = profileName(name)
	if err != nil || !hasArchived || !hasLogo || name == "" || !profileColor.MatchString(color) {
		return item{}, 0, false
	}
	theme, isString := obj["theme"].(string)
	if _, present := obj["theme"]; present && (!isString || (theme != "" && !profileTheme.MatchString(theme))) {
		return item{}, 0, false
	}
	if logo != "" {
		if !profileLogo.MatchString(logo) {
			return item{}, 0, false
		}
		path := filepath.Join(dir, logo)
		if info, err := os.Lstat(path); err != nil || !info.Mode().IsRegular() {
			return item{}, 0, false
		}
		// Match Path.as_uri() so saving an edit keeps the original logo.
		escaped := strings.ReplaceAll(url.QueryEscape(path), "%2F", "/")
		logo = "file://" + strings.ReplaceAll(escaped, "+", "%20")
	}
	return item{ID: id, Name: name, Color: strings.ToUpper(color), Theme: theme, Logo: logo, Archived: archived}, created, true
}

func (c *controller) records() ([]item, error) {
	root := filepath.Join(c.home, ".local/share/omarchy-projects")
	if !privateDir(root) {
		return nil, errors.New("unsafe profile directory")
	}
	dirs, err := os.ReadDir(root)
	if err != nil {
		return nil, err
	}
	items := make([]item, 0)
	created := make(map[string]int64)
	for _, d := range dirs {
		row, stamp, ok := loadProfile(root, d.Name())
		if !ok {
			continue // A broken profile must not hide the remaining facets.
		}
		row.Running = c.liveBroker(row.ID) != nil
		items = append(items, row)
		created[row.ID] = stamp
	}
	sort.SliceStable(items, func(i, j int) bool { return created[items[i].ID] < created[items[j].ID] })
	return items, nil
}

// Check the process birth time to distinguish a live broker from a reused PID.
// A legacy two-field marker still denotes a running facet, but cannot be pinged.
func (c *controller) liveBroker(id string) []string {
	if !validID(id) {
		return nil
	}
	raw, err := readBounded(filepath.Join(c.state, id), 1024)
	if err != nil {
		return nil
	}
	fields := strings.Fields(string(raw))
	if len(fields) < 2 {
		return nil
	}
	pid, err := strconv.ParseUint(fields[0], 10, 31)
	if err != nil || pid == 0 {
		return nil
	}
	stat, err := readBounded(filepath.Join("/proc", strconv.FormatUint(pid, 10), "stat"), 4096)
	if err != nil {
		return nil
	}
	// The comm field may itself contain spaces and closing parentheses.
	end := bytes.LastIndexByte(stat, ')')
	rest := strings.Fields(string(stat[end+1:]))
	if end < 0 || len(rest) < 20 || rest[0] == "Z" || rest[19] != fields[1] {
		return nil
	}
	return fields
}

func (c *controller) ping(id string) error {
	fields := c.liveBroker(id)
	if len(fields) != 3 {
		return errors.New("facet unavailable")
	}
	suffix, ok := strings.CutPrefix(fields[2], id+".")
	dir := filepath.Join(c.state, fields[2])
	if !ok || !brokerSuffix.MatchString(suffix) || !privateDir(dir) {
		return errors.New("invalid broker directory")
	}
	path := filepath.Join(dir, "launch.sock")
	if info, err := os.Lstat(path); err != nil || info.Mode()&os.ModeSocket == 0 {
		return errors.New("invalid broker socket")
	}
	raw, _, err := exchange(path, []byte(`{"kind":"ping","args":[]}`+"\n"), 1024, '\n')
	if err != nil {
		return err
	}
	var reply map[string]any
	if json.Unmarshal(raw, &reply) != nil || reply["ok"] != true {
		return errors.New("broker ping failed")
	}
	return nil
}
