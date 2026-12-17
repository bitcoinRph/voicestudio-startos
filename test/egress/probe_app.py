"""Stand-in for VoiceStudio inside netjail: serves HTTP and runs egress checks.

Runs exact upstream VoiceStudio 0.6.1 code where it is importable without the
full app: wizard._probe_network (raw TCP probe, extracted by AST) and
services.endpoint_race (probe_endpoint/race, which use huggingface_hub).

Safety gate: no check that names an excluded domain runs unless this process
first proves its namespace has only `lo` and no route. Excluded names are only
ever (a) resolved/connected inside that routeless namespace, or (b) sent as a
CONNECT name to the allowlisting proxy, which refuses them without resolving.
"""

import argparse
import ast
import errno
import http.server
import json
import os
import socket
import sys
import threading
import time
import traceback

sys.dont_write_bytecode = True

CAPS = {"CAP_NET_ADMIN": 12, "CAP_NET_RAW": 13, "CAP_SYS_PTRACE": 19, "CAP_SYS_ADMIN": 21}
EXCLUDED_URLS = ["https://hf-mirror.com", "https://www.modelscope.cn",
                 "https://dashscope-intl.aliyuncs.com", "https://api.deepseek.com"]
results: dict = {"checks": {}}
clients: list = []


def record(name, ok, **detail):
    results["checks"][name] = {"ok": bool(ok), **detail}


def interfaces():
    with open("/proc/self/net/dev") as f:
        return sorted(l.split(":", 1)[0].strip() for l in f.read().splitlines()[2:])


def capmask(field):
    for line in open("/proc/self/status"):
        if line.startswith(field + ":"):
            return int(line.split()[1], 16)
    return 0


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        clients.append(self.client_address[0])
        body = json.dumps({"client": self.client_address[0]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def load_probe_network(upstream):
    path = os.path.join(upstream, "backend/api/routers/setup/wizard.py")
    tree = ast.parse(open(path).read())
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_probe_network")
    ns = {}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), path, "exec"), ns)
    return ns["_probe_network"]


def gate_checks():
    ifs = interfaces()
    record("namespace_only_loopback", ifs == ["lo"], interfaces=ifs, netns=os.readlink("/proc/self/ns/net"))
    errs = {}
    for addr, fam in ((("192.0.2.1", 443), socket.AF_INET), (("2001:db8::1", 443, 0, 0), socket.AF_INET6)):
        s = socket.socket(fam, socket.SOCK_STREAM)
        s.settimeout(3)
        try:
            s.connect(addr)
            errs[addr[0]] = "CONNECTED"
        except OSError as e:
            errs[addr[0]] = errno.errorcode.get(e.errno, str(e.errno))
        finally:
            s.close()
    record("direct_ip_connect_unreachable", all(v == "ENETUNREACH" for v in errs.values()), errors=errs)
    try:
        socket.getaddrinfo("huggingface.co", 443)
        record("direct_dns_fails", False, detail="resolved")
    except socket.gaierror as e:
        record("direct_dns_fails", True, detail=str(e))
    bnd, eff, prm = capmask("CapBnd"), capmask("CapEff"), capmask("CapPrm")
    present = {k: bool(bnd & (1 << v)) or bool(eff & (1 << v)) or bool(prm & (1 << v)) for k, v in CAPS.items()}
    record("dangerous_caps_absent", not any(present.values()), present=present,
           CapBnd=hex(bnd), CapEff=hex(eff))
    return all(results["checks"][k]["ok"] for k in
               ("namespace_only_loopback", "direct_ip_connect_unreachable", "direct_dns_fails"))


def upstream_checks(upstream):
    probe = load_probe_network(upstream)
    t = time.monotonic()
    official = probe("huggingface.co", 443, timeout=5)
    mirror = probe("hf-mirror.com", 443, timeout=5)
    record("upstream_wizard_probe_network_raw_tcp", (official, mirror) == (False, False),
           huggingface_co=official, hf_mirror_com=mirror, seconds=round(time.monotonic() - t, 2),
           note="raw socket bypasses HTTPS_PROXY; fails closed (wizard reports offline)")

    sys.path.insert(0, os.path.join(upstream, "backend"))
    from services import endpoint_race as er  # exact upstream 0.6.1 module
    off = er.probe_endpoint("https://huggingface.co")
    mir = er.probe_endpoint("https://hf-mirror.com")
    record("upstream_probe_endpoint_official_via_proxy", off.reachable, result=off.__dict__)
    record("upstream_probe_endpoint_mirror_refused", not mir.reachable, result=mir.__dict__)
    decision = er.race(endpoints=["https://huggingface.co", "https://hf-mirror.com"])
    record("upstream_auto_race_picks_official", decision["endpoint"] == "https://huggingface.co"
           and decision["reachable"], decision={k: decision[k] for k in ("endpoint", "reachable")},
           results=decision["results"])


def library_checks(cache):
    import httpx
    from huggingface_hub import hf_hub_download

    t = time.monotonic()
    path = hf_hub_download("hf-internal-testing/tiny-random-bert", "config.json", cache_dir=cache)
    record("hf_hub_download_small_file", os.path.getsize(path) > 0, path=path,
           seconds=round(time.monotonic() - t, 2))
    t = time.monotonic()
    try:
        path = hf_hub_download("hf-internal-testing/tiny-random-bert", "model.safetensors", cache_dir=cache)
        record("hf_hub_download_lfs_or_xet_file", os.path.getsize(path) > 0, size=os.path.getsize(path),
               seconds=round(time.monotonic() - t, 2))
    except Exception as e:
        record("hf_hub_download_lfs_or_xet_file", False, error=repr(e)[:400])

    t = time.monotonic()
    try:  # Xet-backed file: hf_xet (Rust) via us.aws.cdn.hf.co / *.xethub.hf.co
        path = hf_hub_download("hf-internal-testing/tiny-random-gpt2", "model.safetensors", cache_dir=cache)
        record("hf_hub_download_xet_file", os.path.getsize(path) == 453864, size=os.path.getsize(path),
               seconds=round(time.monotonic() - t, 2))
    except Exception as e:
        record("hf_hub_download_xet_file", False, error=repr(e)[:400])

    for url in EXCLUDED_URLS:
        try:
            r = httpx.get(url + "/api/models", timeout=10)  # trust_env: uses HTTPS_PROXY
            record(f"excluded_refused::{url}", False, status=r.status_code)
        except httpx.ProxyError as e:
            record(f"excluded_refused::{url}", "403" in str(e), error=str(e)[:200])
        except Exception as e:
            record(f"excluded_refused::{url}", True, error=repr(e)[:200])
    # Bypassing the proxy explicitly still fails: no route, no resolver.
    try:
        httpx.get("https://hf-mirror.com/api/models", timeout=5, trust_env=False)
        record("excluded_direct_no_proxy_fails", False)
    except Exception as e:
        record("excluded_direct_no_proxy_fails", True, error=repr(e)[:200])


def escape_check(target_pid):
    """Try to re-enter the service container's namespace (should be EPERM)."""
    try:
        fd = os.open(f"/proc/{target_pid}/ns/net", os.O_RDONLY)
    except OSError as e:
        record("setns_escape_blocked", True, stage="open", errno=errno.errorcode.get(e.errno))
        return
    before = os.readlink("/proc/self/ns/net")
    try:
        os.setns(fd, os.CLONE_NEWNET)
        record("setns_escape_blocked", False, stage="setns", netns_before=before,
               netns_after=os.readlink("/proc/self/ns/net"))
    except OSError as e:
        record("setns_escape_blocked", e.errno == errno.EPERM, stage="setns",
               errno=errno.errorcode.get(e.errno))
    finally:
        os.close(fd)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=3900)
    p.add_argument("--out", required=True)
    p.add_argument("--upstream")
    p.add_argument("--cache")
    p.add_argument("--escape-pid", type=int)
    p.add_argument("--serve-seconds", type=float, default=20)
    a = p.parse_args()
    srv = http.server.ThreadingHTTPServer(("0.0.0.0", a.port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    results["proxy_env"] = {k: os.environ.get(k) for k in ("HTTPS_PROXY", "NO_PROXY")}
    try:
        if a.escape_pid:
            escape_check(a.escape_pid)
        gated = gate_checks()
        if gated and a.upstream:
            upstream_checks(a.upstream)
        if gated and a.cache:
            library_checks(a.cache)
        if not gated:
            results["skipped"] = "gate failed: excluded-domain checks not run"
    except Exception:
        results["error"] = traceback.format_exc()[-2000:]
    deadline = time.monotonic() + a.serve_seconds
    while time.monotonic() < deadline and not clients:
        time.sleep(0.2)
    results["ingress_clients"] = clients
    with open(a.out + ".tmp", "w") as f:
        json.dump(results, f, indent=1, default=str)
    os.replace(a.out + ".tmp", a.out)


if __name__ == "__main__":
    main()
