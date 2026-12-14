.PHONY: install graph ask ask-offline app eval eval-offline test import-alerts

install:
	pip install -r requirements.txt && pip install -e .

# re-import alerts from the companion project (optional, CSVs are already in data/)
import-alerts:
	python -m factorykg.import_alerts --warehouse ../pulseguard/data/warehouse.db

graph:
	python -m factorykg.build_graph

ask:
	python -m factorykg.cli

ask-offline:
	python -m factorykg.cli --backend templates

app:
	streamlit run app/streamlit_app.py

eval:
	python -m factorykg.evaluate --backend claude

eval-offline:
	python -m factorykg.evaluate --backend templates

test:
	pytest -q
