# Slurm limits for JupyterLab sessions (for the Slurm administrators)

JupyterLab sessions are ordinary Slurm jobs named `jhub-<user>`. They are submitted by the hub as the user, with
the QOS `lab-interactive`. Three layers limit them:

1. **The platform policy** (Admin → Policies): cores, memory and hours per session. The hub caps every session
   request to these values.
2. **The Slurm QOS** below. Slurm enforces it whatever the hub sends, so it is the real guarantee.
3. **cgroups** on the nodes (`ConstrainCores`, `ConstrainRAMSpace`): a session cannot use more than it was given.
   The assessment reports whether these are on.

Calculations (VASP, QE, ...) are **not** run inside JupyterLab sessions. The Simulation Center submits them
through the platform as their own multi-node jobs, which use the platform's existing workers and partitions.

## Suggested QOS (adapt the numbers; nothing here is applied automatically)

Nodes have 16 cores and 32 GB. The numbers below allow one session per user, of at most a node minus 4 GB, for at
most 8 hours. They also keep the lab from taking more than 2 of the 8 nodes at once.

```bash
sacctmgr -i add qos lab-interactive
sacctmgr -i modify qos lab-interactive set \
    MaxJobsPerUser=1 MaxSubmitJobsPerUser=1 \
    MaxTRESPerJob=cpu=16,mem=28G,node=1 \
    MaxWall=08:00:00 \
    GrpTRES=cpu=32,mem=56G \
    Priority=100 Flags=DenyOnLimit
# allow the lab group's users to use it (with accounting associations), e.g. for an account "mpp-lab":
sacctmgr -i add account mpp-lab Description="Materials platform JupyterLab" Organization=mpp
sacctmgr -i modify account mpp-lab set QOS+=lab-interactive
# each platform-created user is added to that account when their Unix account is created:
#   sacctmgr -i add user <name> Account=mpp-lab
```

If the site uses `AccountingStorageEnforce=associations,limits,qos`, users need an association before they can
submit. Adding the `sacctmgr add user` step to the account-creation runbook is the simplest option. The platform
does not run `sacctmgr`.

## Partition

Either use an existing partition, listed in `c.MppSlurmSpawner.partitions`, or add one that covers all 8 nodes with
the QOS as its default:

```
PartitionName=lab Nodes=node[01-08] MaxTime=08:00:00 QOS=lab-interactive State=UP OverSubscribe=NO
```

Check afterwards (as a lab user):

```bash
sbatch --qos=lab-interactive --partition=lab --cpus-per-task=2 --mem=4G --time=00:05:00 --wrap 'hostname; id'
```
