# Deployment templates

The files here are templates with no site values in them. Do not edit them for an installation.
Instead, every site value goes into **`site/site.conf`** (template: [site.conf.example](site.conf.example)).
[scripts/setup/configure.py](../scripts/setup/configure.py) then renders these templates into
`site/generated/`. The setup scripts run all of this for you:

- one node: `scripts/setup/setup_single_node.sh`, see [docs/setup-single-node.md](../docs/setup-single-node.md)
- cluster: `scripts/setup/setup_cluster.sh`, see [docs/setup-cluster.md](../docs/setup-cluster.md)

[docs/programs-and-data.md](../docs/programs-and-data.md) is the reference for the keys and for the
generated files.

| Template | Rendered to | Read by |
|---|---|---|
| [site.conf.example](site.conf.example) | `site/site.conf` (copied, then edited) | `configure.py`, `prepare_data.py` |
| [jfremote/mp_prod.yaml](jfremote/mp_prod.yaml) | `site/generated/jfremote/mp_prod.yaml` (mode 600) | jobflow-remote Runner, backend |
| [atomate2.yaml](atomate2.yaml) | `site/generated/atomate2.yaml` | atomate2 in every job (`ATOMATE2_CONFIG_FILE`) |
| [systemd/](systemd/) | `site/generated/systemd/*.service`, installed in `~/.config/systemd/user/` | systemd (user services of the platform account) |
| [jfremote/mp_prod.windows.yaml](jfremote/mp_prod.windows.yaml) | copied by hand on the Windows PC | backend on Windows only ([docs/windows-backend.md](../docs/windows-backend.md)) |

`configure.py` writes these files itself, with no template: `mpp-env.sh`, `programs/<id>.sh`,
`runner.env`, `pmgrc.yaml` and `nginx-mpplatform.conf`.

Notes:

- **Templates use `@KEY@` placeholders** (`@MPP_ETC@`, `@MONGO_PASSWORD@`, ...). The raw
  `jfremote/mp_prod.yaml` is therefore not valid YAML until it is rendered.
- **The exec_config entries are the same at every site.** Each one only sources
  `$MPP_ETC/programs/<id>.sh`, the file that `configure.py` generates from `<ID>_BIN`,
  `<ID>_MODULES` and `<ID>_SETUP`. To change a program's command, modules or path, edit
  `site.conf`, not the project file.
- **No `~/.jobflow.yaml` is needed.** jobflow-remote takes the jobstore from the project file.
- **Secrets** (the MongoDB password, the Django keys) live only in `.env` and in the generated
  project file. Both are mode 600 and git-ignored, like the whole of `site/` and `data/`.
