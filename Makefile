SHELL := /bin/bash
VENV := .venv/bin
export AWS_DEFAULT_REGION ?= eu-west-2

.PHONY: up down deploy seed run-sources run-source-api run-source-scrape run-source-email \
        demo stats evaluate-matching test lint redrive dashboard folio clean

up:            ## Start LocalStack + mock services
	docker compose up -d --build
	@echo "Waiting for LocalStack..." && until curl -sf http://localhost:4566/_localstack/health >/dev/null; do sleep 1; done
	@echo "LocalStack is up."

down:          ## Stop everything
	docker compose down -v

deploy:        ## Package the Lambdas, apply Terraform to LocalStack, then upload the shop's catalogue
	bash scripts/package_lambdas.sh
	cd infra && ../$(VENV)/tflocal init -input=false >/dev/null && ../$(VENV)/tflocal apply -auto-approve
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
	$(VENV)/python sources/file_drop/make_drop.py
	$(VENV)/python sources/file_drop/read_drop.py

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
	cd dashboard/web && npm run dev &
	set -a && . ./.env && set +a && $(VENV)/python -m uvicorn dashboard.api.main:app --reload --port 8500

folio:         ## Run the local ticket planner (http://127.0.0.1:8772)
	cd folio && python3 server.py

demo: seed up deploy run-sources  ## Cold start to populated pipeline
	@echo "Demo data flowing. Start the UI with: make dashboard"

clean: down
	rm -rf data inbox infra/.terraform infra/terraform.tfstate*
