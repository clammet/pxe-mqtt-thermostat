#!/bin/sh
set -eu
version=${1:-0.1.0}
case "$version" in
    ""|*[!a-zA-Z0-9.+~-]*) echo "Invalid release version" >&2; exit 2 ;;
esac

cd "$(dirname "$0")/.."
sh deploy/build-firmware.sh
python3 - "$version" <<'PY'
import gzip
import hashlib
import io
import os
from pathlib import Path
import sys
import tarfile
import tempfile

package = "pxe-mqtt-thermostat"
prefix = f"usr/local/lib/{package}"
inputs = [
    (Path(f"deploy/{package}.openrc"), f"etc/init.d/{package}", 0o755),
    (Path("LICENSE"), f"{prefix}/LICENSE", 0o644),
    (Path("firmware/version.txt"), f"{prefix}/pxe_mqtt_thermostat/firmware.version", 0o644),
    (Path("firmware/build/package/pxe_mqtt_thermostat.bin"), f"{prefix}/pxe_mqtt_thermostat/firmware.bin", 0o644),
    *((source, f"{prefix}/{source}", 0o644) for source in sorted(Path("pxe_mqtt_thermostat").glob("*.py"))),
]
output = Path("dist") / f"{package}-{sys.argv[1]}-alpine.tar.gz"
output.parent.mkdir(exist_ok=True)

with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as pending:
    temporary = Path(pending.name)
    try:
        with gzip.GzipFile(fileobj=pending, filename="", mode="wb", mtime=0) as compressed:
            with tarfile.open(fileobj=compressed, mode="w", format=tarfile.USTAR_FORMAT) as bundle:
                for source, name, mode in inputs:
                    contents = source.read_bytes()
                    member = tarfile.TarInfo(name)
                    member.size = len(contents)
                    member.mode = mode
                    bundle.addfile(member, io.BytesIO(contents))
        pending.flush()
        os.fchmod(pending.fileno(), 0o644)
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
print(f"{hashlib.sha256(output.read_bytes()).hexdigest()}  {output}")
PY
