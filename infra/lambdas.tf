locals {
  build_dir = "${path.module}/../build"
}

resource "aws_iam_role" "lambda" {
  name = "pipeline-lambda-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action    = "sts:AssumeRole"
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
}

# LocalStack doesn't enforce IAM; a permissive inline policy keeps parity
# with what a real deployment would need to scope down.
resource "aws_iam_role_policy" "lambda" {
  name = "pipeline-lambda-policy"
  role = aws_iam_role.lambda.id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Action = "*", Effect = "Allow", Resource = "*" }]
  })
}

resource "aws_sqs_queue" "ingest_dlq" {
  name = "ingest-dlq"
}

resource "aws_sqs_queue" "profitability_dlq" {
  name = "profitability-dlq"
}

resource "aws_sns_topic" "new_buy_alerts" {
  name = "new-buy-alerts"
}

resource "aws_lambda_function" "api_poller" {
  function_name    = "api-poller"
  role             = aws_iam_role.lambda.arn
  runtime          = "python3.12"
  handler          = "handler.handler"
  filename         = "${local.build_dir}/api_poller.zip"
  source_code_hash = filebase64sha256("${local.build_dir}/api_poller.zip")
  timeout          = 120

  environment {
    variables = {
      RAW_BUCKET       = aws_s3_bucket.raw.bucket
      SUPPLIER_API_URL = var.supplier_api_url
      SUPPLIER_API_KEY = var.supplier_api_key
    }
  }
}

resource "aws_lambda_function" "profitability" {
  function_name    = "profitability"
  role             = aws_iam_role.lambda.arn
  runtime          = "python3.12"
  handler          = "handler.handler"
  filename         = "${local.build_dir}/profitability.zip"
  source_code_hash = filebase64sha256("${local.build_dir}/profitability.zip")
  timeout          = 300

  environment {
    variables = {
      RAW_BUCKET        = aws_s3_bucket.raw.bucket
      PRODUCTS_TABLE    = aws_dynamodb_table.products.name
      DECISIONS_TABLE   = aws_dynamodb_table.decisions.name
      RESULTS_TABLE     = aws_dynamodb_table.profitability.name
      KEEPA_URL         = var.keepa_url
      SPAPI_URL         = var.spapi_url
      NEW_BUY_TOPIC_ARN = aws_sns_topic.new_buy_alerts.arn
    }
  }
}

resource "aws_lambda_event_source_mapping" "products_stream" {
  event_source_arn                   = aws_dynamodb_table.products.stream_arn
  function_name                      = aws_lambda_function.profitability.arn
  starting_position                  = "LATEST"
  batch_size                         = 100
  maximum_batching_window_in_seconds = 2
  maximum_retry_attempts             = 2

  filter_criteria {
    filter {
      pattern = jsonencode({ eventName = ["INSERT", "MODIFY"] })
    }
  }

  destination_config {
    on_failure {
      destination_arn = aws_sqs_queue.profitability_dlq.arn
    }
  }
}

resource "aws_lambda_event_source_mapping" "decisions_stream" {
  event_source_arn       = aws_dynamodb_table.decisions.stream_arn
  function_name          = aws_lambda_function.profitability.arn
  starting_position      = "LATEST"
  batch_size             = 100
  maximum_retry_attempts = 2

  destination_config {
    on_failure {
      destination_arn = aws_sqs_queue.profitability_dlq.arn
    }
  }
}

resource "aws_lambda_function" "ingest" {
  function_name    = "ingest"
  role             = aws_iam_role.lambda.arn
  runtime          = "python3.12"
  handler          = "handler.handler"
  filename         = "${local.build_dir}/ingest.zip"
  source_code_hash = filebase64sha256("${local.build_dir}/ingest.zip")
  timeout          = 300

  dead_letter_config {
    target_arn = aws_sqs_queue.ingest_dlq.arn
  }

  environment {
    variables = {
      RAW_BUCKET     = aws_s3_bucket.raw.bucket
      PRODUCTS_TABLE = aws_dynamodb_table.products.name
      RUNS_TABLE     = aws_dynamodb_table.runs.name
    }
  }
}
