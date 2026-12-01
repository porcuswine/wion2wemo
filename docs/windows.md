# Windows app preview

The main **Convert a plug** screen is an automatic workflow. You provide the physical model, target Wi-Fi/password and empty-outlet confirmation; the app handles factory Wi-Fi, stock network setup, image building, device discovery and flashing. You do not need to switch networks manually or look up an address. **Advanced / recovery** retains the separate steps for troubleshooting.

This automatic radio workflow is implemented and covered by mocked orchestration tests. Windows executable/launch tests and native API structure/firewall checks run in CI. Actual Windows Wi-Fi hardware and the complete WSL-to-plug path still need a live test; do not treat a packaged executable as that validation.

## Before starting

- Windows x64 with an enabled Wi-Fi adapter. Accept the app's administrator prompt so it can temporarily address a factory network and receive setup replies. Windows may also require location access for desktop Wi-Fi scanning.
- The default WSL2 distribution needs Python3.10+, Git and working Docker Desktop integration with Linux containers. The app checks this before changing the plug. Firmware compilation still needs this build runtime; it is not bundled in the ZIP.
- The target network must support the plug's2.4GHz/WPA2 connection and permit local devices to communicate. Client isolation can block provisioning follow-up and flashing. The app does not change router isolation or firewall policy.
- Keep every outlet empty and leave the plug powered until the app finishes.

## Convert

1. Extract the entire app ZIP and open **WiOn2WeMo.exe**. Click **Find plug**. The app scans factory `ECO-…` hotspots, connects, reads the exact identity/version and returns the computer to its original connection. If several plugs appear, choose one and click Find again.
2. Review the plug, choose the model from its physical label, enter a plug name and target Wi-Fi/password twice, and choose a new private kit folder and a separate recovery location. Prefer another disk for the second copy.
3. Confirm empty outlets and click **Connect, build and flash**. The app validates target-network credentials, builds images on the original connection, reconnects to the factory hotspot, provisions only the stock Wi-Fi fields, joins the target network and finds the exact stock plug. It then installs the checked loader, finds it automatically, verifies recovery copies, installs Tasmota and authenticates the final identity. It restores the computer connection afterward.
4. With outlets still empty, test the physical button and OFF after a cold power-up. Echo control separately needs a compatible Echo and permitted local traffic.

Temporary Windows Wi-Fi profiles and any temporary factory address are removed when safe. A narrowly scoped app-only UDP reply rule covers Wireless/LocalSubnet ports8900/49194 during the operation; only that rule is removed afterward. Existing profiles, default firewall policy and router settings are preserved. Credentials go into Windows' normal protected profile storage and the private build kit; they are not passed in command arguments or written to GUI logs.

Both loader and final firmware announce their address only in response to a fresh nonce, with a per-device HMAC signature. The app verifies that signature and MAC before sending HTTP credentials. No subnet-wide authenticated HTTP scan is used.

## Plug name

The plug name becomes its Tasmota device and friendly/WeMo name. A lowercase network hostname is derived with a unique suffix from the plug MAC: `Patio Lights` becomes `patio-lights-000001` for a plug ending in `00:00:01`. The app previews it after identifying the plug. Names allow up to31 UTF-8 bytes; blank/control-character names are rejected before network changes. Hostnames use letters, digits and hyphens, up to31 characters. Router labels and already-discovered Alexa names may remain cached; router/DNS support determines hostname resolution.

## Build runtime and recovery

The WSL worker receives Wi-Fi credentials on standard input, builds privately under Linux `~/.local/share/wion2wemo`, and compiles actual credential-bearing images with Docker networking disabled. It exports only the validated profile and three images into the restricted Windows kit. Full Linux source/logs remain private. Optional CLI caches reuse public dependencies without copying prior device settings or firmware.

The app blocks closing during an operation and never automatically retries a firmware write. Existing journals record attempted uploads and boot commits. **Advanced / recovery → Open kit** prevents repeating factory uploads; a recorded boot commit permits verification only. Interrupted/staged results require inspection, not deletion of journals or blind retries.

Recovery copies are **post-loader**, not pristine factory images. A failed boot transition may require wired recovery. Factory-restoration research is separate and has no button in the GUI.

## Recover a factory address change without rebuilding

If building completed but stock provisioning/discovery stopped before the loader, keep the original kit. In Advanced / recovery, Open kit, enter the current **Factory address**, then choose **Check factory address for open kit**. This sends discovery only and verifies the exact kit identity, firmware and either the previously reviewed factory MAC or the destination station MAC. It updates only saved stock host/MAC; existing images remain unchanged.

The check refuses any journal containing START, upload, commit or unknown phases. A GUI attempt flag from a pre-START identity rejection may be cleared only after this explicit fresh check; the previous flag and selected observed identity are preserved in a separate receipt. Journals are never removed. After a successful check, Install loader is a separate user action. Keep the computer on a network reaching the checked address. Once installed, connect to the target network, enter its actual authenticated loader address and use Finish / verify. Do not use `pending.invalid` or treat the stock address as proven loader reachability.

## Build or run from source

```powershell
python gui.py
```

Use an administrator terminal for source-mode automatic networking. The packaged executable requests elevation itself.

```powershell
python -m pip install pyinstaller==6.22.3
python -m unittest discover -s . -p "test_*.py"
python -m PyInstaller --noconfirm --onedir --windowed --uac-admin --name WiOn2WeMo --add-data "build_worker.py:." --add-data "prepare.py:." --add-data "plug_name.py:." --add-data "wion_flash.py:." --add-data "private_files.py:." --add-data "bridge.h:." --add-data "device_discovery.h:." --add-data "link_bridge.py:." gui.py
.\dist\WiOn2WeMo\WiOn2WeMo.exe --smoke-test
```

The manual **Windows GUI build** GitHub Actions workflow produces the entire `WiOn2WeMo-Windows-preview` artifact and a separate empty-window screenshot for visual checks. Distribute the entire extracted app folder. It contains Python/Tk and build sources, not private firmware/keys. The preview is unsigned. Package/launch checks do not establish live network/flashing compatibility.

API references: [Native Wi-Fi](https://learn.microsoft.com/en-us/windows/win32/api/wlanapi/nf-wlanapi-wlanconnect), [per-user profiles](https://learn.microsoft.com/en-us/windows/win32/api/wlanapi/nf-wlanapi-wlansetprofile), [temporary IPv4 addressing](https://learn.microsoft.com/en-us/windows/win32/api/iphlpapi/nf-iphlpapi-addipaddress).
