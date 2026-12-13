#!/bin/sh
set -eu

version=${1:-0.1.0}
case "$version" in
    [0-9]*) ;;
    *) echo "Expected a Debian package version starting with a digit" >&2; exit 2 ;;
esac
case "$version" in
    *[!a-zA-Z0-9.+~-]*) echo "Invalid version characters" >&2; exit 2 ;;
esac

cd "$(dirname "$0")/.."
sh deploy/build-firmware.sh
package=pxe-mqtt-thermostat
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
chmod 0755 "$stage"

install -d -m 0755 "$stage/DEBIAN" "$stage/usr/lib/python3/dist-packages/pxe_mqtt_thermostat" \
    "$stage/usr/lib/systemd/system" "$stage/usr/lib/sysusers.d" "$stage/usr/share/doc/$package"
install -m 0644 pxe_mqtt_thermostat/*.py "$stage/usr/lib/python3/dist-packages/pxe_mqtt_thermostat/"
install -m 0644 firmware/version.txt "$stage/usr/lib/python3/dist-packages/pxe_mqtt_thermostat/firmware.version"
install -m 0644 firmware/build/package/pxe_mqtt_thermostat.bin "$stage/usr/lib/python3/dist-packages/pxe_mqtt_thermostat/firmware.bin"
install -m 0644 "deploy/$package.service" "$stage/usr/lib/systemd/system/"
install -m 0644 "deploy/$package.sysusers" "$stage/usr/lib/sysusers.d/$package.conf"
install -m 0644 deploy/config.toml.example "$stage/usr/share/doc/$package/"
install -m 0644 LICENSE "$stage/usr/share/doc/$package/copyright"

cat > "$stage/DEBIAN/control" <<CONTROL
Package: $package
Version: $version
Section: misc
Priority: optional
Architecture: all
Depends: python3 (>= 3.11), python3-paho-mqtt (>= 1.6.1), python3-serial (>= 3.5), systemd, tzdata
Maintainer: PXE MQTT Thermostat contributors
Description: MQTT thermostat and USB valve controller for Raspberry Pi
 Publishes Home Assistant MQTT discovery and drives an ESP32-C3 valve
 controller over USB using room temperature feedback and a daily schedule.
CONTROL

cat > "$stage/DEBIAN/postinst" <<'POSTINST'
#!/bin/sh
set -e
if [ "$1" = configure ]; then
    systemd-sysusers pxe-mqtt-thermostat.conf
    if [ -n "${2:-}" ] && [ -d /run/systemd/system ]; then
        systemctl daemon-reload || true
        if systemctl is-active --quiet pxe-mqtt-thermostat.service; then
            deb-systemd-invoke restart pxe-mqtt-thermostat.service || true
        fi
    fi
fi
POSTINST
chmod 0755 "$stage/DEBIAN/postinst"

mkdir -p dist
dpkg-deb --root-owner-group --build "$stage" "dist/${package}_${version}_all.deb"
