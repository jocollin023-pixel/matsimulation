# Programs, data and the site configuration

This page is the reference behind the two setup guides:

- [setup-single-node.md](setup-single-node.md): one machine
- [setup-cluster.md](setup-cluster.md): head node plus compute nodes

It covers:

1. The single site file, `site/site.conf`, and what `configure.py` generates from it.
2. The standard jobflow-remote execution configuration (the same for every site).
3. The programs' data folder: pseudopotentials, basis sets and potentials (`prepare_data.py`).
4. Building VASP, Quantum ESPRESSO with QEpy, CP2K, ABINIT and LAMMPS from source.

## 1. One site file, generated configuration

Every site-specific value lives in **`site/site.conf`**. The setup scripts write it from what they
detect, and the template is [deploy/site.conf.example](../deploy/site.conf.example). The MongoDB
password is the only exception: it stays in `.env` (`MONGODB_URI`).

```
site/site.conf ──► python3 scripts/setup/configure.py ──► site/generated/
                                                           ├── mpp-env.sh             sourced by every job and by the Runner
                                                           ├── programs/<id>.sh       one per program: PATH, modules, command
                                                           ├── jfremote/mp_prod.yaml  jobflow-remote project (mode 600)
                                                           ├── runner.env             environment of the Runner service
                                                           ├── atomate2.yaml, pmgrc.yaml
                                                           ├── systemd/*.service      the four platform services
                                                           └── nginx-mpplatform.conf
```

`configure.py` also updates the deployment keys of `.env`: paths, `JOBFLOW_REMOTE_PROJECTS_FOLDER`,
`PMG_CONFIG_FILE` and the Slurm limits. It first saves a copy as `.env.bak-<time>`, and it keeps the
secrets. `site/` and `data/` are git-ignored.

**After any change to `site.conf`:**

```bash
python3 scripts/setup/configure.py            # add --check to validate without writing
systemctl --user restart mpplatform-runner mpplatform-backend   # as the platform user
```

The jobs read the generated files when they start, so new jobs use the change right away. The
Runner and the backend read them only at start, so restart them.

### Keys of site.conf

| Key | Meaning |
|---|---|
| `MPP_MODE` | `single` or `cluster` |
| `MPP_USER` | account that runs the services and submits the jobs |
| `MPP_APP` | the checkout. On a cluster it must be on the shared folder |
| `MPP_ROOT` | platform files. Shared on a cluster |
| `MPP_DATA` | the programs' data folder (section 3). Default `${MPP_APP}/data` |
| `MPP_WORKER_ENV` | Python environment the jobs run in |
| `MPP_JOBS`, `MPP_VAR` | job run directories, Runner and Python Lab files |
| `MPP_ETC` | where the generated files go. Default `${MPP_APP}/site/generated` |
| `PUBLIC_HOST` | name or IP that users type in the browser |
| `SLURM_PARTITION`, `SLURM_ACCOUNT`, `SLURM_QOS` | where the jobs are submitted |
| `CORES_PER_NODE`, `MAX_NODES` | node size and largest job; they limit what users can request |
| `MAX_WALLTIME_HOURS`, `SINGLE_NODE_WALLTIME_HOURS` | wall-time limits |
| `MAX_JOBS_SINGLE`, `MAX_JOBS_MULTI` | jobs the Runner keeps in Slurm at once, per worker |
| `MPI_LAUNCHER` | how parallel programs start inside a job: `mpirun` (always works) or `srun` (needs an MPI built with PMIx or PMI2) |
| `<ID>_BIN` | directory of the program's executables. Empty means the program is not offered |
| `<ID>_MODULES` | environment modules to load first (optional) |
| `<ID>_SETUP` | a file to source first, e.g. `<cp2k>/tools/toolchain/install/setup` or Intel's `setvars.sh` (optional) |
| `CP2K_EXE`, `LAMMPS_EXE`, `AIMS_EXE` | executable name when it varies with the build |
| `FORCEFIELD_THREADS` | OpenMP threads of an ML force-field job |
| `MONGO_*` | MongoDB host, port, user, auth database and database names |

`<ID>` is one of `VASP`, `QE`, `CP2K`, `ABINIT`, `LAMMPS` or `AIMS`.

## 2. The standard jobflow-remote execution configuration

The project template [deploy/jfremote/mp_prod.yaml](../deploy/jfremote/mp_prod.yaml) is the same
for every site. Only `@KEY@` placeholders (paths, limits, MongoDB) are filled in.

- **Workers.** `vasp_single` (one node) and `vasp_multi` (several nodes) are local Slurm workers.
  Their `pre_run` is

  ```bash
  source "<MPP_ETC>/mpp-env.sh" || exit 3
  ```

  This activates the worker environment, puts the checkout on `PYTHONPATH`, and exports the data
  paths (`ATOMATE2_CONFIG_FILE`, `PMG_CONFIG_FILE`, `ABIPY_PSREPOS_ROOT`, `QE_PSEUDO_DIR`,
  `LAMMPS_POTENTIALS`, ...).
- **Execution configurations.** There is one per program, named after the program id, and each is a
  single line:

  ```yaml
  exec_config:
    cp2k:
      pre_run: source "$MPP_ETC/programs/cp2k.sh" || exit 3
  ```

  The generated `programs/cp2k.sh` holds the site's details. For example:

  ```bash
  export PATH=/shared/sw/cp2k-2024.1/exe/local:"$PATH"
  export ATOMATE2_CP2K_CMD="$MPP_MPI cp2k.psmp"
  ```
- **A program that is not installed** has an empty `<ID>_BIN`. Its file prints
  `mpp: <program> is not installed on this site` and exits with code 3, so its jobs fail at once
  with that message in `queue.err`.
- **The backend's choice.** It uses the execution configuration named after the program
  (`vasp`, `qe`, `cp2k`, `abinit`, `aims`, `lammps`, `forcefields`). An administrator can still
  enter another name on the Catalog admin page.

Commands that each program file sets:

| Program | Variables (with `MPI_LAUNCHER=mpirun`) |
|---|---|
| VASP | `ATOMATE2_VASP_CMD="mpirun vasp_std"`, `ATOMATE2_VASP_GAMMA_CMD`, `ATOMATE2_VASP_NCL_CMD` |
| QE | `QE_BIN_DIR=<QE_BIN>`, `QE_MPI_COMMAND=mpirun` (pw.x itself runs in Python through QEpy) |
| CP2K | `ATOMATE2_CP2K_CMD="mpirun cp2k.psmp"` |
| ABINIT | `ATOMATE2_ABINIT_CMD=abinit`, `ATOMATE2_ABINIT_MPIRUN_CMD=mpirun` |
| LAMMPS | `ATOMATE2_LAMMPS_CMD=lmp`, `ATOMATE2_LAMMPS_MPICMD=mpirun` |
| FHI-aims | `ATOMATE2_AIMS_CMD="mpirun aims.x > aims.out"` |
| force fields | `OMP_NUM_THREADS=<FORCEFIELD_THREADS>` |

To see exactly what a job of program X gets, in a clean shell:

```bash
bash -c 'source site/generated/mpp-env.sh && source site/generated/programs/cp2k.sh && env | grep -E "ATOMATE2|QE_|PATH"'
```

`scripts/deploy/check_head_node.py` and `check_cluster_side.py` evaluate the same chain for every
program.

## 3. The programs' data folder

All pseudopotentials, basis sets and potentials live in **one folder**, `MPP_DATA` (default
`<checkout>/data`). `mpp-env.sh` and `pmgrc.yaml` point every code there, so nothing else needs
configuring.

```
data/
├── qe/SSSP_efficiency/  SSSP_precision/                 SSSP 1.3.0 PBE (Materials Cloud), --qe
├── qe/PseudoDojo_NC_SR_PBE/  PseudoDojo_NC_FR_PBE/       PseudoDojo 0.4 norm-conserving UPF, --qe-extra
├── abinit/pseudos/ONCVPSP-PBE-SR-PDv0.4/  ...-PBEsol-...  PseudoDojo tables via abipy, --abinit
├── cp2k/raw/   cp2k/pmg/                                 CP2K basis sets and potentials, --cp2k
├── vasp/potcars/POT_GGA_PAW_PBE_54/                      your licensed POTCARs, --vasp-potcars
├── lammps/potentials/                                    from the LAMMPS source, --lammps-potentials
├── downloads/                                            archives (removable: --clean-downloads)
└── MANIFEST.json                                         what was installed, from where, when
```

```bash
python3 scripts/setup/prepare_data.py --all          # QE (SSSP), ABINIT, CP2K
python3 scripts/setup/prepare_data.py --qe-extra     # PseudoDojo UPF, used by spin-orbit / NC properties
python3 scripts/setup/prepare_data.py --cp2k --cp2k-source ~/src/cp2k-2024.1/data   # from your source tree
python3 scripts/setup/prepare_data.py --vasp-potcars ~/potpaw_PBE.54.tar.gz
python3 scripts/setup/prepare_data.py --lammps-potentials ~/src/lammps/potentials
python3 scripts/setup/prepare_data.py --status
```

- Run it as the platform user. The ABINIT and CP2K parts use `abips.py` and `pmg` from the
  worker environment.
- The SSSP archives are checked against their MD5 sums. Downloads try the Materials Cloud archive
  first and its failover mirror second.
- A part that is already present is skipped. `--force` redoes it.
- The full set takes about 1 GB including `downloads/`, and `--clean-downloads` frees about half
  of that.
- **VASP POTCARs are licensed.** They are never downloaded: give your own copy of `potpaw_PBE.54`
  (a folder or an archive). The script converts it with `pmg config -p` and makes it readable only
  by the platform user and group.
- On a cluster, `MPP_DATA` is on the shared folder, so the compute nodes see the same files.
- The setup scripts run `--qe --abinit --cp2k`. They use CP2K's own `data/` folder when one is found
  next to the detected `cp2k.psmp`, and LAMMPS's `potentials/` the same way.

## 4. Building the programs from source

The setup scripts install the compilers and libraries (`build-essential gfortran cmake`, OpenMPI,
OpenBLAS, ScaLAPACK, FFTW, HDF5, libxc, netCDF-Fortran) on every node. Build each program
**once**, as the platform user:

- one node: under `/opt/mpplatform/sw` or your home directory
- cluster: under `/shared/sw`, so that every node sees the same path

Then set `<ID>_BIN` in `site.conf` and run `configure.py`.

> These recipes are starting points for Ubuntu 24.04 with the system OpenMPI. Check each program's
> own installation guide for the version you build. Only the CP2K build was used on the test
> machine; the VASP, QE/QEpy, ABINIT and LAMMPS recipes are untested here.

Use the same MPI for the programs and for `MPI_LAUNCHER`. With Ubuntu's OpenMPI 4.1, both
`mpirun` and `srun --mpi=pmix` work inside a Slurm allocation.

### VASP 6 (licensed source)

```bash
cd /shared/sw && tar xzf ~/vasp.6.4.3.tgz && cd vasp.6.4.3
cp arch/makefile.include.gnu_omp makefile.include
# in makefile.include, point these at the Ubuntu libraries:
#   OPENBLAS_ROOT = /usr          (LLIBS += -lopenblas)
#   SCALAPACK_ROOT = /usr         (LLIBS += -lscalapack-openmpi)
#   FFTW_ROOT = /usr              (INCS += -I/usr/include)
#   HDF5_ROOT = /usr/lib/x86_64-linux-gnu/hdf5/openmpi  (optional, CPP_OPTIONS += -DVASP_HDF5)
make DEPS=1 -j"$(nproc)" std gam ncl
ls bin/                                   # vasp_std vasp_gam vasp_ncl
```

Set `VASP_BIN=/shared/sw/vasp.6.4.3/bin`, then run
`prepare_data.py --vasp-potcars <potpaw_PBE.54>`.

### Quantum ESPRESSO with QEpy

The platform runs pw.x **inside Python** through [QEpy](https://qepy.rutgers.edu/install.html). An
installed `pw.x` alone (for example Ubuntu's `quantum-espresso` package) is not enough. QEpy needs
**QE 7.2** built with `-fPIC` (`make all`, not only `pw`), and it compiles against that tree.
The PyPI wheel (`pip install qepy`) is serial only. Build it from source for MPI.

```bash
# 1. QE 7.2, position-independent, with MPI
cd /shared/sw && git clone --depth 1 -b qe-7.2 https://gitlab.com/QEF/q-e.git qe-7.2 && cd qe-7.2
./configure CFLAGS=-fPIC FFLAGS='-fPIC -fallow-argument-mismatch' MPIF90=mpif90 \
    --with-scalapack=no BLAS_LIBS='-lopenblas' LAPACK_LIBS='-lopenblas'
make all -j"$(nproc)"                  # pw.x, projwfc.x, pp.x, ph.x, dynmat.x, epsilon.x, ...

# 2. QEpy, into the worker environment (MPP_WORKER_ENV)
source /shared/mpplatform/worker-env/bin/activate
pip install mpi4py f90wrap
cd /shared/sw && git clone --recurse-submodules https://github.com/Quantum-MultiScale/QEpy.git
qedir=/shared/sw/qe-7.2 python -m pip install -U ./QEpy     # absolute path; unset = QEpy builds its own QE
cd ~ && python -c "import qepy, qepy.driver, qepy.calculator; print(qepy.__file__)"
```

Set `QE_BIN=/shared/sw/qe-7.2/bin`, then run `prepare_data.py --qe` (and `--qe-extra` if
needed). Test with the smoke test in [HPC-environment.md](../HPC-environment.md), "Quantum ESPRESSO
through QEpy", inside an allocation.

### CP2K 2024.1

```bash
cd /shared/sw && wget https://github.com/cp2k/cp2k/releases/download/v2024.1/cp2k-2024.1.tar.bz2
tar xjf cp2k-2024.1.tar.bz2 && cd cp2k-2024.1/tools/toolchain
./install_cp2k_toolchain.sh -j"$(nproc)" --mpi-mode=openmpi --with-openmpi=system \
    --with-openblas=system --with-scalapack=system --with-fftw=system --with-libxc=install \
    --with-libint=install --with-elpa=no --with-sirius=no --with-cosma=no
cp install/arch/local.* ../../arch/
cd ../.. && source tools/toolchain/install/setup
make -j"$(nproc)" ARCH=local VERSION=psmp
ls exe/local/cp2k.psmp
```

```
CP2K_BIN=/shared/sw/cp2k-2024.1/exe/local
CP2K_SETUP=/shared/sw/cp2k-2024.1/tools/toolchain/install/setup   # libraries the toolchain built
```

`prepare_data.py --cp2k` then takes the basis sets from `cp2k-2024.1/data`, which the setup scripts
find on their own.

### ABINIT 10

```bash
cd /shared/sw && wget https://www.abinit.org/sites/default/files/packages/abinit-10.0.9.tar.gz
tar xzf abinit-10.0.9.tar.gz && cd abinit-10.0.9 && mkdir build && cd build
../configure --prefix=/shared/sw/abinit-10.0.9/install --with-mpi \
    --with-libxc=/usr --with-hdf5=/usr/lib/x86_64-linux-gnu/hdf5/openmpi \
    --with-netcdf=/usr --with-netcdf-fortran=/usr \
    LINALG_LIBS="-lscalapack-openmpi -lopenblas" FFTW3_LIBS="-lfftw3 -lfftw3f"
make -j"$(nproc)" && make install
```

Set `ABINIT_BIN=/shared/sw/abinit-10.0.9/install/bin` (it contains abinit, mrgddb and anaddb), then
run `prepare_data.py --abinit`.

### LAMMPS (optional)

```bash
cd /shared/sw && git clone -b stable --depth 1 https://github.com/lammps/lammps.git && cd lammps
cmake -S cmake -B build -D BUILD_MPI=on -D PKG_MANYBODY=on -D PKG_KSPACE=on -D PKG_MOLECULE=on \
      -D PKG_EXTRA-PAIR=on -D PKG_RIGID=on
cmake --build build -j"$(nproc)"
```

```
LAMMPS_BIN=/shared/sw/lammps/build
LAMMPS_EXE=lmp
```

Then run `prepare_data.py --lammps-potentials /shared/sw/lammps/potentials`.

### Check

As the platform user, from the checkout:

```bash
python3 scripts/setup/configure.py                    # prints which programs are configured
source site/generated/runner.env                      # the Runner's environment (worker env active)
.venv-backend/bin/python scripts/deploy/check_head_node.py --worker-python "$MPP_WORKER_ENV/bin/python"
python scripts/deploy/check_cluster_side.py            # programs, data and Python packages of the jobs
```

`check_head_node.py` checks the platform side and `check_cluster_side.py` checks the job side. Then
enable the programs on the Catalog admin page.
