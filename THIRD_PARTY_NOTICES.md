# Third-party notices

`mizink` itself is MIT-licensed; see [LICENSE](LICENSE) and [NOTICE](NOTICE).

The dependencies below are **not vendored** in this source tree: they are installed from PyPI.
They are listed so that a public fork, and above all a distributed `mizink-gui.exe`, can carry
the right notices.

## Runtime

| Component | Tested version | License |
|---|---|---|
| [pyserial](https://github.com/pyserial/pyserial) | 3.5 | BSD-3-Clause |
| [Pillow](https://github.com/python-pillow/Pillow) | 13.0 | MIT-CMU / HPND |
| [customtkinter](https://github.com/TomSchimansky/CustomTkinter) | 6.0.0 | MIT (Copyright (c) 2023 Tom Schimansky) |
| [darkdetect](https://github.com/albertosottile/darkdetect) (customtkinter dependency) | 0.8 | BSD-3-Clause |
| Python | 3.14 | PSF License |
| Tcl/Tk (tkinter) | 9.0 (bundled with Python) | Tcl/Tk license (BSD-style) |

`customtkinter` also ships **Roboto** fonts (Apache License 2.0) and its own shapes font under
`customtkinter/assets/fonts/`; those files keep their upstream licenses.

## Build only

| Component | Tested version | License |
|---|---|---|
| PyInstaller | 6.22 | GPL-2.0-or-later **with the PyInstaller exception** |
| pyinstaller-hooks-contrib | 2026.10 | Apache-2.0 / GPL-2.0 |
| setuptools | 84.2 | MIT |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause |

The PyInstaller exception explicitly allows building and distributing non-free programs; per
[PyInstaller's license page](https://pyinstaller.org/en/stable/license.html) you do **not** need to
include PyInstaller's license file or credit PyInstaller in the generated application.

## If you distribute the Windows executable

`dist/mizink-gui.exe` is a PyInstaller one-file bundle. It contains Python, Tcl/Tk, Pillow,
pyserial, customtkinter, darkdetect and their data files. With the binary, include:

- this project's [LICENSE](LICENSE) and [NOTICE](NOTICE);
- the full license texts for Python, Tcl/Tk, Pillow, pyserial, customtkinter and darkdetect.

The Tcl/Tk license specifically requires its copyright notice to be retained and its terms to
be included verbatim in distributions. The Python installation already contains the Tcl/Tk
`license.terms` and Python's `LICENSE.txt`; copy those files next to the binary (or into a
`licenses/` folder) when publishing a release.

## Assets

`docs/printer.jpg` is the upstream product photo, kept from the original repository. Xiaomi and
Hannto product imagery may also be subject to trademark or copyright rights independent of the
MIT license on the code. If you redistribute the fork as your own product, replace it with your
own photo and keep the README's "unofficial, not affiliated" disclaimer.
