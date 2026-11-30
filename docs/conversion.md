# Converting a factory plug

Use a kit built for the exact model/device/version. Keep every outlet empty and power stable.

## Dry-run

```bash
python3 wion_flash.py convert \
  --package "$HOME/.local/share/wion2wemo/plug-kit" \
  --backup "$HOME/.local/share/wion2wemo/recovery/after-loader.bin" \
  --second-backup /PATH/TO/SECOND/COPY/after-loader.bin
```

Without `--write`, this validates locally and opens no network connection. Backup paths must be new and different; a second disk/independently protected location is preferable. Two paths on one disk are not independent disaster recovery.

## Factory-hotspot handoff

```bash
python3 wion_flash.py convert \
  --package "$HOME/.local/share/wion2wemo/plug-kit" \
  --backup "$HOME/.local/share/wion2wemo/recovery/after-loader.bin" \
  --second-backup /PATH/TO/SECOND/COPY/after-loader.bin \
  --write --outlets-empty --loader-only
```

The converter checks live factory MAC/version/identity before installing a correctly linked loader. An explicitly rejected bank selects the other bank image. Stale/uncorrelated replies are ignored within the request window; only matching acceptance permits payload transfer. Timeout or ambiguous completion stops without automatic upload retry.

`--loader-only` ends at `loader_installed_pause`. The loader joins the destination Wi-Fi compiled into the kit. Backup, Tasmota staging and boot commit have not happened yet.

Reconnect the computer to a network that reaches the loader. Identify it by the intended station MAC and correct the kit's `target_host` to the verified address. Use Vim for terminal editing. Preserve keys/MACs/hashes; replace `pending.invalid` before resuming.

## Finish on the destination network

```bash
python3 wion_flash.py resume \
  --package "$HOME/.local/share/wion2wemo/plug-kit" \
  --backup "$HOME/.local/share/wion2wemo/recovery/after-loader.bin" \
  --second-backup /PATH/TO/SECOND/COPY/after-loader.bin \
  --write --outlets-empty
```

`resume` never calls the factory updater. It authenticates the loader; checks actual chip/flash/MAC/layout; downloads the full1MiB flash; and verifies two copies against the device digest. The backed-up active loader must also match the prepared image.

The backup is **after loader installation**, with the inactive factory bank already changed. It is not pristine pre-conversion flash.

Only then does the program stage/hash-check Tasmota, commit boot sector0 last, and wait for authenticated Tasmota MAC/IP readback. It refuses automatic resume of an already-staged image. Journals retain phase boundaries for interrupted-result inspection.

If both networks are already reachable with no adapter handoff, omit `--loader-only` from write-enabled `convert` to run these same gates continuously.

## Verify

Initial name: **WiOn WeMo Plug**. Web username: `admin`; password: generated `web_password` in the private profile. The program does not operate the outlet for tests or change router/HA/Alexa configuration.

With an empty outlet, verify physical button, relay control and OFF after cold power-up. Echo/WeMo needs a compatible Echo and local peer access; client isolation can block control after discovery.

On failure, inspect journal and actual device state before another action. Do not repeat stock upload if the loader may already be running. Its private profile contains recovery-AP credentials if destination Wi-Fi fails. Network interruptions before staging can be addressed before `resume`; interrupted boot commit may require wired recovery.
