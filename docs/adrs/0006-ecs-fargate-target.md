# ADR-0006: AWS ECS Fargate as Reference Deployment Target

- **Status:** Accepted
- **Date:** 2026-12-19

## Context
The reference build needs AWS Terraform covering compute, container registry, logs, and secrets that passes `terraform validate` and `checkov` without excessive control-plane complexity.

## Decision
Target **AWS ECS on Fargate** with KMS-encrypted ECR, CloudWatch Logs, Secrets Manager secret shells, VPC Flow Logs, private subnets, interface endpoints, and least-privilege IAM execution/task roles.

## Alternatives Considered
- **EKS:** Appropriate when organizations already standardize on Kubernetes operators and multi-tenant pod policies, but introduces control-plane fees, node lifecycle management, and substantially larger IAM/RBAC surface area.

## Consequences
- Positive: Zero node patching, native task-role isolation, and lower idle cost.
- Negative: Fewer ecosystem add-ons than Kubernetes; migration to EKS remains feasible because runtime workloads are standard non-root OCI containers.
