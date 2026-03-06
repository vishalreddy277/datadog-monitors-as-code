terraform {
  required_providers {
    datadog = {
      source  = "DataDog/datadog"
      version = "~> 3.0"
    }
  }
}

provider "datadog" {
  api_key = var.datadog_api_key
  app_key = var.datadog_app_key
}

# --- Infrastructure Monitors ---

resource "datadog_monitor" "high_cpu" {
  name    = "[${var.environment}] High CPU - {{host.name}}"
  type    = "metric alert"
  message = <<-EOT
    CPU usage has been above 90% for 10 minutes on {{host.name}}.

    Runbook: ${var.runbook_base_url}/high_cpu.md

    @pagerduty-${var.environment}
  EOT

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

  tags = local.common_tags
}

resource "datadog_monitor" "high_memory" {
  name    = "[${var.environment}] High Memory - {{host.name}}"
  type    = "metric alert"
  message = <<-EOT
    Memory usage is above 85% on {{host.name}}.
    @pagerduty-${var.environment}
  EOT

  query = "avg(last_5m):avg:system.mem.pct_usable{env:${var.environment}} by {host} < 15"

  monitor_thresholds {
    critical = 15
    warning  = 20
  }

  tags = local.common_tags
}

# --- Kubernetes Monitors ---

resource "datadog_monitor" "pod_crash_looping" {
  name    = "[${var.environment}] Pod CrashLooping - {{kube_namespace}} / {{pod_name}}"
  type    = "metric alert"
  message = <<-EOT
    Pod {{pod_name}} in namespace {{kube_namespace}} is crash looping.

    Common causes:
    - Bad config / secret reference
    - OOM kill
    - Readiness probe failure

    kubectl logs {{pod_name}} -n {{kube_namespace}} --previous

    @pagerduty-${var.environment}
  EOT

  query = "change(sum(last_5m),last_5m):sum:kubernetes.containers.restarts{env:${var.environment}} by {pod_name,kube_namespace} > 5"

  monitor_thresholds {
    critical = 5
    warning  = 3
  }

  tags = concat(local.common_tags, ["service:kubernetes"])
}

resource "datadog_monitor" "node_not_ready" {
  name    = "[${var.environment}] K8s Node NotReady - {{host.name}}"
  type    = "service check"
  message = "Node {{host.name}} is in NotReady state. @pagerduty-${var.environment}"

  query = "\"kubernetes_state.node.ready\".over(\"env:${var.environment}\").last(2).count_by_status()"

  monitor_thresholds {
    critical = 1
  }

  tags = concat(local.common_tags, ["service:kubernetes"])
}

# --- Application Monitors ---

resource "datadog_monitor" "high_error_rate" {
  for_each = toset(var.services)

  name    = "[${var.environment}] High Error Rate - ${each.value}"
  type    = "metric alert"
  message = "Error rate for ${each.value} is above 5%. @pagerduty-${var.environment}"

  query = "sum(last_5m):sum:trace.web.request.errors{env:${var.environment},service:${each.value}}.as_rate() / sum:trace.web.request.hits{env:${var.environment},service:${each.value}}.as_rate() * 100 > 5"

  monitor_thresholds {
    critical = 5
    warning  = 2
  }

  tags = concat(local.common_tags, ["service:${each.value}"])
}

locals {
  common_tags = [
    "env:${var.environment}",
    "managed-by:terraform",
    "repo:datadog-monitors-as-code",
  ]
}
