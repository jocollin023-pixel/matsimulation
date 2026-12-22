# Setting up the platform on one node

This guide installs the whole platform in **production mode** on one Ubuntu 24.04 machine. That
machine is the web server and also the Slurm compute node. It can be a workstation, a server, or a
virtual machine (VMware, VirtualBox).

For several machines (a head node plus compute nodes), see [setup-cluster.md](setup-cluster.md).

| On the node | How |
|---|---|
| nginx with HTTPS | the only service reachable from the network (ports 80 and 443) |
| Frontend (Dash), backend (Django), Python Lab | gunicorn and daphne as systemd user services, on `127.0.0.1` |
| MongoDB 8.0 with authentication | `127.0.0.1:27017` |
| jobflow-remote Runner | systemd user service; submits the jobs with `sbatch` |
| Slurm (`slurmctld` + `slurmd`) | one partition with the node's cores, minus memory kept for the services |
| Programs | VASP, QE, CP2K, ABINIT, LAMMPS built from source ([programs-and-data.md](programs-and-data.md)); ML force fields with `--ml` |

```text
 browser ─https─► nginx :443 ─► frontend :8050 ─► backend :8000 ─► MongoDB :27017
                       └─/ws/─► daphne :8001                 ▲
                    Runner ─sbatch─► Slurm (this node) ──────┘  jobs run in the worker env
```

## 1. Requirements

| | Recommended | Minimum |
|---|---|---|
| CPUs | 8 or more | 4 |
| Memory | 16 GB | 6 GB (the services use about 2.5 GB, and the rest goes to jobs) |
| Disk | 100 GB | 40 GB (worker env about 3 GB, data about 1 GB, plus the job directories) |
| Address | fixed (a DHCP reservation, or a VM in bridged mode) | the certificate and `.env` contain it |
| Access | an account with `sudo` and internet access | |

## 2. Quick start

```bash
git clone <repository> ~/MP && cd ~/MP
scripts/setup/setup_single_node.sh --detect          # look at this node; changes nothing; no sudo
sudo scripts/setup/setup_single_node.sh              # full setup; asks before each decision
```

`--detect` prints what the script found and what it would use:

```text
==> 1. This node
    host        node1 (192.168.1.20, network 192.168.1.0/24)
    OS          Ubuntu 24.04.1 LTS
    CPUs        8 (8 sockets x 1 cores x 1 threads)
    memory      15800 MB; Slurm gets 11230 MB (4096 MB kept for the services)
    programs    CP2K /home/me/src/cp2k-2024.1/exe/local (cp2k.psmp)
                ABINIT /opt/sw/abinit-10.0.9/install/bin (abinit)
                VASP, QE, LAMMPS, AIMS not found
    platform    user me, files /home/me/mpplatform, checkout /home/me/MP
```

If a program build was not found, add `--search DIR`. The script looks for `vasp_std`, `pw.x`,
`cp2k.psmp`, `abinit`, `lmp` and `aims.x` in `PATH`, then up to 6 levels deep under `/opt`,
`/usr/local`, `/shared/sw` and `/home/*/{Documents,opt,sw,apps}`.

### Options

| Option | Use |
|---|---|
| `--user NAME` | account that runs the platform (default: the user who ran `sudo`) |
| `--app DIR` / `--root DIR` | where the checkout and the platform files go (defaults in section 3) |
| `--public-host HOST` | name or IP that users type (default: the node's first IP) |
| `--partition NAME` | Slurm partition (default: the existing default partition, else `batch`) |
| `--reserve-mb N` | memory kept from Slurm for the web services and MongoDB |
| `--ml` | adds CHGNet and MACE (CPU PyTorch) to the worker environment |
| `--vasp-potcars PATH` | your licensed `potpaw_PBE.54` folder or archive |
| `--cp2k-data DIR` | CP2K's `data/` folder (default: next to the detected `cp2k.psmp`, else GitHub) |
| `--search DIR` | extra place to look for program builds (can be repeated) |
| `--reconfigure` | rewrite `site/site.conf` from the detection (otherwise it is kept) |
| `--reconfigure-slurm` | rewrite `slurm.conf` even if Slurm already works |
| `--skip-data`, `--skip-slurm`, `--skip-mongodb`, `--no-firewall` | leave that part out |
| `--dry-run` | print the commands without running them |
| `--yes` | accept every default without asking. A new administrator password is then printed once |

The script is **idempotent**: run it again after a change, and it keeps what already works.

## 3. What the script does

| Step | What happens |
|---|---|
| 1. This node | Detects the OS, CPUs (sockets, cores, threads), memory, network and program builds |
| 2. System packages | Compilers, Python 3.12, OpenMPI, OpenBLAS, ScaLAPACK, FFTW, HDF5, libxc, netCDF (what the source builds need) |
| 3. Checkout | Uses this checkout if the platform user owns it. Otherwise copies it to `/opt/mpplatform/app` |
| 4. Site configuration | Writes `site/site.conf` from the detection: paths, partition, cores, job limits, `<ID>_BIN` of the programs found |
| 5. MongoDB | Installs MongoDB 8.0, creates the root and platform users with random passwords, and turns on authentication. The root password goes to `/etc/mpp/mongodb-admin.txt` (mode 600) |
| 6. Slurm | Keeps a working Slurm. Otherwise installs munge, slurmctld and slurmd and writes `slurm.conf` (see below) |
| 7. Python environments | `.venv-backend`, `.venv-frontend`, and the worker environment `<root>/worker-env` (the jobs' Python, same pinned versions) |
| 8. Configuration files | `scripts/setup/configure.py`: everything under `site/generated/` and the deployment keys of `.env` ([programs-and-data.md](programs-and-data.md), section 1) |
| 9. Programs' data | `scripts/setup/prepare_data.py --qe --abinit --cp2k`: SSSP, PseudoDojo, CP2K basis sets, into `<checkout>/data` |
| 10. Platform database | Indexes, the catalog, the first administrator account, and the jobflow-remote queue |
| 11. Services | The four user services with linger (they start at boot); nginx with a self-signed certificate; ufw allowing SSH, 80 and 443 |
| 12. Check | `scripts/deploy/check_head_node.py`; prints only the WARN and FAIL lines |

**Default locations:**

- The checkout stays where it is when it belongs to the platform user (for example `~/MP`), and the
  platform files go to `~/mpplatform`.
- With a dedicated account (`--user mpplatform`), the checkout goes to `/opt/mpplatform/app` and the
  files to `/opt/mpplatform`.

```
<checkout>/                     MPP_APP
├── site/site.conf              the one file to edit
├── site/generated/             configure.py output (do not edit)
├── data/                       pseudopotentials, basis sets
└── .env                        secrets and Django settings (mode 600)
<root>/                         MPP_ROOT
├── worker-env/                 the jobs' Python
├── jobs/single  jobs/multi     job run directories
└── var/                        Runner files, Python Lab
```

**Slurm on one node.**

- The node is both controller and compute node.
- `RealMemory` is 97 % of the node's memory minus a reserve for the services: 30 % of the memory,
  at least 1.5 GB and at most 4 GB. Change it with `--reserve-mb`.
- `DefMemPerCPU` = RealMemory ÷ CPUs. This matters because the platform asks Slurm for cores and
  time, not memory. Without a default, each job would take all the memory and jobs would run one
  at a time.
- `MpiDefault=pmix`, and cgroup confinement of cores and memory.

## 4. Programs

Install (build) the programs from source as described in
[programs-and-data.md](programs-and-data.md), section 4. Do this before running the script, or at
any time afterwards. Building a program afterwards takes two steps, as the platform user:

```bash
nano site/site.conf                         # e.g. QE_BIN=/opt/sw/qe-7.2/bin
python3 scripts/setup/configure.py          # regenerates programs/qe.sh, prints the program report
python3 scripts/setup/prepare_data.py --qe  # if its data is not there yet
systemctl --user restart mpplatform-runner
```

Nothing in the jobflow-remote project changes. The program's execution configuration `qe` always
sources `site/generated/programs/qe.sh`.

## 5. First login and first calculation

1. Open `https://<PUBLIC_HOST>`. The browser warns about the self-signed certificate: choose
   *Advanced → Proceed*. Log in as the administrator: the password was asked for, or printed once
   with `--yes`.
2. **Admin → Catalog.**
   - Untick **Enabled** for the programs that are not installed.
   - The exec_config field can stay empty, because the platform uses the program id (`vasp`, `qe`,
     `cp2k`, ...).
   - Set the properties you want to offer to **validated**. In production, testing properties are
     hidden from users.
3. **New calculation.** Upload a small structure, such as Si with 2 atoms. Choose a program and
   **Static**, profile **Quick**, and submit.
4. Watch the calculation:

   ```bash
   squeue
   source site/generated/runner.env && jf job list     # READY → SUBMITTED → RUNNING → COMPLETED
   ```

   The **Results** tab shows the energy, and the **Files** tab shows the run directory.

Publish only properties whose program is installed. A job of a missing program fails at once, and
its `queue.err` reads `mpp: <program> is not installed on this site`.

## 6. Daily use

| Task | Command (as the platform user) |
|---|---|
| Status | `systemctl --user status 'mpplatform-*'`; `sudo systemctl status nginx mongod slurmctld slurmd` |
| Logs | `journalctl --user -u mpplatform-backend -f` (also `-frontend`, `-ws`, `-runner`) |
| Runner | `source site/generated/runner.env && jf runner status` |
| A job's output | `<root>/jobs/single/.../queue.out` and `queue.err` |
| After editing `site.conf` | `python3 scripts/setup/configure.py`, then restart the services it lists |
| After editing `.env` | `systemctl --user restart mpplatform-backend mpplatform-frontend mpplatform-ws` |
| Data status | `python3 scripts/setup/prepare_data.py --status` |
| Node stuck in `drain` or `down` (e.g. after a VM suspend) | `sudo scontrol update nodename=$(hostname -s) state=resume` |
| Backup | `mongodump` (the root user is in `/etc/mpp/mongodb-admin.txt`), plus `.env` and `site/site.conf` |

After a reboot everything starts by itself.

## 7. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Login works but you land back on the login page | You opened `http://` or port 8050. Production cookies need HTTPS: use `https://<host>` |
| `400 Bad Request` / `DisallowedHost` | The address is not in `DJANGO_ALLOWED_HOSTS`. Set `PUBLIC_HOST` in `site.conf`, run configure.py, and rerun the script (new certificate) |
| nginx `502 Bad Gateway` | A web service is down: `systemctl --user status 'mpplatform-*'` |
| Calculations stay **queued** | The Runner is not running: `journalctl --user -u mpplatform-runner` |
| Jobs stay `PD` in `squeue` | `squeue -o '%i %R'` shows the reason. `Resources`: the cores or memory are in use. A drained node: resume it |
| `queue.err`: `mpp: X is not installed` | `X_BIN` is empty in `site.conf`; install the program or disable it in the catalog |
| `queue.err`: `mpp: worker environment ... is missing` | Rerun the script, or `--ml` if the force fields are missing |
| `Requested node configuration is not available` | `CORES_PER_NODE` in `site.conf` is larger than the node's CPUs; run configure.py |
| Jobs killed with `OUT_OF_MEMORY` | Lower `MAX_JOBS_SINGLE`, or raise `--reserve-mb` and rerun with `--reconfigure-slurm` |
| MACE fails downloading its model | No internet on the node at the first run. Run once by hand: `<root>/worker-env/bin/python -c "from mace.calculators import mace_mp; mace_mp()"` |
| The address of the node changed | Set `PUBLIC_HOST` in `site.conf` and rerun `sudo scripts/setup/setup_single_node.sh` |
