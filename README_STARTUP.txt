gcloud config set project project-40e5bf3f-dc00-4d50-aca
gcloud auth login
gcloud auth application-default login

gcloud config set project project-40e5bf3f-dc00-4d50-aca

This project uses Google Application Default Credentials (ADC) via gcloud.
No service-account JSON file is required.
Make sure the active gcloud project matches `GCP_PROJECT` in `.env`.



Startup command:
uvicorn app:app --host 0.0.0.0 --port 8000

Or:
python app.py

Install dependencies:
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

Or on PowerShell:
.\install_dependencies.ps1



# 1. Create a fresh virtual environment
python -m venv venv
.\venv\Scripts\activate

# 2. Upgrade pip
python -m pip install --upgrade pip

# 3. Install packages without lxml (use html5lib instead)
pip install fastapi uvicorn aiohttp beautifulsoup4 html5lib pypdf pandas python-magic python-dotenv pydantic requests google-cloud-bigquery vertexai

# 4. If pandas fails, install with --no-deps and then install dependencies
pip install pandas --only-binary :all:
