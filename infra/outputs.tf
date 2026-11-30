output "ecr_repository_url" {
  description = "Push the Lambda image to this repository before the release apply."
  value       = aws_ecr_repository.lambda.repository_url
}

output "lambda_image_uri" {
  description = "The immutable image URI used by the Lambda release."
  value       = var.lambda_image_uri
}

output "frontend_bucket_name" {
  description = "Private S3 bucket that receives the built React assets."
  value       = try(aws_s3_bucket.frontend[0].bucket, null)
}

output "cloudfront_distribution_id" {
  description = "CloudFront distribution ID for invalidation after an asset release."
  value       = try(aws_cloudfront_distribution.frontend[0].id, null)
}

output "cloudfront_url" {
  description = "Public frontend URL."
  value       = try("https://${aws_cloudfront_distribution.frontend[0].domain_name}", null)
}

output "api_gateway_url" {
  description = "Direct API Gateway URL for diagnostics; browser traffic should use the CloudFront /api/* behavior."
  value       = try(aws_apigatewayv2_api.http[0].api_endpoint, null)
}

output "api_routes" {
  description = "The API Gateway route contract."
  value       = ["ANY /api/{proxy+}"]
}

output "quota_table_name" {
  description = "On-demand DynamoDB table used for shared AI quotas and cache."
  value       = try(aws_dynamodb_table.ai_quota[0].name, null)
}
