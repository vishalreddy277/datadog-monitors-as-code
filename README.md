# datadog-monitors-as-code

Terraform + Python to manage Datadog monitors, dashboards, and synthetics from git. The problem this solves: monitors kept drifting from what was in git because someone would tweak thresholds in the UI and forget to update the code. Now there's a drift detection script that runs in CI and fails the pipeline if something's out of sync.

---

## Structure

```
datadog-monitors-as-code/
├── terraform/
│   ├── monitors.tf       # All monitors defined as code
│   ├── dashboards.tf     # Dashboard definitions
│   └── variables.tf
├── python/
│   ├── drift_detector.py # Compares TF state vs live DD config
│   └── alert_muter.py    # Mutes alerts during deployments
├── runbooks/
│   └── high_cpu.md       # What to actually do when the alert fires
└── .github/workflows/
    └── datadog-sync.yml
```

---

## Setup

```bash
export DD_API_KEY="your-api-key"
export DD_APP_KEY="your-app-key"

cd terraform
terraform init
terraform plan
```

---

## Monitors

Monitors are grouped by service. Each one has a `runbook_url` pointing to the relevant runbook.

```hcl
resource "datadog_monitor" "high_cpu" {
  name    = "[${var.environment}] High CPU on {{host.name}}"
  type    = "metric alert"
  message = "CPU is above 90% for 10 minutes. Check the runbook: {{runbook_url}} @pagerduty"

  query = "avg(last_10m):avg:system.cpu.user{env:${var.environment}} by {host} > 90"

  monitor_thresholds {
    critical          = 90
    critical_recovery = 80
    warning           = 75
    warning_recovery  = 65
  }

  notify_no_data    = true
  no_data_timeframe = 10
  renotify_interval = 60

  tags = ["env:${var.environment}", "managed-by:terraform"]
}
```

---

## Drift detection

The drift detector compares every monitor's threshold and query in Terraform state against what's live in Datadog. If they differ, it prints a diff and exits 1.

```bash
python python/drift_detector.py --env prod
```

Run this in CI after every deploy. You'll catch drift before it causes an incident.

---

## Muting during deploys

```bash
# Mute for 30 minutes during a deploy
python python/alert_muter.py --service payments --duration 30 --reason "Deploying v2.1.3"
```

---

## Why not just use the Datadog Terraform provider directly?

You can and should — this repo is an opinionated wrapper around it with tooling I've found useful. The provider is great; the drift is the problem.
