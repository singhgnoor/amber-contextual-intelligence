# Vendored browser libraries

The 3D Ideal map and the PDF tracing page used to load these from public CDNs (cdnjs, jsDelivr). Some site and
campus networks block CDNs, and a site office may be offline, and then the map came up blank while the rest of the
product worked. So we copy the exact files the pages used into this folder and serve them ourselves. Nothing here is
edited.

| File | Library, version | Downloaded from | Licence | SHA-256 |
|---|---|---|---|---|
| `three.module.min.js` | three.js r180 | `https://cdnjs.cloudflare.com/ajax/libs/three.js/0.180.0/three.module.min.js` | MIT | `e2b5ee6bccd38fd6d8a2428546b83c5f2426d84b152ef82be8055556e3b40eb6` |
| `three.core.min.js` | three.js r180 (imported by `three.module.min.js`) | `https://cdnjs.cloudflare.com/ajax/libs/three.js/0.180.0/three.core.min.js` | MIT | `61ba0df005b05991361d040d8ff670e1aadfd0ce7aeebd1fdb0725957a8957de` |
| `OrbitControls.js` | three.js r180 addon | `https://cdn.jsdelivr.net/npm/three@0.180.0/examples/jsm/controls/OrbitControls.js` | MIT | `b97879c748170baadeb3fb84cea1ffdf4674e283dc06042f34e2acb95a76042c` |
| `pdf.min.mjs` | PDF.js 4.4.168 | `https://cdnjs.cloudflare.com/ajax/libs/pdf.js/4.4.168/pdf.min.mjs` | Apache-2.0 | `895c72c332dbd608a07ae54003e5e42741c566ade52ddbd2a00c8e57ffa35d9d` |
| `pdf.worker.min.mjs` | PDF.js 4.4.168 worker | `https://cdnjs.cloudflare.com/ajax/libs/pdf.js/4.4.168/pdf.worker.min.mjs` | Apache-2.0 | `a7cf858ab0bbe21a00ef438c24a4ef5833c3d05935a294382c8d0773a8958f50` |

Each file keeps its own licence header. three.js: Copyright 2010-2025 Three.js Authors (MIT). PDF.js: Copyright
Mozilla Foundation, Apache License 2.0 (https://www.apache.org/licenses/LICENSE-2.0).

`index.html` maps the bare `three` import to `static/vendor/three.module.min.js`; `view3d.js` and `setup.js` import
these files by relative path. To upgrade, download the same files for the new version, replace them, and update this
table.
