.PHONY: up-single up-multi down logs test bench-single bench-multi kill-worker1

up-single:
	docker compose --profile multi down -v
	docker compose up -d --build

up-multi:
	docker compose --profile multi down -v
	docker compose --profile multi up -d --build

down:
	docker compose --profile multi down -v

logs:
	docker compose --profile multi logs -f

test:
	pytest -v tests/

bench-single: up-single
	@echo "Esperando a la API..."
	@sleep 3
	python3 experiments/bench.py --label single

bench-multi: up-multi
	@echo "Esperando a la API..."
	@sleep 3
	python3 experiments/bench.py --label multi

kill-worker1:
	docker compose kill worker-1
