#!/bin/bash
#SBATCH --job-name=static
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=8
#SBATCH --time=0-0:15:0
#SBATCH --output=/home/mat/mpplatform/jobs/single/7e/f7/35/7ef7352e-ae92-47ed-a69f-9b452e81ad66_1/queue.out
#SBATCH --error=/home/mat/mpplatform/jobs/single/7e/f7/35/7ef7352e-ae92-47ed-a69f-9b452e81ad66_1/queue.err

cd /home/mat/mpplatform/jobs/single/7e/f7/35/7ef7352e-ae92-47ed-a69f-9b452e81ad66_1
export MPP_JOB_START=$(date +%s); source "/home/mat/Documents/MP/site/generated/mpp-env.sh" || exit 3
source "$MPP_ETC/programs/abinit.sh" || exit 3
jf -fe execution run /home/mat/mpplatform/jobs/single/7e/f7/35/7ef7352e-ae92-47ed-a69f-9b452e81ad66_1
python -m backend.engines.workflow.usage_probe || true