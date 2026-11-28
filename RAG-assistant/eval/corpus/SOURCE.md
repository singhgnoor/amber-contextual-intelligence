# Evaluation corpus — source and license

| Field | Value |
|---|---|
| Project | uv (Astral) — https://github.com/astral-sh/uv |
| License | MIT OR Apache-2.0 (both license texts included: `LICENSE-MIT`, `LICENSE-APACHE`) |
| Release tag | `0.13.0` |
| Commit | `4ecd0eff2a81e3ffdcd7cfee10d08936e4747c17` (2026-10-09T19:06:29Z) |
| Retrieved | 2026-10-10 (shallow sparse `git clone` of `docs/` and `python/`) |
| Built by | `eval/build_corpus.py` (deterministic rules in its docstring) |
| Contents | 67 Markdown pages, 1 PDF (4 pages), 1 source-code file |

## Derived files
- `concepts/cache.pdf` was rendered from `docs/concepts/cache.md` with fpdf2 (Arial/Consolas fonts; markdown links, bold and backticks converted to plain text). The original `.md` is **not** included, so the PDF is the only source of that content.
- mkdocs include directives (`--8<-- ...`) were removed from the Markdown pages; their targets are generated at docs build time and are not part of the repository.

## Excluded pages
| Page | Reason |
|---|---|
| `docs/concepts/authentication/index.md` | 334 bytes (navigation stub) |
| `docs/concepts/index.md` | 545 bytes (navigation stub) |
| `docs/getting-started/first-steps.md` | 527 bytes (navigation stub) |
| `docs/getting-started/index.md` | 548 bytes (navigation stub) |
| `docs/guides/index.md` | 556 bytes (navigation stub) |
| `docs/guides/migration/index.md` | 446 bytes (navigation stub) |
| `docs/reference/benchmarks.md` | 319 bytes (navigation stub) |
| `docs/reference/contributing.md` | 25 bytes (navigation stub) |
| `docs/reference/internals/index.md` | 178 bytes (navigation stub) |
| `docs/reference/policies/index.md` | 229 bytes (navigation stub) |
| `docs/reference/policies/license.md` | 575 bytes (navigation stub) |
| `docs/reference/policies/rust.md` | 587 bytes (navigation stub) |
| `docs/reference/troubleshooting/index.md` | 318 bytes (navigation stub) |

## Files (sha256) — paths relative to `eval/corpus/docs/` (the evaluation `docs_dir`)
| File | Bytes | sha256 |
|---|---|---|
| `concepts/authentication/certificates.md` | 4154 | `567627381cb2d816b1b968e8e3e176c6d04d4fe507db01b1e129bfdf92ea57a4` |
| `concepts/authentication/cli.md` | 3020 | `38e51ebbe8c0191b074fc8f9db5838c81c55028e16118343441f6ca3a9a43182` |
| `concepts/authentication/git.md` | 2974 | `fcb882e24185dbc717cd97a12e60cbbea3555f91748284e68a82486840b7446c` |
| `concepts/authentication/http.md` | 3633 | `a57f0ef087bcd2ba706ab26896d826214d834ec8b152e189f2012821c7a64ac8` |
| `concepts/authentication/third-party.md` | 1023 | `216413948bee0129ea8f3d7bd5dec6a059e5e444e1acc2e916b74bf9b2566aa2` |
| `concepts/build-backend.md` | 10011 | `e23633d0cb5486069a0ad5977d94a87034d3a5707e8a1889d0ea26737c67e48c` |
| `concepts/configuration-files.md` | 5774 | `e026002bb6cdb2c2c575fca5ceb29b82981874016d67162baf27693c0e335e91` |
| `concepts/indexes.md` | 14277 | `395d010ab8de68a613f513e2d1d33e51dfc59014bb0a7214c375ad4f94a82658` |
| `concepts/preview.md` | 2101 | `78be1b243c2ce5f0a5797690dada40ebf12e436fca84c0146a29b4a972511249` |
| `concepts/projects/build.md` | 4634 | `3b0e4e0d7659674d05e9b16e208cf3612be39f2466dd7d44e7b175e605d896dc` |
| `concepts/projects/config.md` | 24297 | `89b2391be8d6cb94098faef83f79551e490c639cb9c76042ad2604f144e3a6a5` |
| `concepts/projects/dependencies.md` | 29234 | `abd68b302b56e9e23e421099851d3531e3e40bd7ae8eb10b4e9e0281c9d68364` |
| `concepts/projects/export.md` | 4143 | `2d74c77651d396576a51db568417c220b7c18dc260b37771347b5c35535c542e` |
| `concepts/projects/index.md` | 815 | `1f479134613d6051b7ef7cf9b6f56e6a49d201e3d676d9a7b505a71e44a2686c` |
| `concepts/projects/init.md` | 9386 | `2674b6149d069386abee6db63ad740e3a6b91862ab2a3521dcecc9a53b9b3d3f` |
| `concepts/projects/layout.md` | 5649 | `39a4e523e58410f02fd0a6e0cb31d59bf17dd08097f5457aded8b6b7c7ec5b08` |
| `concepts/projects/run.md` | 3461 | `b9c64e077a69916da739204486e6d47505b3919ac5581072a3f41d7e9da24a8e` |
| `concepts/projects/sync.md` | 8386 | `5c6a534a81111800ff37455f8c547bbb67f304b9d0cb02543c7185266dbef218` |
| `concepts/projects/workspaces.md` | 8334 | `178de5e09340807cfafc3bc0435467351aec85da1046da69ea9236c44083e796` |
| `concepts/python-versions.md` | 19364 | `4f6eaa03755b44dfb42e90a13c3cac37b6286cce4c4ac8bdb23649e2e65706c4` |
| `concepts/resolution.md` | 41953 | `6f272bae6e2634520f93dd34bbffd8388832ddb3b78be0b762cac5bc4bdf3407` |
| `concepts/tools.md` | 9705 | `144bacf899273ef35251a4488a1f083c16d4d9ae12efd62c6616ab44ad7eff5f` |
| `getting-started/features.md` | 4417 | `747699527050c3a5ca755b778d6642fe2f46d30905f85e2a6ce8c6b909f97599` |
| `getting-started/help.md` | 2093 | `19708f72711b34fa7706451ba208eba4478ce393ab870cc51819a0346a7eb225` |
| `getting-started/installation.md` | 6962 | `ed135bec23b8e32378936686c3bdcc7d68dc8d4bb946bcb2528459ed32b650e9` |
| `guides/install-python.md` | 4712 | `e2a06c0d84da7e8e49bd15b02cf7ea0bf8b30e6c9c5ba4b8406637fc8a87a653` |
| `guides/integration/aws-lambda.md` | 19446 | `21ac60d06bb85475c371dd96d53006c858218a99b81cf0d8a9379aee82e116cb` |
| `guides/integration/aws.md` | 4182 | `f9abff7e71d4bf1b47102d9c262944f9458222d940a9b9b84294fc13bf5bb2d7` |
| `guides/integration/azure.md` | 4362 | `81b8e0a544c9e1b973182127c0f60a6b644ab6edf03080c3629f75e9f0583c3a` |
| `guides/integration/bazel.md` | 1382 | `853d9934ce1e0b7b6ec2fa579c986fcd804afb62ea63c79fe32c897ff84ecfe2` |
| `guides/integration/coiled.md` | 4625 | `d2ed0c13b87c12c472ff06f119c8fbc0258aae6a8541f533d8dcb8fbfad62eb9` |
| `guides/integration/dependabot.md` | 1445 | `c44ac766acba762134a7ad00cc5b3f40c4466e71904806918e92dfb83e74f790` |
| `guides/integration/docker.md` | 21016 | `b45ce91ab8d5c3e5defeefb8be4b2ab9ef51170bf3c9420637ca3f8ddc12a929` |
| `guides/integration/fastapi.md` | 3329 | `0669e90dc480c1e73f00d72a8430a44577d7d16bc605af4b2b5627fcc5f78265` |
| `guides/integration/github.md` | 13637 | `930cf215c70523c6967781042f1c75686b3b42c152f5d29aecb19c2da080732c` |
| `guides/integration/gitlab.md` | 2414 | `297c6abdc5e095ca82fabeff2e56f52599d83353f07b550071b385ec9be3e088` |
| `guides/integration/google.md` | 4190 | `4dc9004041990128166835924acd8f0bd1d7220c58a973c5e3347f1b2573c906` |
| `guides/integration/index.md` | 898 | `dc9333d1299ca5f5f221009d973863cd5caca17a28a5c296e304079aa0787dc0` |
| `guides/integration/jfrog.md` | 1960 | `23113cb48b0572db892009027e8aa98b19002bad898c628477d40efc4a7f8ba8` |
| `guides/integration/jupyter.md` | 6696 | `4b964789b9dd79a9bc0b5afb0e71d762731723f7b1e036df4eb8c91e53245824` |
| `guides/integration/marimo.md` | 3509 | `7db3d1b2cd324a92db92fde88592db0d203e5c92d1ae5ac7a364440fcd268522` |
| `guides/integration/pre-commit.md` | 2171 | `de18e3a6a8ef2cb5e83890a201ffcc418b83fa0ec05ce79522bcc3c17be5c98d` |
| `guides/integration/pytorch.md` | 16027 | `6f602fcab3cac57f89976ad3f0167b4aaee3108bf0b5ad2b983f5391181c2ed7` |
| `guides/integration/renovate.md` | 2859 | `8b6dd29938f60059d3c0b85c92ce7c9367242e0c612d4a713af7536993397808` |
| `guides/migration/pip-to-project.md` | 15610 | `2f664062e1361dd48a63911f1a64727793b817a61d92d8d947fa5cd1a2849511` |
| `guides/package.md` | 8050 | `a35e97554442b5fed65f95303a4ee8537c824eeda14bf1fa86904157fbebf34d` |
| `guides/projects.md` | 8114 | `4e1bab30bb4629f6ff99e4b4b5d517099d16c7ec09d1112ae85ce2bac112c8da` |
| `guides/scripts.md` | 10929 | `a2d8f384fc9ab1245ac486a84a8373646d4034c3d87848cc2b9b600714eb78ff` |
| `guides/tools.md` | 8022 | `387315d5b32394f44a9a1a97c49cca1624bdbde41be21ab62cac952ae5e1efc9` |
| `index.md` | 6709 | `ec5621ac4593267c2032bcdc178004cc183ea1dc2cfb49d768a752e0c8c3ba38` |
| `pip/compatibility.md` | 24858 | `ec7be5faec521286e3c721c21e2657ad1d2708c379a41a538a232e6d9965eb21` |
| `pip/compile.md` | 8125 | `78b6bf7a41813b35478e493aff942b58fafbc5b0330e04a50027df553883edda` |
| `pip/dependencies.md` | 1682 | `20031acac05c0bf54127bc9ff3cc1c4e13c7653e990799d573258fecf542336c` |
| `pip/environments.md` | 6266 | `1ae64cb659cc39e5e96beafc2dc749e2f64acf2a064173f11bedfa55cf0d66c5` |
| `pip/index.md` | 1330 | `d8402b8ea57ee63c0c66c2f2a83df79f834c440ce1124f4694db735c435bde14` |
| `pip/inspection.md` | 742 | `bb0c0b59b9847a31eb3f967c574ae8470e671b4373aaa378f87e97707ba3f53b` |
| `pip/packages.md` | 3303 | `49a163db73e14708eff30ab9bcc55d6e4efc458e673e5535564c27d8b3e9c4d9` |
| `reference/index.md` | 654 | `8d7291898a3e427bf59f1733a4a0c2b77b4cbf74a52997c92c76b61374bd93c5` |
| `reference/installer.md` | 1957 | `ebf56db7014a059a3860e6bbdc4919245127e3a39eb4b676e30a7fe89d269dd7` |
| `reference/internals/metadata.md` | 17492 | `e58ef28ceb3b96152e10e2069f8a1bc38cbd042467a6687d7e166c08757d202d` |
| `reference/internals/resolver.md` | 22488 | `483f810c414ea51c49319bebcc09f2141830274a63974dafa5e93ef1d7856af2` |
| `reference/policies/platforms.md` | 3286 | `8b7bad0b8a231d051cbf394cb1bba51c76dae58caf1c4f3d11f8154a876e46d9` |
| `reference/policies/python.md` | 1264 | `0867389837810777914d7548b2455473b60358f37136d11538ac40765d37554e` |
| `reference/policies/versioning.md` | 1699 | `5971cabb80aeff6d813737d0c1d3dc45fb5fa8e3b6bd488d199f40cf56c7f2e2` |
| `reference/storage.md` | 6439 | `2a0e9171b46ac7070e29c17842fe3be90ab780b5546b782ad9a6edb76eb67c37` |
| `reference/troubleshooting/build-failures.md` | 15151 | `a06076fdb3c8c4ebeb1e015ee929f2dceda4f4822e3259805c15da9035c5a34c` |
| `reference/troubleshooting/reproducible-examples.md` | 5452 | `6fe5335d365bc066ec6dcfdb0b14d4e2278cb5aef457d0125cfbcbf56e8e4e0b` |
| `concepts/cache.pdf` | 70356 | `e3f0132117d39b6347283185deb628ad8729187fb0f06349b77802e863395770` |
| `code/_find_uv.py` | 3139 | `08ba6cd796dabdf285ac72ce6b0f747f6835f18df2e0b0bdca5237e68fea94a1` |
