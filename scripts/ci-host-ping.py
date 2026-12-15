"""Start the registry program the way a browser does and send it one "ping".

Usage: python scripts/ci-host-ping.py firefox|chrome

Reads the browser registration that "compound-registry setup" wrote for the
current user (the manifest in the browser's NativeMessagingHosts folder),
starts the program it names with the arguments that browser passes, and sends
one framed request. Prints the answer and ends with 1 when it is not "ok".
Used by the macOS workflow; it changes nothing.
"""

from __future__ import annotations

import json
import struct
import subprocess
import sys
from pathlib import Path

from compound_registry import install_host, protocol


def main(browser: str) -> int:
    target = install_host.default_target()
    manifest_path = target.chrome_manifest_path if browser == "chrome" else target.manifest_path
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    print(f"{browser} manifest: {manifest_path}")
    print(f"program: {manifest['path']}")
    if browser == "chrome":
        arguments = [manifest["allowed_origins"][0]]
    else:
        arguments = [str(manifest_path), manifest["allowed_extensions"][0]]
    body = json.dumps({"id": 1, "v": protocol.PROTOCOL_VERSION, "op": "ping",
                       "params": {}}).encode("utf-8")
    done = subprocess.run([manifest["path"], *arguments],
                          input=struct.pack("=I", len(body)) + body,
                          capture_output=True, timeout=120, check=False)
    if done.stderr:
        print(done.stderr.decode("utf-8", "replace"))
    data = done.stdout
    if len(data) < 4:
        print(f"no answer (exit code {done.returncode})")
        return 1
    (size,) = struct.unpack_from("=I", data)
    answer = json.loads(data[4:4 + size])
    print(json.dumps(answer, indent=2)[:3000])
    return 0 if answer.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
