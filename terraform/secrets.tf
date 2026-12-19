# Secret shell only — no secret value is stored in Terraform state or git.
# Populate out-of-band via AWS console/CLI or external secrets manager.
resource "aws_secretsmanager_secret" "llm_api_key" {
  # checkov:skip=CKV2_AWS_57:External LLM API keys are rotated out-of-band by the model provider.
  name                    = "${var.project_name}/${var.environment}/llm-api-key"
  description             = "Placeholder secret container for external LLM API key (no value stored in IaC)."
  kms_key_id              = aws_kms_key.factory.arn
  recovery_window_in_days = 30
}
