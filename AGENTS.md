# SQL Agent development workflow

The repository owner wants each completed version improvement committed and pushed to https://github.com/SATYAM111872/SQL_AGENT.git.

- Keep each version in its own focused commit. Include relevant tests, documentation and sanitized measurements.
- Run the offline tests, lint and secret scan before publishing. Review the staged diff and keep credentials, private runs, databases and downloaded repositories out of Git.
- Verify the destination and push the working branch to origin after each verified improvement. Confirm the remote commit. Preserve other contributors' changes and never force-push.
- If publication is blocked, keep the local commit and report the blocker. Do not publish unfinished work or unrelated local edits.
