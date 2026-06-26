.PHONY: install playground run test generate-traces grade

install:
	uv sync

playground:
	uvx google-agents-cli playground --port 8080

run:
	uv run python -m expense_agent.fast_api_app

test:
	uv run pytest

generate-traces:
	uv run python tests/eval/generate_traces.py

grade:
	uvx google-agents-cli eval grade --traces artifacts/traces/generated_traces.json --config tests/eval/eval_config.yaml
