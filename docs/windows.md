# Windows app — prebuilt firmware

**v0.2.7 adds Saved plugs.** Store each plug’s web login in Windows Credential Manager, then reopen it by name without choosing kit folders. It retains the masked web-access panel from v0.2.6. Firmware is unchanged. [Download v0.2.7](https://github.com/porcuswine/wion2wemo/releases/tag/v0.2.7).

The app retains optional saved Wi-Fi in Windows Credential Manager. Earlier previews remain withdrawn after the Defender report; hosted scans are not universal antivirus clearance. Keep protections enabled.

Download **WiOn2WeMo.exe** and run it. Python, WSL, Docker, Git and an internet download are **not required**. The executable includes its runtime and the reviewed firmware. It is an unsigned preview; Windows may ask you to allow it to run. Administrator permission is used for temporary Wi-Fi addressing and a narrow local UDP reply rule. Windows may also require location access to scan Wi-Fi.

## Saved plugs library

Open **Saved plugs…** beside Plug web access to manage logins saved for your Windows account on this PC.

Use **Save to library** in a completed plug’s web-access panel, or **Import saved kit…** in Saved plugs. Saving is explicit. Each plug gets a separate current-user Windows Credential Manager entry keyed by station MAC, containing its saved name, address, username and password. There is no plaintext library/index or non-Windows credential fallback. The existing Wi-Fi credential is separate.

The library lists plug names, MACs and saved addresses. **Open login…** retrieves the selected login without needing its kit again. **Edit saved details…** updates only this PC’s saved name, private IP, username or password: it does not change settings on the plug. **Forget** removes only that entry; recovery kits and device firmware remain untouched. Keep recovery kits separately, even after saving logins. The saved address can become stale after DHCP changes.

Saving to the library is separate from conversion. Existing converted plugs need no reflashing: import their completed private kits or use Save to library in Plug web access.

## Convert a plug

1. Power a supported factory RC-031W or SP-048W running1.6.3, with every outlet empty. Click **Find plug**. Select one if several plugs appear. If the setup hotspot is no longer visible after Wi-Fi setup, enter its target Wi-Fi name/password before clicking Find plug; the app searches that network too. A stock plug already on that network can be converted without resetting it or repeating network setup.
2. Choose the model printed on its label. Enter a **Plug name**, target2.4GHz WPA2 Wi-Fi name and password twice.
3. Confirm empty outlets and press **Convert plug**. Leave it powered and wait for completion. The app connects to the plug and target network automatically, prepares settings locally, verifies identity/images and recovery copies, installs firmware, authenticates the final plug and restores the computer connection.
4. Test the physical button and OFF after a cold power-up with outlets still empty. Compatible Echo discovery/control requires local network communication.

The network must allow devices to communicate. Guest/client isolation can prevent discovery and Alexa control. The app does not change router rules. The initial stock network discovery check happens before any firmware upload; it stops with an explanation if the plug cannot be reached. Network changes may leave a stock plug on the selected network even if later discovery fails.

## Remember Wi-Fi for more plugs

Enter the target Wi-Fi name and password twice, then click **Save Wi-Fi on this PC**. Saving is optional. The app remembers one network in Windows Credential Manager for the current Windows account on this PC, fills it in next launch, and keeps it ready between conversions. Saving again replaces that one saved network. Edited details are saved only when you click Save again.

**Forget saved Wi-Fi** removes the saved entry and clears the form. It does not erase existing private plug kits/recovery files, which already contain the settings needed for recovery. No plaintext preferences file or cloud upload is added. If Windows cannot read or save credentials, the app reports that and you can still enter them manually. Source runs on other operating systems do not offer persistent saving.

After a successful automatic conversion, the app creates fresh default kit/backup paths for the next plug and resets the empty-outlet confirmation. Custom paths in Advanced are preserved and must be changed manually before another conversion.

## Open the plug’s web page

After a successful conversion, **Plug web access** opens automatically. It shows the plug name, station MAC, expected hostname, last verified IP address, username **admin**, and the generated web password. The password starts masked; use **Show password** or **Copy password** when signing in. **Open plug web page** opens only the address, without sending credentials in the URL.

Use the **Plug web access…** button near the top of the app to return to the last completed plug, even after the conversion form resets for the next one. After restarting the app, choose **Open saved plug…** in that panel and select the plug’s original private kit folder. You can also open a kit through Advanced/recovery, then use Plug web access. Reading these details does not scan Wi-Fi, change settings or repeat conversion.

The login password is separate from the Wi-Fi password. Keep it and the recovery kit private. Copy is explicit; clipboard history or sync may retain copied text. The saved IP can change after reconnecting: if it no longer opens, use the router’s current IP for the matching station MAC. Kits without a recorded final verification show the saved login but do not offer an unverified address to open.

## Names and recovery

A friendly name becomes its Tasmota/WeMo name. `Patio Lights` becomes a network hostname such as `patio-lights-000001`, including the plug suffix to distinguish devices. Names allow31 UTF-8 bytes; the app previews the safe hostname. Existing router or Alexa labels may be cached. Hostname resolution depends on network DNS.

The two supported models currently share the same firmware templates, relay/button pins and flash layout. The selection records a model tag; switching between these two choices does not select different control logic. It does not establish compatibility with any other model or firmware.

Private settings and two post-loader recovery copies are stored automatically under the current Windows user's profile. They contain credentials; keep them private. Two copies on one computer do not protect against disk loss. **Advanced / recovery** allows choosing separate locations, including another disk, and opening an existing kit. Never erase journals to restart a firmware upload. An interrupted boot transition can require wired recovery.

For an address change before upload: open the kit near the top of Advanced, enter the current Factory address, then use **Check factory address for open kit**. This sends discovery only and validates exact identity, version and the reviewed MAC. Any journal START/upload/commit/unknown event prevents restarting factory installation. A checked pre-START rejection can be recovered while preserving its history. Install loader remains a separate explicit action. This is a troubleshooting feature; normal conversion requires no address entry.

## How the self-contained version works

Maintainers build the two bank-specific loaders and small Tasmota once using [the release builder](building.md). Shipped templates contain a reserved zero-configuration block, not personal credentials. On the user's PC, the app fills that block with Wi-Fi, name, identity and freshly generated unique keys, repairs the image checksums, and independently validates the complete images. No source compilation or cloud credential transfer takes place. Unconfigured templates fail closed on the device.

Signed nonce/HMAC loader and final discovery verifies identity before HTTP credentials. Temporary per-user Wi-Fi profiles, factory address and app-only UDP reply rule are cleaned up. Router settings and existing profiles are preserved. Recovery after a possible firmware write does not automatically repeat it.

The release is checked with real image personalization for both models, corruption/key/identity tests and native Windows ACL/firewall/source/package checks. The exact v0.2.2 executable completed a Windows conversion from already-connected stock SP-048W, followed by physical button, direct WeMo and cold-power OFF checks. Continuous factory-hotspot setup, the new generic indoor image and Echo voice control still need live validation. The Wi-Fi/status LED is deliberately unassigned; relay/button behavior is verified, but a connected-status LED is not implemented.

## Run/package from source

Python is required only for developers running source:

```powershell
python -m unittest discover -s . -p "test_*.py"
python verify_release.py
python gui.py
python -m pip install pyinstaller==6.22.3
python -m PyInstaller --noconfirm --onefile --windowed --uac-admin --name WiOn2WeMo --version-file version_info.txt --add-data "firmware:firmware" gui.py
```

The Windows workflow produces a single executable and native screenshots of the app, masked login panel and Saved plugs library. The generic firmware and license are embedded in that executable; an existing kit remains separate and private. Maintainer compilation tools are not used by the app.

## Tested executable

v0.2.7 publishes the unchanged executable from Windows workflow run [46988213454](https://github.com/porcuswine/wion2wemo/actions/runs/46988213454), build source `f318ac31eef41dd2138400ec6e6b1c0e021742ad`. All 119 native tests passed, including Credential Manager persistence/replacement/scoped deletion and masked library/edit controls. Source and packaged launch, bundle personalization and pre-execution Defender checks passed. Native app/library/login screenshots were visually inspected with synthetic records. Executable: 13,286,988 bytes; SHA-256 `186a1ec306b10524f9a79e859ab6244cc56796704262291462447d9210820bd4`. Hosted Defender scanning found no threats with cloud reporting and sample uploads disabled; this is not universal antivirus clearance. Firmware is unchanged. Existing converted plugs can import completed kits without reflashing.

### Historical v0.2.6 login panel

v0.2.6 is the unchanged executable from Windows workflow run [46982922308](https://github.com/porcuswine/wion2wemo/actions/runs/46982922308), build source `226356b3cb41153a961424150f7392bafab51edc`. All 105 native tests, source/packaged launch, bundle personalization and pre-execution Defender checks passed. The masked web-access panel was visually inspected from the native Windows capture. Executable: 13,269,918 bytes; SHA-256 `7a44309155ec058c7892ebc847df165955162f0b494c1261abaf6669589de717`. Firmware is unchanged; no existing plug needs reflashing to use the saved-kit login panel.

### Historical v0.2.2 physical test

v0.2.2 publishes the identical executable from workflow run 46551350330 (build source d63ee086579c79be4cd3320060cd262311165d4e); documentation-only updates do not rebuild it. It is 13,232,523 bytes. SHA-256:

```text
005f7e0f55f7620de91063aec66403ab24404d1379e528ad1aeaad56b32cebb0
```

The embedded product version retains the preview suffix from the tested build. The filename and functional code are unchanged. Hosted Defender custom scanning found no threats with cloud reporting off; this does not reproduce every PC’s cloud/reputation decision.

## If stock Wi-Fi setup stops

A settings-read failure occurs before the settings write or firmware upload in that attempt. v0.2.5 makes up to three read-only requests, accepting only a complete successful reply with matching source, command, sequence, timestamp, client and header/body identities. Null-terminated string padding is ignored; identity content and all nonce fields remain checked. The subsequent Wi-Fi settings write remains exactly once. On failure, the dialog gives only packet/rejection counters; share that message, not the private kit/profile or raw packets.

If an automatic attempt already created its default kit folder, Convert now verifies that kit belongs to the same plug and contains no firmware-attempt flag or START/later/unknown journal phase. It then selects fresh default paths while preserving the entire old kit. The UI retains the effective new path so a later possible firmware attempt cannot be hidden behind an older pre-flash kit. Existing custom paths are preserved and require an explicit new folder in Advanced. If any firmware attempt is recorded, normal conversion stays blocked; use recovery controls instead of deleting history.
