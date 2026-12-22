#!/bin/bash
#SBATCH --job-name=relax
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=8
#SBATCH --time=0-0:15:0
#SBATCH --output=/home/mat/mpplatform/jobs/single/d2/4f/09/d24f09f7-84e9-47ab-9deb-96968cb002c7_1/queue.out
#SBATCH --error=/home/mat/mpplatform/jobs/single/d2/4f/09/d24f09f7-84e9-47ab-9deb-96968cb002c7_1/queue.err

cd /home/mat/mpplatform/jobs/single/d2/4f/09/d24f09f7-84e9-47ab-9deb-96968cb002c7_1
export MPP_JOB_START=$(date +%s); source "/home/mat/Documents/MP/site/generated/mpp-env.sh" || exit 3
source "$MPP_ETC/programs/cp2k.sh" || exit 3
jf -fe execution run /home/mat/mpplatform/jobs/single/d2/4f/09/d24f09f7-84e9-47ab-9deb-96968cb002c7_1
python -m backend.engines.workflow.usage_probe || true