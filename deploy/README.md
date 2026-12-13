# Configuration templates for the HPC head node

Copy these files into place as the **service account** (for example `mpplatform`). Then replace
every value marked `CHANGE`. The row numbers in the comments (H4, M3, P2 ...) refer to
[docs/project overview/deployment-variables.md](../docs/project%20overview/deployment-variables.md). The whole procedure is in
[docs/hpc-connection.md](../docs/hpc-connection.md).

| Template | Install as | Read by | Contains |
|---|---|---|---|
| [jfremote/mp_prod.yaml](jfremote/mp_prod.yaml) | `~/.jfremote/mp_prod.yaml` | jobflow-remote Runner, backend | workers, per-program modules and run commands, queue and jobstore databases |
| [atomate2.yaml](atomate2.yaml) | `~/.atomate2.yaml` | atomate2, in every job on the compute nodes | error handling, output storage and compression |
| [pmgrc.yaml](pmgrc.yaml) | `~/.config/.pmgrc.yaml` | pymatgen, in every job on the compute nodes | POTCAR, CP2K data and FHI-aims species directories |
| [runner.env](runner.env) | sourced from `~/.bashrc` | the shell that runs `jf runner start` | project name, SLURM partition, account and QoS |
| [jfremote/mp_prod.windows.yaml](jfremote/mp_prod.windows.yaml) | `%LOCALAPPDATA%\materials_platform\jfremote-prod\mp_prod.yaml` | backend on Windows only ([docs/windows-backend.md](../docs/windows-backend.md)) | the backend's copy: same names and databases, MongoDB through the SSH tunnel, SSH workers for cancelling |

```bash
mkdir -p ~/.jfremote ~/.config
cp deploy/jfremote/mp_prod.yaml ~/.jfremote/mp_prod.yaml
cp deploy/atomate2.yaml        ~/.atomate2.yaml
cp deploy/pmgrc.yaml           ~/.config/.pmgrc.yaml
cp deploy/runner.env           ~/.mpplatform-runner.env
echo 'source ~/.mpplatform-runner.env' >> ~/.bashrc
chmod 600 ~/.jfremote/mp_prod.yaml      # contains the MongoDB password
# edit the CHANGE values, then:
.venv-backend/bin/python scripts/deploy/check_head_node.py --partition <partition>
```

The service units are in [systemd/](systemd/): `mpplatform-backend` (REST API, gunicorn),
`mpplatform-frontend`, `mpplatform-runner` and `mpplatform-ws` (the Python Lab's WebSockets, daphne on
port 8001; the reverse proxy sends `/ws/` there, see the comments in the unit).

Notes:
- **No `~/.jobflow.yaml` is needed.** jobflow-remote takes the jobstore from the project file
  and ignores jobflow's own settings.
- **Program commands go in the project file** (`exec_config.<program>.export.ATOMATE2_*_CMD`),
  not in `atomate2.yaml`. Environment variables override that file.
- **If the home directory is not mounted on the compute nodes**, put `atomate2.yaml` and
  `pmgrc.yaml` on the shared file system. Then uncomment the `ATOMATE2_CONFIG_FILE` and
  `PMG_CONFIG_FILE` lines in the workers' `pre_run`.
- **Keep the templates in this folder free of real values.** Edit only the installed copies,
  because the project file contains secrets.
