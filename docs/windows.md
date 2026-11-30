# Windows GUI preview

The native desktop app is an early implementation. It uses the same identity, image, chip/layout, two-backup, staging and commit gates as the CLI. No plug is written merely by opening the app or building firmware. The Windows build, native regression suite and source/packaged launch checks passed in [this build](https://github.com/porcuswine/wion2wemo/actions/runs/46527087512). Download the `WiOn2WeMo-Windows-preview` artifact there. Actual Windows-to-plug hardware operation and real WSL builds still need a live test.

## Run

With Python 3.10+ and Tkinter installed on Windows:

```powershell
python gui.py
```

A packaged `WiOn2WeMo.exe` can be built using the manual **Windows GUI build** GitHub Actions workflow, or locally as below. The executable contains Python/Tk, not Wi-Fi credentials or firmware. It is unsigned; a first version may trigger Windows reputation prompts. Do not disable system protections globally.

## Firmware builds

The GUI currently builds through the default WSL2 distribution. Install Python 3.10+ and Git there, enable Docker Desktop's WSL integration, and verify `docker info` works inside that distribution. The app does not install or alter WSL, Docker, Wi-Fi, router rules or adapters.

Choose a new private kit folder on a local Windows drive. Windows ACLs restrict it to the current user (plus any existing SYSTEM/Administrators rules); the app rejects extra allowed identities. Native Windows discovery and flashing avoid relying on WSL's UDP networking. Allow the app's UDP8900 replies on the appropriate private network if Windows Firewall asks.

The build worker receives Wi-Fi credentials through standard input, not command arguments, logs or environment variables. It builds privately under Linux `~/.local/share/wion2wemo`, uses offline credential-bearing compilations, then copies only the validated profile and three images to the protected Windows kit. Full Linux source/logs remain private for recovery. Docker is still a requirement for new builds. Existing validated kits can be opened without a new build.

## Guided steps

1. Connect Windows to the factory plug hotspot. Select the physical model, click **Identify**, and review the station MAC candidate against that device.
2. Reconnect Windows to internet access. Enter target Wi-Fi/password twice, choose a new kit and separate backup path, then **Build images**. A second disk is preferable for recovery.
3. Reconnect to the factory plug, empty every outlet, check the confirmation and click **Install loader**. This changes firmware. Wait for completion.
4. Connect Windows to a network reaching the destination Wi-Fi. Find the plug in the router by its station MAC, enter that verified IP/hostname, confirm outlets remain empty and click **Finish / verify**.
5. Check button, relay and OFF after cold power-up. Echo discovery/control separately requires compatible hardware and permitted peer traffic.

The UI remains responsive during operations and blocks closing while an operation runs. It does not automatically retry writes. **Open kit** uses saved journals: any attempted factory upload prevents another loader upload; a recorded boot-commit attempt permits verification only. Other interrupted/staged states stop for manual inspection. Never delete journals to bypass these checks.

Recovery backups are after loader installation, not pristine factory images. A failed boot transition can require wired recovery. This app has no factory-restoration button.

## Build the executable on Windows

```powershell
python -m pip install pyinstaller==6.22.3
python -m unittest discover -s . -p "test_*.py"
python -m PyInstaller --noconfirm --onedir --windowed --name WiOn2WeMo --add-data "build_worker.py:." --add-data "prepare.py:." --add-data "wion_flash.py:." --add-data "private_files.py:." --add-data "bridge.h:." --add-data "link_bridge.py:." gui.py
.\dist\WiOn2WeMo\WiOn2WeMo.exe --smoke-test
```

Distribute the entire `dist/WiOn2WeMo` folder, or its ZIP. Do not package a private kit, build cache, credentials or recovery dumps. Package/smoke tests do not establish live flashing or WSL build compatibility; those require a separate end-to-end Windows test.
