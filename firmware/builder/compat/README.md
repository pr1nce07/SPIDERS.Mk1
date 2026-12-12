# Toolchain compatibility patches

ArduPilot 4.7.1 (`dbe79216`) is tested upstream with arm-none-eabi-gcc 10. Ubuntu 24.04 ships
gcc 13, which adds warnings that ArduPilot's `-Werror` turns into build failures on some boards.
`fwbuild.py` applies every `*.patch` here after the PUSHPAK patches. None of them touch IDS code
or change generated machine code.

| Patch | Why |
|---|---|
| `gcc11plus_chibios_waddress.patch` | ChibiOS's STM32 Ethernet driver (`hal_mac_lld.c`) compares linker-defined arrays with NULL. gcc 11+ reports `-Waddress` ("will always evaluate as false") and `-Werror` stops the build on every board with Ethernet (Pixhawk6X, CubeOrangePlus, Durandal, …). The patch keeps the warning but stops it being fatal. |
