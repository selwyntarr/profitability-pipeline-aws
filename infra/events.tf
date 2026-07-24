resource "aws_cloudwatch_event_rule" "api_poll" {
  name                = "api-poll-schedule"
  schedule_expression = "rate(5 minutes)"
}

resource "aws_cloudwatch_event_target" "api_poll" {
  rule = aws_cloudwatch_event_rule.api_poll.name
  arn  = aws_lambda_function.api_poller.arn
}

resource "aws_lambda_permission" "allow_events" {
  statement_id  = "AllowEventBridgeInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.api_poller.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.api_poll.arn
}
