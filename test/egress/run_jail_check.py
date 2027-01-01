"""Local network-admission check for netjail + egress_proxy (Linux, unprivileged).

Models StartOS: `unshare -Ur` gives root-with-all-caps in a user namespace, like
the service LXC; the current network namespace plays the service container's.
The proxy runs outside that user namespace, like its own subcontainer.

Scenarios
  main      jail + proxy; real requests to huggingface.co; excluded names refused.
  escape    outer netns owned by the jail's userns (as in StartOS); jailed app
            tries setns() back into it -> must be EPERM.
  mutant    same as escape with the capability drop removed from a scratch copy
            of netjail.py -> escape must SUCCEED (the drop is load-bearing).

Usage: python3 -I run_jail_check.py --venv-python PY --upstream DIR --work DIR
"""

import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.normpath(os.path.join(HERE, "..", "..", "assets", "egress"))
SYS_PY = "/usr/bin/python3"


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def wait_file(path, timeout):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if os.path.exists(path):
            return True
        time.sleep(0.2)
    return False


def scenario_main(a, work):
    run = os.path.join(work, "run")
    os.makedirs(run, exist_ok=True)
    sock = os.path.join(run, "proxy.sock")
    plog = open(os.path.join(work, "proxy.log"), "w")
    proxy = subprocess.Popen([SYS_PY, "-I", os.path.join(ASSETS, "egress_proxy.py"), "--socket", sock],
                             stdout=plog, stderr=subprocess.STDOUT)
    assert wait_file(sock, 10), "proxy socket missing"
    port = free_port()
    out = os.path.join(work, "main-results.json")
    jlog = open(os.path.join(work, "jail-main.log"), "w")
    env = dict(os.environ, HF_HUB_DISABLE_TELEMETRY="1")
    jail = subprocess.Popen(
        ["unshare", "-Ur", SYS_PY, "-I", os.path.join(ASSETS, "netjail.py"),
         "--listen", f"0.0.0.0:{port}", "--app-port", "3900", "--proxy-socket", sock,
         "--", a.venv_python, "-I", os.path.join(HERE, "probe_app.py"), "--port", "3900",
         "--out", out, "--upstream", a.upstream, "--cache", os.path.join(work, "hf-cache"),
         "--serve-seconds", "240"],
        stdout=jlog, stderr=subprocess.STDOUT, env=env)
    ingress = None
    end = time.monotonic() + 240
    while time.monotonic() < end and ingress is None and jail.poll() is None:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/whoami", timeout=3) as r:
                ingress = json.load(r)
        except Exception:
            time.sleep(0.5)
    ok = wait_file(out, 300)
    jail.send_signal(signal.SIGTERM)
    try:
        jail.wait(20)
    except subprocess.TimeoutExpired:
        jail.kill()
    proxy.terminate()
    proxy.wait(10)
    plog.close()
    res = json.load(open(out)) if ok else {"error": "no results"}
    res["ingress_from_outer"] = ingress
    res["jail_exit"] = jail.returncode
    decisions = [json.loads(l) for l in open(os.path.join(work, "proxy.log")) if l.startswith("{")]
    allowed = sorted({d["host"] for d in decisions if d.get("decision") == "allow"})
    denied = sorted({(d.get("host"), d.get("reason")) for d in decisions if d.get("decision") == "deny"})
    res["proxy_allowed_hosts"] = allowed
    res["proxy_denied"] = denied
    res["proxy_allowed_only_official"] = bool(allowed) and all(
        any(h == x or h.endswith("." + x) for x in ("huggingface.co", "hf.co")) for h in allowed)
    return res


def scenario_escape(a, work, mutant):
    jail_src = os.path.join(ASSETS, "netjail.py")
    if mutant:
        mdir = os.path.join(work, "mutant")
        os.makedirs(mdir, exist_ok=True)
        src = open(jail_src).read()
        marker = "        drop_bounding_caps()\n    except (OSError, JailError) as e:"
        assert src.count(marker) == 1
        src = src.replace(marker, "        pass  # MUTANT: capability drop removed\n    except (OSError, JailError) as e:")
        jail_src = os.path.join(mdir, "netjail_mutant.py")
        open(jail_src, "w").write(src)
    name = "mutant" if mutant else "escape"
    out = os.path.join(work, f"{name}-results.json")
    port = free_port()
    script = (
        'sleep 120 & S=$!; '
        f'"{SYS_PY}" -I "{jail_src}" --listen 0.0.0.0:{port} --app-port 3900 '
        f'--proxy-socket /nonexistent.sock -- "{SYS_PY}" -I "{os.path.join(HERE, "probe_app.py")}" '
        f'--port 3900 --out "{out}" --escape-pid $S --serve-seconds 0; R=$?; kill $S; exit $R')
    log = open(os.path.join(work, f"jail-{name}.log"), "w")
    p = subprocess.run(["unshare", "-Urn", "sh", "-c", script], stdout=log, stderr=subprocess.STDOUT, timeout=120)
    res = json.load(open(out)) if os.path.exists(out) else {"error": "no results"}
    res["exit"] = p.returncode
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--venv-python", required=True)
    ap.add_argument("--upstream", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--only", choices=["main", "escape", "mutant"])
    a = ap.parse_args()
    if os.path.exists(a.work):
        shutil.rmtree(a.work)
    os.makedirs(a.work)
    report = {}
    for name in ["escape", "mutant", "main"]:
        if a.only and a.only != name:
            continue
        report[name] = (scenario_main(a, a.work) if name == "main"
                        else scenario_escape(a, a.work, mutant=(name == "mutant")))
    json.dump(report, open(os.path.join(a.work, "report.json"), "w"), indent=1, default=str)
    print(json.dumps(report, indent=1, default=str))


if __name__ == "__main__":
    main()
