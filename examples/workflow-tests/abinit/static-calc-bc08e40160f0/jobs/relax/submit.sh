#!/bin/bash
#SBATCH --job-name=relax
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=8
#SBATCH --time=0-0:15:0
#SBATCH --output=/home/mat/mpplatform/jobs/single/a8/b3/e2/a8b3e255-dde3-4244-8fc1-2c15f46ea781_1/queue.out
#SBATCH --error=/home/mat/mpplatform/jobs/single/a8/b3/e2/a8b3e255-dde3-4244-8fc1-2c15f46ea781_1/queue.err

cd /home/mat/mpplatform/jobs/single/a8/b3/e2/a8b3e255-dde3-4244-8fc1-2c15f46ea781_1
export MPP_JOB_START=$(date +%s); source "/home/mat/Documents/MP/site/generated/mpp-env.sh" || exit 3
source "$MPP_ETC/programs/abinit.sh" || exit 3
jf -fe execution run /home/mat/mpplatform/jobs/single/a8/b3/e2/a8b3e255-dde3-4244-8fc1-2c15f46ea781_1
python -m backend.engines.workflow.usage_probe || true