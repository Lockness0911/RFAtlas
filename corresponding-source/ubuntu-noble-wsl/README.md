# Ubuntu 24.04 WSL corresponding source

This directory contains corresponding source for GPL and LGPL packages installed in the Ubuntu WSL root filesystem bundled with RF Atlas v0.45.4.

Image SHA-256: `8251e27ffff381a4af5f41dcb94d867de3e0d9774a9241908ab34555d99315ea`

- `sources/` contains one directory per required source package, including the `.dsc`, original source archive and Debian/Ubuntu packaging files.
- `copyright/` contains copyright notices extracted from the image, plus recovered notices where the image stored a symlink or omitted a file.
- `COLLECTION_REPORT.json` records collected source packages, skipped non-GPL source packages and verification results.
- `BINARY_TO_SOURCE.json` maps each installed binary package to its source package.

Source packages shared by multiple binary packages are stored once.

Non-GPL packages were not collected as corresponding source. Their copyright notices remain in `copyright/` where the image provided them.

These files are release materials. They are not ordinary Git source files.
