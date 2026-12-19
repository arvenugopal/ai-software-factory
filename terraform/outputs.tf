output "vpc_id" {
  description = "Isolated VPC ID."
  value       = aws_vpc.main.id
}

output "ecs_cluster_name" {
  description = "ECS Fargate cluster name."
  value       = aws_ecs_cluster.main.name
}

output "ecr_repository_urls" {
  description = "Map of ECR repository URLs."
  value       = { for k, r in aws_ecr_repository.repos : k => r.repository_url }
}

output "log_group_name" {
  description = "Encrypted CloudWatch log group name."
  value       = aws_cloudwatch_log_group.factory.name
}

output "llm_api_key_secret_arn" {
  description = "ARN of the empty Secrets Manager shell for LLM API credentials."
  value       = aws_secretsmanager_secret.llm_api_key.arn
}

output "kms_key_arn" {
  description = "ARN of the rotating customer-managed KMS key."
  value       = aws_kms_key.factory.arn
}
