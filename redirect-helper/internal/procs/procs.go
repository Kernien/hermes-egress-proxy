// Package procs lists running processes for the picker UI.
package procs

import (
	"sort"
	"strings"
	"unsafe"

	"golang.org/x/sys/windows"
)

// Process is one running process.
type Process struct {
	PID       uint32
	ParentPID uint32
	Name      string
}

// List returns the current processes sorted by name (case-insensitive).
func List() ([]Process, error) {
	snap, err := windows.CreateToolhelp32Snapshot(windows.TH32CS_SNAPPROCESS, 0)
	if err != nil {
		return nil, err
	}
	defer windows.CloseHandle(snap)

	var entry windows.ProcessEntry32
	entry.Size = uint32(unsafe.Sizeof(entry))
	if err := windows.Process32First(snap, &entry); err != nil {
		return nil, err
	}
	var out []Process
	for {
		name := windows.UTF16ToString(entry.ExeFile[:])
		if entry.ProcessID != 0 && name != "" {
			out = append(out, Process{
				PID:       entry.ProcessID,
				ParentPID: entry.ParentProcessID,
				Name:      name,
			})
		}
		if err := windows.Process32Next(snap, &entry); err != nil {
			break // ERROR_NO_MORE_FILES
		}
	}
	sort.Slice(out, func(i, j int) bool {
		ni, nj := strings.ToLower(out[i].Name), strings.ToLower(out[j].Name)
		if ni == nj {
			return out[i].PID < out[j].PID
		}
		return ni < nj
	})
	return out, nil
}

// PathOf returns the full image path of a process, or "" if it can't be read
// (system processes commonly deny access). Best effort.
func PathOf(pid uint32) string {
	h, err := windows.OpenProcess(windows.PROCESS_QUERY_LIMITED_INFORMATION, false, pid)
	if err != nil {
		return ""
	}
	defer windows.CloseHandle(h)
	buf := make([]uint16, windows.MAX_PATH)
	size := uint32(len(buf))
	if err := windows.QueryFullProcessImageName(h, 0, &buf[0], &size); err != nil {
		return ""
	}
	return windows.UTF16ToString(buf[:size])
}

// Descendants returns roots plus every process transitively spawned by them.
// Useful because many apps do their networking from child processes.
func Descendants(roots ...uint32) map[uint32]bool {
	return descendantsFromParentMap(parentMap(), roots...)
}

func descendantsFromParentMap(parent map[uint32]uint32, roots ...uint32) map[uint32]bool {
	result := make(map[uint32]bool)
	for _, r := range roots {
		result[r] = true
	}
	// Iterate to a fixed point so grandchildren are included.
	for {
		grew := false
		for pid, par := range parent {
			if result[pid] {
				continue
			}
			if result[par] {
				result[pid] = true
				grew = true
			}
		}
		if !grew {
			break
		}
	}
	return result
}

func parentMap() map[uint32]uint32 {
	m := make(map[uint32]uint32)
	snap, err := windows.CreateToolhelp32Snapshot(windows.TH32CS_SNAPPROCESS, 0)
	if err != nil {
		return m
	}
	defer windows.CloseHandle(snap)
	var e windows.ProcessEntry32
	e.Size = uint32(unsafe.Sizeof(e))
	if windows.Process32First(snap, &e) != nil {
		return m
	}
	for {
		m[e.ProcessID] = e.ParentProcessID
		if windows.Process32Next(snap, &e) != nil {
			break
		}
	}
	return m
}
