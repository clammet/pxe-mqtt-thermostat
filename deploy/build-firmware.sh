#!/bin/sh
set -eu

if ! command -v idf.py >/dev/null 2>&1; then
    echo "Activate the ESP-IDF 5.5 environment before building the thermostat package" >&2
    exit 1
fi

cd "$(dirname "$0")/../firmware"
IDF_TARGET=esp32c3 idf.py -B build/package -D SDKCONFIG=build/package/sdkconfig build >&2
