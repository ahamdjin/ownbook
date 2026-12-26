// Windows x64 console launcher. No Windows service or persistent startup task.
package main

import (
	"bufio"
	"bytes"
	"crypto/sha256"
	_ "embed"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"strings"
	"time"
)

//go:embed payload.tar.gz
var payload []byte

//go:embed provision.sh
var provision string

//go:embed start.sh
var start string

const distro = "OwnBook-Preview"
const ubuntu = "https://releases.ubuntu.com/24.04/ubuntu-24.04.5-wsl-amd64.wsl"
const digest = "bb415d824822c4b878125729af451a5d18fb13d1cf5cbed9a7393ad64ac6039e"

var system = filepath.Join(os.Getenv("SystemRoot"), "System32")
var keyboard = bufio.NewReader(os.Stdin)
var home string

func command(args ...string) *exec.Cmd {
	c := exec.Command(filepath.Join(system, "wsl.exe"), args...)
	c.Dir = home
	c.Stderr = os.Stderr
	c.Stdout = os.Stdout
	return c
}
func linux(user, script string, args ...string) *exec.Cmd {
	a := []string{"-d", distro, "-u", user, "--cd", "/", "--exec", "/bin/bash", "-c", script, "ownbook"}
	return command(append(a, args...)...)
}
func confirm(msg string) bool {
	fmt.Println(msg)
	fmt.Print("Type YES to continue or press Enter to cancel > ")
	s, _ := keyboard.ReadString('\n')
	return strings.EqualFold(strings.TrimSpace(s), "yes")
}
func fetch(path string) error {
	client := http.Client{Timeout: 45 * time.Minute}
	r, e := client.Get(ubuntu)
	if e != nil {
		return e
	}
	defer r.Body.Close()
	if r.StatusCode != 200 {
		return errors.New(r.Status)
	}
	f, e := os.CreateTemp(home, "ubuntu-*.part")
	if e != nil {
		return e
	}
	defer os.Remove(f.Name())
	h := sha256.New()
	_, e = io.Copy(io.MultiWriter(f, h), io.LimitReader(r.Body, 2<<30))
	closeErr := f.Close()
	if e != nil {
		return e
	}
	if closeErr != nil {
		return closeErr
	}
	if fmt.Sprintf("%x", h.Sum(nil)) != digest {
		return errors.New("Ubuntu checksum mismatch. Retry with a current build.")
	}
	return os.Rename(f.Name(), path)
}
func setup() error {
	w := command("--version")
	w.Stdout = io.Discard
	if w.Run() != nil {
		if !confirm("OwnBook requires current WSL 2. Request Windows administrator approval to install WSL?") {
			return errors.New("Setup cancelled")
		}
		ps := exec.Command(filepath.Join(system, "WindowsPowerShell", "v1.0", "powershell.exe"), "-NoProfile", "-NonInteractive", "-Command", `$ErrorActionPreference='Stop'; $p=Start-Process -FilePath "$env:SystemRoot\System32\wsl.exe" -ArgumentList '--install','--no-distribution' -Verb RunAs -Wait -PassThru; exit $p.ExitCode`)
		ps.Stderr = os.Stderr
		if ps.Run() != nil {
			return errors.New("Enable WSL 2 in Windows, restart, and reopen OwnBook.")
		}
		return errors.New("Restart Windows and reopen OwnBook to finish setup.")
	}
	// The WSL CLI can report an error for a machine with zero distros.
	// Check the registration path too, before issuing any privileged commands.
	query := exec.Command(filepath.Join(system, "WindowsPowerShell", "v1.0", "powershell.exe"), "-NoProfile", "-NonInteractive", "-Command", `
$ErrorActionPreference='Stop'
$key='HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss'
if (Test-Path $key) {
 foreach ($entry in Get-ChildItem $key) {
  $v=Get-ItemProperty $entry.PSPath
  if ($v.DistributionName -eq 'OwnBook-Preview') {
   $expected=Join-Path $env:LOCALAPPDATA 'OwnBook\Preview\Linux'
   if ($v.Version -ne 2 -or ($v.BasePath -replace '^\\\\\?\\','').TrimEnd('\') -ne $expected) { exit 2 }
   Write-Output 'present'
  }
 }
}`)
	raw, e := query.Output()
	if e != nil {
		return errors.New("Could not confirm private WSL storage. Check the OwnBook-Preview registration.")
	}
	found := strings.TrimSpace(string(raw)) == "present"
	target := filepath.Join(home, "Linux")
	if !found {
		if _, e := os.Stat(target); !os.IsNotExist(e) {
			return errors.New("Existing storage found. Restore the original WSL registration before continuing.")
		}
		if _, err := os.Stat(filepath.Join(os.Getenv("ProgramFiles"), "Docker", "Docker", "Docker Desktop.exe")); err == nil {
			fmt.Println("Docker Desktop detected. To reuse it, enable WSL integration for OwnBook-Preview after the download. Otherwise OwnBook uses its own Linux engine.")
		}
		if !confirm("Create a private Ubuntu environment for OwnBook? First setup downloads Ubuntu, dependencies and local services. Allow several minutes and at least 10 GB free.") {
			return errors.New("Setup cancelled")
		}
		path := filepath.Join(home, "ubuntu.wsl")
		fmt.Println("Downloading and verifying Ubuntu...")
		if e := fetch(path); e != nil {
			return e
		}
		fmt.Println("Preparing local storage...")
		if e := command("--import", distro, target, path, "--version", "2").Run(); e != nil {
			return e
		}
		os.Remove(path)
		if _, err := os.Stat(filepath.Join(os.Getenv("ProgramFiles"), "Docker", "Docker", "Docker Desktop.exe")); err == nil {
			fmt.Println("Enable Docker Desktop integration now if desired, then press Enter to continue.")
			keyboard.ReadString('\n')
		}
	} else if _, e := os.Stat(filepath.Join(target, "ext4.vhdx")); e != nil {
		return errors.New("This WSL name is already in use or storage has moved. No changes made.")
	}
	return nil
}
func browse(s string) {
	u, e := url.Parse(s)
	if e != nil || u.Scheme != "http" || u.Hostname() != "127.0.0.1" || u.User != nil || u.Port() == "" || !strings.HasPrefix(u.Path, "/open/") {
		fmt.Println("Invalid local sign-in link.")
		return
	}
	if exec.Command(filepath.Join(system, "rundll32.exe"), "url.dll,FileProtocolHandler", s).Run() != nil {
		fmt.Println("Could not open the browser. Press Enter to retry.")
	}
}
func run() error {
	dir, e := os.UserCacheDir()
	if e != nil {
		return e
	}
	home = filepath.Join(dir, "OwnBook", "Preview")
	if e := os.MkdirAll(home, 0700); e != nil {
		return e
	}
	if e := setup(); e != nil {
		return e
	}
	id := fmt.Sprintf("%x", sha256.Sum256(payload))
	fmt.Println("Checking local services...")
	if e := linux("root", provision).Run(); e != nil {
		return e
	}
	c := linux("ownbook", `set -eu
umask 077
cd "$HOME"
mkdir -p releases data
if ! test -d "releases/$1"; then
  stage=$(mktemp -d releases/setup.XXXXXXXX)
  tar -xzf - -C "$stage"
  ln -s ../../data "$stage/data"
  mv -T "$stage" "releases/$1"
fi`, id)
	// Avoid a broken pipe on subsequent launches.
	if linux("ownbook", `test -d "$HOME/releases/$1"`, id).Run() != nil {
		c.Stdin = bytes.NewReader(payload)
		if e := c.Run(); e != nil {
			return e
		}
	}
	c = linux("ownbook", start, id)
	c.Stdout = nil
	out, e := c.StdoutPipe()
	if e != nil {
		return e
	}
	in, e := c.StdinPipe()
	if e != nil {
		return e
	}
	if e = c.Start(); e != nil {
		return e
	}
	s := bufio.NewScanner(out)
	s.Buffer(make([]byte, 65536), 4<<20)
	for s.Scan() {
		line := s.Text()
		switch {
		case line == "STATUS Ready":
			fmt.Println("OwnBook is ready. Keep this window open. Press Enter to reopen or type Q and Enter to stop.")
			fmt.Fprintln(in, "open")
			signals := make(chan os.Signal, 1)
			signal.Notify(signals, os.Interrupt)
			defer signal.Stop(signals)
			go func() { <-signals; fmt.Fprintln(in, "stop") }()
			go func() {
				for {
					v, e := keyboard.ReadString('\n')
					if e != nil || strings.EqualFold(strings.TrimSpace(v), "q") {
						fmt.Fprintln(in, "stop")
						return
					}
					fmt.Fprintln(in, "open")
				}
			}()
		case strings.HasPrefix(line, "OPEN "):
			go browse(strings.TrimPrefix(line, "OPEN "))
		case strings.HasPrefix(line, "STATUS "):
			fmt.Println(strings.TrimPrefix(line, "STATUS "))
		case strings.HasPrefix(line, "ERROR "):
			fmt.Println(line)
		}
	}
	in.Close()
	if e := c.Wait(); e != nil {
		return e
	}
	return s.Err()
}
// The build injects these public links from the shared workspace registry.
var setupURL, reportURL string

func main() {
	fmt.Println("OwnBook 0.1.9  |  Windows x64 preview  |  Use test data only")
	fmt.Println("Setup guide  ", setupURL)
	fmt.Println("Report a problem  ", reportURL)
	if e := run(); e != nil {
		fmt.Println(e)
		fmt.Println("Press Enter to close.")
		keyboard.ReadString('\n')
		os.Exit(1)
	}
}
