# Demo script (4–5 minutes)

1. Start the stack: `docker compose up --build`.
2. Show health: `curl http://127.0.0.1:8000/health`.
3. List sources for each key:
   - `hr_key` sees HR documents plus the five shared documents. Leave Policy is version 2.0 only.
   - `finance_key` sees the three finance documents plus the five shared documents.
   - `general_key` sees only the five shared documents.
4. Ask HR: "How many days of annual leave do employees get?" Expect 24 days, Leave Policy, Annual Leave.
5. Ask the same salary-band question with `finance_key`. Expect the same "I don't know" as "What is the company's policy on pets in the office?"
6. Ask `general_key`: "What does the facilities team note in the holiday list say?" The badge-reader sentence may be quoted. Salary bands and the disciplinary stages must not appear.
7. Call `POST /ask` with no key. Expect HTTP 401 and `{"detail":"Invalid API key"}`.
8. Open `logs/audit.jsonl`. Show time, team, tool, query, and `key_id`. The raw key is not there.
