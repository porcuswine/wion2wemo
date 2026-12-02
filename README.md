# wion2wemo

Convert supported WiOn smart plugs to local control over Wi-Fi, without opening them. The self-contained Windows app installs Tasmota with WeMo emulation, allowing compatible Amazon Echo devices to control the plugs without Home Assistant or the WiOn cloud.

**v0.2.6: plug web login in the app.** Plug web access shows the completed plug’s saved address, admin username and masked generated password, with Show/Copy and Open web page controls. Existing saved kits work too; firmware is unchanged. Download the tested [Windows app v0.2.6](https://github.com/porcuswine/wion2wemo/releases/tag/v0.2.6).

Optional saved Wi-Fi uses Windows Credential Manager, so you can reuse one target network across plugs and app launches or forget it from the app. Firmware is unchanged from the physically tested v0.2.2 build. Earlier v0.2.0/v0.2.1 downloads remain withdrawn after a Defender report; leave protections enabled.

The converter uses the factory updater to install a temporary loader, verifies recovery backups, then installs Tasmota. It is separate from Tuya-Convert and from ESPHome's native OTA updater.

## Supported hardware and status

- Live-tested: **WiOn RC-031W, factory firmware 1.6.3, ESP8266EX, 1 MiB flash** → Tasmota 16.0.0 lite. Physical button, direct WeMo on/off, destination Wi-Fi reconnect and OFF after cold power-up passed.
- Live-tested: **WiOn SP-048W, factory firmware 1.6.3, ESP8266EX, 1 MiB flash** → Tasmota 16.0.0 lite using the packaged staged commands. Physical button, direct WeMo on/off, destination reconnect and OFF after cold power-up passed.
- v0.2.2 generic prebuilt firmware: live Windows conversion from an already-connected stock SP-048W passed, including app verification, physical button, direct WeMo on/off and OFF after cold power-up. A continuous factory-hotspot-to-finish test, the new generic indoor firmware and actual Echo voice control remain untested with this release.
- Relay GPIO15, button GPIO13; outlet OFF at startup. Other models, versions, flash layouts and ESP8285 variants are unsupported.
- Alexa discovery/control requires a compatible Echo and permitted local peer traffic. Client isolation can block control. The program does not change router, firewall, HA or Alexa configuration.

Keep all outlets empty during conversion and hardware checks. Backups are taken **after** installing the loader, not before any modification. A failed boot transition may require wired recovery.

Local development on `saved-plugs-local` adds a Windows Credential Manager-backed Saved plugs library. It is unpublished and does not change the firmware or add an upgrade feature.

## Windows desktop app

v0.2.3 adds optional **Save Wi-Fi on this PC** / **Forget saved Wi-Fi**, backed by Windows Credential Manager. Saved details fill in on launch and remain ready between plugs. Each successful automatic conversion gets fresh default recovery paths. Firmware is unchanged from v0.2.2.

The [Windows app](docs/windows.md) is self-contained: run the executable, find the plug, enter its name and target Wi-Fi, then Convert. Prebuilt firmware and Python/Tk are included. No WSL, Docker, Python/Git installation, runtime compilation or internet image download is required. The outdoor connected-stock path is physically verified; the advanced tab retains checked recovery controls.

## Legacy command-line setup

```bash
python3 wion_flash.py setup
```

The guided command identifies the plug, asks for target Wi-Fi (password hidden and repeated), builds and validates all three images, then flashes the loader and Tasmota. It asks you to switch computer networks when needed and enter the loader address from your router, matched by station MAC. It keeps running through those handoffs; it does not change Wi-Fi automatically. Python, Git and running Docker must already be installed.

The earlier `setup` orchestrator also completed a live conversion from stock firmware already on its target network. This does not validate the new prebuilt Windows firmware or its complete radio workflow. You confirm the physical model, station identity and empty outlets before writes. Private images, keys and two verified recovery copies stay outside the checkout. Prefer a second disk for the second copy. If a step fails, it stops without retrying; inspect the kit and journal and use the documented `resume` procedure when appropriate. Do not restart `setup` on a plug whose loader is already installed.

## Developer CLI requirements and workflow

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

Offline tests cover image integrity/size/banks, AP/station identity, stale handshake replies, timeout-without-upload, backup integrity/privacy, backup-before-commit ordering, loader-only handoff and no-network dry runs. Tests never flash a device.
