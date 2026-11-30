data "aws_caller_identity" "current" {}

locals {
  release_ready        = var.lambda_image_uri != ""
  name                 = "${var.project_name}-${var.environment}"
  ecr_repository_name  = "${local.name}-lambda"
  bucket_prefix        = var.frontend_bucket_prefix != "" ? var.frontend_bucket_prefix : "${local.name}-frontend-"
  api_origin_domain    = local.release_ready ? replace(aws_apigatewayv2_api.http[0].api_endpoint, "https://", "") : ""
  frontend_origin_name = "s3-frontend"
  api_origin_name      = "api-gateway"
  gemini_parameter_arn = var.gemini_parameter_name == null ? null : "arn:aws:ssm:${var.aws_region}:${data.aws_caller_identity.current.account_id}:parameter${var.gemini_parameter_name}"
}

check "release_inputs" {
  assert {
    condition     = !local.release_ready || var.budget_alert_email != null
    error_message = "A budget_alert_email is required for a release apply so the $2/$4/$5 project budget notifications are configured."
  }

  assert {
    condition     = !var.hosted_ai_enabled || (var.distributed_quotas_verified && var.gemini_parameter_name != null)
    error_message = "Hosted AI requires verified distributed quota tests and an externally-created SSM SecureString parameter."
  }
}

resource "aws_ecr_repository" "lambda" {
  name                 = local.ecr_repository_name
  image_tag_mutability = "IMMUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }

  encryption_configuration {
    encryption_type = "AES256"
  }
}

resource "aws_ecr_lifecycle_policy" "lambda" {
  repository = aws_ecr_repository.lambda.name

  policy = jsonencode({
    rules = [
      {
        rulePriority = 1
        description  = "Keep the five newest tagged release images."
        selection = {
          tagStatus     = "tagged"
          tagPrefixList = ["release-"]
          countType     = "imageCountMoreThan"
          countNumber   = 5
        }
        action = { type = "expire" }
      },
      {
        rulePriority = 2
        description  = "Remove untagged images left by failed or abandoned pushes."
        selection = {
          tagStatus   = "untagged"
          countType   = "sinceImagePushed"
          countUnit   = "days"
          countNumber = 7
        }
        action = { type = "expire" }
      }
    ]
  })
}

resource "aws_dynamodb_table" "ai_quota" {
  count        = local.release_ready ? 1 : 0
  name         = "${local.name}-ai-quota"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "pk"

  attribute {
    name = "pk"
    type = "S"
  }

  ttl {
    attribute_name = "expires"
    enabled        = true
  }
}

resource "aws_iam_role" "lambda" {
  count = local.release_ready ? 1 : 0
  name  = "${local.name}-lambda"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_cloudwatch_log_group" "lambda" {
  count             = local.release_ready ? 1 : 0
  name              = "/aws/lambda/${local.name}-api"
  retention_in_days = var.log_retention_days
}

resource "aws_iam_role_policy" "lambda_logs" {
  count = local.release_ready ? 1 : 0
  name  = "cloudwatch-logs"
  role  = aws_iam_role.lambda[0].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
      Resource = "${aws_cloudwatch_log_group.lambda[0].arn}:*"
    }]
  })
}

resource "aws_iam_role_policy" "ai_quota" {
  count = local.release_ready ? 1 : 0
  name  = "ai-quota-state"
  role  = aws_iam_role.lambda[0].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:TransactWriteItems"]
      Resource = aws_dynamodb_table.ai_quota[0].arn
    }]
  })
}

resource "aws_iam_role_policy" "ai_parameter" {
  count = local.release_ready && var.gemini_parameter_name != null ? 1 : 0
  name  = "read-gemini-ssm-parameter"
  role  = aws_iam_role.lambda[0].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["ssm:GetParameter"]
      Resource = local.gemini_parameter_arn
    }]
  })
}

resource "aws_lambda_function" "api" {
  count         = local.release_ready ? 1 : 0
  function_name = "${local.name}-api"
  role          = aws_iam_role.lambda[0].arn
  package_type  = "Image"
  image_uri     = var.lambda_image_uri
  architectures = ["x86_64"]
  memory_size   = 1024
  timeout       = 30

  reserved_concurrent_executions = var.lambda_reserved_concurrency

  environment {
    variables = {
      INFRAGUARD_AI_ENABLED                  = tostring(var.hosted_ai_enabled)
      INFRAGUARD_ENV                         = "hosted"
      INFRAGUARD_CORS_ORIGINS                = join(",", var.cors_origins)
      INFRAGUARD_DISTRIBUTED_QUOTAS_VERIFIED = tostring(var.distributed_quotas_verified)
      INFRAGUARD_QUOTA_TABLE                 = aws_dynamodb_table.ai_quota[0].name
      INFRAGUARD_AI_DAILY_REQUESTS           = "5"
      INFRAGUARD_AI_MONTHLY_REQUESTS         = "50"
      INFRAGUARD_AI_MONTHLY_TOKENS           = "100000"
      INFRAGUARD_AI_MONTHLY_MICRO_USD        = "1000000"
      INFRAGUARD_AI_MAX_INPUT_TOKENS         = "8192"
      INFRAGUARD_AI_MAX_OUTPUT_TOKENS        = "512"
      GEMINI_PARAMETER_NAME                  = var.gemini_parameter_name == null ? "" : var.gemini_parameter_name
      PYTHONUNBUFFERED                       = "1"
    }
  }

  depends_on = [aws_iam_role_policy.lambda_logs, aws_iam_role_policy.ai_quota, aws_iam_role_policy.ai_parameter]
}

resource "aws_apigatewayv2_api" "http" {
  count         = local.release_ready ? 1 : 0
  name          = "${local.name}-http"
  protocol_type = "HTTP"

  cors_configuration {
    allow_credentials = false
    allow_headers     = ["content-type"]
    allow_methods     = ["GET", "POST", "OPTIONS"]
    allow_origins     = var.cors_origins
    max_age           = 600
  }
}

resource "aws_apigatewayv2_integration" "lambda" {
  count                  = local.release_ready ? 1 : 0
  api_id                 = aws_apigatewayv2_api.http[0].id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.api[0].invoke_arn
  integration_method     = "POST"
  payload_format_version = "2.0"
  timeout_milliseconds   = 30000
}

resource "aws_apigatewayv2_route" "api_proxy" {
  count     = local.release_ready ? 1 : 0
  api_id    = aws_apigatewayv2_api.http[0].id
  route_key = "ANY /api/{proxy+}"
  target    = "integrations/${aws_apigatewayv2_integration.lambda[0].id}"
}

resource "aws_cloudwatch_log_group" "api_gateway" {
  count             = local.release_ready ? 1 : 0
  name              = "/aws/apigateway/${local.name}"
  retention_in_days = var.log_retention_days
}

resource "aws_apigatewayv2_stage" "default" {
  count       = local.release_ready ? 1 : 0
  api_id      = aws_apigatewayv2_api.http[0].id
  name        = "$default"
  auto_deploy = true

  default_route_settings {
    throttling_rate_limit  = var.api_throttling_rate_limit
    throttling_burst_limit = var.api_throttling_burst_limit
  }

  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.api_gateway[0].arn
    format = jsonencode({
      requestId     = "$context.requestId"
      routeKey      = "$context.routeKey"
      status        = "$context.status"
      responseBytes = "$context.responseLength"
    })
  }
}

resource "aws_lambda_permission" "api_gateway" {
  count         = local.release_ready ? 1 : 0
  statement_id  = "AllowHttpApiInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api[0].function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.http[0].execution_arn}/*/*"
}

resource "aws_s3_bucket" "frontend" {
  count         = local.release_ready ? 1 : 0
  bucket_prefix = local.bucket_prefix
}

resource "aws_s3_bucket_ownership_controls" "frontend" {
  count  = local.release_ready ? 1 : 0
  bucket = aws_s3_bucket.frontend[0].id

  rule { object_ownership = "BucketOwnerEnforced" }
}

resource "aws_s3_bucket_public_access_block" "frontend" {
  count                   = local.release_ready ? 1 : 0
  bucket                  = aws_s3_bucket.frontend[0].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "frontend" {
  count  = local.release_ready ? 1 : 0
  bucket = aws_s3_bucket.frontend[0].id

  versioning_configuration { status = "Enabled" }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "frontend" {
  count  = local.release_ready ? 1 : 0
  bucket = aws_s3_bucket.frontend[0].id

  rule {
    apply_server_side_encryption_by_default { sse_algorithm = "AES256" }
  }
}

resource "aws_cloudfront_origin_access_control" "frontend" {
  count                             = local.release_ready ? 1 : 0
  name                              = "${local.name}-s3-oac"
  description                       = "SigV4 access from CloudFront to the private frontend bucket."
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

resource "aws_cloudfront_distribution" "frontend" {
  count               = local.release_ready ? 1 : 0
  enabled             = true
  comment             = "${local.name} frontend"
  default_root_object = "index.html"

  origin {
    domain_name              = aws_s3_bucket.frontend[0].bucket_regional_domain_name
    origin_id                = local.frontend_origin_name
    origin_access_control_id = aws_cloudfront_origin_access_control.frontend[0].id
  }

  origin {
    domain_name = local.api_origin_domain
    origin_id   = local.api_origin_name

    custom_origin_config {
      http_port              = 80
      https_port             = 443
      origin_protocol_policy = "https-only"
      origin_ssl_protocols   = ["TLSv1.2"]
    }
  }

  default_cache_behavior {
    target_origin_id       = local.frontend_origin_name
    viewer_protocol_policy = "redirect-to-https"
    compress               = true
    allowed_methods        = ["GET", "HEAD", "OPTIONS"]
    cached_methods         = ["GET", "HEAD", "OPTIONS"]
    cache_policy_id        = "658327ea-f89d-4fab-a63d-7e88639e58f6"
  }

  ordered_cache_behavior {
    path_pattern             = "/api/*"
    target_origin_id         = local.api_origin_name
    viewer_protocol_policy   = "redirect-to-https"
    compress                 = true
    allowed_methods          = ["GET", "HEAD", "OPTIONS", "PUT", "PATCH", "POST", "DELETE"]
    cached_methods           = ["GET", "HEAD"]
    cache_policy_id          = "4135ea2d-6df8-44a3-9df3-4b5a84be39ad"
    origin_request_policy_id = "b689b0a8-53d0-40ab-baf2-68738e2966ac"
  }

  restrictions {
    geo_restriction { restriction_type = "none" }
  }

  viewer_certificate { cloudfront_default_certificate = true }
  price_class = "PriceClass_100"
}

resource "aws_s3_bucket_policy" "frontend" {
  count  = local.release_ready ? 1 : 0
  bucket = aws_s3_bucket.frontend[0].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AllowCloudFrontServicePrincipalReadOnly"
      Effect    = "Allow"
      Principal = { Service = "cloudfront.amazonaws.com" }
      Action    = "s3:GetObject"
      Resource  = "${aws_s3_bucket.frontend[0].arn}/*"
      Condition = {
        StringEquals = {
          "AWS:SourceArn" = aws_cloudfront_distribution.frontend[0].arn
        }
      }
    }]
  })
}

resource "aws_budgets_budget" "monthly" {
  count        = local.release_ready ? 1 : 0
  name         = "${local.name}-monthly-notifications"
  budget_type  = "COST"
  limit_amount = "5"
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  cost_types {
    include_tax          = true
    include_subscription = true
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 2
    threshold_type             = "ABSOLUTE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.budget_alert_email]
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 4
    threshold_type             = "ABSOLUTE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.budget_alert_email]
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 5
    threshold_type             = "ABSOLUTE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.budget_alert_email]
  }
}
