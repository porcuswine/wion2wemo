# wion2wemo

Convert reviewed factory WiOn ESP8266 plugs to a small Tasmota build with local WeMo emulation. Home Assistant is not required.

The converter uses the factory updater to install a temporary loader, verifies recovery backups, then installs Tasmota. It is separate from Tuya-Convert and from ESPHome's native OTA updater.

## Supported hardware and status

- Live-tested: **WiOn RC-031W, factory firmware 1.6.3, ESP8266EX, 1 MiB flash** → Tasmota 16.0.0 lite. Physical button, direct WeMo on/off, destination Wi-Fi reconnect and OFF after cold power-up passed.
- The related **SP-048W/1.6.3** uses the reviewed mapping and earlier loader transition; this packaged direct-to-Tasmota path has not been separately live-tested on it.
- Relay GPIO15, button GPIO13; outlet OFF at startup. Other models, versions, flash layouts and ESP8285 variants are unsupported.
- Alexa discovery/control requires a compatible Echo and permitted local peer traffic. Client isolation can block control. The program does not change router, firewall, HA or Alexa configuration.

Keep all outlets empty during conversion and hardware checks. Backups are taken **after** installing the loader, not before any modification. A failed boot transition may require wired recovery.

## Requirements and workflow

The flasher uses Python 3.10+ on macOS or Linux, with standard-library modules only. Preparing images also needs Git, Docker and internet access for public dependencies. The pinned build image is linux/amd64; Apple Silicon may use Docker emulation.

1. Read factory identity with `inspect`.
2. Build a private device kit with `prepare`, entering the destination SSID and hidden password.
3. Validate with `check` and review a dry-run.
4. Run write-enabled `convert`, or `convert --loader-only` followed by `resume` for a network handoff.
5. Physically verify button, outlet and cold-power behavior.

```bash
python3 wion_flash.py --help
python3 wion_flash.py inspect --host 192.168.4.1
```

`192.168.4.1` is the usual factory setup address. The computer must be connected to that hotspot or otherwise able to reach the plug. The program does not change computer Wi-Fi or provision the stock Wi-Fi settings.

**[Firmware build instructions](docs/building.md)** · **[Conversion and network handoff](docs/conversion.md)**

Private kits contain credentials, generated keys, firmware and recovery dumps. Keep them outside this Git checkout. They are not shipped here. Test addresses/MACs are synthetic fixtures, not deployment settings.

## Tests

```bash
python3 -m unittest discover -s . -p 'test_*.py' -v
```

Eighteen offline tests cover image integrity/size/banks, AP/station identity, stale handshake replies, timeout-without-upload, backup integrity/privacy, backup-before-commit ordering, loader-only handoff and no-network dry runs. Tests never flash a device.
