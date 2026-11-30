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

A serial route would require opening the unplugged device and a separately verified isolated3.3V flashing setup. No serial or OTA restore has been performed by this program. A future OTA restorer needs its own small executable, authenticated transfer, fresh-current rollback backup, per-device identity/calibration checks and boot-last commit design; it should not be inferred from the forward converter.

References: [Espressif SDK](https://www.espressif.com/sites/default/files/documentation/2c-esp8266_non_os_sdk_api_reference_en.pdf), [open SDK startup reconstruction](https://github.com/SuperHouse/esp-open-rtos/blob/master/core/app_main.c), [esptool](https://docs.espressif.com/projects/esptool/en/latest/esp8266/esptool/basic-commands.html). Boot-branch evidence also comes from direct offline disassembly of the saved reviewed bootloader; it is not a claim that another SDK version has this layout.
