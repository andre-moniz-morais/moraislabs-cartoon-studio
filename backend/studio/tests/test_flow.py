import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import responses
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from config import celery_app
from studio.models import Character, Project, Scene
from studio.services.ranking import rank_text_models, rank_video_models, snap_duration

BASE = "https://openrouter.ai/api/v1"
User = get_user_model()
unittest_skip_no_ffmpeg = unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg ausente")

VIDEO_MODELS = {
    "data": [
        {
            "id": "vendor/cheap-480",
            "name": "Cheap 480",
            "supported_durations": [5, 10],
            "supported_resolutions": ["480p"],
            "supported_aspect_ratios": ["16:9", "9:16"],
            "input_modalities": ["text", "image"],
            "required_input_modalities": ["text"],
            "generate_audio": None,
            "pricing_skus": {"per_second": "0.02"},
        },
        {
            "id": "vendor/pro-1080",
            "name": "Pro 1080",
            "supported_durations": [4, 6, 8],
            "supported_resolutions": ["720p", "1080p"],
            "supported_aspect_ratios": ["16:9", "9:16"],
            "input_modalities": ["text", "image"],
            "required_input_modalities": ["text"],
            "generate_audio": True,
            "pricing_skus": {"per_second": "0.40"},
        },
    ]
}


def png_bytes(color=(255, 0, 0), size=(128, 128), mode="RGB"):
    buf = io.BytesIO()
    Image.new(mode, size, color).save(buf, "PNG")
    return buf.getvalue()


def make_clip(path, size="320x180", audio=True, seconds=1):
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc=duration={seconds}:size={size}:rate=24"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=duration={seconds}", "-c:a", "aac", "-shortest"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)]
    subprocess.run(cmd, check=True)
    return Path(path).read_bytes()


class BaseCase(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        celery_app.conf.task_always_eager = True
        celery_app.conf.task_eager_propagates = True
        cls._media = tempfile.mkdtemp()
        cls._override = override_settings(MEDIA_ROOT=cls._media, OPENROUTER_API_KEY="test-key", VIDEO_POLL_INTERVAL=0)
        cls._override.enable()

    @classmethod
    def tearDownClass(cls):
        cls._override.disable()
        shutil.rmtree(cls._media, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user("andre", password="pass12345!")
        self.client = APIClient()
        self.client.force_authenticate(self.user)


class AuthTests(BaseCase):
    def test_register_login_me_logout(self):
        anon = APIClient()
        r = anon.post("/api/auth/register/", {"username": "novo", "password": "uma-pass-forte-1"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        token = r.json()["token"]
        r = anon.post("/api/auth/login/", {"username": "novo", "password": "uma-pass-forte-1"}, format="json")
        self.assertEqual(r.json()["token"], token)
        anon.credentials(HTTP_AUTHORIZATION=f"Token {token}")
        self.assertEqual(anon.get("/api/auth/me/").json()["username"], "novo")
        self.assertEqual(anon.post("/api/auth/logout/").status_code, 204)
        self.assertEqual(anon.get("/api/auth/me/").status_code, 401)

    def test_bad_login_and_protected(self):
        anon = APIClient()
        self.assertEqual(anon.post("/api/auth/login/", {"username": "x", "password": "y"}, format="json").status_code, 400)
        self.assertEqual(anon.get("/api/projects/").status_code, 401)

    @override_settings(ALLOW_REGISTRATION=False)
    def test_registration_can_be_disabled(self):
        r = APIClient().post("/api/auth/register/", {"username": "n", "password": "uma-pass-forte-1"}, format="json")
        self.assertEqual(r.status_code, 403)


class CharacterTests(BaseCase):
    def test_create_upload_and_isolation(self):
        r = self.client.post("/api/characters/", {"name": "Bolinha", "description": "Gato laranja de laço azul"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        cid = r.json()["id"]
        img = SimpleUploadedFile("a.png", png_bytes(), content_type="image/png")
        r = self.client.post(f"/api/characters/{cid}/images/", {"image": img}, format="multipart")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(len(r.json()["images"]), 1)
        bad = SimpleUploadedFile("a.png", b"not an image", content_type="image/png")
        self.assertEqual(self.client.post(f"/api/characters/{cid}/images/", {"image": bad}, format="multipart").status_code, 400)

        other = User.objects.create_user("outra", password="pass12345!")
        c2 = APIClient()
        c2.force_authenticate(other)
        self.assertEqual(c2.get("/api/characters/").json(), [])
        self.assertEqual(c2.get(f"/api/characters/{cid}/").status_code, 404)
        r = c2.post("/api/characters/", {"name": "x", "description": "d", "is_global": True}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_duplicate_name_rejected(self):
        self.client.post("/api/characters/", {"name": "Bolinha", "description": "d"}, format="json")
        r = self.client.post("/api/characters/", {"name": "bolinha", "description": "d"}, format="json")
        self.assertEqual(r.status_code, 400)


class RankingTests(TestCase):
    def test_text_ranking_by_intelligence_unscored_last(self):
        raw = [
            {"id": "a", "name": "A", "pricing": {"prompt": "0.000001", "completion": "0.000002"}},
            {"id": "b", "name": "B", "benchmarks": {"artificial_analysis": {"intelligence_index": 40}}},
            {"id": "c", "name": "C", "benchmarks": {"artificial_analysis": {"intelligence_index": 70}}},
        ]
        ranked = rank_text_models(raw)
        self.assertEqual([m["id"] for m in ranked], ["c", "b", "a"])
        self.assertEqual(ranked[0]["rank"], 1)
        self.assertEqual(ranked[2]["rank_basis"], "sem_benchmark")
        self.assertEqual(ranked[2]["price_in"], 1.0)

    def test_video_ranking_and_curated_override(self):
        ranked = rank_video_models(VIDEO_MODELS["data"])
        self.assertEqual(ranked[0]["id"], "vendor/pro-1080")
        self.assertEqual(ranked[0]["rank_basis"], "estimada")
        curated = rank_video_models(VIDEO_MODELS["data"], curated=["vendor/cheap-480"])
        self.assertEqual(curated[0]["id"], "vendor/cheap-480")
        self.assertEqual(curated[0]["rank_basis"], "curada")

    def test_snap_duration(self):
        model = {"supported_durations": [4, 6, 8]}
        self.assertEqual(snap_duration(model, 5), 4)
        self.assertEqual(snap_duration(model, 7), 6)
        self.assertEqual(snap_duration(model, 30), 8)
        self.assertEqual(snap_duration(None, 7), 7)


def register_catalog():
    responses.add(responses.GET, f"{BASE}/videos/models", json=VIDEO_MODELS)
    responses.add(responses.GET, f"{BASE}/models", json={"data": []})


class PipelineTests(BaseCase):
    def setUp(self):
        super().setUp()
        self.char = Character.objects.create(owner=self.user, name="Bolinha", description="Gato laranja de laço azul")
        self.char.images.create(image=SimpleUploadedFile("r.png", png_bytes(), content_type="image/png"))
        self.char2 = Character.objects.create(owner=self.user, name="Rex", description="Cão castanho de óculos")
        self.project = Project.objects.create(
            owner=self.user, title="Teste", brief="1. O gato acorda. 2. O gato encontra o cão.",
            text_model="vendor/text", video_model="vendor/pro-1080", aspect_ratio="16:9", resolution="720p",
        )
        self.project.characters.set([self.char, self.char2])

    def _storyboard(self):
        return {
            "choices": [{"message": {"content": json.dumps({"scenes": [
                {"title": "Acordar", "prompt": "Bolinha wakes up in a sunny room.", "characters": ["Bolinha"], "duration": 5},
                {"title": "Encontro", "prompt": "Bolinha meets Rex in the garden.", "characters": ["bolinha", "REX", "Fantasma"], "duration": 7},
            ]})}}]
        }

    @responses.activate
    def test_catalog_endpoints(self):
        responses.add(responses.GET, f"{BASE}/models", json={"data": [
            {"id": "x/low", "name": "Low", "benchmarks": {"artificial_analysis": {"intelligence_index": 10}}},
            {"id": "x/high", "name": "High", "benchmarks": {"artificial_analysis": {"intelligence_index": 90}}},
        ]})
        responses.add(responses.GET, f"{BASE}/videos/models", json=VIDEO_MODELS)
        text = self.client.get("/api/models/text/").json()
        self.assertEqual([m["id"] for m in text["models"]], ["x/high", "x/low"])
        video = self.client.get("/api/models/video/").json()
        self.assertEqual(video["models"][0]["id"], "vendor/pro-1080")
        self.assertIn("ranking", video)

    @override_settings(OPENROUTER_API_KEY="")
    def test_catalog_without_key(self):
        self.assertEqual(self.client.get("/api/models/text/").status_code, 503)

    @responses.activate
    def test_plan_creates_scenes(self):
        register_catalog()
        responses.add(responses.POST, f"{BASE}/chat/completions", json=self._storyboard())
        r = self.client.post(f"/api/projects/{self.project.id}/plan/")
        self.assertEqual(r.status_code, 202, r.content)
        data = self.client.get(f"/api/projects/{self.project.id}/").json()
        self.assertEqual(data["status"], "planned")
        self.assertEqual(len(data["scenes"]), 2)
        self.assertEqual(data["scenes"][0]["duration"], 4)   # 5 → 4 (suportados 4/6/8)
        self.assertEqual(data["scenes"][1]["duration"], 6)   # 7 → 6
        self.assertEqual(data["scenes"][0]["characters"], [self.char.id])
        self.assertEqual(sorted(data["scenes"][1]["characters"]), sorted([self.char.id, self.char2.id]))
        self.assertIn("Bolinha: Gato laranja", data["scenes"][0]["final_prompt"])
        sent = json.loads(responses.calls[-1].request.body)
        self.assertEqual(sent["model"], "vendor/text")
        self.assertEqual(sent["response_format"]["type"], "json_schema")
        self.assertIn("4, 6, 8", sent["messages"][0]["content"])

    @responses.activate
    def test_plan_falls_back_when_structured_output_rejected(self):
        register_catalog()
        responses.add(responses.POST, f"{BASE}/chat/completions", status=400, json={"error": {"message": "no schema"}})
        fenced = {"choices": [{"message": {"content": "```json\n" + json.dumps({"scenes": [
            {"title": "A", "prompt": "p", "characters": [], "duration": 5}]}) + "\n```"}}]}
        responses.add(responses.POST, f"{BASE}/chat/completions", json=fenced)
        self.client.post(f"/api/projects/{self.project.id}/plan/")
        self.assertEqual(self.project.scenes.count(), 1)

    @responses.activate
    def test_plan_failure_keeps_state_and_reports(self):
        register_catalog()
        responses.add(responses.POST, f"{BASE}/chat/completions", status=402, json={"error": {"message": "x"}})
        self.client.post(f"/api/projects/{self.project.id}/plan/")
        self.project.refresh_from_db()
        self.assertEqual(self.project.status, "draft")
        self.assertIn("Saldo", self.project.error)

    def test_plan_requires_brief_and_model(self):
        self.project.brief = ""
        self.project.save()
        self.assertEqual(self.client.post(f"/api/projects/{self.project.id}/plan/").status_code, 400)

    def test_scene_editing_and_validation(self):
        scene = Scene.objects.create(project=self.project, order=0, prompt="old", duration=5)
        r = self.client.patch(f"/api/scenes/{scene.id}/", {"prompt": "novo prompt", "characters": [self.char.id]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["prompt"], "novo prompt")
        stranger = Character.objects.create(owner=self.user, name="Fora", description="d")
        r = self.client.patch(f"/api/scenes/{scene.id}/", {"characters": [stranger.id]}, format="json")
        self.assertEqual(r.status_code, 400)
        other = APIClient()
        other.force_authenticate(User.objects.create_user("x", password="pass12345!"))
        self.assertEqual(other.patch(f"/api/scenes/{scene.id}/", {"prompt": "hack"}, format="json").status_code, 404)

    def test_reorder_add_delete(self):
        a = Scene.objects.create(project=self.project, order=0, prompt="a")
        b = Scene.objects.create(project=self.project, order=1, prompt="b")
        r = self.client.post(f"/api/projects/{self.project.id}/scenes/reorder/", {"order": [b.id, a.id]}, format="json")
        self.assertEqual([s["id"] for s in r.json()["scenes"]], [b.id, a.id])
        r = self.client.post(f"/api/projects/{self.project.id}/scenes/", {"prompt": "c"}, format="json")
        self.assertEqual(len(r.json()["scenes"]), 3)
        self.assertEqual(self.client.delete(f"/api/scenes/{a.id}/").status_code, 204)
        self.assertEqual(self.project.scenes.count(), 2)

    @responses.activate
    def test_untrusted_polling_url_is_rejected_and_key_not_sent(self):
        register_catalog()
        responses.add(responses.POST, f"{BASE}/videos", status=202, json={"id": "j1", "polling_url": "https://evil.example.com/steal"})
        Scene.objects.create(project=self.project, order=0, prompt="p", duration=4)
        self.client.post(f"/api/projects/{self.project.id}/generate/")
        scene = self.project.scenes.get()
        self.assertEqual(scene.status, "failed")
        self.assertFalse(any("evil.example.com" in c.request.url for c in responses.calls))

    @responses.activate
    def test_generation_failure_marks_scene(self):
        register_catalog()
        responses.add(responses.POST, f"{BASE}/videos", status=202, json={"id": "j1", "polling_url": f"{BASE}/videos/j1"})
        responses.add(responses.GET, f"{BASE}/videos/j1", json={"status": "failed", "error": "conteúdo bloqueado"})
        Scene.objects.create(project=self.project, order=0, prompt="p", duration=4)
        self.client.post(f"/api/projects/{self.project.id}/generate/")
        scene = self.project.scenes.get()
        self.project.refresh_from_db()
        self.assertEqual((scene.status, scene.error), ("failed", "conteúdo bloqueado"))
        self.assertEqual(self.project.status, "planned")

    @unittest_skip_no_ffmpeg
    @responses.activate
    def test_full_generation_and_final_compilation(self):
        tmp = Path(tempfile.mkdtemp())
        clip_a = make_clip(tmp / "a.mp4", "320x180", audio=True)
        clip_b = make_clip(tmp / "b.mp4", "640x360", audio=False)

        register_catalog()
        s1 = Scene.objects.create(project=self.project, order=0, title="1", prompt="Bolinha wakes up.", duration=5)
        s1.characters.set([self.char])
        s2 = Scene.objects.create(project=self.project, order=1, title="2", prompt="Rex arrives.", duration=5)
        s2.characters.set([self.char2])

        responses.add(responses.POST, f"{BASE}/videos", status=202, json={"id": "j1", "polling_url": f"{BASE}/videos/j1"})
        responses.add(responses.POST, f"{BASE}/videos", status=202, json={"id": "j2", "polling_url": f"{BASE}/videos/j2"})
        for jid in ("j1", "j2"):
            responses.add(responses.GET, f"{BASE}/videos/{jid}", json={"status": "in_progress", "progress": 40})
            responses.add(responses.GET, f"{BASE}/videos/{jid}", json={
                "status": "completed", "unsigned_urls": [f"{BASE}/videos/{jid}/content?index=0"], "usage": {"cost": 0.25}})
        responses.add(responses.GET, f"{BASE}/videos/j1/content?index=0", body=clip_a, content_type="video/mp4")
        responses.add(responses.GET, f"{BASE}/videos/j2/content?index=0", body=clip_b, content_type="video/mp4")

        r = self.client.post(f"/api/projects/{self.project.id}/generate/")
        self.assertEqual(r.status_code, 202, r.content)

        data = self.client.get(f"/api/projects/{self.project.id}/").json()
        self.assertEqual(data["status"], "done")
        self.assertEqual(data["final_status"], "done", data["final_error"])
        self.assertEqual(data["total_cost"], "0.5000")
        self.assertTrue(all(s["status"] == "completed" and s["video_url"] for s in data["scenes"]))
        self.assertTrue(data["final_video_url"].endswith(".mp4"))

        final = Path(self._media) / data["final_video_url"].removeprefix("/media/")
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height",
             "-of", "json", str(final)], capture_output=True, text=True, check=True).stdout
        info = json.loads(probe)
        self.assertAlmostEqual(float(info["format"]["duration"]), 2.0, delta=0.3)
        video = next(s for s in info["streams"] if s["codec_type"] == "video")
        self.assertEqual((video["width"], video["height"]), (320, 180))

        submits = [json.loads(c.request.body) for c in responses.calls if c.request.url.endswith("/videos") and c.request.method == "POST"]
        first = submits[0]
        self.assertEqual(first["model"], "vendor/pro-1080")
        self.assertEqual(first["duration"], 4)
        self.assertEqual(first["resolution"], "720p")
        self.assertIs(first["generate_audio"], False)
        self.assertTrue(first["input_references"][0]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
        self.assertIn("Bolinha: Gato laranja", first["prompt"])
        self.assertIn("Scene: Bolinha wakes up.", first["prompt"])
        self.assertNotIn("Rex:", first["prompt"])
        auth = [c.request.headers.get("Authorization") for c in responses.calls if "/content" in c.request.url]
        self.assertTrue(all(a == "Bearer test-key" for a in auth))

        # regenerar uma cena invalida o vídeo final até nova compilação
        responses.add(responses.POST, f"{BASE}/videos", status=202, json={"id": "j1", "polling_url": f"{BASE}/videos/j1"})
        r = self.client.post(f"/api/scenes/{s1.id}/generate/")
        self.assertEqual(r.status_code, 202)
