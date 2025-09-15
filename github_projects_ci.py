#!/usr/bin/env python3
"""
GitHub Projects CI Pipeline for IBM Cloud Code Engine
Consolidated script that fetches GitHub project data and syncs to git/Airtable
"""

import os
import sys
import json
import subprocess
import requests
import pandas as pd
from pathlib import Path
import tempfile
import shutil

# Configuration
GITHUB_GRAPHQL_URL = "https://api.github.ibm.com/graphql"
PROJECT_ID = "MDk6UHJvamVjdFYyODQxNw=="
AIRTABLE_BASE_URL = "https://api.airtable.com/v0/apppO0Ty7TevRqC9t/tblifrl8nbJcXm47D/sync/co6oqobx"
REPO_URL = "https://github.ibm.com/samwinslet/projects-automation.git"

class GitHubProjectsCI:
    def __init__(self):
        self.github_token = os.getenv("GITHUB_TOKEN")
        self.airtable_token = os.getenv("AIRTABLE_TOKEN")
        
        # Validate environment variables
        if not self.github_token:
            raise EnvironmentError("GITHUB_TOKEN environment variable is not set")
        if not self.airtable_token:
            raise EnvironmentError("AIRTABLE_TOKEN environment variable is not set")
        
        self.headers = {
            "Authorization": f"Bearer {self.github_token}",
            "Accept": "application/vnd.github+json"
        }
        
        print("✓ Environment variables validated")

    def run_command(self, cmd, check=True, shell=True):
        """Execute shell command with error handling"""
        print(f"Running: {cmd}")
        try:
            result = subprocess.run(
                cmd, 
                shell=shell, 
                check=check, 
                capture_output=True, 
                text=True
            )
            if result.stdout:
                print(result.stdout)
            return result
        except subprocess.CalledProcessError as e:
            print(f"Command failed: {e}")
            if e.stderr:
                print(f"Error: {e.stderr}")
            if check:
                raise
            return e

    def run_graphql_query(self, query, variables=None):
        """Execute GraphQL queries against GitHub API"""
        try:
            response = requests.post(
                GITHUB_GRAPHQL_URL, 
                json={"query": query, "variables": variables}, 
                headers=self.headers,
                timeout=30
            )
            
            if response.status_code == 200:
                return response.json()
            else:
                print(f"GraphQL Query Failed: {response.status_code} - {response.text}")
                return None
        except requests.RequestException as e:
            print(f"Request failed: {e}")
            return None

    def get_project_items(self):
        """Fetch up to 1500 items from the GitHub project with pagination"""
        query = """
        query($projectId: ID!, $cursor: String) {
            node(id: $projectId) {
                ... on ProjectV2 {
                    items(first: 100, after: $cursor) {
                        nodes {
                            id
                            fieldValues(first: 20) {
                                nodes {
                                    ... on ProjectV2ItemFieldSingleSelectValue {
                                        field {
                                            ... on ProjectV2SingleSelectField {
                                                name
                                            }
                                        }
                                        name
                                    }
                                }
                            }
                            content {
                                ... on Issue {
                                    title
                                    state
                                    createdAt
                                    closedAt
                                    url
                                }
                            }
                        }
                        pageInfo {
                            hasNextPage
                            endCursor
                        }
                    }
                }
            }
        }
        """
        
        items = []
        cursor = None
        all_responses = []
        
        print("Fetching GitHub project items...")
        
        while len(items) < 1500:
            variables = {"projectId": PROJECT_ID, "cursor": cursor}
            result = self.run_graphql_query(query, variables)
            
            if not result:
                break
            
            all_responses.append(result)
            
            data = result.get("data", {}).get("node", {}).get("items", {})
            batch_items = data.get("nodes", [])
            items.extend(batch_items)
            
            print(f"Fetched {len(batch_items)} items (total: {len(items)})")
            
            # Check if there's another page
            if not data.get("pageInfo", {}).get("hasNextPage", False):
                break
                
            cursor = data.get("pageInfo", {}).get("endCursor")
        
        # Save API response to JSON file
        with open("github_project_data.json", "w", encoding="utf-8") as json_file:
            json.dump(all_responses, json_file, indent=4)
        
        print(f"✓ JSON file saved: github_project_data.json")
        
        return items[:1500]  # Ensure we don't exceed 1500

    def process_project_data(self, items):
        """Convert project items to CSV format"""
        project_data = []
        
        for item in items:
            if not item.get("content"):
                continue
                
            # Initialize issue data with basic fields
            issue_data = {
                "Issue Title": item["content"]["title"],
                "Issue State": item["content"]["state"],
                "Created At": item["content"]["createdAt"],
                "Closed At": item["content"]["closedAt"],
                "Issue URL": item["content"]["url"]
            }
            
            # Add column (status) information from field values
            field_values = item.get("fieldValues", {}).get("nodes", [])
            for field_value in field_values:
                if field_value and field_value.get("field", {}).get("name"):
                    field_name = field_value["field"]["name"]
                    field_value_name = field_value.get("name", "")
                    issue_data[f"Column: {field_name}"] = field_value_name
            
            project_data.append(issue_data)

        # Save project data to CSV
        df = pd.DataFrame(project_data)
        df.to_csv("github_project_data.csv", index=False)
        
        print(f"✓ CSV file generated with {len(project_data)} issues: github_project_data.csv")
        return len(project_data)

    def setup_git(self):
        """Configure Git for commits"""
        print("Configuring Git...")
        
        self.run_command('git config --global user.email "samwinslet@ibm.com"')
        self.run_command('git config --global user.name "samwinslet"')
        
        print("✓ Git configured")

    def sync_to_git(self):
        """Handle git operations: stash, pull, commit, push"""
        csv_exists = Path("github_project_data.csv").exists()
        json_exists = Path("github_project_data.json").exists()
        
        if not csv_exists or not json_exists:
            raise FileNotFoundError("CSV or JSON files not found")
        
        print("Starting Git sync...")
        
        # Stash any existing changes
        print("Stashing existing changes...")
        self.run_command("git stash push -- github_project_data.csv github_project_data.json", check=False)
        
        # Ensure we're on main branch and up to date
        print("Updating main branch...")
        self.run_command("git fetch origin main")
        self.run_command("git checkout main")
        self.run_command("git pull origin main --rebase")
        
        # Restore our changes
        print("Restoring changes...")
        self.run_command("git reset --hard")
        self.run_command("git stash pop", check=False)  # Don't fail if no stash
        
        # Add files
        print("Adding files...")
        self.run_command("git add github_project_data.csv github_project_data.json")
        
        # Check if there are changes to commit
        result = self.run_command("git diff --staged --quiet", check=False)
        
        if result.returncode == 0:
            print("No changes to commit")
            return False
        else:
            print("Changes detected, committing...")
            self.run_command('git commit -m "Auto-update GitHub Projects CSV & JSON [skip ci]"')
            
            # Push to GitHub
            print("Pushing to GitHub...")
            repo_url_with_token = f"https://{self.github_token}@github.ibm.com/samwinslet/projects-automation.git"
            self.run_command(f'git push "{repo_url_with_token}" main')
            
            print("✓ Push to GitHub completed successfully")
            return True

    def sync_to_airtable(self):
        """Push CSV data to Airtable"""
        csv_path = Path("github_project_data.csv")
        
        if not csv_path.exists():
            raise FileNotFoundError("CSV file not found for Airtable sync")
        
        print("Pushing CSV to Airtable...")
        
        try:
            with open(csv_path, 'rb') as csv_file:
                response = requests.post(
                    AIRTABLE_BASE_URL,
                    headers={
                        "Authorization": f"Bearer {self.airtable_token}",
                        "Content-Type": "text/csv"
                    },
                    data=csv_file,
                    timeout=60
                )
                
            if response.status_code in [200, 201, 202]:
                print("✓ CSV push to Airtable completed successfully")
                if response.text:
                    print(f"Response: {response.text}")
            else:
                print(f"Airtable sync failed: {response.status_code} - {response.text}")
                raise requests.HTTPError(f"Airtable API returned {response.status_code}")
                
        except requests.RequestException as e:
            print(f"Failed to sync to Airtable: {e}")
            raise

    def run_pipeline(self):
        """Execute the complete CI pipeline"""
        print("🚀 Starting GitHub Projects CI Pipeline")
        print("=" * 50)
        
        try:
            # Step 1: Fetch GitHub project data
            print("\n📡 Step 1: Fetching GitHub project data...")
            items = self.get_project_items()
            
            # Step 2: Process and save data
            print("\n📊 Step 2: Processing project data...")
            issue_count = self.process_project_data(items)
            
            # Step 3: Setup Git
            print("\n🔧 Step 3: Setting up Git...")
            self.setup_git()
            
            # Step 4: Sync to Git repository
            print("\n📤 Step 4: Syncing to Git...")
            changes_made = self.sync_to_git()
            
            # Step 5: Sync to Airtable
            print("\n🔄 Step 5: Syncing to Airtable...")
            self.sync_to_airtable()
            
            print("\n" + "=" * 50)
            print("✅ Pipeline completed successfully!")
            print(f"   - Processed {issue_count} issues")
            print(f"   - Git changes: {'Yes' if changes_made else 'No'}")
            print(f"   - Airtable sync: Complete")
            
        except Exception as e:
            print(f"\n❌ Pipeline failed: {e}")
            sys.exit(1)


def main():
    """Main entry point"""
    try:
        pipeline = GitHubProjectsCI()
        pipeline.run_pipeline()
    except EnvironmentError as e:
        print(f"❌ Configuration error: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"❌ Unexpected error: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
