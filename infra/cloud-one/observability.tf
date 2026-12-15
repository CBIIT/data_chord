resource "aws_cloudwatch_metric_alarm" "ecs_running_tasks" {
  count = var.runtime_enabled ? 1 : 0

  alarm_name          = "${local.name_prefix}-running-tasks-low"
  alarm_description   = "DataChord has fewer running ECS tasks than its configured desired count."
  comparison_operator = "LessThanThreshold"
  evaluation_periods  = 2
  datapoints_to_alarm  = 2
  threshold            = var.desired_count
  treat_missing_data   = "breaching"

  namespace   = "ECS/ContainerInsights"
  metric_name = "RunningTaskCount"
  statistic   = "Minimum"
  period      = 60

  dimensions = {
    ClusterName = aws_ecs_cluster.app.name
    ServiceName = aws_ecs_service.app[0].name
  }

  tags = local.common_tags
}

resource "aws_cloudwatch_metric_alarm" "ecs_cpu_high" {
  count = var.runtime_enabled ? 1 : 0

  alarm_name          = "${local.name_prefix}-cpu-high"
  alarm_description   = "DataChord ECS CPU utilization has exceeded 80 percent for 15 minutes."
  comparison_operator = "GreaterThanOrEqualToThreshold"
  evaluation_periods  = 3
  datapoints_to_alarm  = 3
  threshold            = 80
  treat_missing_data   = "notBreaching"

  namespace   = "AWS/ECS"
  metric_name = "CPUUtilization"
  statistic   = "Average"
  period      = 300

  dimensions = {
    ClusterName = aws_ecs_cluster.app.name
    ServiceName = aws_ecs_service.app[0].name
  }

  tags = local.common_tags
}

resource "aws_cloudwatch_metric_alarm" "ecs_memory_high" {
  count = var.runtime_enabled ? 1 : 0

  alarm_name          = "${local.name_prefix}-memory-high"
  alarm_description   = "DataChord ECS memory utilization has exceeded 85 percent for 15 minutes."
  comparison_operator = "GreaterThanOrEqualToThreshold"
  evaluation_periods  = 3
  datapoints_to_alarm  = 3
  threshold            = 85
  treat_missing_data   = "notBreaching"

  namespace   = "AWS/ECS"
  metric_name = "MemoryUtilization"
  statistic   = "Average"
  period      = 300

  dimensions = {
    ClusterName = aws_ecs_cluster.app.name
    ServiceName = aws_ecs_service.app[0].name
  }

  tags = local.common_tags
}
