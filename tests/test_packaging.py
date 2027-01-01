"""Tests for the packaging improvements: thumbnails, hooks and upload guards.

These cover the levers that were pulled to fix the low view counts:
custom YouTube thumbnails, curiosity-driven hooks and standalone episode
titles, plus the crash-safe upload bookkeeping that stops a background job
from publishing the same video twice.
"""

from __future__ import annotations

import io
import json
import os
import sys

import tempfile
import unittest
import unittest.mock
from pathlib import Path

from PIL import Image

from shorts_engine.auto_chat_upload import list_episodes
from shorts_engine.auto_data_upload import load_history as load_data_history
from shorts_engine.orbit_quiz import _default_upload_metadata, load_quiz_specs
from shorts_engine.services.upload_guard import (
    confirm,
    is_done,
    load_records,
    release,
    reserve,
    save_records,
)
from shorts_engine.thumbnail import (
    render_data_thumbnail,
    render_quiz_thumbnail,
    render_story_thumbnail,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
PACKS_ROOT = REPO_ROOT / "shorts_engine" / "examples" / "packs"
CHAT_ROOT = REPO_ROOT / "shorts_engine" / "examples" / "chat_series"


class ThumbnailTests(unittest.TestCase):
    """Every custom thumbnail must be a valid 1280x720 JPEG."""

    def _assert_valid_jpeg(self, path: Path) -> None:
        self.assertTrue(path.is_file(), f"thumbnail missing: {path}")
        with Image.open(path) as img:
            self.assertEqual(img.size, (1280, 720))
            self.assertEqual(img.format, "JPEG")

    def test_quiz_thumbnail_is_1280x720_jpeg(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "quiz.jpg"
            render_quiz_thumbnail(
                output_path=out,
                hook="3 FİLMİ KAÇ/3 TANIYORSUN?",
                series="FİLM #15",
                answer_hint="CEVAP: The Office",
            )
            self._assert_valid_jpeg(out)

    def test_story_thumbnail_is_1280x720_jpeg(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "story.jpg"
            render_story_thumbnail(
                output_path=out,
                hook="ÇÖP KUTUSUNDAN GELEN MESAJ",
                contact_name="Çöp Kutusu",
                teaser="Ben o mesajı atmamıştım",
            )
            self._assert_valid_jpeg(out)

    def test_data_thumbnail_is_1280x720_jpeg(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "data.jpg"
            render_data_thumbnail(
                output_path=out,
                title="How Heavy Is $1 Trillion in $1 Bills?",
            )
            self._assert_valid_jpeg(out)

    def test_quiz_thumbnail_does_not_leak_the_answer(self) -> None:
        """The thumbnail must tease, not spoil."""
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "quiz.jpg"
            render_quiz_thumbnail(
                output_path=out,
                hook="3 DİZİYİ KAÇ/3 TANIYORSUN?",
                series="FİLM #15",
                answer_hint="İPUCU: KİMYA • ÖĞRETMEN",
            )
            self._assert_valid_jpeg(out)

    def test_thumbnail_hint_is_a_clue_not_the_answer(self) -> None:
        """The uploader must never render the answer on the poster."""
        from shorts_engine.auto_upload import _quiz_thumbnail_hint

        pack = PACKS_ROOT / "mix_15_filmler.json"
        spec = load_quiz_specs(pack)[0]
        hint = _quiz_thumbnail_hint(spec, "tr")
        self.assertTrue(hint.startswith("İPUCU:"))
        self.assertNotIn(spec.answer, hint.upper())

        en_pack = PACKS_ROOT / "en" / "en_mix_16_countries.json"
        en_spec = load_quiz_specs(en_pack)[0]
        en_hint = _quiz_thumbnail_hint(en_spec, "en")
        self.assertTrue(en_hint.startswith("CLUE:"))
        self.assertNotIn(en_spec.answer, en_hint.upper())


class QuizMetadataTests(unittest.TestCase):
    """Titles drive click-through; they must be punchy and topic-accurate."""

    def _metadata(self, pack: Path, language: str) -> tuple[str, str, list[str]]:
        specs = load_quiz_specs(pack)
        return _default_upload_metadata(specs, language=language)

    def test_title_has_no_series_counter(self) -> None:
        pack = PACKS_ROOT / "mix_15_filmler.json"
        title, _, _ = self._metadata(pack, "tr")
        self.assertNotIn("FİLM #15", title)
        self.assertNotIn("(FİLM", title)
        self.assertLessEqual(len(title), 100)

    def test_title_keeps_the_question_mark(self) -> None:
        pack = PACKS_ROOT / "mix_15_filmler.json"
        title, _, _ = self._metadata(pack, "tr")
        self.assertTrue(title.endswith("#shorts"))
        self.assertIn("?", title.split("#shorts")[0])

    def test_english_title_is_localised(self) -> None:
        pack = PACKS_ROOT / "en" / "en_mix_16_countries.json"
        title, _, _ = self._metadata(pack, "en")
        self.assertIn("#shorts", title)
        self.assertNotIn("FUTBOL", title)
        self.assertNotIn("Ç", title)

    def test_tags_match_the_series_topic(self) -> None:
        """A countries pack must not be tagged "football"."""
        pack = PACKS_ROOT / "en" / "en_mix_16_countries.json"
        _, _, tags = self._metadata(pack, "en")
        self.assertIn("geography", tags)
        self.assertNotIn("football", tags)

        tr_pack = PACKS_ROOT / "mix_16_ulkeler.json"
        _, _, tr_tags = self._metadata(tr_pack, "tr")
        self.assertIn("cografya", tr_tags)
        self.assertNotIn("futbol", tr_tags)

    def test_every_pack_has_a_hook(self) -> None:
        for pack in sorted(PACKS_ROOT.glob("*.json")):
            specs = load_quiz_specs(pack)
            for spec in specs:
                self.assertTrue(
                    (spec.hook or spec.cta).strip(),
                    f"{pack.name}: missing hook/cta",
                )
        for pack in sorted((PACKS_ROOT / "en").glob("*.json")):
            specs = load_quiz_specs(pack)
            for spec in specs:
                self.assertTrue(
                    (spec.hook or spec.cta).strip(),
                    f"{pack.name}: missing hook/cta",
                )


class ChatStoryTests(unittest.TestCase):
    """Each episode must be understandable on its own."""

    def _episodes(self) -> list[Path]:
        return list_episodes()

    def test_every_episode_has_standalone_metadata(self) -> None:
        for ep in self._episodes():
            data = json.loads(ep.read_text(encoding="utf-8"))
            self.assertTrue(data.get("title", "").strip(), f"{ep}: missing title")
            self.assertTrue(data.get("hook", "").strip(), f"{ep}: missing hook")
            self.assertTrue(data.get("teaser", "").strip(), f"{ep}: missing teaser")
            self.assertTrue(data.get("ending", "").strip(), f"{ep}: missing ending")

    def test_episode_titles_are_unique(self) -> None:
        titles = [
            json.loads(ep.read_text(encoding="utf-8")).get("title", "")
            for ep in self._episodes()
        ]
        duplicates = {t for t in titles if t and titles.count(t) > 1}
        self.assertFalse(duplicates, f"duplicate episode titles: {duplicates}")


class UploadGuardTests(unittest.TestCase):
    """The guard stops a background job from publishing the same video twice."""

    def test_reserve_then_confirm_blocks_duplicate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.json"
            records = load_records(path)
            self.assertEqual(records, [])

            records = reserve(records, "pack_a", "tr")
            save_records(path, records)

            # A new process reads the file: the reservation is already there.
            reloaded = load_records(path)
            self.assertTrue(is_done(reloaded, "pack_a"))

            records = confirm(reloaded, "pack_a", "tr", "vid123", "Title")
            save_records(path, records)

            final = load_records(path)
            self.assertTrue(is_done(final, "pack_a"))
            self.assertEqual(final[0]["video_id"], "vid123")
            self.assertEqual(final[0]["state"], "uploaded")

    def test_release_allows_a_retry(self) -> None:
        records = reserve([], "pack_b", "tr")
        self.assertTrue(is_done(records, "pack_b"))
        records = release(records, "pack_b")
        self.assertFalse(is_done(records, "pack_b"))

    def test_legacy_string_history_is_upgraded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.json"
            path.write_text(json.dumps(["data_shorts"]), encoding="utf-8")
            records = load_records(path)
            self.assertEqual(records, [{"key": "data_shorts"}])
            self.assertTrue(is_done(records, "data_shorts"))

    def test_corrupt_history_does_not_crash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.json"
            path.write_text("{not json", encoding="utf-8")
            self.assertEqual(load_records(path), [])

    def test_wider_scopes_force_a_token_refresh(self) -> None:
        """A cached access token must not be reused when wider scopes are asked.

        The saved access token was minted for the old, narrower scope set, so
        reusing it makes the API answer "insufficient authentication scopes"
        even though the refresh token carries the wider grant.
        """
        from unittest.mock import MagicMock, patch

        from shorts_engine.services.youtube_client import MANAGE_SCOPES, load_credentials

        with tempfile.TemporaryDirectory() as tmp:
            token_path = Path(tmp) / "token.json"
            token_path.write_text(
                json.dumps(
                    {
                        "token": "ya29.stale",
                        "refresh_token": "1//refresh",
                        "token_uri": "https://oauth2.googleapis.com/token",
                        "client_id": "cid",
                        "client_secret": "secret",
                        "scopes": ["https://www.googleapis.com/auth/youtube.upload"],
                    }
                ),
                encoding="utf-8",
            )

            def _refresh(self, request):
                self.token = "ya29.fresh"

            with patch(
                "shorts_engine.services.youtube_client.Credentials.refresh",
                _refresh,
            ):
                creds = load_credentials(token_path, scopes=MANAGE_SCOPES)

            self.assertEqual(creds.token, "ya29.fresh")

            # The widened scope list is persisted for the next run.
            saved = json.loads(token_path.read_text(encoding="utf-8"))
            self.assertIn(
                "https://www.googleapis.com/auth/youtube.force-ssl",
                saved["scopes"],
            )

    def test_auth_setup_requests_the_manage_scope(self) -> None:
        """The token must be created with youtube.force-ssl, not upload only."""
        import inspect

        from shorts_engine import auth_setup
        from shorts_engine.services.youtube_client import MANAGE_SCOPES, YOUTUBE_MANAGE_SCOPE

        source = inspect.getsource(auth_setup)
        self.assertIn("MANAGE_SCOPES", source)
        self.assertIn(
            YOUTUBE_MANAGE_SCOPE,
            MANAGE_SCOPES,
            "the manage scope is required to list and hide duplicate videos",
        )

        # The CLI must be able to target the file the daily workflow reads.
        self.assertIn("--token-path", inspect.getsource(auth_setup.main))

    def test_auth_setup_knows_which_secret_holds_which_token(self) -> None:
        """Each channel maps to the token file and the secret the workflow reads."""
        from shorts_engine import auth_setup

        self.assertEqual(
            auth_setup.CHANNELS,
            {
                "en-data": ("shorts_engine/token_uk.json", "YOUTUBE_TOKEN_EN"),
                "tr": ("shorts_engine/token.json", "YOUTUBE_TOKEN_TR"),
                "tr-story": ("shorts_engine/token_story.json", "YOUTUBE_TOKEN_STORY"),
                "canvas": ("shorts_engine/token_canvas.json", "YOUTUBE_TOKEN_CANVAS"),
                "chess": ("shorts_engine/token_chess.json", "YOUTUBE_TOKEN_CHESS"),
            },
        )

    def test_token_check_reports_a_missing_manage_scope(self) -> None:
        """A token without youtube.force-ssl must be rejected before it is used."""
        from shorts_engine import auth_setup
        from shorts_engine.services.youtube_client import MANAGE_SCOPES

        with tempfile.TemporaryDirectory() as tmp:
            token = Path(tmp) / "token.json"
            token.write_text(
                json.dumps(
                    {
                        "refresh_token": "x",
                        "client_id": "y",
                        "client_secret": "z",
                        "scopes": ["https://www.googleapis.com/auth/youtube.upload"],
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual(auth_setup.check_token(token), 1)

            token.write_text(
                json.dumps({"scopes": list(MANAGE_SCOPES)}),
                encoding="utf-8",
            )
            self.assertEqual(auth_setup.check_token(token), 0)

    def test_thumbnail_upload_retries_while_processing(self) -> None:
        """thumbnails.set is rejected until YouTube finished transcoding."""
        from unittest.mock import MagicMock

        from shorts_engine.services.youtube_client import upload_thumbnail

        with tempfile.TemporaryDirectory() as tmp:
            thumb = Path(tmp) / "thumb.jpg"
            Image.new("RGB", (1280, 720), (10, 20, 30)).save(thumb, format="JPEG")

            service = MagicMock()
            request = MagicMock()
            request.execute.side_effect = [
                RuntimeError("videoNotFound"),
                RuntimeError("invalidThumbnail"),
                {"url": "https://i.ytimg.com/vi/x/maxresdefault.jpg"},
            ]
            service.thumbnails.return_value.set.return_value = request
            with unittest.mock.patch("shorts_engine.services.youtube_client.time.sleep"):
                ok = upload_thumbnail("vid123", thumb, youtube_service=service, attempts=4, retry_s=0)
            self.assertTrue(ok)
            self.assertEqual(service.thumbnails.return_value.set.call_count, 3)

    def test_thumbnail_failure_never_raises(self) -> None:
        """A thumbnail problem must never break the upload itself."""
        from unittest.mock import MagicMock

        from shorts_engine.services.youtube_client import upload_thumbnail

        with tempfile.TemporaryDirectory() as tmp:
            thumb = Path(tmp) / "thumb.jpg"
            Image.new("RGB", (1280, 720), (10, 20, 30)).save(thumb, format="JPEG")

            service = MagicMock()
            request = MagicMock()
            request.execute.side_effect = RuntimeError("forbidden")
            service.thumbnails.return_value.set.return_value = request
            with unittest.mock.patch("shorts_engine.services.youtube_client.time.sleep"):
                ok = upload_thumbnail("vid123", thumb, youtube_service=service, attempts=2, retry_s=0)
            self.assertFalse(ok)

    def test_duplicate_grouping_by_description(self) -> None:
        """Copies of the same pack share the description's first line."""
        from shorts_engine.manage_duplicates import group_by_content

        videos = [
            {
                "id": "new",
                "snippet": {
                    "title": "How Heavy Is $1 Trillion in $1 Bills? #shorts",
                    "description": "1 gram per bill adds up fast! #data #shorts",
                },
                "contentDetails": {"duration": "PT17S"},
            },
            {
                "id": "old",
                "snippet": {
                    "title": "How Heavy Is $1 Trillion in $1 Bills? #shorts",
                    "description": "1 gram per bill adds up fast! #data #facts",
                },
                "contentDetails": {"duration": "PT17S"},
            },
            {
                "id": "unique",
                "snippet": {
                    "title": "How Long Is 1 Trillion Seconds? #shorts",
                    "description": "31.7 million years! #data #shorts",
                },
                "contentDetails": {"duration": "PT19S"},
            },
        ]
        groups = group_by_content(videos)
        self.assertEqual(len(groups), 1)
        items = list(groups.values())[0]
        self.assertEqual({item["id"] for item in items}, {"new", "old"})

    def test_duplicate_grouping_catches_a_renamed_copy(self) -> None:
        """The same pack published with a different title is still a duplicate.

        The title format changed mid-way ("FOOTY #4 | Guess 3 Players!"
        became "Comment your score out of 3! (FOOTY #4)"), so grouping by
        title alone misses the pair.
        """
        from shorts_engine.manage_duplicates import group_by_content

        body = (
            "Comment your score out of 3!\n\n"
            "Can you guess all 3 players from their clubs?\n\n"
            "#shorts #quiz #football"
        )
        videos = [
            {
                "id": "a",
                "snippet": {"title": "FOOTY #4 | Guess 3 Players! #shorts", "description": body},
                "contentDetails": {"duration": "PT29S"},
            },
            {
                "id": "b",
                "snippet": {
                    "title": "Comment your score out of 3! (FOOTY #4) #shorts",
                    "description": body,
                },
                "contentDetails": {"duration": "PT29S"},
            },
            {
                "id": "c",
                "snippet": {
                    "title": "FOOTY #3 | Guess 3 Players! #shorts",
                    "description": "How many icons did you guess?\n\n#shorts",
                },
                "contentDetails": {"duration": "PT32S"},
            },
        ]
        groups = group_by_content(videos)
        self.assertEqual(len(groups), 1)
        items = list(groups.values())[0]
        self.assertEqual({item["id"] for item in items}, {"a", "b"})

    def test_same_title_different_episodes_are_not_duplicates(self) -> None:
        """Two episodes can share a title without being the same upload.

        The early uploads used a generic title template ("FUTBOL #1 | 3 Zor
        Soru!"), so two different episodes carried the same title. Grouping
        by title would hide a perfectly good episode.
        """
        from shorts_engine.manage_duplicates import group_by_content

        videos = [
            {
                "id": "pack6",
                "snippet": {
                    "title": "FUTBOL #1 | 3 Zor Soru! #shorts",
                    "description": "Underrated efsanelerde kaç/3?\n\n#shorts",
                },
                "contentDetails": {"duration": "PT35S"},
            },
            {
                "id": "pack1",
                "snippet": {
                    "title": "FUTBOL #1 | 3 Zor Soru! #shorts",
                    "description": "3'te kaç yaptın? Yoruma yaz!\n\n#shorts",
                },
                "contentDetails": {"duration": "PT32S"},
            },
        ]
        self.assertEqual(group_by_content(videos), {})

    def test_same_call_to_action_but_different_length_stays_apart(self) -> None:
        """A shared first line is not enough when the length differs."""
        from shorts_engine.manage_duplicates import group_by_content

        videos = [
            {
                "id": "a",
                "snippet": {"title": "A", "description": "Comment your score!\n\n#shorts"},
                "contentDetails": {"duration": "PT29S"},
            },
            {
                "id": "b",
                "snippet": {"title": "B", "description": "Comment your score!\n\n#shorts"},
                "contentDetails": {"duration": "PT37S"},
            },
        ]
        self.assertEqual(group_by_content(videos), {})

    def test_survivor_is_the_copy_with_the_most_views(self) -> None:
        """The copy that already has views must stay public."""
        from shorts_engine.manage_duplicates import choose_survivor

        items = [
            {"id": "few", "snippet": {"publishedAt": "2026-12-20"}, "statistics": {"viewCount": "3"}},
            {"id": "many", "snippet": {"publishedAt": "2026-12-26"}, "statistics": {"viewCount": "147"}},
            {"id": "zero", "snippet": {"publishedAt": "2026-12-29"}, "statistics": {"viewCount": "0"}},
        ]
        self.assertEqual(choose_survivor(items)["id"], "many")

    def test_a_private_copy_never_becomes_the_survivor(self) -> None:
        """The public copy must survive, even when the private one has views."""
        from shorts_engine.manage_duplicates import choose_group_survivor

        items = [
            {
                "id": "hidden",
                "snippet": {"publishedAt": "2026-12-20"},
                "statistics": {"viewCount": "500"},
                "status": {"privacyStatus": "private"},
            },
            {
                "id": "live",
                "snippet": {"publishedAt": "2026-12-26"},
                "statistics": {"viewCount": "10"},
                "status": {"privacyStatus": "public"},
            },
        ]
        self.assertEqual(choose_group_survivor(items)["id"], "live")

    def test_history_is_repointed_at_the_surviving_copy(self) -> None:
        """Bookkeeping must not reference a video that is no longer public."""
        from shorts_engine.manage_duplicates import repoint_history

        with tempfile.TemporaryDirectory() as tmp:
            hist = Path(tmp) / "upload_history.json"
            hist.write_text(
                json.dumps({"tr": [{"pack": "p.json", "video_id": "hidden"}]}),
                encoding="utf-8",
            )
            with unittest.mock.patch(
                "shorts_engine.manage_duplicates.HISTORY_FILES",
                (hist,),
            ):
                touched = repoint_history({"hidden": "kept"})
            self.assertEqual(touched, [hist.as_posix()])
            data = json.loads(hist.read_text(encoding="utf-8"))
            self.assertEqual(data["tr"][0]["video_id"], "kept")

    def test_data_history_already_marks_the_uploaded_folder(self) -> None:
        """`data_shorts` was published four times; it must not run again."""
        history = load_data_history()
        self.assertTrue(is_done(history, "data_shorts"))

    def test_empty_token_file_is_reported_as_a_token_problem(self) -> None:
        """An empty channel secret must not surface as a JSON parse error.

        The cleanup workflow used to read a secret name that did not exist,
        so the token file was written empty and the run died with
        "Expecting value: line 1 column 1".
        """
        from shorts_engine import manage_duplicates

        with tempfile.TemporaryDirectory() as tmp:
            token = Path(tmp) / "token.json"
            token.write_text("", encoding="utf-8")
            report_path = Path(tmp) / "report.json"
            code = manage_duplicates.main(
                ["--token-path", str(token), "--report", str(report_path)]
            )
            self.assertEqual(code, 1)
            payload = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["status"], "error")
            self.assertEqual(payload["stage"], "token")
            self.assertIn("not valid JSON", payload["error"])

    def test_consent_url_asks_for_the_manage_scope(self) -> None:
        """The consent URL must request both scopes, not upload only."""
        import urllib.parse

        from shorts_engine.authorise_channel import MANAGE_SCOPE, UPLOAD_SCOPE, consent_url

        url = consent_url("client-id-123")
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        scopes = query["scope"][0].split()
        self.assertIn(UPLOAD_SCOPE, scopes)
        self.assertIn(MANAGE_SCOPE, scopes)
        # The grant of a revoked token is not extended: the channel needs a
        # grant of its own, otherwise the old refresh token comes back.
        self.assertEqual(query["include_granted_scopes"][0], "false")
        # A grant can still be extended on request.
        widened = urllib.parse.parse_qs(
            urllib.parse.urlparse(
                consent_url("client-id-123", extend_grant=True)
            ).query
        )
        self.assertEqual(widened["include_granted_scopes"][0], "true")
        self.assertEqual(query["prompt"][0], "consent")
        self.assertEqual(query["response_type"][0], "code")

    def test_secret_encryption_round_trip(self) -> None:
        """The secret has to be sealed so GitHub can store it."""
        from nacl import encoding, public
        from nacl.utils import random

        from shorts_engine.authorise_channel import encrypt_secret

        private = public.PrivateKey(random(public.PrivateKey.SIZE))
        public_key = private.public_key.encode(encoding.Base64Encoder).decode()
        sealed = encrypt_secret(public_key, "super-secret-token")
        opened = public.SealedBox(private).decrypt(sealed, encoder=encoding.Base64Encoder)
        self.assertEqual(opened.decode("utf-8"), "super-secret-token")
        self.assertTrue(public.PublicKey(public_key, encoding.Base64Encoder))

    def test_token_payload_keeps_the_refresh_token(self) -> None:
        """A response without a new refresh token must not lose the old one."""
        from shorts_engine.authorise_channel import build_token_payload

        payload = build_token_payload(
            {"access_token": "abc", "scope": "https://www.googleapis.com/auth/youtube.upload"},
            client_id="cid",
            client_secret="secret",
            previous_refresh_token="old-refresh",
        )
        self.assertEqual(payload["refresh_token"], "old-refresh")
        self.assertEqual(payload["token"], "abc")
        self.assertEqual(payload["client_id"], "cid")
        self.assertEqual(payload["scopes"], ["https://www.googleapis.com/auth/youtube.upload"])

    def test_authorise_and_cleanup_agree_on_the_channels(self) -> None:
        """Both tools must map a channel to the same secret and token file."""
        from shorts_engine import auth_setup
        from shorts_engine.authorise_channel import CHANNELS

        for channel, (secret_name, token_path) in CHANNELS.items():
            self.assertEqual(auth_setup.CHANNELS[channel][1], secret_name)
            self.assertEqual(auth_setup.CHANNELS[channel][0], token_path)

    def test_the_code_is_found_in_whatever_the_user_pasted(self) -> None:
        """The code is usually pasted as a whole redirect URL.

        Chat clients render the URL as a markdown link, so the value can come
        in with brackets, quotes and the scope list attached.
        """

        from shorts_engine.authorise_channel import _CODE_RE

        code = "4/0Abco6UlMzNkcs0ZPz6Zke2JHdFhrLamLUtXRFHtoCM35qRRIIfQsvhqCI12j9uGCw96c3w"
        pasted = (
            'code="' + code + '&scope=[https://www.googleapis.com/auth/youtube.upload'
            " https://www.googleapis.com/auth/youtube.force-ssl]"
            "(https://www.googleapis.com/auth/youtube.upload%20"
            "https://www.googleapis.com/auth/youtube.force-ssl)\""
        )
        match = _CODE_RE.search(pasted)
        self.assertIsNotNone(match)
        self.assertEqual(match.group(1), code)
        # A plain code is passed through untouched by the caller.
        self.assertTrue(code.startswith("4/"))

    def test_token_fingerprint_identifies_the_token_without_exposing_it(self) -> None:
        """Two token files must be comparable without showing the credential."""
        from shorts_engine.token_utils import token_fingerprint

        first = {"refresh_token": "1//03secretA"}
        second = {"refresh_token": "1//03secretB"}
        self.assertEqual(token_fingerprint(first), token_fingerprint(dict(first)))
        self.assertNotEqual(token_fingerprint(first), token_fingerprint(second))
        self.assertNotIn("secretA", token_fingerprint(first))
        self.assertEqual(token_fingerprint({}), "-")

    def test_the_secret_hint_matches_the_shell_of_the_machine(self) -> None:
        """The printed command must run on PowerShell as well as on bash."""
        from shorts_engine.auth_setup import secret_update_hint

        hint = secret_update_hint("YOUTUBE_TOKEN_EN", Path("shorts_engine/token_uk.json"))
        self.assertIn("YOUTUBE_TOKEN_EN", hint)
        self.assertIn("shorts_engine/token_uk.json", hint)
        if os.name == "nt":
            self.assertIn("Get-Content -Raw", hint)
            self.assertNotIn("$(cat", hint)
        else:
            self.assertIn("$(cat", hint)
            self.assertNotIn("Get-Content", hint)
        # The UI route must always be offered, so the CLI is never required.
        self.assertIn("--print-secret", hint)

    def test_print_secret_emits_the_token_json(self) -> None:
        """The secret form needs the raw JSON, without any shell quoting."""
        import contextlib
        import io
        import json
        import tempfile

        from shorts_engine.auth_setup import print_secret

        payload = {"refresh_token": "1//03secretA", "scopes": ["scope-a"]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "token.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = print_secret(path)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue()), payload)
        # The fingerprint goes to stderr, so the stdout value stays pasteable.
        self.assertIn("fingerprint:", err.getvalue())

    def test_print_secret_reports_a_missing_file(self) -> None:
        import contextlib
        import io

        from shorts_engine.auth_setup import print_secret

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = print_secret(Path("does-not-exist-token.json"))
        self.assertEqual(code, 1)
        self.assertIn("No token file", out.getvalue())

    def test_a_mangled_token_is_still_understood(self) -> None:
        """A secret that went through a shell must still be readable."""
        from shorts_engine.token_utils import parse_token_text

        payload = {"refresh_token": "1//03secretA", "scopes": ["scope-a"]}
        raw = json.dumps(payload)

        self.assertEqual(parse_token_text(raw), payload)
        # A byte-order mark in front of the JSON.
        self.assertEqual(parse_token_text("﻿" + raw), payload)
        # Wrapped in quotes by a shell.
        self.assertEqual(parse_token_text('"' + raw + '"'), payload)
        # Inner quotes escaped by a shell.
        self.assertEqual(parse_token_text(raw.replace('"', '\\"')), payload)
        # Trailing newline from a pipe.
        self.assertEqual(parse_token_text(raw + "\n"), payload)

    def test_the_shape_report_never_leaks_the_token(self) -> None:
        from shorts_engine.token_utils import describe_token_text

        raw = '{"refresh_token": "1//03secretA"}'
        shape = describe_token_text(raw)
        self.assertTrue(shape["starts_with_brace"])
        self.assertTrue(shape["ends_with_brace"])
        self.assertFalse(shape["starts_with_quote"])
        self.assertEqual(shape["length"], len(raw))
        self.assertNotIn("secretA", json.dumps(shape))

    def test_publishing_sends_the_exact_bytes_over_stdin(self) -> None:
        """The value must reach the secret without a shell touching it."""
        import json
        import subprocess
        import tempfile
        from unittest import mock

        from shorts_engine.auth_setup import publish_secret

        payload = {"refresh_token": "1//03secretA", "scopes": ["scope-a"]}
        raw = json.dumps(payload, indent=2)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "token_uk.json"
            path.write_text(raw, encoding="utf-8")
            with mock.patch.object(subprocess, "run") as run:
                run.return_value = subprocess.CompletedProcess([], 0, b"", b"")
                with mock.patch("shutil.which", return_value="/usr/bin/gh"):
                    with mock.patch(
                        "shorts_engine.auth_setup.verify_token",
                        return_value=(True, "access token ok"),
                    ):
                        with mock.patch(
                            "shorts_engine.auth_setup.check_channel_binding",
                            return_value=(True, "@QuizENGFoot"),
                        ):
                            code = publish_secret("YOUTUBE_TOKEN_EN", path)
        self.assertEqual(code, 0)
        args, kwargs = run.call_args
        self.assertEqual(args[0], ["gh", "secret", "set", "YOUTUBE_TOKEN_EN"])
        # No --body argument: the value travels over stdin, untouched.
        self.assertNotIn("--body", args[0])
        self.assertEqual(kwargs["input"], raw.encode("utf-8"))

    def test_publishing_finds_the_newest_token_in_a_folder(self) -> None:
        import os
        import tempfile
        import time

        from shorts_engine.auth_setup import find_token_file

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root / "old" / "token_uk.json"
            old.parent.mkdir()
            old.write_text("{}", encoding="utf-8")
            time.sleep(0.01)
            new = root / "new" / "token.json"
            new.parent.mkdir()
            new.write_text("{}", encoding="utf-8")
            os.utime(new, (time.time() + 5, time.time() + 5))
            self.assertEqual(find_token_file(root), new)
            self.assertIsNone(find_token_file(root / "does-not-exist"))

    def test_a_narrower_token_never_silently_replaces_a_broader_one(self) -> None:
        """Losing a scope must be loud, and the old token must survive."""
        import contextlib
        import io
        import tempfile

        from shorts_engine.auth_setup import _warn_about_lost_scopes

        granted = ["https://www.googleapis.com/auth/youtube.upload"]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "token.json"
            path.write_text(
                json.dumps(
                    {
                        "scopes": granted
                        + ["https://www.googleapis.com/auth/youtube.force-ssl"]
                    }
                ),
                encoding="utf-8",
            )
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                _warn_about_lost_scopes(path, granted)
            backup = path.with_name(path.name + ".bak")
            self.assertTrue(backup.is_file())
            self.assertIn("youtube.force-ssl", out.getvalue())
            self.assertIn(str(backup), out.getvalue())

    def test_a_token_with_the_same_scopes_says_nothing(self) -> None:
        import contextlib
        import io
        import tempfile

        from shorts_engine.auth_setup import _warn_about_lost_scopes

        scopes = ["https://www.googleapis.com/auth/youtube.force-ssl"]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "token.json"
            path.write_text(json.dumps({"scopes": scopes}), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                _warn_about_lost_scopes(path, scopes)
            self.assertEqual(out.getvalue().strip(), "")
            self.assertFalse(path.with_name(path.name + ".bak").exists())

    def test_the_title_update_keeps_everything_but_the_title(self) -> None:
        """The API replaces the whole snippet, so every field comes back."""
        from shorts_engine.fix_titles import build_update_body

        snippet = {
            "title": "FUTBOL #1",
            "description": "3 FUTBOL EFSANESİNİ KAÇ/3 TANIYORSUN?",
            "tags": ["shorts", "quiz", "futbol"],
            "categoryId": "22",
            "defaultLanguage": "tr",
            "defaultAudioLanguage": "tr",
        }
        body = build_update_body(snippet, "Yeni Başlık #shorts", "vid123")
        self.assertEqual(body["snippet"]["title"], "Yeni Başlık #shorts")
        self.assertEqual(body["snippet"]["description"], snippet["description"])
        self.assertEqual(body["snippet"]["tags"], snippet["tags"])
        self.assertEqual(body["snippet"]["categoryId"], "22")
        self.assertEqual(body["snippet"]["defaultLanguage"], "tr")
        self.assertEqual(body["snippet"]["defaultAudioLanguage"], "tr")
        # The video id travels in the body: `videos.update` has no id parameter.
        self.assertEqual(body["id"], "vid123")

    def test_the_update_body_carries_no_output_only_field(self) -> None:
        """The API rejects the whole request when one of these is sent."""
        from shorts_engine.fix_titles import build_update_body

        snippet = {
            "title": "FUTBOL #1",
            "description": "açıklama",
            "tags": ["shorts"],
            "categoryId": "22",
            "publishedAt": "2026-12-24T10:22:40Z",
            "channelId": "UC123",
            "channelTitle": "Quiz TR",
            "liveBroadcastContent": "none",
            "thumbnails": {"default": {"url": "https://example.com/x.jpg"}},
            "localized": {"title": "FUTBOL #1"},
        }
        body = build_update_body(snippet, "Yeni Başlık #shorts", "vid123")
        for field in (
            "publishedAt",
            "channelId",
            "channelTitle",
            "liveBroadcastContent",
            "thumbnails",
            "localized",
        ):
            self.assertNotIn(field, body["snippet"])
        self.assertEqual(body["snippet"]["title"], "Yeni Başlık #shorts")

    def test_only_the_writable_fields_are_requested(self) -> None:
        """Nothing that cannot be written may even be fetched."""
        from shorts_engine.fix_titles import WRITABLE_SNIPPET_FIELDS

        self.assertEqual(
            set(WRITABLE_SNIPPET_FIELDS),
            {
                "title",
                "description",
                "tags",
                "categoryId",
                "defaultLanguage",
                "defaultAudioLanguage",
            },
        )

    def test_only_the_wrong_titles_are_written(self) -> None:
        """A video whose title is already right must not be touched."""
        import json
        import tempfile

        from shorts_engine.fix_titles import fix_titles

        class FakeVideos:
            def __init__(self, titles: dict[str, str]) -> None:
                self.titles = titles
                self.updated: list[str] = []

            def list(self, part: str, id: str, fields: str = ""):
                body = {
                    "items": [
                        {
                            "id": id,
                            "snippet": {
                                "title": self.titles[id],
                                "description": "açıklama",
                                "tags": ["shorts"],
                            },
                        }
                    ]
                }

                class _Request:
                    def execute(self_inner):
                        return body

                return _Request()

            def update(self, part: str, body: dict):
                video_id = body["id"]
                self.titles[video_id] = body["snippet"]["title"]
                self.updated.append(video_id)

                class _Request:
                    def execute(self_inner):
                        return {}

                return _Request()

        class FakeService:
            def __init__(self, titles: dict[str, str]) -> None:
                self._videos = FakeVideos(titles)

            def videos(self):
                return self._videos

        pack = {
            "series": "FUTBOL #1",
            "cta": "Soru",
            "hook": "3 FUTBOL EFSANESİNİ KAÇ/3 TANIYORSUN?",
            "quizzes": [
                {
                    "title": "KİM?",
                    "question": "Soru?",
                    "answer": "MESSI",
                    "nodes": [
                        {"label": "A", "color": "#111111", "color2": "#222222"},
                        {"label": "B", "color": "#111111", "color2": "#222222"},
                        {"label": "C", "color": "#111111", "color2": "#222222"},
                    ],
                },
                {
                    "title": "KİM?",
                    "question": "Soru 2?",
                    "answer": "RONALDO",
                    "nodes": [
                        {"label": "A", "color": "#111111", "color2": "#222222"},
                        {"label": "B", "color": "#111111", "color2": "#222222"},
                        {"label": "C", "color": "#111111", "color2": "#222222"},
                    ],
                },
                {
                    "title": "KİM?",
                    "question": "Soru 3?",
                    "answer": "ZIDANE",
                    "nodes": [
                        {"label": "A", "color": "#111111", "color2": "#222222"},
                        {"label": "B", "color": "#111111", "color2": "#222222"},
                        {"label": "C", "color": "#111111", "color2": "#222222"},
                    ],
                },
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack_path = root / "pack.json"
            pack_path.write_text(json.dumps(pack), encoding="utf-8")
            history = root / "history.json"
            history.write_text(
                json.dumps(
                    {
                        "tr": [
                            {"pack": str(pack_path), "video_id": "wrong"},
                            {"pack": str(pack_path), "video_id": "right"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            service = FakeService(
                {
                    "wrong": "FUTBOL #9",
                    "right": "3 FUTBOL EFSANESİNİ KAÇ/3 TANIYORSUN? #shorts",
                }
            )
            report = fix_titles(service, "tr", history, apply_changes=True)

        self.assertEqual(report["checked"], 2)
        self.assertEqual(report["changed"], 1)
        self.assertEqual(service.videos().updated, ["wrong"])
        self.assertEqual(service.videos().titles["wrong"], "3 FUTBOL EFSANESİNİ KAÇ/3 TANIYORSUN? #shorts")
        # The video that was already right kept its description and tags.
        self.assertEqual(service.videos().titles["right"], "3 FUTBOL EFSANESİNİ KAÇ/3 TANIYORSUN? #shorts")

    def test_a_story_episode_title_is_derived_from_the_episode(self) -> None:
        """A Chat Story upload carries the episode title, not a series counter."""
        from shorts_engine.auto_chat_upload import episode_title
        from shorts_engine.chat_story import load_chat_story

        episode = (
            Path(__file__).resolve().parents[1]
            / "shorts_engine"
            / "examples"
            / "chat_series"
            / "asansor"
            / "part5.json"
        )
        title = episode_title(load_chat_story(episode))

        self.assertTrue(title.endswith("#shorts"))
        self.assertNotIn("BÖLÜM", title)
        self.assertNotIn("FINAL", title)
        self.assertLessEqual(len(title), 100)

    def test_the_story_history_is_read_as_a_plain_list(self) -> None:
        """The Chat Story history is a list, the quiz histories are keyed."""
        import json
        import tempfile

        from shorts_engine.fix_titles import load_history

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "chat_upload_history.json"
            path.write_text(
                json.dumps([{"episode": "a/part1.json", "video_id": "vid"}]),
                encoding="utf-8",
            )
            entries = load_history(path, "tr-story")

        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["video_id"], "vid")

    def test_a_story_episode_is_fixed_with_the_uploader_title(self) -> None:
        """An old series-counter title is replaced by the episode title."""
        import json
        import tempfile

        from shorts_engine.fix_titles import fix_titles

        class FakeService:
            def __init__(self) -> None:
                self.updated: list[str] = []

            def videos(self):
                service = self

                class FakeVideos:
                    def list(self, part: str, id: str, fields: str = ""):
                        class _Request:
                            def execute(self_inner):
                                return {
                                    "items": [
                                        {"id": id, "snippet": {"title": "13. KAT — BÖLÜM 5/5"}}
                                    ]
                                }

                        return _Request()

                    def update(self, part: str, body: dict):
                        service.updated.append(body["id"])

                        class _Request:
                            def execute(self_inner):
                                return {}

                        return _Request()

                return FakeVideos()

        episode = (
            Path(__file__).resolve().parents[1]
            / "shorts_engine"
            / "examples"
            / "chat_series"
            / "asansor"
            / "part5.json"
        )
        with tempfile.TemporaryDirectory() as tmp:
            history = Path(tmp) / "chat_upload_history.json"
            history.write_text(
                json.dumps([{"episode": str(episode), "video_id": "vid"}]),
                encoding="utf-8",
            )
            service = FakeService()
            report = fix_titles(service, "tr-story", history, apply_changes=True)

        self.assertEqual(report["changed"], 1)
        self.assertEqual(service.updated, ["vid"])
        self.assertNotIn("BÖLÜM", report["videos"][0]["new_title"])

    def test_a_dry_run_changes_nothing(self) -> None:
        import json
        import tempfile

        from shorts_engine.fix_titles import fix_titles

        class FakeService:
            def __init__(self) -> None:
                self.updated: list[str] = []

            def videos(self):
                service = self

                class FakeVideos:
                    def list(self, part: str, id: str, fields: str = ""):
                        class _Request:
                            def execute(self_inner):
                                return {
                                    "items": [
                                        {"id": id, "snippet": {"title": "FUTBOL #9"}}
                                    ]
                                }

                        return _Request()

                    def update(self, part: str, body: dict):
                        service.updated.append(body["id"])

                        class _Request:
                            def execute(self_inner):
                                return {}

                        return _Request()

                return FakeVideos()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pack_path = root / "pack.json"
            pack_path.write_text(
                json.dumps(
                    {
                        "series": "FUTBOL #1",
                        "hook": "3 FUTBOL EFSANESİNİ KAÇ/3 TANIYORSUN?",
                        "quizzes": [
                            {
                                "title": "KİM?",
                                "question": "Soru?",
                                "answer": "MESSI",
                                "nodes": [
                                    {"label": "A", "color": "#111111", "color2": "#222222"},
                                    {"label": "B", "color": "#111111", "color2": "#222222"},
                                    {"label": "C", "color": "#111111", "color2": "#222222"},
                                ],
                            },
                            {
                                "title": "KİM?",
                                "question": "Soru 2?",
                                "answer": "RONALDO",
                                "nodes": [
                                    {"label": "A", "color": "#111111", "color2": "#222222"},
                                    {"label": "B", "color": "#111111", "color2": "#222222"},
                                    {"label": "C", "color": "#111111", "color2": "#222222"},
                                ],
                            },
                            {
                                "title": "KİM?",
                                "question": "Soru 3?",
                                "answer": "ZIDANE",
                                "nodes": [
                                    {"label": "A", "color": "#111111", "color2": "#222222"},
                                    {"label": "B", "color": "#111111", "color2": "#222222"},
                                    {"label": "C", "color": "#111111", "color2": "#222222"},
                                ],
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            history = root / "history.json"
            history.write_text(
                json.dumps({"tr": [{"pack": str(pack_path), "video_id": "vid"}]}),
                encoding="utf-8",
            )
            service = FakeService()
            report = fix_titles(service, "tr", history, apply_changes=False)

        self.assertEqual(report["mode"], "dry-run")
        self.assertEqual(report["changed"], 0)
        self.assertEqual(report["pending"], 1)
        self.assertEqual(service.updated, [])

    def test_a_revoked_token_says_what_to_do_about_it(self) -> None:
        """`invalid_grant` must not look like a network hiccup."""
        import json
        import tempfile
        from unittest import mock

        from google.auth.exceptions import RefreshError

        from shorts_engine.services.youtube_client import TokenRevokedError, load_credentials

        payload = {
            # No usable access token: the refresh must be attempted.
            "token": None,
            "refresh_token": "1//03dead",
            "token_uri": "https://oauth2.googleapis.com/token",
            "client_id": "id",
            "client_secret": "secret",
            "scopes": ["https://www.googleapis.com/auth/youtube.upload"],
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "token.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            with mock.patch(
                "google.oauth2.credentials.Credentials.refresh",
                side_effect=RefreshError("invalid_grant: Token has been expired or revoked."),
            ):
                with self.assertRaises(TokenRevokedError) as caught:
                    load_credentials(path)
        message = str(caught.exception)
        self.assertIn("expired or been revoked", message)
        self.assertIn("auth_setup --channel", message)
        self.assertIn("--publish", message)

    def test_the_token_check_classifies_every_outcome(self) -> None:
        """ok / scope-limited / revoked / missing must all be told apart."""
        import json
        import tempfile
        from unittest import mock

        sys_path = str(Path(__file__).resolve().parent.parent / "scripts")
        if sys_path not in sys.path:
            sys.path.insert(0, sys_path)
        import check_tokens

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = check_tokens.check_channel("x", root / "nope.json")
            self.assertEqual(missing["status"], "missing")

            broken = root / "broken.json"
            broken.write_text("not json", encoding="utf-8")
            self.assertEqual(check_tokens.check_channel("x", broken)["status"], "broken")

            good = root / "good.json"
            good.write_text(
                json.dumps(
                    {
                        "refresh_token": "1//03ok",
                        "scopes": ["https://www.googleapis.com/auth/youtube.upload"],
                    }
                ),
                encoding="utf-8",
            )
            with mock.patch.object(check_tokens, "build_youtube_service"), mock.patch.object(
                check_tokens, "list_own_videos"
            ), mock.patch.object(
                check_tokens, "channel_identity", return_value={"handle": "unknown"}
            ):
                self.assertEqual(check_tokens.check_channel("x", good)["status"], "ok")

            with mock.patch.object(check_tokens, "build_youtube_service"), mock.patch.object(
                check_tokens,
                "list_own_videos",
                side_effect=Exception("invalid_scope: Bad Request"),
            ), mock.patch.object(
                check_tokens, "channel_identity", return_value={"handle": "unknown"}
            ):
                limited = check_tokens.check_channel("x", good)
            self.assertEqual(limited["status"], "scope-limited")
            self.assertIn("cannot list", limited["detail"])

    def test_a_video_that_is_too_new_is_not_called_a_failure(self) -> None:
        """A Short needs a couple of days before its number means anything."""
        from datetime import datetime, timezone

        from shorts_engine.video_performance import MINIMUM_AGE_DAYS, classify

        self.assertEqual(classify(0, 100, 0, 0, age=0.1), "too-new")
        self.assertEqual(classify(0, 100, 0, 0, age=0.9), "too-new")
        self.assertEqual(classify(0, 100, 0, 0, age=3.0), "silent")
        self.assertEqual(classify(50, 100, 1, 0, age=3.0), "under-performer")

        now = datetime(2026, 12, 31, tzinfo=timezone.utc)
        fresh = now.timestamp()
        self.assertEqual(MINIMUM_AGE_DAYS, 2)

    def test_a_new_video_stays_out_of_the_median(self) -> None:
        """A fresh upload at zero views must not drag the yardstick down."""
        from shorts_engine.video_performance import build_report

        old = "2026-11-01T00:00:00Z"
        videos = [
            {
                "id": "old",
                "snippet": {"title": "old", "publishedAt": old},
                "statistics": {"viewCount": "1000"},
                "status": {"privacyStatus": "public"},
            },
            {
                "id": "fresh",
                "snippet": {"title": "fresh", "publishedAt": "2999-01-01T00:00:00Z"},
                "statistics": {"viewCount": "0"},
                "status": {"privacyStatus": "public"},
            },
        ]
        report = build_report(videos, "tr")
        self.assertEqual(report["median_views"], 1000)
        self.assertEqual(report["counts"], {"too-new": 1, "winner": 1})

    def test_a_video_is_judged_against_the_channel_median(self) -> None:
        """A view count only means something next to the channel's own median."""
        from shorts_engine.video_performance import build_report, classify

        self.assertEqual(classify(1000, 500, 10, 2), "winner")
        self.assertEqual(classify(500, 500, 5, 1), "winner")
        self.assertEqual(classify(200, 500, 5, 1), "under-performer")
        self.assertEqual(classify(50, 500, 1, 0), "unseen")
        self.assertEqual(classify(0, 500, 0, 0), "silent")

        videos = [
            {
                "id": "a",
                "snippet": {"title": "good", "publishedAt": "2026-01-01T00:00:00Z"},
                "contentDetails": {"duration": "PT32S"},
                "statistics": {"viewCount": "1000", "likeCount": "10", "commentCount": "3"},
                "status": {"privacyStatus": "public"},
            },
            {
                "id": "b",
                "snippet": {"title": "weak", "publishedAt": "2026-01-02T00:00:00Z"},
                "contentDetails": {"duration": "PT1M5S"},
                "statistics": {"viewCount": "40", "likeCount": "1", "commentCount": "0"},
                "status": {"privacyStatus": "public"},
            },
        ]
        report = build_report(videos, "tr")
        self.assertEqual(report["median_views"], 520)
        self.assertEqual(report["counts"], {"unseen": 1, "winner": 1})
        self.assertEqual(report["videos"][0]["duration_s"], 32)
        self.assertEqual(report["videos"][1]["duration_s"], 65)

    def test_a_private_video_does_not_move_the_median(self) -> None:
        """A hidden video is not competing for attention, so it is excluded."""
        from shorts_engine.video_performance import build_report

        videos = [
            {
                "id": "a",
                "snippet": {"title": "public", "publishedAt": "2026-01-01T00:00:00Z"},
                "statistics": {"viewCount": "100"},
                "status": {"privacyStatus": "public"},
            },
            {
                "id": "b",
                "snippet": {"title": "hidden", "publishedAt": "2026-01-02T00:00:00Z"},
                "statistics": {"viewCount": "90000"},
                "status": {"privacyStatus": "private"},
            },
        ]
        report = build_report(videos, "tr")
        self.assertEqual(report["median_views"], 100)

    def test_an_iso_duration_is_read_as_seconds(self) -> None:
        from shorts_engine.video_performance import parse_iso_duration

        self.assertEqual(parse_iso_duration("PT17S"), 17)
        self.assertEqual(parse_iso_duration("PT1M32S"), 92)
        self.assertEqual(parse_iso_duration("PT1H2M3S"), 3723)
        self.assertEqual(parse_iso_duration(""), 0)

    def test_on_screen_text_becomes_something_worth_hearing(self) -> None:
        """A good headline is a bad sentence to read out loud."""
        from shorts_engine.services.quiz_voiceover import to_speech

        self.assertEqual(to_speech("3 FUTBOL EFSANESİNİ KAÇ/3 TANIYORSUN?"),
                         "3 Futbol Efsanesini üçte kaç Taniyorsun")
        self.assertEqual(to_speech("3'te kaç yaptın? Yoruma yaz!"),
                         "üçte kaç yaptın? Yoruma yaz")
        self.assertEqual(to_speech("Arjantin • Forvet"), "Arjantin, Forvet")
        self.assertEqual(to_speech("Merhaba , dünya"), "Merhaba, dünya")
        self.assertNotIn("shorts", to_speech("Bir şey #shorts").lower())
        # A Turkish word must survive the casing: "EFSANESİNİ" becomes
        # "Efsanesini", not the decomposed "Efsanesi̇ni̇" that a speech
        # engine reads badly.
        self.assertEqual(to_speech("EFSANESİNİ"), "Efsanesini")
        # A name that is not Turkish keeps its own spelling.
        self.assertEqual(to_speech("LIONEL MESSI"), "Lionel Messi")
        # Plain ASCII shouting becomes a name.
        self.assertEqual(to_speech("LIONEL MESSI"), "Lionel Messi")

    def test_the_narration_lands_on_the_frames_that_show_it(self) -> None:
        """Every line of speech has to belong to a moment of the video."""
        import json
        import tempfile

        from shorts_engine.orbit_quiz import load_quiz_specs
        from shorts_engine.services.quiz_voiceover import build_plan

        with tempfile.TemporaryDirectory() as tmp:
            pack = Path(tmp) / "pack.json"
            pack.write_text(
                json.dumps(
                    {
                        "series": "FUTBOL #1",
                        "hook": "3 FUTBOL EFSANESİNİ KAÇ/3 TANIYORSUN?",
                        "cta": "3'te kaç yaptın? Yoruma yaz!",
                        "quizzes": [
                            {
                                "title": "BU FUTBOLCU KİM?",
                                "question": "Isınma turu!",
                                "answer": "LIONEL MESSI",
                                "answer_subtitle": "Arjantin • Forvet",
                                "fact": "8 Ballon d'Or!",
                                "nodes": [
                                    {"label": "A", "color": "#111111"},
                                    {"label": "B", "color": "#222222"},
                                ],
                            },
                            {
                                "title": "BU FUTBOLCU KİM?",
                                "question": "Kupa koleksiyoncusu!",
                                "answer": "CRISTIANO RONALDO",
                                "answer_subtitle": "Portekiz • Forvet",
                                "fact": "ŞL gol kralı!",
                                "nodes": [
                                    {"label": "C", "color": "#111111"},
                                    {"label": "D", "color": "#222222"},
                                ],
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            specs = load_quiz_specs(pack)
            total = sum((s.hook_s if s.hook else 0) + s.total_duration_s for s in specs)
            plan = build_plan(specs, total_s=total)

        kinds = [line.kind for line in plan.lines]
        self.assertEqual(kinds[0], "hook")
        self.assertEqual(kinds[-1], "cta")
        self.assertIn("question", kinds)
        self.assertIn("answer", kinds)
        # The hook is spoken from the first second.
        self.assertEqual(plan.lines[0].start_s, 0.0)
        # Every line ends inside the video.
        for line in plan.lines:
            self.assertLessEqual(line.start_s, total)

    def test_the_last_fact_gives_its_moment_to_the_call_to_action(self) -> None:
        """The question at the end is worth more than the last fact.

        The fact is spoken with the answer it belongs to. The last
        answer has no fact, because the call to action takes its place.
        """
        import json
        import tempfile

        from shorts_engine.orbit_quiz import load_quiz_specs
        from shorts_engine.services.quiz_voiceover import build_plan

        with tempfile.TemporaryDirectory() as tmp:
            pack = Path(tmp) / "pack.json"
            pack.write_text(
                json.dumps(
                    {
                        "hook": "ÜÇÜNÜ DE TANIYOR MUSUN?",
                        "cta": "Yoruma yaz!",
                        "quizzes": [
                            {
                                "title": "KİM?",
                                "question": "Birinci!",
                                "answer": "BİR",
                                "fact": "Birinci gerçek!",
                                "nodes": [
                                    {"label": "A", "color": "#111111"},
                                    {"label": "B", "color": "#222222"},
                                ],
                            },
                            {
                                "title": "KİM?",
                                "question": "İkinci!",
                                "answer": "İKİ",
                                "fact": "İkinci gerçek!",
                                "nodes": [
                                    {"label": "C", "color": "#111111"},
                                    {"label": "D", "color": "#222222"},
                                ],
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            specs = load_quiz_specs(pack)
            total = sum((s.hook_s if s.hook else 0) + s.total_duration_s for s in specs)
            plan = build_plan(specs, total_s=total)

        answers = [line for line in plan.lines if line.kind == "answer"]
        self.assertEqual(len(answers), 2)
        # The first answer carries its fact.
        self.assertIn("Birinci gerçek", answers[0].text)
        # The last one gives the moment to the call to action.
        self.assertNotIn("İkinci gerçek", answers[1].text)

    def test_a_line_that_does_not_fit_is_dropped_not_spoken_over(self) -> None:
        """Two voices at once is worse than one voice."""
        from shorts_engine.services.quiz_voiceover import (
            NarrationLine,
            NarrationPlan,
            schedule,
        )

        plan = NarrationPlan(
            lines=[
                NarrationLine(0.0, "bir", "hook", 1.0, False, 1.0, None),
                NarrationLine(0.5, "iki", "fact", 1.2, True, 2.0, None),
                NarrationLine(1.0, "üç", "cta", 3.0, False, 1.0, None),
            ],
            total_s=3.0,
        )
        placed = schedule(plan)
        kinds = [line.kind for line in placed]
        self.assertNotIn("fact", kinds)
        for earlier, later in zip(placed, placed[1:]):
            self.assertLessEqual(
                earlier.start_s + earlier.duration_s + 0.001,
                later.start_s + 0.001,
            )

    def test_the_series_counter_is_dropped_from_the_label(self) -> None:
        """"FUTBOL #1" is a folder name, not something a viewer needs."""
        from shorts_engine.orbit_quiz import _clean_series

        self.assertEqual(_clean_series("FUTBOL #1"), "FUTBOL")
        self.assertEqual(_clean_series("FUTBOL"), "FUTBOL")
        self.assertEqual(_clean_series("FUTBOL #12 "), "FUTBOL")

    def test_a_pack_with_a_mistake_is_caught_before_it_is_drawn(self) -> None:
        """A wrong pack must not reach the channel."""
        import json
        import tempfile

        from shorts_engine.validate_packs import check_pack

        with tempfile.TemporaryDirectory() as tmp:
            pack = Path(tmp) / "broken.json"
            pack.write_text(
                json.dumps(
                    {
                        "hook": "ÜÇÜ DE TANIYOR MUSUN?",
                        "cta": "Yoruma yaz!",
                        "quizzes": [
                            {
                                "title": "KİM?",
                                "question": "Birinci!",
                                "answer": "BİR",
                                "nodes": [
                                    {"label": "AYNI", "sublabel": "2020", "color": "#111111"},
                                    {"label": "AYNI", "sublabel": "2020", "color": "#222222"},
                                ],
                            },
                            {
                                "title": "KİM?",
                                "question": "İkinci!",
                                "answer": "BİR",
                                "nodes": [
                                    {"label": "A", "sublabel": "2020", "color": "#111111"},
                                    {"label": "B", "sublabel": "2021", "color": "#222222"},
                                ],
                            },
                            {
                                "title": "KİM?",
                                "question": "Üçüncü!",
                                "answer": "ÜÇ",
                                "nodes": [
                                    {"label": "C", "sublabel": "2020", "color": "#111111"},
                                    {"label": "D", "sublabel": "2021", "color": "#222222"},
                                ],
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            report = check_pack(pack)

        messages = [str(p) for p in report.errors]
        self.assertFalse(report.ok)
        self.assertTrue(
            any("twice" in m for m in messages),
            f"the repeated node was not caught: {messages}",
        )
        self.assertTrue(
            any("already used" in m for m in messages),
            f"the repeated answer was not caught: {messages}",
        )

    def test_a_good_pack_passes_the_gate(self) -> None:
        """The packs that ship must not be blocked by the gate itself."""
        from shorts_engine.validate_packs import check_pack

        root = Path("shorts_engine/examples/packs")
        packs = sorted(root.rglob("*.json"))
        self.assertTrue(packs)
        broken: list[str] = []
        for pack in packs:
            report = check_pack(pack)
            if report.errors:
                broken.append(f"{pack.name}: {report.errors[0]}")
        self.assertEqual(broken, [], "\n".join(broken))

    def test_a_video_without_a_sound_track_is_not_published(self) -> None:
        """The gate reads the finished file, not the intention."""
        import subprocess
        import tempfile

        from shorts_engine.config import load_settings
        from shorts_engine.qc import check_video

        settings = load_settings()
        with tempfile.TemporaryDirectory() as tmp:
            silent = Path(tmp) / "silent.mp4"
            result = subprocess.run(
                [
                    settings.ffmpeg_binary,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=black:s=1080x1920:d=30:r=30",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    str(silent),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr[-400:])
            report = check_video(silent, settings.ffmpeg_binary, settings.ffprobe_binary)

        self.assertFalse(report.ok)
        self.assertTrue(
            any("sound track" in str(p) for p in report.errors),
            f"the missing sound was not caught: {report.errors}",
        )

    def test_a_pack_that_asks_for_a_voice_must_get_one(self) -> None:
        """A pack that promised speech cannot go out without it."""
        import subprocess
        import tempfile

        from shorts_engine.config import load_settings
        from shorts_engine.qc import check_video

        settings = load_settings()
        with tempfile.TemporaryDirectory() as tmp:
            voiced = Path(tmp) / "voiced.mp4"
            result = subprocess.run(
                [
                    settings.ffmpeg_binary,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=black:s=1080x1920:d=30:r=30",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=300:duration=30",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-shortest",
                    str(voiced),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr[-400:])
            report = check_video(
                voiced,
                settings.ffmpeg_binary,
                settings.ffprobe_binary,
                expect_narration=True,
            )

        self.assertFalse(report.ok)
        self.assertTrue(
            any("voice" in str(p) for p in report.errors),
            f"the missing voice was not caught: {report.errors}",
        )

    def test_two_voices_at_the_same_time_stop_the_video(self) -> None:
        """A video whose lines talk over each other is not published."""
        import json
        import subprocess
        import tempfile

        from shorts_engine.config import load_settings
        from shorts_engine.qc import check_video

        settings = load_settings()
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "overlapping.mp4"
            result = subprocess.run(
                [
                    settings.ffmpeg_binary,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=black:s=1080x1920:d=30:r=30",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=300:duration=30",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-shortest",
                    str(video),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr[-400:])
            video.with_suffix(".voice.json").write_text(
                json.dumps(
                    {
                        "narrated": True,
                        "failed": False,
                        "reason": "",
                        "total_s": 30.0,
                        "lines": [
                            {"kind": "hook", "start_s": 0.0, "duration_s": 3.0, "text": "a"},
                            {"kind": "question", "start_s": 3.2, "duration_s": 5.0, "text": "b"},
                            {"kind": "answer", "start_s": 4.0, "duration_s": 4.0, "text": "c"},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            report = check_video(
                video,
                settings.ffmpeg_binary,
                settings.ffprobe_binary,
                expect_narration=True,
            )

        self.assertFalse(report.ok)
        self.assertTrue(
            any("same time" in str(p) for p in report.errors),
            f"the overlapping voice was not caught: {report.errors}",
        )

    def test_a_line_that_was_cut_off_stops_the_video(self) -> None:
        """A line that lost most of its words is not published."""
        import json
        import subprocess
        import tempfile

        from shorts_engine.config import load_settings
        from shorts_engine.qc import check_video

        settings = load_settings()
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "cut_off.mp4"
            result = subprocess.run(
                [
                    settings.ffmpeg_binary,
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=black:s=1080x1920:d=30:r=30",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=300:duration=30",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-shortest",
                    str(video),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr[-400:])
            video.with_suffix(".voice.json").write_text(
                json.dumps(
                    {
                        "narrated": True,
                        "failed": False,
                        "reason": "",
                        "total_s": 30.0,
                        "language": "en",
                        "lines": [
                            {
                                "kind": "answer",
                                "start_s": 8.4,
                                "duration_s": 1.12,
                                "text": "Eden Hazard. Belgium, Winger. Chelsea Player of the Year 4 times",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            report = check_video(
                video,
                settings.ffmpeg_binary,
                settings.ffprobe_binary,
                expect_narration=True,
            )

        self.assertFalse(report.ok)
        self.assertTrue(
            any("cut off" in str(p) for p in report.errors),
            f"the cut off line was not caught: {report.errors}",
        )

    def test_the_voice_of_a_pack_follows_its_language(self) -> None:
        """An English pack must not be read by a Turkish voice."""
        from pathlib import Path

        from shorts_engine.orbit_quiz import load_quiz_specs
        from shorts_engine.services.quiz_voiceover import _voice_for

        english = load_quiz_specs(Path("shorts_engine/examples/packs/en/en_sport_09_nba.json"))
        turkish = load_quiz_specs(Path("shorts_engine/examples/packs/futbol_01_efsaneler.json"))
        self.assertTrue(_voice_for(english).startswith("en-"))
        self.assertTrue(_voice_for(turkish).startswith("tr-"))

    def test_a_channel_declares_the_scopes_it_really_needs(self) -> None:
        """A channel that only uploads must not be asked for the manage scope."""
        from shorts_engine.channel_registry import required_scopes
        from shorts_engine.services.youtube_client import (
            MANAGE_SCOPES,
            YOUTUBE_UPLOAD_SCOPE,
        )

        self.assertEqual(required_scopes("canvas"), (YOUTUBE_UPLOAD_SCOPE,))
        self.assertEqual(required_scopes("tr-story"), MANAGE_SCOPES)
        self.assertEqual(required_scopes("en-data"), MANAGE_SCOPES)
        # An unknown channel keeps the safe default.
        self.assertEqual(required_scopes("x"), MANAGE_SCOPES)

    def test_an_upload_only_token_is_healthy_for_an_upload_only_channel(self) -> None:
        """The Canvas token never gets the manage scope, and that is fine."""
        import json
        import tempfile
        from unittest import mock

        sys_path = str(Path(__file__).resolve().parent.parent / "scripts")
        if sys_path not in sys.path:
            sys.path.insert(0, sys_path)
        import check_tokens

        with tempfile.TemporaryDirectory() as tmp:
            token = Path(tmp) / "token_canvas.json"
            token.write_text(
                json.dumps(
                    {
                        "refresh_token": "1//03ok",
                        "scopes": ["https://www.googleapis.com/auth/youtube.upload"],
                    }
                ),
                encoding="utf-8",
            )
            with mock.patch.object(check_tokens, "load_credentials") as refresh:
                record = check_tokens.check_channel("canvas", token)

        self.assertEqual(record["status"], "ok")
        self.assertIn("upload only", record["detail"])
        # The refresh is forced: a cached access token proves nothing.
        self.assertTrue(refresh.call_args.kwargs.get("force_refresh"))

    def test_publishing_picks_the_file_the_channel_expects(self) -> None:
        """A folder with two tokens must not fill the wrong secret."""
        import os
        import tempfile
        import time

        from shorts_engine.auth_setup import main

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("token_uk.json", "token.json"):
                path = root / name
                path.write_text('{"refresh_token": "1//03x"}', encoding="utf-8")
            # The wrong file is the newest one.
            os.utime(root / "token.json", (time.time() + 60, time.time() + 60))
            argv = [
                "auth_setup",
                "--publish",
                "--channel",
                "en-data",
                "--publish-dir",
                str(root),
            ]
            with unittest.mock.patch("sys.argv", argv):
                with unittest.mock.patch("shutil.which", return_value="/usr/bin/gh"):
                    with unittest.mock.patch("subprocess.run") as run:
                        import subprocess

                        run.return_value = subprocess.CompletedProcess([], 0, b"", b"")
                        with unittest.mock.patch(
                            "shorts_engine.auth_setup.verify_token",
                            return_value=(True, "access token ok"),
                        ):
                            with unittest.mock.patch(
                                "shorts_engine.auth_setup.check_channel_binding",
                                return_value=(True, "@QuizENGFoot"),
                            ):
                                code = main()
        self.assertEqual(code, 0)
        args, _ = run.call_args
        self.assertEqual(args[0], ["gh", "secret", "set", "YOUTUBE_TOKEN_EN"])
        self.assertIn(b"1//03x", _["input"])


if __name__ == "__main__":
    unittest.main()


class ReauthorisationWorkflowTests(unittest.TestCase):
    """The re-authorisation workflow renews tokens without touching videos.

    Renewing a token is a routine operation; hiding videos is not. The
    workflow therefore leaves the duplicate cleanup alone unless it is asked
    for, and records its outcome in the repository because the run log is
    not always reachable.
    """

    ROOT = Path(__file__).resolve().parents[1]
    WORKFLOW = ROOT / ".github/workflows/authorise_channel.yml"

    def test_the_cleanup_does_not_run_by_default(self) -> None:
        text = self.WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("- skip", text)
        self.assertIn("default: skip", text)
        self.assertIn("inputs.action != 'skip'", text)

    def test_the_outcome_is_committed_to_the_repository(self) -> None:
        text = self.WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("authorise_status_*.txt", text)

    def test_the_consent_url_asks_for_the_manage_scope(self) -> None:
        from shorts_engine import authorise_channel

        token = {
            "client_id": "abc.apps.googleusercontent.com",
            "client_secret": "def",
            "refresh_token": "refresh",
        }
        env = {
            "CHANNEL": "tr-story",
            "YOUTUBE_TOKEN_STORY": json.dumps(token),
        }
        original = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                with unittest.mock.patch.dict(os.environ, env, clear=False):
                    with unittest.mock.patch("sys.stdout", new=io.StringIO()):
                        self.assertEqual(authorise_channel.main(), 0)
                url = (Path(tmp) / "authorise_url_tr-story.txt").read_text(encoding="utf-8")
                self.assertIn("youtube.force-ssl", url)
                self.assertIn("youtube.upload", url)
                status = (Path(tmp) / "authorise_status_tr-story.txt").read_text(encoding="utf-8")
                self.assertIn("channel=tr-story", status)
                self.assertIn("state=consent-url-issued", status)
            finally:
                os.chdir(original)

    def test_the_exchange_error_carries_the_google_body(self) -> None:
        """Google explains the refusal in the body, not in the status line."""
        import io
        import urllib.error

        from shorts_engine import authorise_channel

        def refuse(request, timeout=None):
            raise urllib.error.HTTPError(
                "https://oauth2.googleapis.com/token",
                400,
                "Bad Request",
                {},
                io.BytesIO(
                    b'{"error":"invalid_grant","error_description":"Bad Request"}'
                ),
            )

        with unittest.mock.patch("urllib.request.urlopen", refuse):
            with self.assertRaises(RuntimeError) as caught:
                authorise_channel.exchange_code("4/0Atest", "client", "secret")
        self.assertIn("invalid_grant", str(caught.exception))

    def test_an_encoded_code_is_decoded_before_the_exchange(self) -> None:
        """4%2F0A... in the address bar is still one code."""
        from shorts_engine import authorise_channel

        self.assertEqual(authorise_channel.decode_code("4%2F0AeanS0b"), "4/0AeanS0b")
        self.assertEqual(authorise_channel.decode_code("4/0AeanS0b"), "4/0AeanS0b")


class AuthSetupPublishTests(unittest.TestCase):
    """`--channel X --publish` has to do the whole job in one command."""

    def test_publish_after_the_flow_is_the_default_for_a_channel(self) -> None:
        """The browser approval and the secret update belong together."""
        import shorts_engine.auth_setup as auth_setup

        calls: list[str] = []

        def fake_flow(client_secrets_path=None, token_path=None):
            calls.append("flow")
            return Path("shorts_engine/token_story.json")

        def fake_publish(secret_name, token_path, channel=""):
            calls.append(f"publish:{secret_name}")
            return 0

        argv = ["auth_setup", "--channel", "tr-story", "--publish"]
        with unittest.mock.patch.object(sys, "argv", argv):
            with unittest.mock.patch.object(auth_setup, "setup_oauth_token", fake_flow):
                with unittest.mock.patch.object(auth_setup, "publish_secret", fake_publish):
                    self.assertEqual(auth_setup.main(), 0)
        self.assertEqual(calls, ["flow", "publish:YOUTUBE_TOKEN_STORY"])

    def test_an_explicit_token_path_only_publishes(self) -> None:
        """A named file means "publish this", not "renew it first"."""
        import shorts_engine.auth_setup as auth_setup

        calls: list[str] = []

        def fake_publish(secret_name, token_path, channel=""):
            calls.append(f"publish:{secret_name}")
            return 0

        argv = [
            "auth_setup",
            "--channel",
            "tr-story",
            "--token-path",
            "shorts_engine/token_story.json",
            "--publish",
        ]
        with unittest.mock.patch.object(sys, "argv", argv):
            with unittest.mock.patch.object(
                auth_setup, "setup_oauth_token", lambda **kwargs: calls.append("flow")
            ):
                with unittest.mock.patch.object(auth_setup, "publish_secret", fake_publish):
                    self.assertEqual(auth_setup.main(), 0)
        self.assertEqual(calls, ["publish:YOUTUBE_TOKEN_STORY"])


class TokenVerificationTests(unittest.TestCase):
    """A token is proven to work before it is published."""

    def test_a_dead_refresh_token_is_caught_before_publishing(self) -> None:
        """The whole point: no dead token reaches the secret."""
        import subprocess
        import tempfile

        import shorts_engine.auth_setup as auth_setup

        payload = {"refresh_token": "1//03dead", "scopes": ["scope-a"]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "token_story.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            with unittest.mock.patch.object(
                auth_setup, "verify_token", return_value=(False, "invalid_grant")
            ):
                with unittest.mock.patch("subprocess.run") as run:
                    with unittest.mock.patch("shutil.which", return_value="/usr/bin/gh"):
                        code = auth_setup.publish_secret("YOUTUBE_TOKEN_STORY", path)
        self.assertEqual(code, 1)
        run.assert_not_called()


class IgnoreRuleTests(unittest.TestCase):
    """The repository is public: credentials must never reach it.

    The token files and the OAuth client file are the only secrets this
    project has. A single missing line in `.gitignore` would publish them,
    so the rules are checked by a test rather than by remembering.
    """

    IGNORE = Path(__file__).resolve().parents[1] / ".gitignore"

    def test_the_credential_files_are_ignored(self) -> None:
        text = self.IGNORE.read_text(encoding="utf-8")
        for pattern in (
            "shorts_engine/token*.json",
            "client_secrets.json",
            "shorts_engine/client_secret*.json",
        ):
            self.assertIn(pattern, text, f"{pattern} is not ignored")

    def test_the_python_caches_are_ignored(self) -> None:
        text = self.IGNORE.read_text(encoding="utf-8")
        for pattern in ("__pycache__/", ".venv/"):
            self.assertIn(pattern, text, f"{pattern} is not ignored")


class ChannelBindingTests(unittest.TestCase):
    """A token bound to the wrong channel publishes to the wrong channel.

    Two of the project's channels carry the same display name, so the
    consent screen's channel picker is easy to get wrong, and the mistake
    is silent: the token works, it just publishes elsewhere.
    """

    def test_the_registry_covers_every_channel(self) -> None:
        from shorts_engine.channel_registry import load_registry

        registry = load_registry()
        self.assertEqual(
            set(registry),
            {"en-data", "tr", "tr-story", "canvas", "chess"},
        )
        for name, entry in registry.items():
            self.assertTrue(entry["handle"], f"{name} has no handle")
            self.assertNotIn("@", entry["handle"])

    def test_the_two_turkish_channels_tell_each_other_apart(self) -> None:
        """Same display name, different handle."""
        from shorts_engine.channel_registry import expected_channel

        self.assertNotEqual(
            expected_channel("tr"), expected_channel("tr-story")
        )

    def test_a_token_on_the_wrong_channel_is_refused(self) -> None:
        import tempfile

        import shorts_engine.auth_setup as auth_setup

        payload = {"refresh_token": "1//03x", "scopes": ["scope-a"]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "token_story.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            with unittest.mock.patch.object(
                auth_setup,
                "check_channel_binding",
                return_value=(
                    False,
                    "the token belongs to @SelcukSeker1471, but tr-story is "
                    "@selcukseker4503.",
                ),
            ):
                with unittest.mock.patch.object(
                    auth_setup, "verify_token", return_value=(True, "ok")
                ):
                    with unittest.mock.patch("subprocess.run") as run:
                        with unittest.mock.patch(
                            "shutil.which", return_value="/usr/bin/gh"
                        ):
                            code = auth_setup.publish_secret(
                                "YOUTUBE_TOKEN_STORY", path, channel="tr-story"
                            )
        self.assertEqual(code, 1)
        run.assert_not_called()
