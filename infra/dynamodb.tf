resource "aws_dynamodb_table" "products" {
  name         = "products"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "product_id"

  attribute {
    name = "product_id"
    type = "S"
  }

  attribute {
    name = "ean"
    type = "S"
  }

  global_secondary_index {
    name            = "ean-index"
    hash_key        = "ean"
    projection_type = "ALL"
  }

  stream_enabled   = true
  stream_view_type = "NEW_AND_OLD_IMAGES"
}

resource "aws_dynamodb_table" "profitability" {
  name         = "profitability"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "ean"

  attribute {
    name = "ean"
    type = "S"
  }

  attribute {
    name = "verdict"
    type = "S"
  }

  global_secondary_index {
    name            = "verdict-index"
    hash_key        = "verdict"
    projection_type = "ALL"
  }
}

resource "aws_dynamodb_table" "runs" {
  name         = "runs"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "run_id"

  attribute {
    name = "run_id"
    type = "S"
  }
}

resource "aws_dynamodb_table" "decisions" {
  name         = "decisions"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "product_id"

  attribute {
    name = "product_id"
    type = "S"
  }
}
