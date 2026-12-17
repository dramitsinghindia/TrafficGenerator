#!/usr/bin/env python3
\"\"\"
trex_alerting.py - Enterprise Alerting Module for TRex

Sends webhook notifications to Slack, PagerDuty, or generic HTTP endpoints
when TRex tests fail, experience packet loss above threshold, or complete.

Usage:
    from trex_alerting import AlertManager
    
    alert_manager = AlertManager(slack_webhook=\"https://hooks.slack.com/services/...\")
    alert_manager.send_alert(
        title=\"TRex Test Failed\",
        message=\"Test 12345 experienced 15% packet loss\",
        severity=\"error\",
        details={\"test_id\": \"12345\", \"loss\": 15.2}
    )
\"\"\"
import os
import sys
import json
import logging
import requests

logging.basicConfig(
    level=logging.INFO,
    format=\"%(asctime)s [%(levelname)s] %(message)s\",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger(\"trex_alerting\")


class AlertManager:
    \"\"\"Manages multi-channel alerting for TRex test events.\"\"\"

    def __init__(self, slack_webhook=None, pagerduty_key=None, generic_webhook=None):
        self.slack_webhook = slack_webhook or os.environ.get(\"SLACK_WEBHOOK_URL\")
        self.pagerduty_key = pagerduty_key or os.environ.get(\"PAGERDUTY_INTEGRATION_KEY\")
        self.generic_webhook = generic_webhook or os.environ.get(\"GENERIC_WEBHOOK_URL\")

    def send_slack(self, title, message, severity=\"info\"):
        \"\"\"Send notification to Slack via Webhook.\"\"\"
        if not self.slack_webhook:
            return False

        color = \"#198754\"  # green
        if severity == \"warning\":
            color = \"#ffc107\"
        elif severity == \"error\":
            color = \"#dc3545\"

        payload = {
            \"attachments\": [{
                \"color\": color,
                \"title\": f\"[TRex] {title}\",
                \"text\": message,
                \"footer\": \"TRex Enterprise Automation\",
                \"ts\": int(__import__(\"time\").time()),
            }]
        }

        try:
            resp = requests.post(self.slack_webhook, json=payload, timeout=5)
            if resp.status_code == 200:
                logger.info(\"Slack alert sent successfully\")
                return True
            else:
                logger.error(f\"Failed to send Slack alert: status {resp.status_code}\")
                return False
        except Exception as e:
            logger.error(f\"Exception sending Slack alert: {e}\")
            return False

    def send_pagerduty(self, title, message, severity=\"error\"):
        \"\"\"Send event to PagerDuty Events API v2.\"\"\"
        if not self.pagerduty_key:
            return False

        url = \"https://events.pagerduty.com/v2/enqueue\"
        payload = {
            \"routing_key\": self.pagerduty_key,
            \"event_action\": \"trigger\",
            \"payload\": {
                \"summary\": f\"TRex Alert: {title} - {message}\",
                \"source\": \"trex-cluster\",
                \"severity\": severity if severity in [\"info\", \"warning\", \"error\", \"critical\"] else \"error\",
                \"component\": \"traffic-generator\",
            },
        }

        try:
            resp = requests.post(url, json=payload, timeout=5)
            if resp.status_code in (200, 202):
                logger.info(\"PagerDuty event sent successfully\")
                return True
            else:
                logger.error(f\"Failed to send PagerDuty event: status {resp.status_code}\")
                return False
        except Exception as e:
            logger.error(f\"Exception sending PagerDuty event: {e}\")
            return False

    def send_webhook(self, title, message, severity=\"info\", details=None):
        \"\"\"Send JSON payload to generic webhook endpoint.\"\"\"
        if not self.generic_webhook:
            return False

        payload = {
            \"title\": title,
            \"message\": message,
            \"severity\": severity,
            \"details\": details or {},
            \"timestamp\": __import__(\"datetime\").datetime.now(__import__(\"datetime\").timezone.utc).isoformat(),
        }

        try:
            resp = requests.post(self.generic_webhook, json=payload, timeout=5)
            if resp.status_code in (200, 201, 202):
                logger.info(\"Generic webhook sent successfully\")
                return True
            else:
                logger.error(f\"Failed to send webhook: status {resp.status_code}\")
                return False
        except Exception as e:
            logger.error(f\"Exception sending webhook: {e}\")
            return False

    def send_alert(self, title, message, severity=\"info\", details=None):
        \"\"\"Broadcast alert across all configured channels.\"\"\"
        logger.warning(f\"Alert [{severity.upper()}] {title}: {message}\")
        self.send_slack(title, message, severity)
        self.send_pagerduty(title, message, severity)
        self.send_webhook(title, message, severity, details)


if __name__ == \"__main__\":
    print(\"TRex Alert Manager module loaded.\")
    print(\"Set SLACK_WEBHOOK_URL, PAGERDUTY_INTEGRATION_KEY, or GENERIC_WEBHOOK_URL env vars.\")
