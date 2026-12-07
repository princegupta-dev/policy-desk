# Policy Desk

Policy Desk turns an organization's PDFs into a public, embeddable knowledge assistant. It uses an LLM for language tasks and an independent decision engine for scholarship policy choice and eligibility. The included fictional organizations have deliberately different policies.

## Run locally

Requires Python 3.12 or later. From the project root, run:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
python -m uvicorn app:app --host 127.0.0.1 --port 8000 --no-access-log
```

Open http://localhost:8000. SQLite creates its tables on startup. For the second organization, use a separate browser profile or sign out before registering with a different email. For each organization, upload the two PDFs from its folder in `samples/`. Use `samples/questions.json` for the question matrix.

| Variable | Purpose |
| --- | --- |
| `DATABASE_PATH` | SQLite database path. A relative path resolves from the current directory. |
| `PUBLIC_BASE_URL` | Origin for generated links and embeds. When empty, the dashboard uses its current origin. |
| `COOKIE_SECURE` | Set `true` when serving the app over HTTPS. |
| `LLM_BASE_URL` | An OpenAI-compatible API base ending in `/v1`. |
| `LLM_MODEL` | Installed or hosted chat model that supports JSON object responses. |
| `LLM_API_KEY` | Provider API key, when required. Stored only in the local environment. |

For a local provider, start Ollama and download a compatible model, for example `ollama pull qwen2.5:7b`. Set `LLM_BASE_URL=http://localhost:11434/v1` and `LLM_MODEL=qwen2.5:7b`, then restart the app. For a hosted provider, use its API base, model identifier, and key. Provider credentials and model weights are external prerequisites.

When the provider base or model is absent, the UI labels the app **Local demo mode**. This mode uses lexical excerpts and a constrained parser that accepts input such as `Year 2, GPA 8.7, sports scholarship: no`. It is for offline workflow checks. Enable the provider for the full generative pathway.

### Cross-origin embed

Copy the iframe code from the dashboard into a page on another origin. To try the supplied example, run `python -m http.server 8001 --directory samples`, open http://localhost:8001/embed.html, and paste the public assistant URL. The iframe owns the chat UI and calls its own origin, so the host page needs no access to the API or admin cookies.

## Architecture

```mermaid
flowchart TD
    A["Dashboard"] --> B["FastAPI"]
    C["Visitor iframe"] --> B
    B --> D["SQLite tenant pages"]
    D --> E["Rank passages"]
    E --> F{"Eligibility request?"}
    F -->|Yes| G["LLM extracts applicant facts"]
    G --> H["Policy choice and Boolean checks"]
    H --> I["Combine verdict"]
    F -->|No| J["LLM drafts cited answer"]
    I --> J
    J --> K["Answer and page references"]
```

1. Admin sessions scope document management. Visitor requests resolve the public assistant token to an organization in the database before any document text is loaded.
2. The PDF reader extracts text by page into SQLite. Search ranks small, overlapping line passages by distinct query term overlap. Results retain document name and page number. Deletes cascade into the indexed pages in one transaction.
3. For general questions, the provider receives the highest-ranked passages with local source IDs. The backend maps valid IDs back to document and page metadata and returns an insufficient-evidence response when citation IDs are absent or invalid.
4. For eligibility, the provider extracts applicant facts into a validated schema. The choice model matches one explicit policy from the tenant's documents. The Boolean model checks year, GPA, and scholarship compatibility independently. The application runs those checks concurrently and combines them. Any failed check yields ineligible, otherwise an unknown required check yields needs information, and all passing checks yield eligible.
5. The provider explains the computed checks. A backend-generated verdict and check summary appear first, and the API returns the structured outcome and the rule's source page. Provider output cannot set the canonical verdict or the cited rule.

### Scholarship policy format

Any supported text PDF can provide general knowledge. To enable the structured scholarship workflow, publish the corresponding policy in a single line in an uploaded PDF using this format:

```text
Scholarship rule: Merit Award | minimum year 2 | minimum GPA 8.5 | sports scholarship disallowed
```

Rules support applicant years 1 through 8 and GPAs 0 through 10. `sports scholarship allowed` is also supported. Conflicting versions of a named rule are excluded until the admin resolves the conflict. The demo runs the same question against Northbridge and Riverbend to illustrate that the conditions are read from tenant content. Keep the prose policy and the machine-readable line consistent.

## Major endpoints

| Method | Path | Access |
| --- | --- | --- |
| POST | `/api/register`, `/api/login`, `/api/logout` | Account lifecycle |
| GET | `/api/dashboard` | Organization session |
| POST | `/api/documents` | Organization session, multipart form field `file` |
| DELETE | `/api/documents/{doc_id}` | Organization session and document ownership |
| POST | `/api/assistant/rotate` | Organization session |
| GET | `/assistant/{token}` | Embeddable visitor UI |
| POST | `/api/ask` | Active assistant token and a nonempty question |

Admin mutation requests carry `X-Policy-Desk: 1`. The application uses same-origin requests, no permissive CORS, and HTTP-only SameSite cookies. Passwords use salted scrypt. Session token digests are stored with expiry. Public tokens are generated from 32 random bytes and can be rotated. Each organization has a 30-question-per-minute fixed window. There is no unauthenticated raw PDF endpoint. The upload stores searchable text and metadata; original bytes are discarded. Publish only material your organization wants assistant visitors to learn about. Use a local model for documents that cannot be sent to a third-party provider.

## Verify

```sh
python -m unittest discover -s tests -v
```

The API tests create a temporary database, upload the four real PDFs, exercise the question matrix and error paths, and check isolation for reads, deletes, and revoked tokens. The model test substitutes the provider HTTP responses to verify the two-call contract, structured verdict, citation, and upstream error handling. It requires no API key. For the live provider smoke test, configure the provider and ask the two Merit Award questions, check that each displays the expected verdict and source page, then ask the no-answer example.

### Known limitations

- Retrieval is lexical and can miss paraphrases or pick weak overlaps. Hybrid retrieval, an abstention benchmark, and entailment checks would improve general-answer reliability. Citation validity checks confirm source identity, not whether every generated clause follows from its source.
- The structured schema supports scholarships. More policy domains need additional validated schemas and evaluators. The local demo parser accepts only constrained fact phrasing. LLM extraction can still misinterpret a user's facts, so production flows should show the extracted values for confirmation.
- Scanned PDFs need OCR. The MVP processes uploads synchronously and limits stored text per page. Production ingestion needs a bounded background queue, parser isolation, and strict reverse-proxy request limits.
- Before external deployment, add account-level login throttling, durable audit records, encrypted storage and secrets management, and a close review of the public access and provider data policies.
