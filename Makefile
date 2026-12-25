CLUSTER := gpu-view
CONTEXT := kind-$(CLUSTER)
# Always name the demo cluster, so this can never touch your real one.
KUBECTL := kubectl --context $(CONTEXT)
IMAGE   := gpu-passthrough-view:dev
PYTHON  := .venv/bin/python

.PHONY: demo table check test clean

demo: ## Build everything and start the demo on http://localhost:3000
	kind get clusters | grep -qx $(CLUSTER) || kind create cluster --name $(CLUSTER) --config sim/kind.yaml
	docker build -t $(IMAGE) .
	kind load docker-image $(IMAGE) --name $(CLUSTER)
	$(KUBECTL) apply -f sim/crds.yaml
	$(KUBECTL) wait --for=condition=Established --timeout=60s -f sim/crds.yaml
	$(KUBECTL) apply -f sim/cluster.yaml -f deploy/exporter.yaml
	$(KUBECTL) -n gpu-view create configmap prometheus-config --from-file=sim/prometheus.yml --dry-run=client -o yaml | $(KUBECTL) apply -f -
	$(KUBECTL) -n gpu-view create configmap gpu-view-dashboard --from-file=dashboards/ --dry-run=client -o yaml | $(KUBECTL) apply -f -
	$(KUBECTL) apply -f sim/monitoring.yaml
	$(KUBECTL) -n gpu-view rollout restart deployment
	for name in gpu-view fake-dcgm prometheus grafana; do $(KUBECTL) -n gpu-view rollout status --timeout=300s deployment/$$name || exit 1; done
	@echo "Open http://localhost:3000/d/gpu-passthrough-view"

.venv: requirements.txt
	python3 -m venv .venv
	.venv/bin/pip install -q -r requirements.txt pytest ruff
	touch .venv

table: .venv ## Print the GPU table in the terminal
	$(PYTHON) -m gpuview table --context $(CONTEXT)

check: .venv ## Test every dashboard query against the running demo
	$(PYTHON) scripts/check_dashboard.py http://localhost:9090

test: .venv ## Unit tests and lint
	$(PYTHON) -m pytest -q
	.venv/bin/ruff check .

clean: ## Delete the demo cluster
	kind delete cluster --name $(CLUSTER)
