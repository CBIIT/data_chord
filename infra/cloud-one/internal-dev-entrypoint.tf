resource "aws_security_group" "internal_alb" {
  count = local.internal_https_active ? 1 : 0

  name_prefix = "${local.name_prefix}-internal-alb-"
  description = "Internal HTTPS access to DataChord non-production"
  vpc_id      = var.vpc_id

  lifecycle {
    create_before_destroy = true
  }

  dynamic "ingress" {
    for_each = var.ingress_cidr_blocks
    content {
      description = "Redirect approved internal clients to HTTPS"
      from_port   = 80
      to_port     = 80
      protocol    = "tcp"
      cidr_blocks = [ingress.value]
    }
  }

  dynamic "ingress" {
    for_each = var.ingress_cidr_blocks
    content {
      description = "HTTPS from approved internal clients"
      from_port   = 443
      to_port     = 443
      protocol    = "tcp"
      cidr_blocks = [ingress.value]
    }
  }

  egress {
    description = "Forward requests to DataChord tasks"
    from_port   = 8000
    to_port     = 8000
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = local.common_tags
}

resource "aws_lb" "internal_dev" {
  # checkov:skip=CKV_AWS_150:reason=Pre-authentication internal non-production endpoints remain intentionally replaceable while environment promotion is validated;ref=CHECKOV_EXCEPTIONS.md;owner=DataChord Engineering;review=2027-02-28
  # checkov:skip=CKV_AWS_91:reason=The approved centralized ALB access-log bucket and retention policy are not yet available;ref=CHECKOV_EXCEPTIONS.md;owner=DataChord Engineering;review=2027-02-28
  count = local.internal_https_active ? 1 : 0

  name                       = substr("${local.name_prefix}-internal", 0, 32)
  internal                   = true
  load_balancer_type         = "application"
  security_groups            = [aws_security_group.internal_alb[0].id]
  subnets                    = var.private_subnet_ids
  drop_invalid_header_fields = true

  lifecycle {
    # Cloud One enabled access logging outside this stack before supplying the
    # approved centralized bucket contract. Preserve that operational control
    # until its destination and retention policy can be managed here.
    ignore_changes = [access_logs]
  }

  tags = local.common_tags
}

resource "aws_lb_target_group" "internal_dev" {
  # checkov:skip=CKV_AWS_378:reason=TLS terminates at the planned ALB listener and traffic to private Fargate targets remains inside the approved VPC;ref=CHECKOV_EXCEPTIONS.md;owner=DataChord Engineering;review=2027-02-28
  count = local.internal_https_active ? 1 : 0

  name        = substr("${local.name_prefix}-preview", 0, 32)
  port        = 8000
  protocol    = "HTTP"
  target_type = "ip"
  vpc_id      = var.vpc_id

  health_check {
    enabled             = true
    path                = "/healthz"
    matcher             = "200"
    interval            = 30
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }

  tags = local.common_tags
}

resource "aws_lb_listener" "internal_dev_http" {
  count = local.internal_https_active ? 1 : 0

  load_balancer_arn = aws_lb.internal_dev[0].arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type = "redirect"

    redirect {
      port        = "443"
      protocol    = "HTTPS"
      status_code = "HTTP_301"
    }
  }

  tags = local.common_tags
}

resource "aws_lb_listener" "internal_dev_https" {
  count = local.internal_https_active ? 1 : 0

  load_balancer_arn = aws_lb.internal_dev[0].arn
  port              = 443
  protocol          = "HTTPS"
  certificate_arn   = var.certificate_arn
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.internal_dev[0].arn
  }

  tags = local.common_tags
}
