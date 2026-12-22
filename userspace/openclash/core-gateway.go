// SPDX-License-Identifier: GPL-2.0-only
// Linux/arm64. Forward the dashboard to the loopback controller, replacing
// only its native updater (which needs multiple full copies in tmpfs).
package main

import (
	"compress/gzip"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"syscall"
	"time"
)

const (
	backend    = "http://127.0.0.1:19090"
	store      = "/overlay/sr7100-core"
	runtimeDir = "/tmp/etc/openclash/core"
	binary     = runtimeDir + "/clash_meta"
	repo       = "https://github.com/MetaCubeX/mihomo/releases/download/"
	latest     = "https://api.github.com/repos/MetaCubeX/mihomo/releases/latest"
	MiB        = 1 << 20
)

var guard sync.Mutex
var local = &http.Client{Timeout: 4 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
var validHash = regexp.MustCompile("^[a-f0-9]{64}$")

type release struct {
	Tag        string `json:"tag_name"`
	Prerelease bool
	Assets     []struct {
		Name, Digest string
		Size         int64
	}
}

func control(method, path, auth string) (*http.Response, error) {
	req, _ := http.NewRequest(method, backend+path, nil)
	req.Header.Set("Authorization", auth)
	return local.Do(req)
}
func version(auth string) string {
	r, e := control("GET", "/version", auth)
	if e != nil {
		return ""
	}
	defer r.Body.Close()
	var v struct{ Version string }
	if r.StatusCode != 200 || json.NewDecoder(r.Body).Decode(&v) != nil {
		return ""
	}
	return v.Version
}
func client(config string) (*http.Client, error) {
	// Use the current profile's own HTTP proxy, without leaking its password to argv.
	out, err := exec.Command("ruby", "-ryaml", "-e", `c=YAML.load_file(ARGV[0],aliases:true); puts c.fetch("port"); print Array(c["authentication"]).first`, config).Output()
	if err != nil {
		return nil, errors.New("cannot read local proxy settings")
	}
	port, pair, _ := strings.Cut(string(out), "\n")
	if !regexp.MustCompile("^[0-9]{1,5}$").MatchString(port) {
		return nil, errors.New("no HTTP proxy port")
	}
	p := &url.URL{Scheme: "http", Host: "127.0.0.1:" + port}
	if user, pass, ok := strings.Cut(pair, ":"); ok {
		p.User = url.UserPassword(user, pass)
	}
	tr := http.DefaultTransport.(*http.Transport).Clone()
	tr.Proxy = http.ProxyURL(p)
	tr.DisableCompression = true
	return &http.Client{Transport: tr, Timeout: 150 * time.Second, CheckRedirect: func(r *http.Request, via []*http.Request) error {
		if len(via) > 6 || r.URL.Scheme != "https" || !(r.URL.Host == "github.com" || r.URL.Host == "release-assets.githubusercontent.com" || r.URL.Host == "objects.githubusercontent.com") {
			return errors.New("unexpected asset redirect")
		}
		return nil
	}}, nil
}
func fetch(c *http.Client, link string) (io.ReadCloser, error) {
	for i := 0; i < 2; i++ {
		r, e := c.Get(link)
		if e == nil {
			if r.StatusCode == 200 {
				return r.Body, nil
			}
			r.Body.Close()
			if r.StatusCode < 500 {
				return nil, fmt.Errorf("GitHub HTTP %d", r.StatusCode)
			}
		}
	}
	return nil, errors.New("GitHub download failed via local proxy")
}
func space(path string, need int64) error {
	var s syscall.Statfs_t
	if e := syscall.Statfs(path, &s); e != nil {
		return e
	}
	if int64(s.Bavail)*s.Bsize < need {
		return fmt.Errorf("not enough space on %s", path)
	}
	return nil
}
func save(path string, src io.Reader, limit int64, mode os.FileMode) (int64, string, error) {
	f, e := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, mode)
	if e != nil {
		return 0, "", e
	}
	h := sha256.New()
	n, e := io.Copy(io.MultiWriter(f, h), io.LimitReader(src, limit+1))
	if e == nil && (n == 0 || n > limit) {
		e = errors.New("invalid file size")
	}
	if e == nil {
		e = f.Sync()
	}
	if err := f.Close(); e == nil {
		e = err
	}
	return n, fmt.Sprintf("%x", h.Sum(nil)), e
}
func syncDir(dir string) error {
	d, e := os.Open(dir)
	if e != nil {
		return e
	}
	defer d.Close()
	return d.Sync()
}
func pointer(id string) error {
	f, e := os.CreateTemp(store, ".current.gateway-")
	if e != nil {
		return e
	}
	defer os.Remove(f.Name())
	_, e = fmt.Fprintln(f, id)
	if e == nil {
		e = f.Sync()
	}
	f.Close()
	if e != nil {
		return e
	}
	if e = os.Rename(f.Name(), store+"/current"); e != nil {
		return e
	}
	return syncDir(store)
}
func restart(auth, want string) bool {
	r, e := control("POST", "/restart", auth)
	if e == nil {
		r.Body.Close()
	}
	for i := 0; i < 35; i++ {
		time.Sleep(time.Second)
		if version(auth) == want {
			return true
		}
	}
	return false
}
func upgrade(config, auth string) error {
	for _, name := range []string{"openclash_core", "sr7100-core-store"} {
		f, e := os.OpenFile("/tmp/lock/"+name+".lock", os.O_CREATE|os.O_RDWR, 0600)
		if e != nil {
			return e
		}
		defer f.Close()
		if syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB) != nil {
			return errors.New("another core operation is running")
		}
	}
	layout, _ := os.ReadFile("/overlay/.sr7100-layout")
	mounts, _ := os.ReadFile("/proc/mounts")
	if strings.TrimSpace(string(layout)) != "sr7100-plugin-expanded-v2" || !strings.Contains(string(mounts), " /overlay ubifs rw") {
		return errors.New("writable expanded Plugin required")
	}
	old, _ := os.ReadFile(store + "/current")
	prior := strings.TrimSpace(string(old))
	if !validHash.MatchString(prior) {
		return errors.New("invalid Plugin pointer")
	}
	prev := version(auth)
	if prev == "" {
		return errors.New("cannot read running version")
	}
	c, e := client(config)
	if e != nil {
		return e
	}
	defer c.CloseIdleConnections()
	body, e := fetch(c, latest)
	if e != nil {
		return e
	}
	var rel release
	e = json.NewDecoder(io.LimitReader(body, 4*MiB)).Decode(&rel)
	body.Close()
	if e != nil || rel.Prerelease || !regexp.MustCompile(`^v[0-9]+\.[0-9]+\.[0-9]+$`).MatchString(rel.Tag) {
		return errors.New("invalid stable release metadata")
	}
	if prev == rel.Tag {
		return fmt.Errorf("already using latest version %s", prev)
	}
	name := "mihomo-linux-arm64-" + rel.Tag + ".gz"
	var digest string
	var size int64
	for _, a := range rel.Assets {
		if a.Name == name {
			digest = strings.TrimPrefix(a.Digest, "sha256:")
			size = a.Size
		}
	}
	if !validHash.MatchString(digest) || size <= 0 || size > 32*MiB {
		return errors.New("missing official ARM64 package or checksum")
	}
	if e = space(store, size+3*MiB); e != nil {
		return e
	}
	if e = space(runtimeDir, 72*MiB); e != nil {
		return e
	}
	log.Printf("staging %s -> %s", prev, rel.Tag)
	stage, e := os.MkdirTemp(store, ".upgrade-")
	if e != nil {
		return e
	}
	defer os.RemoveAll(stage)
	work, e := os.MkdirTemp(runtimeDir, ".upgrade-")
	if e != nil {
		return e
	}
	defer os.RemoveAll(work)
	body, e = fetch(c, repo+rel.Tag+"/"+name)
	if e != nil {
		return e
	}
	archive := stage + "/package.gz"
	n, got, e := save(archive, body, size, 0600)
	body.Close()
	if e != nil {
		return e
	}
	if n != size || got != digest {
		return errors.New("release checksum mismatch")
	}
	log.Printf("verified %s sha256=%s", rel.Tag, got)
	f, e := os.Open(archive)
	if e != nil {
		return e
	}
	defer f.Close()
	z, e := gzip.NewReader(f)
	if e != nil {
		return e
	}
	next := work + "/next"
	_, id, e := save(next, z, 68*MiB, 0755)
	z.Close()
	if e != nil {
		return e
	}
	out, e := exec.Command(next, "-v").Output()
	if e != nil || !strings.HasPrefix(string(out), "Mihomo Meta "+rel.Tag+" ") {
		return errors.New("unexpected core version")
	}
	cmd := exec.Command(next, "-t", "-d", "/etc/openclash", "-f", config)
	cmd.Env = append(os.Environ(), "SAFE_PATHS=/usr/share/openclash:/etc/ssl")
	if cmd.Run() != nil {
		return errors.New("new core rejected runtime configuration")
	}
	if version(auth) != prev {
		return errors.New("core changed while updating")
	}
	if e = os.Link(binary, work+"/prior"); e != nil {
		return e
	}
	if e = os.Rename(archive, store+"/"+id+".gz"); e != nil {
		return e
	}
	if e = syncDir(store); e != nil {
		return e
	}
	if e = os.Rename(next, binary); e != nil {
		return e
	}
	log.Printf("checking live %s", rel.Tag)
	if restart(auth, rel.Tag) {
		if e = pointer(id); e == nil {
			if id != prior {
				if err := os.Remove(store + "/" + prior + ".gz"); err != nil {
					log.Printf("prune: %v", err)
				}
			}
			syncDir(store)
			log.Printf("persisted %s id=%s", rel.Tag, id)
			return nil
		}
	}
	if e = pointer(prior); e != nil {
		return fmt.Errorf("restore pointer: %w", e)
	}
	if e = os.Rename(work+"/prior", binary); e != nil {
		return fmt.Errorf("restore executable: %w", e)
	}
	if id != prior {
		os.Remove(store + "/" + id + ".gz")
	}
	if !restart(auth, prev) {
		return errors.New("restart failed; previous files restored, check OpenClash")
	}
	return errors.New("new core failed health or persistence check; previous core restored")
}
func main() {
	if len(os.Args) != 3 || filepath.Dir(os.Args[2]) != "/etc/openclash" {
		log.Fatal("expected listen address and running config")
	}
	u, _ := url.Parse(backend)
	reverse := httputil.NewSingleHostReverseProxy(u)
	reverse.FlushInterval = -1
	handler := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "POST" || strings.TrimRight(r.URL.Path, "/") != "/upgrade" {
			reverse.ServeHTTP(w, r)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		fail := func(code int, msg string) {
			w.WriteHeader(code)
			json.NewEncoder(w).Encode(map[string]string{"message": msg})
		}
		auth := r.Header.Get("Authorization")
		if !strings.HasPrefix(auth, "Bearer ") || len(auth) <= 7 {
			fail(401, "Unauthorized")
			return
		}
		check, _ := http.NewRequest("GET", backend+"/configs", nil)
		check.Header.Set("Authorization", auth)
		check.Header.Set("Origin", r.Header.Get("Origin"))
		v, e := local.Do(check)
		if e != nil {
			fail(503, "controller unavailable")
			return
		}
		v.Body.Close()
		for _, k := range []string{"Access-Control-Allow-Origin", "Access-Control-Allow-Credentials", "Vary"} {
			if s := v.Header.Get(k); s != "" {
				w.Header().Set(k, s)
			}
		}
		if v.StatusCode != 200 {
			fail(401, "Unauthorized")
			return
		}
		if ch := r.URL.Query().Get("channel"); ch != "" && ch != "release" && ch != "auto" {
			fail(400, "SR7100 supports stable releases only")
			return
		}
		if !guard.TryLock() {
			fail(409, "upgrade already running")
			return
		}
		defer guard.Unlock()
		if e := upgrade(os.Args[2], auth); e != nil {
			log.Printf("upgrade: %v", e)
			fail(500, e.Error())
			return
		}
		io.WriteString(w, `{"status":"ok"}`)
	})
	s := http.Server{Addr: os.Args[1], Handler: handler, ReadHeaderTimeout: 10 * time.Second, IdleTimeout: 90 * time.Second, MaxHeaderBytes: 64 << 10}
	log.Fatal(s.ListenAndServe())
}
