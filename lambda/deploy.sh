#!/usr/bin/env bash
set -euo pipefail

# KTB Lambda deployment script
# Usage:
#   ./deploy.sh                       # Deploy testnet (default profile)
#   ./deploy.sh mainnet               # Deploy mainnet
#   ./deploy.sh testnet --guided      # First-time guided deployment
#
# Uses AWS profile "ktb" by default. Override with AWS_PROFILE env var.

export AWS_PROFILE="${AWS_PROFILE:-ktb}"

STAGE="${1:-testnet}"
EXTRA_ARGS="${@:2}"

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
INFRA_DIR="$(dirname "$SCRIPT_DIR")/infra"

echo "=== KTB Trading Bot Deployment ==="
echo "Stage:       ${STAGE}"
echo "AWS Profile: ${AWS_PROFILE}"
echo "Account:     $(aws sts get-caller-identity --query Account --output text)"
echo "Template:    ${INFRA_DIR}/template.yaml"
echo ""

# Validate stage
if [[ "$STAGE" != "testnet" && "$STAGE" != "mainnet" ]]; then
    echo "ERROR: Stage must be 'testnet' or 'mainnet'"
    exit 1
fi

# Safety check for mainnet
if [[ "$STAGE" == "mainnet" ]]; then
    echo "WARNING: Deploying to MAINNET with REAL funds"
    read -p "Are you sure? (yes/no): " confirm
    if [[ "$confirm" != "yes" ]]; then
        echo "Aborted."
        exit 0
    fi
fi

# Build
echo "Building Lambda package..."
cd "$INFRA_DIR"
sam build --template-file template.yaml

# Deploy
echo "Deploying to AWS..."
sam deploy \
    --stack-name "ktb-trading-${STAGE}" \
    --parameter-overrides "Stage=${STAGE}" \
    --capabilities CAPABILITY_IAM \
    --no-confirm-changeset \
    --no-fail-on-empty-changeset \
    --profile "${AWS_PROFILE}" \
    --region us-east-1 \
    $EXTRA_ARGS

echo ""
echo "=== Deployment complete ==="
echo ""
echo "Next steps:"
echo "  1. Update the Binance API secret:"
echo "     aws secretsmanager put-secret-value \\"
echo "       --secret-id ktb/binance/${STAGE} \\"
echo "       --secret-string '{\"api_key\": \"YOUR_KEY\", \"api_secret\": \"YOUR_SECRET\"}' \\"
echo "       --profile ${AWS_PROFILE}"
echo ""
echo "  2. Test manually:"
echo "     aws lambda invoke --function-name ktb-trading-${STAGE} --payload '{}' /dev/stdout --profile ${AWS_PROFILE}"
echo ""
echo "  3. Check logs:"
echo "     sam logs -n TradingFunction --stack-name ktb-trading-${STAGE} --profile ${AWS_PROFILE} --tail"
