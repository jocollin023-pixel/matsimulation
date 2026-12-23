#!/bin/bash
#SBATCH --job-name=static
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=2
#SBATCH --time=0-0:15:0
#SBATCH --output=/home/mat/mpplatform/jobs/single/15/5b/99/155b99fc-b251-4d30-86d8-fe14f362a0d2_1/queue.out
#SBATCH --error=/home/mat/mpplatform/jobs/single/15/5b/99/155b99fc-b251-4d30-86d8-fe14f362a0d2_1/queue.err

cd /home/mat/mpplatform/jobs/single/15/5b/99/155b99fc-b251-4d30-86d8-fe14f362a0d2_1
export MPP_JOB_START=$(date +%s); source "/home/mat/Documents/MP/site/generated/mpp-env.sh" || exit 3
source "$MPP_ETC/programs/qe.sh" || exit 3
jf -fe execution run /home/mat/mpplatform/jobs/single/15/5b/99/155b99fc-b251-4d30-86d8-fe14f362a0d2_1
python -m backend.engines.workflow.usage_probe || true