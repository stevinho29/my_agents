
# Variables
PACKAGE_NAMES= committer watcher ticket_automation
TEST_DIR= tests
# Run Pre-Commit Hooks
pre-commit:
	uv run pre-commit run --all-files

test:
	uv run pytest --cov=$(PACKAGE_NAMES) --cov-report=xml $(PACKAGE_NAMES)

install:
	uv sync

start-dev:
	uv run langgraph dev

build-agent-x:
	uv run langgraph build -t ${agent}:latest

push-agent-x:
	docker push ${agent}:latest

check:
	lint test

# Linting and Formatting Checks
lint:
	uv run ruff check $(PACKAGE_NAME) $(TEST_DIR)
	uv run black --check $(PACKAGE_NAME) $(TEST_DIR)
	uv run isort --check-only $(PACKAGE_NAME) $(TEST_DIR)

up:
	uv run langgraph dev
# Format Code (auto-fix)
format:
	uv run black $(PACKAGE_NAMES) $(TEST_DIR)
	uv run isort $(PACKAGE_NAMES) $(TEST_DIR)
	uv run ruff check --fix --unsafe-fixes $(PACKAGE_NAMES) $(TEST_DIR)
