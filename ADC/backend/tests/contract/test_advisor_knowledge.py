from io import BytesIO
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth.hashers import make_password
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings

from tests.fixtures.scenarios import load_synthetic_base


ROOT = "/api/v1/advisor/knowledge/documents"


class AdvisorKnowledgeTests(TestCase):
    databases = {"default", "runtime"}

    @classmethod
    def setUpTestData(cls):
        load_synthetic_base()
        password = make_password("sample-knowledge-password")
        cls.passwords = {name: password for name in ("demo.reports", "demo.front-a")}

    def login(self, name):
        client = Client()
        with override_settings(ADC_STAFF_PASSWORD_HASHES=self.passwords):
            response = client.post("/api/v1/auth/web/login", {
                "login_identity": name, "password": "sample-knowledge-password",
            }, content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        return client

    def upload(self, client, *, body="周末预约需要确认候诊时段。", endpoint=ROOT):
        return client.post(endpoint, {
            "title": "课程预约管理制度", "category": "RULES", "version_note": "课程样例",
            "file": SimpleUploadedFile("policy.md", ("# 预约安排\n\n" + body).encode("utf-8")),
        })

    def process(self):
        from adc.knowledge.ingestion import process_next

        with patch("adc.knowledge.ingestion.embed_passages", side_effect=lambda passages: [[1.0, 0.0]] * len(passages)):
            self.assertTrue(process_next())

    def test_upload_parse_duplicate_and_manage_versions(self):
        client = self.login("demo.reports")
        accepted = self.upload(client)
        self.assertEqual(accepted.status_code, 202, accepted.content)
        document = accepted.json()["data"]
        self.assertEqual(document["status"], "PENDING")
        self.assertEqual(self.upload(client).status_code, 409)
        self.process()
        first_path = ROOT + "/" + document["id"]
        first = client.get(first_path).json()["data"]
        self.assertEqual(first["status"], "READY")
        self.assertIn("周末预约", first["chunks"][0]["text"])
        self.assertEqual(first["chunks"][0]["heading"], "预约安排")

        revision = self.upload(client, body="节假日预约由当班主管安排。", endpoint=first_path + "/versions")
        self.assertEqual(revision.status_code, 202, revision.content)
        self.assertEqual(client.get(first_path).json()["data"]["status"], "READY")
        self.process()
        second = revision.json()["data"]
        self.assertEqual(second["version"], 2)
        self.assertEqual(client.get(first_path).json()["data"]["status"], "DISABLED")
        second_path = ROOT + "/" + second["id"]
        self.assertEqual(client.post(second_path + "/disable").status_code, 200)
        self.assertEqual(client.get(second_path).json()["data"]["status"], "DISABLED")
        self.assertEqual(client.delete(second_path).status_code, 204)
        self.assertEqual(client.get(second_path).status_code, 404)

    def test_staff_cannot_maintain_knowledge_library(self):
        front = self.login("demo.front-a")
        self.assertEqual(front.get(ROOT).status_code, 403)
        self.assertEqual(self.upload(front).status_code, 403)

    def test_conversation_does_not_replay_retired_knowledge(self):
        from adc.advisor.api import history_for, scope_key
        from adc.advisor.models import AssistantConversation
        from adc.identity.models import UserAccount
        from adc.identity.permissions import current_principal

        manager = self.login("demo.reports")
        first = self.upload(manager).json()["data"]
        self.process()
        source = manager.get(ROOT + "/" + first["id"]).json()["data"]["chunks"][0]["id"]
        account = UserAccount.objects.get(login_identity="demo.reports")
        principal = current_principal(account.pk, "staff")
        conversation = AssistantConversation.objects.create(account_id=account.pk, scope_fingerprint=scope_key(principal), title="查制度")
        key = uuid4()
        conversation.messages.create(turn_id=key, role="user", content="课程预约制度是什么？")
        conversation.messages.create(turn_id=key, role="assistant", content="这是该版本保留的经营答复。",
                                     result={"knowledge_chunk_ids": [source]})
        url = "/api/v1/advisor/conversations/" + str(conversation.pk)
        self.assertContains(manager.get(url), "这是该版本保留的经营答复。")
        self.assertEqual(manager.post(ROOT + "/" + first["id"] + "/disable").status_code, 200)
        self.assertNotContains(manager.get(url), "这是该版本保留的经营答复。")
        self.assertNotIn("这是该版本保留的经营答复。", str(history_for(conversation, principal)))
        self.assertEqual(self.login("demo.front-a").get(url).status_code, 404)

    def test_uploaded_knowledge_index_and_source_obey_store_scope(self):
        from adc.identity.models import UserAccount
        from adc.identity.permissions import current_principal
        from adc.knowledge.search import retrieve_uploaded

        manager = self.login("demo.reports")
        front = self.login("demo.front-a")
        front_id = UserAccount.objects.get(login_identity="demo.front-a").pk
        principal = current_principal(front_id, "staff")
        for clinic in (1, 2):
            result = manager.post(ROOT, {
                "title": f"门店 {clinic} 预约制度", "category": "RULES", "clinic_ids": f"[{clinic}]",
                "file": SimpleUploadedFile(f"policy-{clinic}.txt", f"门店 {clinic} 预约安排".encode()),
            })
            self.assertEqual(result.status_code, 202, result.content)
            self.process()
        with patch("adc.knowledge.search.embed_query", return_value=[1.0, 0.0]):
            matches = retrieve_uploaded(principal, "前台该怎样排预约？")
        self.assertEqual([match["title"] for match in matches], ["门店 1 预约制度"])
        response = front.get("/api/v1" + matches[0]["reference"])
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn("门店 1", response.json()["data"]["summary"])

    def test_uploading_corrupt_pdf_records_a_failure(self):
        client = self.login("demo.reports")
        uploaded = client.post(ROOT, {
            "title": "损坏的制度资料", "category": "REFERENCE",
            "file": SimpleUploadedFile("broken.pdf", BytesIO(b"%PDF-1.4\ninvalid").getvalue()),
        })
        self.assertEqual(uploaded.status_code, 202, uploaded.content)
        self.process()
        document = client.get(ROOT + "/" + uploaded.json()["data"]["id"]).json()["data"]
        self.assertEqual(document["status"], "FAILED")
        self.assertIn("PDF", document["error"])
