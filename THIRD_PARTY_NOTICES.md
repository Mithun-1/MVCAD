# Third-party notices

The MVCAD agent kit has no npm dependencies. It ships the following third-party code.

## three 0.186.1

Source: https://github.com/mrdoob/three.js. Vendored, unmodified, in `viewer/vendor/` (`three.module.min.js` and the addons the viewer uses, such as `OrbitControls` and `STLLoader`).

The MIT License

Copyright © 2010-2026 three.js authors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.

## IBM Plex Sans

Source: https://github.com/IBM/plex, as packaged in @fontsource/ibm-plex-sans 5.2.6. Vendored, unmodified, in
`viewer/vendor/fonts/` (Latin, four weights). Copyright © 2017 IBM Corp. with Reserved Font Name "Plex". SIL Open
Font License 1.1, full text in `viewer/vendor/LICENSE-ibm-plex.txt`.

## Prebuilt network kernels (`engine/bin/`)

The kernels are compiled from `engine/network.cpp` (MVCAD's own code) with Zig 0.14 (MIT, https://ziglang.org).
They are statically linked with these runtime libraries, which Zig ships:

- LLVM libc++, libc++abi and libunwind: Apache License 2.0 with LLVM Exceptions,
  https://llvm.org/LICENSE.txt. The exception waives the attribution requirement for compiled binaries.
- `network-linux-x64`: musl libc, MIT License, Copyright © 2005-2020 Rich Felker, et al.,
  https://git.musl-libc.org/cgit/musl/tree/COPYRIGHT
- `network-win-x64.exe`: the mingw-w64 runtime, under permissive licenses (ZPL 2.1, MIT-style, public domain),
  https://sourceforge.net/p/mingw-w64/mingw-w64/ci/master/tree/COPYING.MinGW-w64-runtime/COPYING.MinGW-w64-runtime.txt
- `network-macos-*`: link only against the system libraries of macOS.

Python packages in `requirements.txt` are installed by the user with pip and are not shipped.
