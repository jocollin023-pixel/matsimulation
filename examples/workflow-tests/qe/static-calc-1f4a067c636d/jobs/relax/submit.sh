#!/bin/bash
#SBATCH --job-name=relax
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=8
#SBATCH --time=0-0:15:0
#SBATCH --output=/home/mat/mpplatform/jobs/single/7c/37/7e/7c377e94-2b8f-4539-83eb-ed7399457973_1/queue.out
#SBATCH --error=/home/mat/mpplatform/jobs/single/7c/37/7e/7c377e94-2b8f-4539-83eb-ed7399457973_1/queue.err

cd /home/mat/mpplatform/jobs/single/7c/37/7e/7c377e94-2b8f-4539-83eb-ed7399457973_1
export MPP_JOB_START=$(date +%s); source "/home/mat/Documents/MP/site/generated/mpp-env.sh" || exit 3
source "$MPP_ETC/programs/qe.sh" || exit 3
jf -fe execution run /home/mat/mpplatform/jobs/single/7c/37/7e/7c377e94-2b8f-4539-83eb-ed7399457973_1
python -m backend.engines.workflow.usage_probe || true