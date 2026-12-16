`egress/` is mounted read-only into both VoiceStudio subcontainers:

- `netjail.py` runs VoiceStudio in a network namespace that has only loopback,
  relays inbound connections to it, and relays its proxy traffic to
- `egress_proxy.py`, which admits `CONNECT` to `huggingface.co` and `hf.co`
  (and their subdomains) on port 443 only.

Both are standard-library Python, run with the image's `python3 -I`.
