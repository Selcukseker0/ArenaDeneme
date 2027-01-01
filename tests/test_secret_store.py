"""The secret has to reach the repository, whatever the runner offers.

The GitHub CLI of a runner can be older than the flags the workflow needs,
so the secret is written through the API instead. These tests hold that
path to its promise: the value is sealed with the public key of the
repository, the right endpoint is called, and a failure leaves a readable
reason behind.
"""
from __future__ import annotations

import importlib
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def _load_module():
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        module = importlib.import_module("secret_store")
    finally:
        sys.path.pop(0)
    return module


class SecretStoreTests(unittest.TestCase):
    """The secret is written through the API."""

    def setUp(self) -> None:
        self.module = _load_module()
        self._environ = dict(os.environ)
        os.environ["GH_PAT"] = "pat-with-rights"
        self._tmp = tempfile.TemporaryDirectory()
        self.cwd = Path(self._tmp.name)
        self._previous = Path.cwd()
        os.chdir(self.cwd)

    def tearDown(self) -> None:
        os.chdir(self._previous)
        os.environ.clear()
        os.environ.update(self._environ)
        self._tmp.cleanup()

    def test_a_value_is_sealed_with_the_public_key(self) -> None:
        """The value travels encrypted, never in the clear."""
        from nacl import encoding, public

        key = public.PrivateKey.generate()
        public_b64 = key.public_key.encode(encoding.Base64Encoder).decode("ascii")

        with mock.patch.object(self.module, "_get") as get:
            get.return_value.json.return_value = {"key": public_b64, "key_id": "1"}
            with mock.patch.object(self.module.requests, "put") as put:
                put.return_value.status_code = 204
                self.module.store("owner/repo", "SECRET", "the value")

        payload = put.call_args.kwargs["json"]
        import base64

        opened = public.SealedBox(key).decrypt(
            base64.b64decode(payload["encrypted_value"])
        )
        self.assertEqual(opened.decode("utf-8"), "the value")
        self.assertEqual(payload["key_id"], "1")
        self.assertIn("/repos/owner/repo/actions/secrets/SECRET", put.call_args.args[0])
        self.assertNotIn(b"the value", json.dumps(payload).encode("utf-8"))

    def test_a_refused_write_is_reported(self) -> None:
        """A refusal must say what happened."""
        with mock.patch.object(self.module, "_get") as get:
            get.return_value.json.return_value = {"key": "k", "key_id": "1"}
            with mock.patch.object(self.module, "seal", return_value="sealed"):
                with mock.patch.object(self.module.requests, "put") as put:
                    put.return_value.status_code = 403
                    put.return_value.text = "forbidden"
                    with self.assertRaises(SystemExit) as caught:
                        self.module.store("owner/repo", "SECRET", "value")
        self.assertIn("403", str(caught.exception))

    def test_the_token_of_an_earlier_run_is_restored(self) -> None:
        """The renewed token of an earlier run reaches the secret."""
        token = json.dumps({"token": "abc", "refresh_token": "xyz"})
        bundle = io.BytesIO()
        with zipfile.ZipFile(bundle, "w") as archive:
            archive.writestr("shorts_engine/token_canvas.json", token)
        payload = bundle.getvalue()

        artifact = {
            "id": 42,
            "name": "youtube-token-canvas",
            "expired": False,
            "workflow_run": {"id": 53152484414},
        }

        with mock.patch.object(self.module, "newest_artifact", return_value=artifact):
            with mock.patch.object(self.module, "artifact_token", return_value=token):
                with mock.patch.object(self.module, "store") as store:
                    with mock.patch.object(self.module, "extend_retention"):
                        code = self.module.restore("owner/repo", "canvas", "YOUTUBE_TOKEN_CANVAS")

        self.assertEqual(code, 0)
        store.assert_called_once_with("owner/repo", "YOUTUBE_TOKEN_CANVAS", token)
        report = (self.cwd / "authorise_stored_canvas.txt").read_text(encoding="utf-8")
        self.assertIn("secret_stored=yes", report)
        self.assertIn("53152484414", report)

    def test_a_missing_artifact_is_reported(self) -> None:
        """Nothing to restore is a reason, not a crash."""
        with mock.patch.object(
            self.module, "newest_artifact", side_effect=SystemExit("no artifact")
        ):
            code = self.module.restore("owner/repo", "canvas", "YOUTUBE_TOKEN_CANVAS")

        self.assertEqual(code, 1)
        report = (self.cwd / "authorise_stored_canvas.txt").read_text(encoding="utf-8")
        self.assertIn("secret_stored=no", report)
        self.assertIn("no artifact", report)

    def test_the_artifact_is_read_from_the_zip(self) -> None:
        """The token is taken out of the downloaded artifact."""
        token = json.dumps({"token": "abc"})
        bundle = io.BytesIO()
        with zipfile.ZipFile(bundle, "w") as archive:
            archive.writestr("shorts_engine/token_canvas.json", token)

        response = mock.Mock(status_code=200, content=bundle.getvalue())
        with mock.patch.object(self.module.requests, "get", return_value=response):
            value = self.module.artifact_token(
                "owner/repo", {"id": 7, "name": "youtube-token-canvas"}
            )
        self.assertEqual(json.loads(value)["token"], "abc")

    def test_a_token_without_a_file_is_reported(self) -> None:
        """An artifact without a token cannot be restored."""
        bundle = io.BytesIO()
        with zipfile.ZipFile(bundle, "w") as archive:
            archive.writestr("readme.txt", "nothing here")

        response = mock.Mock(status_code=200, content=bundle.getvalue())
        with mock.patch.object(self.module.requests, "get", return_value=response):
            with self.assertRaises(SystemExit) as caught:
                self.module.artifact_token("owner/repo", {"id": 7, "name": "x"})
        self.assertIn("no token file", str(caught.exception))

    def test_without_a_token_the_script_stops(self) -> None:
        """Without a token with rights, nothing can be written."""
        os.environ.pop("GH_PAT", None)
        os.environ.pop("GH_TOKEN", None)
        with self.assertRaises(SystemExit) as caught:
            self.module._token()
        self.assertIn("GH_PAT", str(caught.exception))

    def test_the_newest_artifact_of_the_channel_is_chosen(self) -> None:
        """The token of the newest successful run wins."""
        runs = {
            "workflow_runs": [
                {"id": 2, "conclusion": "success"},
                {"id": 1, "conclusion": "success"},
            ]
        }
        listing = {
            "artifacts": [
                {"id": 20, "name": "youtube-token-canvas", "expired": False},
                {"id": 10, "name": "youtube-token-canvas", "expired": False},
                {"id": 30, "name": "youtube-token-chess", "expired": False},
            ]
        }

        def fake_get(path, **kwargs):
            response = mock.Mock()
            if "workflows/" in path:
                response.json.return_value = runs
            else:
                response.json.return_value = listing
            return response

        with mock.patch.object(self.module, "_get", side_effect=fake_get):
            artifact = self.module.newest_artifact("owner/repo", "canvas")
        self.assertEqual(artifact["id"], 20)

    def test_an_expired_artifact_is_not_used(self) -> None:
        """An artifact that is gone holds no token."""
        runs = {"workflow_runs": [{"id": 2, "conclusion": "success"}]}
        listing = {
            "artifacts": [
                {"id": 20, "name": "youtube-token-canvas", "expired": True},
            ]
        }

        def fake_get(path, **kwargs):
            response = mock.Mock()
            if "workflows/" in path:
                response.json.return_value = runs
            else:
                response.json.return_value = listing
            return response

        with mock.patch.object(self.module, "_get", side_effect=fake_get):
            with self.assertRaises(SystemExit):
                self.module.newest_artifact("owner/repo", "canvas")

    def test_the_artifact_is_kept_for_a_long_time(self) -> None:
        """The renewed token outlives the secret."""
        with mock.patch.object(self.module.requests, "patch") as patch:
            patch.return_value.status_code = 200
            reason = self.module.extend_retention("owner/repo", {"id": 7}, 90)
        self.assertEqual(patch.call_args.kwargs["json"]["retention_days"], 90)
        self.assertEqual(reason, "ok")

    def test_a_refused_retention_is_only_a_warning(self) -> None:
        """A refusal must not stop the run."""
        with mock.patch.object(self.module.requests, "patch") as patch:
            patch.return_value.status_code = 403
            patch.return_value.text = "forbidden"
            reason = self.module.extend_retention("owner/repo", {"id": 7}, 90)
        self.assertIn("403", reason)

    def test_every_token_artifact_is_kept(self) -> None:
        """The artifacts that hold a token are kept."""
        listing = {
            "artifacts": [
                {"id": 20, "name": "youtube-token-canvas", "expired": False},
                {"id": 30, "name": "youtube-token-chess", "expired": True},
                {"id": 40, "name": "github-pages", "expired": False},
            ]
        }

        with mock.patch.object(self.module, "_get") as get:
            get.return_value.json.return_value = listing
            with mock.patch.object(
                self.module, "extend_retention", return_value="ok"
            ) as keep:
                kept = self.module.extend_all_retention("owner/repo", 90)

        keep.assert_called_once()
        self.assertEqual(kept, ["youtube-token-canvas=20 (ok)"])

    def test_a_list_that_is_refused_is_only_a_warning(self) -> None:
        """Without the right to list the artifacts, the run goes on."""
        with mock.patch.object(self.module, "_get", side_effect=SystemExit("403")):
            kept = self.module.extend_all_retention("owner/repo", 90)
        self.assertEqual(kept, [])

    def test_the_repository_is_understood_after_the_command(self) -> None:
        """The command may be followed by the repository."""
        with mock.patch.object(self.module, "store") as store:
            with mock.patch.object(self.module, "read_value", return_value="value"):
                code = self.module.main(
                    ["set", "--repo", "owner/repo", "--name", "SECRET", "--value-file", "x"]
                )
        self.assertEqual(code, 0)
        store.assert_called_once_with("owner/repo", "SECRET", "value")

    def test_the_repository_is_understood_before_the_command(self) -> None:
        """The command may also be preceded by the repository."""
        with mock.patch.object(self.module, "extend_all_retention", return_value=[]):
            with mock.patch.object(self.module, "store"):
                code = self.module.main(
                    ["--repo", "owner/repo", "keep"]
                )
        self.assertEqual(code, 0)

    def test_the_repository_is_read_from_the_environment(self) -> None:
        """The environment names the repository when the command does not."""
        os.environ["REPO"] = "owner/repo"
        with mock.patch.object(self.module, "extend_all_retention", return_value=[]):
            with mock.patch.object(self.module, "store") as store:
                code = self.module.main(["keep"])
        self.assertEqual(code, 0)

    def test_without_a_repository_the_script_stops(self) -> None:
        """A repository that is not named is a reason to stop."""
        os.environ.pop("REPO", None)
        with self.assertRaises(SystemExit) as caught:
            self.module.main(["keep"])
        self.assertIn("No repository", str(caught.exception))

    def test_the_token_is_written_for_a_new_artifact(self) -> None:
        """The token of the artifact is written where the workflow reads it."""
        token = json.dumps({"token": "abc"})
        artifact = {"id": 42, "name": "youtube-token-canvas"}

        with mock.patch.object(self.module, "newest_artifact", return_value=artifact):
            with mock.patch.object(self.module, "artifact_token", return_value=token):
                result = self.module.refresh_artifact(
                    "owner/repo", "canvas", self.cwd / "token_canvas.json"
                )

        self.assertEqual(result, "42")
        self.assertEqual(
            json.loads((self.cwd / "token_canvas.json").read_text(encoding="utf-8"))["token"],
            "abc",
        )
        old = (self.cwd / "artifact_old_canvas.txt").read_text(encoding="utf-8").strip()
        self.assertEqual(old, "42")

    def test_a_missing_token_leaves_no_artifact_to_remove(self) -> None:
        """Without a token there is nothing to upload or to remove."""
        with mock.patch.object(
            self.module, "newest_artifact", side_effect=SystemExit("no artifact")
        ):
            result = self.module.refresh_artifact(
                "owner/repo", "canvas", self.cwd / "token_canvas.json"
            )
        self.assertIn("none", result)
        self.assertFalse((self.cwd / "artifact_old_canvas.txt").exists())

    def test_an_old_artifact_is_removed(self) -> None:
        """The old artifact does not pile up in the repository."""
        with mock.patch.object(self.module.requests, "delete") as delete:
            delete.return_value.status_code = 204
            reason = self.module.delete_artifact("owner/repo", 42)
        self.assertEqual(reason, "ok")
        self.assertIn("/actions/artifacts/42", delete.call_args.args[0])

    def test_an_artifact_that_cannot_be_removed_stays(self) -> None:
        """A refusal does not stop the run."""
        with mock.patch.object(self.module.requests, "delete") as delete:
            delete.return_value.status_code = 403
            delete.return_value.text = "forbidden"
            reason = self.module.delete_artifact("owner/repo", 42)
        self.assertIn("403", reason)


if __name__ == "__main__":
    unittest.main()
