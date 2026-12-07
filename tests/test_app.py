import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from pypdf import PdfWriter

import app
import answer
from decisions import read_rules

ROOT = Path(__file__).resolve().parents[1]
HEADERS = {"X-Policy-Desk": "1"}


class WorkflowTests(unittest.TestCase):
    def start(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(app, "DATABASE", Path(self.tmp) / "test.sqlite"))
        self.enterContext(patch.dict(os.environ, {"LLM_BASE_URL": "", "LLM_MODEL": ""}))
        self.client = self.enterContext(TestClient(app.app, headers=HEADERS))
        self.visitor = self.enterContext(TestClient(app.app))
        self.tenants = {}

    def setUp(self):
        self.start()
        for tenant in ("northbridge", "riverbend"):
            admin = self.enterContext(TestClient(app.app, headers=HEADERS))
            credentials = {"name": tenant.title(), "email": tenant + "@example.test", "password": "sample-password"}
            assert admin.post("/api/register", json=credentials).status_code == 201
            for pdf in sorted((ROOT / "samples" / tenant).glob("*.pdf")):
                result = admin.post("/api/documents", files={"file": (pdf.name, pdf.read_bytes(), "application/pdf")})
                self.assertEqual(result.status_code, 201, result.text)
            self.tenants[tenant] = admin

    def ask(self, tenant, question):
        token = self.tenants[tenant].get("/api/dashboard").json()["token"]
        response = self.visitor.post("/api/ask", json={"token": token, "question": question})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_sample_question_matrix(self):
        questions = json.loads((ROOT / "samples/questions.json").read_text())
        for item in questions:
            with self.subTest(item=item):
                result = self.ask(item["tenant"], item["question"])
                if "result" in item:
                    self.assertEqual(result["decision"]["result"], item["result"])
                    self.assertEqual(len(result["decision"]["checks"]), 3)
                else:
                    self.assertIn(item["expected"], result["answer"])
                    if "also" in item:
                        self.assertIn(item["also"], result["answer"])
                if item["type"] == "no answer":
                    self.assertEqual(result["references"], [])
                else:
                    self.assertTrue(result["references"])
                    self.assertTrue(all(ref["page"] == 1 for ref in result["references"]))

    def test_tenant_read_write_and_revocation(self):
        tenant_a, tenant_b = self.tenants.values()
        a = tenant_a.get("/api/dashboard").json()
        b = tenant_b.get("/api/dashboard").json()
        for other_doc in b["documents"]:
            self.assertEqual(tenant_a.delete(f"/api/documents/{other_doc['id']}").status_code, 404)
        question = "What is the scholarship application deadline?"
        self.assertNotIn("30 May", self.ask("northbridge", question)["answer"])
        self.assertNotIn("15 April", self.ask("riverbend", question)["answer"])
        self.assertEqual(self.visitor.get("/api/dashboard", headers={"Authorization": "Bearer " + a["token"]}).status_code, 401)
        self.assertEqual(tenant_a.post("/api/assistant/rotate").status_code, 200)
        self.assertEqual(self.visitor.post("/api/ask", json={"token": a["token"], "question": question}).status_code, 404)
        self.assertIn("15 April", self.ask("northbridge", question)["answer"])

    def test_document_and_question_limits(self):
        tenant = self.tenants["northbridge"]
        self.assertEqual(tenant.post("/api/documents", files={"file": ("bad.pdf", b"no")}).status_code, 422)
        pdf = PdfWriter()
        for _ in range(21):
            pdf.add_blank_page(72, 72)
        output = io.BytesIO()
        pdf.write(output)
        self.assertEqual(tenant.post("/api/documents", files={"file": ("long.pdf", output.getvalue())}).status_code, 422)
        self.assertEqual(tenant.post("/api/documents", files={"file": ("large.pdf", b"x" * (app.LIMIT_BYTES + 1))}).status_code, 413)
        sample = (ROOT / "samples/northbridge/Application_Guide.pdf").read_bytes()
        for _ in range(8):
            self.assertEqual(tenant.post("/api/documents", files={"file": ("copy.pdf", sample)}).status_code, 201)
        self.assertEqual(tenant.post("/api/documents", files={"file": ("extra.pdf", sample)}).status_code, 409)
        dashboard = tenant.get("/api/dashboard").json()
        self.assertEqual(self.visitor.post("/api/ask", json={"token": dashboard["token"], "question": "  "}).status_code, 422)
        doc_id = dashboard["documents"][0]["id"]
        self.assertEqual(tenant.delete(f"/api/documents/{doc_id}").status_code, 204)
        self.assertEqual(tenant.post("/api/documents", files={"file": ("replacement.pdf", sample)}).status_code, 201)

    def test_login_and_frame_boundaries(self):
        tenant = self.tenants["northbridge"]
        data = tenant.get("/api/dashboard").json()
        self.assertNotIn("X-Frame-Options", self.visitor.get("/assistant/" + data["token"]).headers)
        self.assertEqual(tenant.get("/").headers["X-Frame-Options"], "DENY")
        self.assertEqual(self.visitor.post("/api/assistant/rotate").status_code, 403)
        self.assertEqual(tenant.post("/api/logout").status_code, 200)
        self.assertEqual(tenant.get("/api/dashboard").status_code, 401)
        self.assertEqual(tenant.post("/api/login", json={"email": data["email"], "password": "bad-password"}).status_code, 401)
        self.assertEqual(tenant.post("/api/login", json={"email": data["email"], "password": "sample-password"}).status_code, 200)

    def test_llm_contract_and_provider_failure(self):
        plan = {"policy":"Merit Award", "year":2, "gpa":8.7, "sports":False}
        draft = {"answer":"All required conditions passed.", "source_ids":[1]}
        replies = [plan, draft]
        calls = []

        def model(url, **kwargs):
            calls.append(kwargs["json"])
            return answer.httpx.Response(
                200,
                request=answer.httpx.Request("POST", url),
                json={"choices":[{"message":{"content":json.dumps(replies.pop(0))}}]},
            )

        settings = {"LLM_BASE_URL":"http://example.test/v1", "LLM_MODEL":"test-model"}
        question = "Am I eligible for the Merit Award? Year 2, GPA 8.7, sports scholarship: no."
        with patch.dict(os.environ, settings), patch.object(answer.httpx, "post", side_effect=model):
            result = self.ask("northbridge", question)
        self.assertEqual(result["mode"], "LLM")
        self.assertEqual(result["decision"]["result"], "eligible")
        self.assertIn("All required conditions passed.", result["answer"])
        self.assertEqual(len(calls), 2)
        self.assertNotIn("Riverbend", json.dumps(calls))
        token = self.tenants["northbridge"].get("/api/dashboard").json()["token"]
        with patch.dict(os.environ, settings), patch.object(answer.httpx, "post", side_effect=answer.httpx.ConnectError("offline")):
            result = self.visitor.post("/api/ask", json={"token": token, "question": question})
        self.assertEqual(result.status_code, 502)

    def test_conflicting_rules_are_excluded(self):
        template = "Scholarship rule: Merit Award | minimum year 2 | minimum GPA {} | sports scholarship allowed"
        sources = [{"text": template.format(value)} for value in (8.5, 9.0, 8.5)]
        self.assertFalse(read_rules(sources))


if __name__ == "__main__":
    unittest.main()
