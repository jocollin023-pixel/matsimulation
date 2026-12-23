#!/bin/bash
#SBATCH --job-name=static
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=2
#SBATCH --time=0-0:15:0
#SBATCH --output=/home/mat/mpplatform/jobs/single/64/11/3f/64113fcb-b325-4586-a8b9-bd0a7b876139_1/queue.out
#SBATCH --error=/home/mat/mpplatform/jobs/single/64/11/3f/64113fcb-b325-4586-a8b9-bd0a7b876139_1/queue.err

cd /home/mat/mpplatform/jobs/single/64/11/3f/64113fcb-b325-4586-a8b9-bd0a7b876139_1
export MPP_JOB_START=$(date +%s); source "/home/mat/Documents/MP/site/generated/mpp-env.sh" || exit 3
source "$MPP_ETC/programs/qe.sh" || exit 3
jf -fe execution run /home/mat/mpplatform/jobs/single/64/11/3f/64113fcb-b325-4586-a8b9-bd0a7b876139_1
python -m backend.engines.workflow.usage_probe || true