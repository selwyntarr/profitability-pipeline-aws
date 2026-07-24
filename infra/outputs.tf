output "raw_bucket" {
  value = aws_s3_bucket.raw.bucket
}

output "products_stream_arn" {
  value = aws_dynamodb_table.products.stream_arn
}

output "new_buy_topic_arn" {
  value = aws_sns_topic.new_buy_alerts.arn
}
