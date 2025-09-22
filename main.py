import os
import datetime
import io
import csv
from flask import Flask, render_template, request, make_response, session, redirect, url_for, flash
import vertexai
from vertexai.generative_models import GenerativeModel
from google.cloud import bigquery
from jira import JIRA
from bs4 import BeautifulSoup

# --- Flask App Initialization ---
app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('FLASK_SECRET_KEY', 'a-default-fallback-key-for-local-dev')

# --- Config for Services ---
PROJECT_ID = os.environ.get("GCP_PROJECT")
LOCATION = os.environ.get("GCP_REGION")

# Jira Config (from environment variables)
JIRA_SERVER = os.environ.get('JIRA_SERVER')
JIRA_USER_EMAIL = os.environ.get('JIRA_USER_EMAIL')
JIRA_API_TOKEN = os.environ.get('JIRA_API_TOKEN')
JIRA_PROJECT_KEY = os.environ.get('JIRA_PROJECT_KEY')

# --- Service Initialization ---
vertexai.init(project=PROJECT_ID, location=LOCATION)
bq_client = bigquery.Client()
TABLE_ID = f"{PROJECT_ID}.ai_test_generator_logs.generation_log"
model = GenerativeModel("gemini-2.5-pro")

# --- Helper Functions ---
def log_to_bigquery(user_story, acceptance_criteria, output):
    try:
        row_to_insert = [{"request_timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(), "user_story": user_story, "acceptance_criteria": acceptance_criteria, "generated_test_cases": output}]
        errors = bq_client.insert_rows_json(TABLE_ID, row_to_insert)
        if errors:
            print(f"Encountered errors while inserting rows: {errors}")
    except Exception as e:
        print(f"Error logging to BigQuery: {e}")

def create_jira_issue(summary, description_html, project_key):
    """Creates an issue in Jira and returns the issue URL or an error message."""
    if not all([JIRA_SERVER, JIRA_USER_EMAIL, JIRA_API_TOKEN, JIRA_PROJECT_KEY]):
        return "Jira environment variables are not configured on the server."
    
    try:
        jira_client = JIRA(server=JIRA_SERVER, basic_auth=(JIRA_USER_EMAIL, JIRA_API_TOKEN))
        
        # Convert HTML description to Jira's ADF format for better rendering
        soup = BeautifulSoup(description_html, 'html.parser')
        jira_description = soup.get_text(separator='\n') # Simple conversion for prototype
        
        issue_dict = {
            'project': {'key': project_key},
            'summary': summary,
            'description': jira_description,
            'issuetype': {'name': 'Task'}, # Or 'Story', 'Bug'
        }
        new_issue = jira_client.create_issue(fields=issue_dict)
        return f"Successfully created Jira issue: <a href='{new_issue.permalink()}' target='_blank'>{new_issue.key}</a>"
    except Exception as e:
        print(f"Error creating Jira issue: {e}")
        return f"Failed to create Jira issue. Check server logs and credentials. Error: {e}"

# --- Authentication Routes (no changes) ---
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if request.form["username"] == "admin" and request.form["password"] == "root":
            session["logged_in"] = True
            return redirect(url_for("generate_test_cases"))
        else:
            flash("Invalid username or password.")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.pop("logged_in", None)
    flash("You have been logged out.")
    return redirect(url_for("login"))

# --- Main Application Routes ---
@app.route("/", methods=["GET", "POST"])
def generate_test_cases():
    if not session.get("logged_in"):
        return redirect(url_for("login"))

    if request.method == "POST":
        user_story = request.form["user_story"]
        acceptance_criteria = request.form["acceptance_criteria"]
        if user_story:
            prompt = f"..." # Your prompt here
            response = model.generate_content(prompt)
            generated_text = response.text.strip()
            
            # Log to BigQuery
            log_to_bigquery(user_story, acceptance_criteria, generated_text)

            # --- NEW: Create Jira Issue ---
            jira_result = create_jira_issue(
                summary=f"Test Cases for: {user_story[:100]}",
                description_html=generated_text,
                project_key=JIRA_PROJECT_KEY
            )
            flash(jira_result) # Send feedback to the user
            
            return render_template("index.html", generated_text=generated_text, last_user_story=user_story, last_acceptance_criteria=acceptance_criteria)

    return render_template("index.html")

@app.route("/dashboard")
def dashboard():
    # ... same as before
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    query = f"SELECT user_story, COUNT(user_story) AS test_case_runs FROM `{TABLE_ID}` GROUP BY user_story ORDER BY test_case_runs DESC"
    results = bq_client.query(query).result()
    return render_template("dashboard.html", stories=results)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)), debug=True)