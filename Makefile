SHELL := /bin/bash
VENV := .venv/bin
export AWS_DEFAULT_REGION ?= eu-west-2
export AWS_ACCESS_KEY_ID := test
export AWS_SECRET_ACCESS_KEY := test
export DISABLE_DEPRECATION_NOTICE := 1

.PHONY: setup setup-vision reset-demo up down deploy seed run-sources run-source-api run-source-scrape run-source-email \
        demo stats evaluate-matching test lint redrive dashboard folio clean

setup:         ## Download and install everything the demo needs, so that it then works offline
	[ -d .venv ] || python3 -m venv .venv
	$(VENV)/pip install -q -r requirements-dev.txt
	cd dashboard/web && npm ci
	[ -f .env ] || cp .env.example .env
	docker pull python:3.13-slim
	docker pull localstack/localstack:4.9
	docker pull public.ecr.aws/lambda/python:3.12
	docker compose pull --ignore-buildable
	docker compose build
	$(MAKE) infra/.terraform/providers seed
	@echo "Setup is done. Start the demo with: make demo"

setup-vision:  ## Optional: download the vision model that reads scans (Apple silicon, about 700 MB)
	$(VENV)/pip install -q -r sources/scan_reader/requirements.txt
	$(VENV)/hf download mlx-community/PaddleOCR-VL-1.6-4bit

up:            ## Start LocalStack + mock services
	docker compose up -d --build
	@echo "Waiting for LocalStack..." && until curl -sf http://localhost:4566/_localstack/health >/dev/null; do sleep 1; done
	@echo "LocalStack is up."

down:          ## Stop everything
	docker compose down -v

infra/.terraform/providers: infra/main.tf
	terraform -chdir=infra init -input=false
	@touch $@

deploy: infra/.terraform/providers  ## Package the Lambdas, apply Terraform to LocalStack, then upload the shop's catalogue
	bash scripts/package_lambdas.sh
	cd infra && ../$(VENV)/tflocal apply -auto-approve
	$(VENV)/awslocal s3 cp data/shop_catalogue.csv s3://raw-supplier-data/catalogue/shop_catalogue.csv

seed:          ## Prepare datasets and mock seeds
	$(VENV)/python seed/prepare_data.py

run-source-api:    ## Trigger the API poller Lambda manually
	@reply=$$(mktemp); \
	error=$$($(VENV)/awslocal lambda invoke --function-name api-poller --payload '{}' --query FunctionError --output text "$$reply"); \
	cat "$$reply"; echo; rm -f "$$reply"; \
	[ "$$error" = None ] || { echo "api-poller failed" >&2; exit 1; }

run-source-scrape: ## Scrape the supplier website -> CSV -> S3
	$(VENV)/python sources/scraper/scrape.py

run-source-email:  ## Send supplier emails to the test inbox, read them -> CSV -> S3
	$(VENV)/python sources/email_ingest/generate_emails.py
	$(VENV)/python sources/email_ingest/parse_inbox.py

.PHONY: run-source-file-drop
run-source-file-drop: ## Drop the supplier's file, read it -> CSV -> S3
	$(if $(FILE),,$(VENV)/python sources/file_drop/make_drop.py)
	$(VENV)/python sources/file_drop/read_drop.py $(if $(FILE),"$(FILE)")

run-sources: run-source-api run-source-scrape run-source-email run-source-file-drop  ## Fire every source

stats:         ## Pipeline throughput stats
	$(VENV)/python scripts/stats.py

redrive:       ## Replay messages from the DLQs
	$(VENV)/python scripts/redrive.py

evaluate-matching: ## Score matching on FOLDER (default data/practice)
	$(VENV)/python scripts/evaluate_matching.py $(or $(FOLDER),data/practice)

test:          ## Unit tests (no AWS needed)
	$(VENV)/python -m pytest tests -x -q --ignore=tests/e2e

test-e2e:      ## End-to-end tests against running LocalStack
	$(VENV)/python -m pytest tests/e2e -x -q

lint:          ## Lint Python with Ruff
	$(VENV)/python -m ruff check .

.PHONY: compare-scans
compare-scans: ## Make scanned price lists and score both readers on them
	$(VENV)/python sources/scan_reader/compare_scans.py

dashboard:     ## Run dashboard API + web dev server
	@set -a && . ./.env && set +a && exec $(VENV)/python scripts/run_dashboard.py

folio:         ## Run the local ticket planner (http://127.0.0.1:8772)
	cd folio && python3 server.py

demo: seed up deploy run-sources  ## Start everything and wait until every product is scored
	@$(VENV)/python scripts/demo.py wait

reset-demo:    ## Put a running demo back to its starting point
	@$(VENV)/python scripts/demo.py clear
	@$(MAKE) --no-print-directory run-sources
	@$(VENV)/python scripts/demo.py wait

clean: down
	rm -rf data inbox infra/.terraform infra/terraform.tfstate*
