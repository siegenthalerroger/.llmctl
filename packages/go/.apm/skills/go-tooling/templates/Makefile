SHELL := bash
.DEFAULT_GOAL := help
.PHONY: help fmt lint test cover vuln build tidy tidy-check generate-check ci

GOLANGCI_LINT ?= golangci-lint # binary pinned to v2.16.0 on PATH
BIN ?= bin/app

help: ## list targets
	grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*## "} {printf "%-16s %s\n", $1, $2}'

fmt: ## gofumpt and goimports through golangci-lint
	$(GOLANGCI_LINT) fmt

lint: ## static analysis
	$(GOLANGCI_LINT) run

test: ## unit tests with race detector and shuffled order
	go test -race -shuffle=on -count=1 ./...

cover: ## coverage across all packages, including cross-package calls
	go test -race -count=1 -covermode=atomic -coverpkg=./... -coverprofile=cover.out ./...
	go tool cover -func=cover.out | tail -1

vuln: ## reachable known vulnerabilities (needs the govulncheck tool directive)
	go tool govulncheck ./...

build: ## static, stripped, reproducible binary
	CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o $(BIN) ./cmd/app
	go version -m $(BIN) | head -3

tidy: ## sync go.mod and go.sum
	go mod tidy

tidy-check: ## fail when go.mod or go.sum would change
	go mod tidy -diff
	go mod verify

generate-check: ## fail when generated files are stale
	go generate ./...
	git diff --exit-code

ci: tidy-check generate-check lint test vuln build
