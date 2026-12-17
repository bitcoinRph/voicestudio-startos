`egress/` is mounted read-only into both VoiceStudio subcontainers:

- `netjail.py` runs VoiceStudio with no outbound network route, relays inbound
  connections from `127.0.0.2`, and relays HTTPS to the proxy socket.
- `egress_proxy.py` admits `CONNECT` to `huggingface.co` and `hf.co`
  (and their subdomains) on port 443 only when TLS SNI matches the tunnel host.
  It cannot inspect encrypted HTTP headers or files from allowed hosts.

Both are standard-library Python, run with the pinned image's `python3 -I`.
