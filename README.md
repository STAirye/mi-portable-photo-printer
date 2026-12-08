# mizink

<img src="docs/printer.jpg" alt="Xiaomi Mi Portable Photo Printer" width="170" align="right">

Print to the **Xiaomi Mi Portable Photo Printer** over Bluetooth from your Mac,
Windows or Linux - no Mi Home app, no phone.

- **Full name** - Xiaomi Mi Portable Photo Printer (ZINK)
- **Retail model** - `XMKDDYJ01HT` (the physical label is authoritative; upstream's README said `XMKDDYJ01HM`)
- **MIoT model** - `hannto.printer.basil`

> **Fork note:** this repository is a fork of
> [`fliptheweb/mi-portable-photo-printer`](https://github.com/fliptheweb/mi-portable-photo-printer)
> (MIT). Upstream is macOS-only; this fork adds the Windows/Linux serial transport, an optional
> customtkinter GUI and a PyInstaller build. See [NOTICE](NOTICE) and
> [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## New additions

Beyond the obvious Windows support, this fork adds what upstream does not: a **Linux** path over
the same serial backend (`/dev/rfcomm0`, with `--port` / `MIZINK_PORT` / `"port"` overrides); an
optional **bilingual Spanish/English GUI** with a prepared-frame preview, an app-side queue with
cancel, a manual paper counter and non-blocking over-queue warning, a keepalive toggle and in-app
licenses, packaged as a one-file PyInstaller exe; **firmware-aware handling** that stops on
`-7101` (no paper) and `-8002` (printer not ready) with a human hint instead of waiting out the
180 s timeout, and shows the real `battery_pct` rather than the battery status code; **hardened
plumbing** (frame checksums enforced, oversized/desynced frames rejected, a malformed config
reported instead of silently ignored, COM discovery retried, CLI errors on one clean line); and a
**hardware-free test suite** that drives the serial transport against a fake printer, including
the ES/EN catalogue checks.

## Why

The printer only pairs with the Mi Home phone app over Bluetooth - no Wi-Fi, no AirPrint. `mizink`
prints to it from a script, so it can be a Home Assistant action or a "print this" button instead
of a phone-only gadget. [Protocol](docs/PROTOCOL.md) and encryption were reverse-engineered from Bluetooth packet captures, live on-device probing, the official Xiaomi firmware image (unpacking + partial disassembly), and the Mi Home Android plugin. No vendor SDK or documentation.

## What it does

```bash
mizink status                 # battery + state
mizink info                   # firmware, serial, MAC
mizink print photo.jpg        # resize any image to 1040×1560 and print
mizink print a.jpg b.jpg      # print several in sequence (queued one at a time)
mizink-gui                    # optional desktop GUI (customtkinter)
```

## Idle shutdown

The printer powers itself off after **~10 minutes** of inactivity by default. Its status reports
`time_left`, the milliseconds left until that auto-off. Reading status does **not** reset it; only
the `retime` method does. Keep the printer awake with:

```bash
mizink keepalive --reconnect  # sends retime on an interval to reset the auto-off timer
```

## Print lifecycle

<details>
<summary><b>Print lifecycle diagram</b></summary>

<img src="docs/lifecycle.svg" alt="Print lifecycle: init → smart_sheet (calibration paper) → decoding → pre_heat → load_paper → printing → idle" width="100%">

</details>

## Install

```bash
git clone https://github.com/STAirye/mi-portable-photo-printer.git
cd mi-portable-photo-printer
pip install -e .                # Windows / Linux (pyserial serial transport)
# or on macOS:
pip install -e ".[macos]"       # pyobjc IOBluetooth transport
```

Install the optional desktop GUI with `pip install -e ".[gui]"` (see [Windows GUI](#windows-gui)
below).

> [!IMPORTANT]
> Upstream (`fliptheweb/mi-portable-photo-printer`) is macOS-only. This fork adds a `pyserial`
> transport for Windows (outgoing SPP COM) and Linux (`/dev/rfcomm0`), validated on a
> `hannto.printer.basil` (`XMKDDYJ01HT`). See [Protocol](docs/PROTOCOL.md).

## Windows GUI

The fork ships a local **customtkinter** GUI for picking photos, previewing them and printing:

```powershell
pip install -e ".[gui]"
mizink-gui
# or: python -m mizink.gui [photo.jpg ...]
```

<details>
<summary><b>Screenshots — Español</b></summary>

![GUI en español: selector de idioma, contador de papel y keepalive](docs/gui-windows.png)

![Acerca de mizink](docs/gui-about.png)

</details>

<details>
<summary><b>Screenshots — English</b></summary>

![GUI in English: language selector, paper counter and keepalive](docs/gui-windows-en.png)

![About mizink](docs/gui-about-en.png)

</details>

- Add/remove photos, preview, `cover` / `contain` / `stretch`, copies.
- **Idioma / Language** in the sidebar switches the whole GUI between Spanish (default) and
  English; the choice is saved as `language` in `~/.config/mizink/gui.json` and the photo
  queue, paper counter and log survive the switch (log lines keep the language they were
  written in).
- The preview is the **prepared 1040×1560 frame**, not the raw source: `cover` centre-crops
  (edges can be lost), `contain` pads with white bars (whole image kept).
- Default is **`contain`** (nothing cropped) and the last choice is remembered in
  `~/.config/mizink/gui.json`; pick `cover` for full-bleed photos.
- The **“Confirmo que hay papel cargado”** checkbox must be ticked before **Imprimir**.
- Shows the printer state/battery and a live log; stops on a printer error (`-7101` = no paper on
  this unit; `-7103`/`-7105` on the Pro family). A `print_job` rejection `-8002` means the printer
  is not ready (paper, cover, battery/power, a job still running, or — unconfirmed — overheating
  after many consecutive prints; let it cool) and nothing was sent.
- On startup the GUI asks the printer for its status once. If it does not answer within **10 s**,
  it reminds you to **turn the printer on** (and to check that the phone is not holding the
  Bluetooth link) instead of showing a raw timeout.
- When the counter reaches 0, the banner asks for a **new pack** (“Nuevo sobre…”), not to trim the
  photo list to zero.
- **Paper counter:** “Nuevo sobre…” asks how many sheets the pack has and shows
  “Quedan N usos en bandeja”; “Ajustar…” corrects it. It is saved in
  `~/.config/mizink/gui.json` and **decremented after each photo of the queue finishes** (with its
  copies), so the number moves while the queue is still printing.
- The printer does **not** report remaining sheets, but it does report a lifetime print counter
  (`event.big_data.total.printed`). The GUI anchors the current pack to that counter and reconciles
  after every job, so a sheet printed while the GUI was disconnected — a paused job that resumed
  automatically when paper was reloaded, or a CLI print between runs — is counted without guessing.
  If no counter reading arrives, it falls back to the printer's `prt_copies` and then to the
  requested copies; “Ajustar…” re-anchors the counter after a manual correction.
- If the photos **still queued** (times copies) need more sheets than the counter has, a
  **non-blocking amber banner** appears at the top: “Faltan N hojas por imprimir y quedan M.
  ¿Quieres ajustar las fotos cargadas?”, with an **Ajustar** button that removes the last photos
  until they fit. The count is `(photos queued − photos printed) × copies`, so it tracks the
  queue as it advances and does not pop up mid-queue when the rest fits. Printing is not blocked.
- The queue is **app-side**: the GUI sends one photo at a time and waits for it. **Cancelar cola**
  stops sending the rest after the current photo finishes; that photo still prints because the
  printer already has it. There is no printer-side cancel command.
- When the queue ends, the GUI reports **“Impreso x de y foto(s)”**; if **x = y** it asks whether
  to clear the queue (yes/no). Cancelling reports `x de y` too.
- **Mantener despierta (keepalive)** at the bottom of the page holds the COM link and sends
  `retime` every 10 s so the printer does not auto-power-off (~10 min). It is **off by default,
  not persisted**, and the warning says it **drains the battery**; it pauses itself while a print
  or a status query uses the port and resumes afterwards.
- **Acerca de** includes the MIT `LICENSE`, `NOTICE` and third-party notices in-app, links to the
  fork and upstream GitHub, and shows the config path as `~/.config/mizink/config.json` (no Windows
  user name).

### Build a Windows exe

The GUI has a PyInstaller spec at the repo root. It produces a one-file, windowed
`dist/mizink-gui.exe` (customtkinter themes/fonts included):

```powershell
pip install -e ".[gui,build]"
pyinstaller --noconfirm mizink-gui.spec
```

The spec is Windows-only on purpose: it excludes the macOS pyobjc transport.

## Setup

The printer encrypts everything with a key that is unique to *your* device - its 12-byte Xiaomi
miio token. You need yours; there is no shared or default key.

1. Get your printer's token - three ways (full guide in [docs/GET_KEY.md](docs/GET_KEY.md)):
   - from **Home Assistant** - [`extract_token_from_ha.py`](tools/extract_token_from_ha.py) (if you have already added your Xiaomi account to Home Assistant)
   - from **Mi Cloud** - [Xiaomi-cloud-tokens-extractor](https://github.com/PiotrMachowski/Xiaomi-cloud-tokens-extractor)
   - **without a token** - recover a keystream from a white-page capture with [`recover_keystream_from_pklg.py`](tools/recover_keystream_from_pklg.py)
2. Pair the printer once with Bluetooth:
   - **Windows**: Settings → Bluetooth → add device (PIN `0000`, then `1234` if asked). Open
     `bthprops.cpl` → **COM Ports** and confirm an **Outgoing** port exists for the printer; if
     not, add it there or unpair/re-pair and restart Bluetooth. `mizink` discovers the outgoing
     COM port from the printer's MAC; override it with `--port COMx` or `MIZINK_PORT`. (On many
     PCs `COM1` is a motherboard serial port, not Bluetooth — never use it.) In Device Manager →
     Bluetooth adapter → Power Management, disable power-saving so the link is not dropped
     mid-print.
   - **macOS**: System Settings → Bluetooth.
   - **Linux**: pair and bind `/dev/rfcomm0` (RFCOMM channel 1), then pass `--port /dev/rfcomm0`.
3. Configure - pass `--token`/`--address`, set `MIZINK_TOKEN`/`MIZINK_ADDRESS`, or use
   `~/.config/mizink/config.json` (see `config.example.json`).

```bash
mizink --address AA:BB:CC:DD:EE:FF --token <token> status
mizink print birthday.jpg
```

> [!TIP]
> The printer's Bluetooth link accepts **one** connection at a time and drops idle links after
> ~15 s. Close other apps that may hold the COM port (Bluetooth File Transfer, terminals, another
> `mizink` window) before printing, and use `mizink keepalive --reconnect --interval 10` to hold
> the link open during a long session.

## Tests

The hardware-free suite (framing, crypto, image, config, CLI and the print lifecycle) needs no
printer — just the stdlib `unittest` runner:

```bash
# Windows / Linux
pip install -e ".[test]"
# macOS (also needs the pyobjc transport)
pip install -e ".[macos,test]"

python -m unittest discover -s tests
```

The serial-transport tests skip automatically when `pyserial` is not installed (for example, on
macOS without the `test` extra), so the rest of the suite still runs.

## Library

```python
from mizink import Printer, Cipher

with Printer("AA:BB:CC:DD:EE:FF", Cipher.from_token("<token>")) as p:
    p.print_image("photo.jpg")
```

## Home Assistant

Call `mizink print` from a [`shell_command`](https://www.home-assistant.io/integrations/shell_command/),
and run `mizink keepalive --reconnect` as a background service. See [examples/](examples/).

## Other models

Got the **Xiaomi Portable Photo Printer Pro** instead? It speaks the same frame format but a
different cipher (AES-ECB after a Diffie-Hellman handshake) - use
[tuat-yate/xiaomi-photo-printer](https://github.com/tuat-yate/xiaomi-photo-printer), which also
helped confirm the frame format here.

## Notes

Unofficial, reverse-engineered. Not affiliated with Xiaomi or Hannto; their names are trademarks.
Use at your own risk.

## License

MIT - see [LICENSE](LICENSE).
