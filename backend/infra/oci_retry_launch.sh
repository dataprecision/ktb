#!/bin/bash
# Auto-retry OCI ARM instance launch until capacity is available
# Usage: bash infra/oci_retry_launch.sh
# Ctrl+C to stop

TENANCY=$(grep tenancy ~/.oci/config | cut -d= -f2)
AD="cluZ:AP-MUMBAI-1-AD-1"
SUBNET_ID="ocid1.subnet.oc1.ap-mumbai-1.aaaaaaaas4n7hwz26lvpujeqdgss74k2b74uqj5g64vfjzd6hyp5vl4dlqea"
IMAGE_ID="ocid1.image.oc1.ap-mumbai-1.aaaaaaaahzcec4tjbvlvkptojwrc5zo4zazgdnwwyg5f5ayjpkreigtzwpxa"
SSH_KEY_FILE="/Users/ketav/.ssh/oci_ktb.pub"

ATTEMPT=0

while true; do
    ATTEMPT=$((ATTEMPT + 1))
    NOW=$(date '+%Y-%m-%d %H:%M:%S')
    echo "[$NOW] Attempt #$ATTEMPT — launching VM.Standard.A1.Flex (1 OCPU, 6GB)..."

    RESULT=$(oci compute instance launch \
      --compartment-id "$TENANCY" \
      --availability-domain "$AD" \
      --shape "VM.Standard.A1.Flex" \
      --shape-config '{"ocpus":1,"memoryInGbs":6}' \
      --image-id "$IMAGE_ID" \
      --subnet-id "$SUBNET_ID" \
      --display-name "ktb-bot" \
      --assign-public-ip false \
      --ssh-authorized-keys-file "$SSH_KEY_FILE" 2>&1)

    if echo "$RESULT" | grep -q '"lifecycle-state"'; then
        echo ""
        echo "SUCCESS! Instance launched!"
        echo "$RESULT" | grep -E '"id"|"display-name"|"lifecycle-state"'
        INSTANCE_ID=$(echo "$RESULT" | python3 -c "import sys,json; print(json.load(sys.stdin)['data']['id'])" 2>/dev/null)
        echo ""
        echo "Instance ID: $INSTANCE_ID"
        echo "Waiting for RUNNING state..."

        oci compute instance get --instance-id "$INSTANCE_ID" --wait-for-state RUNNING --max-wait-seconds 300 2>&1 | grep -E '"lifecycle-state"'

        echo ""
        echo "Done! Now run:"
        echo "  INSTANCE_ID=$INSTANCE_ID"
        echo ""
        echo "Next steps: assign reserved public IP and SSH in."
        break
    elif echo "$RESULT" | grep -q "Out of host capacity"; then
        echo "  -> Out of capacity. Retrying in 60s..."
        sleep 60
    else
        echo "  -> Unexpected error:"
        echo "$RESULT" | head -5
        echo "  -> Retrying in 60s..."
        sleep 60
    fi
done
