#!/bin/bash
#SBATCH --job-name=static
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=8
#SBATCH --time=0-0:15:0
#SBATCH --output=/home/mat/mpplatform/jobs/single/09/ad/e1/09ade17c-63ed-4550-9eab-9aff1bfe2b2e_1/queue.out
#SBATCH --error=/home/mat/mpplatform/jobs/single/09/ad/e1/09ade17c-63ed-4550-9eab-9aff1bfe2b2e_1/queue.err

cd /home/mat/mpplatform/jobs/single/09/ad/e1/09ade17c-63ed-4550-9eab-9aff1bfe2b2e_1
export MPP_JOB_START=$(date +%s); source "/home/mat/Documents/MP/site/generated/mpp-env.sh" || exit 3
source "$MPP_ETC/programs/qe.sh" || exit 3
jf -fe execution run /home/mat/mpplatform/jobs/single/09/ad/e1/09ade17c-63ed-4550-9eab-9aff1bfe2b2e_1
python -m backend.engines.workflow.usage_probe || true