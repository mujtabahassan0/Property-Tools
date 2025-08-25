# Deployment Setup for PropertyTools.ai

This guide explains how to set up automatic deployment from GitHub Actions to the staging environment at `stagingbe.propertytools.ai`.

## GitHub Actions Setup

The deployment works by triggering a workflow whenever code is pushed to the `dev` branch. The workflow connects to your EC2 instance and uses the existing Git repository to pull the latest changes.

### Step 1: Set Up SSH Access for GitHub Actions

1. Add your EC2 SSH private key (the same one you use to connect to the instance) as a GitHub secret:
   - Go to your GitHub repository
   - Navigate to Settings > Secrets and variables > Actions
   - Click "New repository secret"
   - Name: `STAGING_SSH_PRIVATE_KEY`
   - Value: Copy the entire contents of your `propertyToolsStaging.pem` file

### Step 2: Verify Workflow Configuration

The workflow configuration is already set up in `.github/workflows/deploy-staging.yml`. It uses the `appleboy/ssh-action` GitHub Action to securely connect to your EC2 instance.

The workflow will:
1. Connect to your EC2 instance via SSH
2. Pull the latest code from the `dev` branch
3. Backup and restore environment variables
4. Rebuild and restart the Docker containers

The workflow uses these connection parameters:
- Host: ec2-18-220-132-153.us-east-2.compute.amazonaws.com
- Username: ubuntu
- Key: Your SSH private key (from the `STAGING_SSH_PRIVATE_KEY` secret)

### Step 3: Optional: Set Up Slack Notifications

To receive Slack notifications for deployments:
1. Create a Slack webhook
2. Add it as a GitHub secret named `SLACK_WEBHOOK`

## Security Considerations

This approach takes advantage of the existing Git integration on your EC2 instance. The benefits are:

1. Simplicity: Uses the existing Git setup without additional configuration
2. Reliability: No need to transfer files between systems
3. Version control: Uses Git's built-in version tracking and rollback capabilities
4. Security: Uses a specialized SSH action that handles connections securely

## How It Works

1. When code is pushed to the `dev` branch, the GitHub Actions workflow is triggered
2. The workflow uses the `appleboy/ssh-action` to securely connect to your EC2 instance
3. It runs Git commands to update the repository to the latest commit
4. It preserves your environment configuration
5. It rebuilds and restarts the Docker containers with the new code

## Troubleshooting

If deployments fail, check:
1. The GitHub secret `STAGING_SSH_PRIVATE_KEY` is properly set and contains the complete private key
2. The EC2 instance is running and accessible
3. The Git repository on the EC2 instance is correctly configured
4. The directory paths in the workflow match your actual setup on the server 