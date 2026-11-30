# Factory restoration research

`recovery.py` is an **offline analyzer and candidate-image generator**, with no networking or device-write command. It is not a supported factory-restore feature and is not wired into the GUI.

Reviewed post-loader dumps retain the original WiOn 1.6.3 bank2 and Espressif second-stage bootloader1.2. The analyzer gates on their exact reviewed hashes and validates inner XOR, bank SDK CRC, stable boot records and both SDK parameter checksums. An expected full-dump hash from the original verified backup receipt is mandatory; calculating a new hash does not establish backup provenance.

Decoded boot code for the reviewed1MiB layout reads `FF000[0]` to choose the `FD000` or `FE000` parameter record, then uses the first byte's low nibble (`0`→bank1, `1`→bank2). Record byte1 must be stable2. SDK parameter checksums use XOR startingEF over the32 bytes recorded in the flag sector; changing the bank nibble also requires correcting both recorded checksums. Merely changing a selector byte is insufficient.

A candidate keeps the original boot sector, bank2, RF/calibration and other saved device bytes. It erases the installed bank1 loader, selects bank2 in both redundant records, and updates their checksums. It remains a reconstruction from that specific device's post-loader backup, not a pristine factory dump. It may retain saved settings and need the stock device's own pairing/reset procedure after a successful stock boot.

```bash
python3 recovery.py --backup /PRIVATE/flash-after-loader.bin --sha256 VERIFIED_ORIGINAL_DUMP_HASH
python3 recovery.py --backup /PRIVATE/flash-after-loader.bin --sha256 VERIFIED_ORIGINAL_DUMP_HASH --candidate /PRIVATE/NEW/factory-candidate.bin
```

The candidate is a full1MiB flash image and contains private device settings. Keep it outside Git. **Do not upload it through Tasmota's normal application updater.** That updater's staging/layout is different; a raw full-flash image is not a validated reverse OTA path. Physical stock boot, radio calibration, stock settings, repeated reboot and factory reset must be tested before calling restoration successful.

A serial route would require opening the unplugged device and a separately verified isolated3.3V flashing setup. The Wi-Fi prototype returned a reviewed SP-048W to stock1.6.3 and its original factory hotspot; a subsequent cold power-up still reported1.6.3. A second return-to-stock also passed. No serial restore was performed. An experimental `restore_bridge.h` and `restore_stage.py` prototype now implements a separate small executable, authenticated transfer, post-restorer backup, per-device identity/layout/candidate checks and boot-last commit. The native restorer compiled and its dry run passed, and its reverse OTA path is now live-tested on that reviewed SP-048W. It is not exposed in the GUI or the ordinary factory converter.

References: [Espressif SDK](https://www.espressif.com/sites/default/files/documentation/2c-esp8266_non_os_sdk_api_reference_en.pdf), [open SDK startup reconstruction](https://github.com/SuperHouse/esp-open-rtos/blob/master/core/app_main.c), [esptool](https://docs.espressif.com/projects/esptool/en/latest/esp8266/esptool/basic-commands.html). Boot-branch evidence also comes from direct offline disassembly of the saved reviewed bootloader; it is not a claim that another SDK version has this layout.

## Experimental Wi-Fi prototype

The temporary restorer is bound at build time to one station MAC, secret key and expected full candidate digest. It runs from the normal lower application area, stages/verifies only the nonexecuting region `7C000..FBFFF`, and holds the original boot sector plus four SDK tail sectors in RAM. Commit checks the fresh backup hash and candidate reconstruction, replies that restoration is armed, then disables Wi-Fi, writes/verifies the SDK tail and writes/verifies boot sector0 last. The running lower application is intentionally left in place; the reconstructed digest treats that inactive range as erased. A successful stock boot would therefore restore the selected original firmware, not make every physical flash byte identical to a pristine factory image. Stock reset and repeated boot behavior still need testing.

The client defaults to offline dry-run; live staging requires explicit write/empty-outlet flags. It saves two verified full dumps **after restorer installation**, then pauses before commit. A separate explicit commit requires both existing copies to match the device hash; no automatic commit/retry is performed. The current Tasmota build and configuration must also be retained before installing the temporary restorer. Do not treat a build or dry run as successful restoration. These helpers remain experimental until live identity, stable stock boot, pairing/reset and reconversion are verified.

## Observed scope

The restored stock device was provisioned onto the target network, and the actual `setup` CLI ran its image build/loader/backups/Tasmota path through final authenticated verification. It was returned to stock again to reserve the device for a later Windows GUI test. The stock updater was not simulated, but the CLI test began with a provisioned stock plug; it did not exercise automatic Windows radio control. The GUI's newer factory-network automation therefore remains a separate live test. The full pristine factory image is still unavailable; only the selected original stock bank and saved device data were restored.
