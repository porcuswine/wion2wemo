# Building the firmware images

`prepare` builds three device-specific images: a loader for each factory bank and a complete small Tasmota image. There are no ready-made binaries here: the images embed destination Wi-Fi settings, unique keys and a selected station MAC.

## Tools and pinned sources

Install Python 3.10+, Git and Docker on macOS/Linux, and start Docker. Allow at least 2 GiB for the build container and sufficient disk space for source/toolchains. The first build downloads public dependencies; actual credential-bearing compilations run offline.

- Tasmota `v16.0.0`, commit `1c2173927cdf1be61759bcc3b064b9511a18e5d7`.
- ESPHome container `ghcr.io/esphome/esphome@sha256:4a918585150e95e7675be84a347384ff308fde1bd32d0e4472666e1252cc0e8f`, `linux/amd64`.
- Framework/toolchain paths are explicitly checked by `link_bridge.py`.

A Home Assistant installation is not required.

For an interactive build-and-flash session, run `python3 wion_flash.py setup`. The steps below remain available for separate builds and recovery.

## Identify the plug

```bash
python3 wion_flash.py inspect --host 192.168.4.1
```

Use its actual model label and reported version/identity. In the reviewed factory-AP case, an interface MAC starting `3a:2b:78` corresponds to a station address starting `38:2b:78`. The inspector labels this as a `station_mac_candidate`; review the physical identity rather than treating it as a universal rule. `--mac` selects the destination station identity; `--stock-mac` supplies the separately observed factory-interface MAC. On an already provisioned device these normally match, so `--stock-mac` can be omitted.

Choose a 2.4 GHz/WPA2-compatible destination network. Prefer a verified DHCP reservation. Do not reuse another appliance's address. If the destination address is unknown, use `pending.invalid` for a loader-only handoff and replace it before `resume`.

## Build a private kit

Replace uppercase arguments with the inspected values; do not use source-code test fixture MACs.

```bash
python3 wion_flash.py prepare \
  --directory "$HOME/.local/share/wion2wemo/plug-kit" \
  --model RC-031W \
  --mac DESTINATION_STATION_MAC \
  --stock-mac ADVERTISED_FACTORY_MAC \
  --stock-host 192.168.4.1 \
  --target-host pending.invalid
```

Optional `--name "Patio Lights"` sets the friendly/device name and derives a unique hostname. Omit it to retain the historical default names.

The builder prompts for destination SSID and twice for its password with terminal echo hidden. `--ssid "NETWORK_NAME"` optionally supplies the SSID. There is no password command-line argument; run interactively for hidden entry.

For a provisioned plug, use its actual current address for `--stock-host` and the verified destination address for `--target-host`. Use `--model SP-048W` only for that hardware. Both reviewed models have passed the packaged staged conversion; the `setup` orchestration remains offline-tested.

An optional `--cache /PATH/TO/ESPHOME_CACHE` reuses a suitable writable dependency cache. Do not change permissions on shared/read-only caches just to force a build. The PlatformIO core cache stays package-local. `--tasmota-cache /TRUSTED/PRIOR/Tasmota/.platformio` can seed only public `packages` and `platforms` into the new kit to avoid repeating downloads; old settings, headers and firmware are not copied. Both cache options are also accepted by `setup`. Use caches from a trusted matching build.

## Build pipeline and formats

1. Generate loader YAML, MAC-preservation header and placeholder credentials.
2. Compile the placeholder loader while downloading public dependencies.
3. Clone/check pinned Tasmota, patch station MAC preservation and compile a placeholder small build for its public dependencies.
4. Only after public downloads finish, write real network settings and unique loader/web/recovery keys.
5. Recompile actual images with Docker networking disabled, non-root execution, read-only root filesystem, no capabilities and bounded CPU/memory.
6. Relink both loader banks and package validated images with an owner-only profile.

The loader IROM VMAs are **`0x40201010`** for slot1 and **`0x40281010`** for slot2. These are separately linked images, not one binary with a changed marker. `link_bridge.py` creates each EA factory image, writes its bank marker/SDK CRC and checks the linked symbol. The flasher independently validates inner segments/XOR and outer SDK CRC.

Final Tasmota contains eboot at offset0 and its application at `0x1000`, DOUT/1MiB flash. It must fit the factory staging limit **`0x7b000` bytes (503,808)**. Reviewed builds are approximately 483 KB; size varies with settings. A larger regular native-OTA image may not fit and is rejected. Complete-image CRC checks support the reviewed Arduino boot-padding and app-metadata formats.

The build retains WeMo, web administration, GPIO15 relay, GPIO13 button and OFF-at-boot. It omits Hue emulation, rules, timers and sunrise scheduling to fit the slot. If adding features in `prepare.py`, keep the size/integrity checks and both MAC/GPIO patches; do not substitute a generic binary.

## Validate and retain outputs

```bash
python3 wion_flash.py check \
  --package "$HOME/.local/share/wion2wemo/plug-kit"
```

| Output | Purpose |
|---|---|
| `bridge-user1.bin`, `bridge-user2.bin` | Correctly linked factory-bank loaders |
| `tasmota.bin` | Complete small eboot/application image |
| `profile-private.json` | Device identity, addresses, keys and image hashes |
| `secrets.yaml`, generated headers | Private build inputs |
| Source/cache/build logs | Private reproducibility/troubleshooting artifacts |

Keep the entire kit private, outside the checkout. Binaries contain credentials too. Rebuild a new kit for another device/network; editing a profile does not change values compiled into its images.

Preparation and `check` do not contact or flash the plug. Continue with [conversion](conversion.md).
