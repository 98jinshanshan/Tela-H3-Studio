// Tela Studio GUI launcher.
//
// Built as a Windows GUI subsystem executable (-H=windowsgui) so double-clicking
// the app icon starts Tela Studio without a black console window. It reuses the
// existing studio/bootstrap.ps1 engine (Python discovery, dependency bootstrap,
// run_tela.py supervisor) but runs it hidden and reports failures via MessageBox.
package main

import (
	"bytes"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"
	"unsafe"
)

var (
	user32          = syscall.NewLazyDLL("user32.dll")
	procMessageBoxW = user32.NewProc("MessageBoxW")
)

const (
	mbOK        = 0x00000000
	mbIconError = 0x00000010
	mbIconInfo  = 0x00000040
)

func messageBox(title, text string, flags uintptr) {
	t, _ := syscall.UTF16PtrFromString(title)
	m, _ := syscall.UTF16PtrFromString(text)
	procMessageBoxW.Call(0, uintptr(unsafe.Pointer(m)), uintptr(unsafe.Pointer(t)), flags)
}

func appRoot() string {
	exe, err := os.Executable()
	if err != nil {
		return "."
	}
	if resolved, err := filepath.EvalSymlinks(exe); err == nil {
		exe = resolved
	}
	return filepath.Dir(exe)
}

func basePort() int {
	if raw := strings.TrimSpace(os.Getenv("TELA_PORT")); raw != "" {
		if n, err := strconv.Atoi(raw); err == nil && n >= 1024 && n <= 65535 {
			return n
		}
	}
	return 17860
}

var probeClient = &http.Client{
	Timeout: 1500 * time.Millisecond,
	Transport: &http.Transport{
		// Never route loopback probes through a system HTTP proxy.
		Proxy: nil,
	},
}

func probeStatus(port int) bool {
	resp, err := probeClient.Get(fmt.Sprintf("http://127.0.0.1:%d/", port))
	if err != nil {
		return false
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return false
	}
	body, err := io.ReadAll(io.LimitReader(resp.Body, 4096))
	if err != nil {
		return false
	}
	return bytes.Contains(body, []byte("<title>Tela Studio"))
}

func findRunningPort() int {
	base := basePort()
	for p := base; p < base+30; p++ {
		if probeStatus(p) {
			return p
		}
	}
	return 0
}

func openAppWindow(url string) {
	if os.Getenv("TELA_NO_BROWSER") == "1" {
		return
	}
	candidates := []string{
		filepath.Join(os.Getenv("ProgramFiles(x86)"), "Microsoft", "Edge", "Application", "msedge.exe"),
		filepath.Join(os.Getenv("ProgramFiles"), "Microsoft", "Edge", "Application", "msedge.exe"),
		filepath.Join(os.Getenv("ProgramFiles"), "Google", "Chrome", "Application", "chrome.exe"),
		filepath.Join(os.Getenv("LOCALAPPDATA"), "Google", "Chrome", "Application", "chrome.exe"),
	}
	for _, p := range candidates {
		if p == "" || strings.HasPrefix(p, "Microsoft") || strings.HasPrefix(p, "Google") {
			continue
		}
		if st, err := os.Stat(p); err == nil && !st.IsDir() {
			cmd := exec.Command(p, "--app="+url, "--window-size=1400,920")
			if err := cmd.Start(); err == nil {
				return
			}
		}
	}
	_ = exec.Command("rundll32.exe", "url.dll,FileProtocolHandler", url).Start()
}

func readTail(path string, max int) string {
	raw, err := os.ReadFile(path)
	if err != nil || len(raw) == 0 {
		return ""
	}
	if len(raw) > max {
		raw = raw[len(raw)-max:]
	}
	text := strings.TrimSpace(string(raw))
	if text == "" {
		return ""
	}
	return text
}

func main() {
	root := appRoot()
	title := "Tela Studio"

	if port := findRunningPort(); port != 0 {
		openAppWindow(fmt.Sprintf("http://127.0.0.1:%d", port))
		return
	}

	bootstrap := filepath.Join(root, "studio", "bootstrap.ps1")
	if st, err := os.Stat(bootstrap); err != nil || st.IsDir() {
		messageBox(title, "找不到启动脚本：\n"+bootstrap+"\n\n请确认 exe 放在 Tela Studio 根目录（与 run_tela.py 同级）。", mbOK|mbIconError)
		return
	}

	logDir := filepath.Join(root, "outputs", "logs")
	_ = os.MkdirAll(logDir, 0o755)
	logPath := filepath.Join(logDir, "launcher.log")
	logFile, err := os.Create(logPath)
	if err != nil {
		logFile = nil
	}

	cmd := exec.Command(
		"powershell.exe",
		"-NoProfile",
		"-ExecutionPolicy", "Bypass",
		"-File", bootstrap,
	)
	cmd.Dir = root
	if logFile != nil {
		cmd.Stdout = logFile
		cmd.Stderr = logFile
		defer logFile.Close()
	}
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true}

	if err := cmd.Start(); err != nil {
		messageBox(title, "无法启动 PowerShell 引导进程：\n"+err.Error(), mbOK|mbIconError)
		return
	}

	done := make(chan error, 1)
	go func() { done <- cmd.Wait() }()

	base := basePort()
	deadline := time.Now().Add(150 * time.Second)
	for time.Now().Before(deadline) {
		select {
		case err := <-done:
			// The PowerShell bootstrap exited before the web server came up.
			if findRunningPort() != 0 {
				return
			}
			if err == nil {
				return
			}
			tail := readTail(logPath, 1600)
			msg := "Tela Studio 启动失败。\n\n请查看日志：\n" + logPath
			if tail != "" {
				msg += "\n\n最近输出：\n" + tail
			}
			messageBox(title, msg, mbOK|mbIconError)
			return
		default:
		}
		for p := base; p < base+30; p++ {
			if probeStatus(p) {
				return
			}
		}
		time.Sleep(450 * time.Millisecond)
	}

	messageBox(title, "启动等待超时（150 秒）。\n\n首次运行可能需要下载依赖，请查看日志：\n"+logPath, mbOK|mbIconInfo)
}
