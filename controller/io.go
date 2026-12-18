package main

import (
	"bufio"
	"bytes"
	"context"
	"errors"
	"io"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"time"
)

type controller struct {
	home, runtime, state, plugin string
}

var errOversize = errors.New("input too large")

func readBounded(path string, maxBytes int64) ([]byte, error) {
	f, err := os.OpenFile(path, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil {
		return nil, err
	}
	if !st.Mode().IsRegular() || st.Size() > maxBytes {
		return nil, errors.New("invalid file")
	}
	data, err := io.ReadAll(io.LimitReader(f, maxBytes+1))
	if int64(len(data)) > maxBytes {
		return nil, errOversize
	}
	return data, err
}

// Same filesystem and visibility guarantees as registry._write. Readers see
// either the old or the new selection, even when switching across monitors.
func atomicWrite(path string, contents []byte) error {
	file, err := os.CreateTemp(filepath.Dir(path), ".facet-")
	if err != nil {
		return err
	}
	name := file.Name()
	if _, err = file.Write(contents); err == nil {
		err = file.Sync()
	}
	if closeErr := file.Close(); err == nil {
		err = closeErr
	}
	if err == nil {
		err = os.Rename(name, path)
	}
	if err != nil {
		_ = os.Remove(name)
	}
	return err
}

// A connected peer may have received the request even when no answer arrives.
// Callers can fall back to a different transport only before connecting.
func exchange(path string, message []byte, maxBytes int64, delimiter byte) ([]byte, bool, error) {
	deadline := time.Now().Add(3 * time.Second)
	conn, err := net.DialTimeout("unix", path, 3*time.Second)
	if err != nil {
		return nil, false, err
	}
	defer conn.Close()
	if err = conn.SetDeadline(deadline); err != nil {
		return nil, true, err
	}
	if _, err = conn.Write(message); err != nil {
		return nil, true, err
	}
	reader := io.LimitReader(conn, maxBytes+1)
	var data []byte
	if delimiter == 0 {
		data, err = io.ReadAll(reader)
	} else {
		data, err = bufio.NewReader(reader).ReadBytes(delimiter)
	}
	if int64(len(data)) > maxBytes {
		return nil, true, errOversize
	}
	if err == nil && len(data) == 0 {
		err = io.ErrUnexpectedEOF
	}
	return data, true, err
}

type limitedBuffer struct {
	buf bytes.Buffer
	max int64
}

func (b *limitedBuffer) Write(p []byte) (int, error) {
	if int64(len(p)+b.buf.Len()) > b.max {
		return 0, errOversize
	}
	return b.buf.Write(p)
}

func runBounded(timeout time.Duration, limit int64, path string, args ...string) ([]byte, error) {
	ctx, cancel := context.WithTimeout(context.Background(), timeout)
	defer cancel()
	cmd := exec.CommandContext(ctx, path, args...)
	out := &limitedBuffer{max: limit}
	cmd.Stdout = out
	cmd.WaitDelay = 500 * time.Millisecond
	err := cmd.Run()
	return out.buf.Bytes(), err
}
