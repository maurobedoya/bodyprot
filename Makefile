.PHONY: install backend frontend test demo-pdfs docker-up installer

export PATH := $(HOME)/.local/bin:$(PATH)
NVM := . "$(HOME)/.nvm/nvm.sh"

install:
	cd backend && (command -v uv >/dev/null && uv venv .venv --python 3.12 || python3 -m venv .venv)
	cd backend && . .venv/bin/activate && (command -v uv >/dev/null && uv pip install -r requirements.txt || pip install -r requirements.txt)
	$(NVM); cd frontend && npm install

backend:
	cd backend && . .venv/bin/activate && uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

frontend:
	$(NVM); cd frontend && npm run dev -- --host 0.0.0.0 --port 5173

test:
	cd backend && . .venv/bin/activate && pytest -q

# Same as the "Download papers" button in the app, for every demo
demo-pdfs:
	cd backend && . .venv/bin/activate && python ../scripts/download_demo.py --all

docker-up:
	docker compose up --build

# Desktop app + installer for this OS. Uses the backend venv.
installer:
	cd backend && . .venv/bin/activate && (command -v uv >/dev/null && uv pip install -r ../packaging/requirements-build.txt || pip install -r ../packaging/requirements-build.txt)
	cd backend && . .venv/bin/activate && python ../packaging/build.py
