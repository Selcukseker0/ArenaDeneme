"""A channel has to publish by itself when its token dies.

A refresh token can die quietly: Google revokes it when the account
changes, or it simply expires. The upload then fails even though the
channel was re-authorised a moment earlier, because the renewed token
waits in the artifact of that run and never reached the secret.

So the secret is not trusted on its own. The token of the secret is
written first, then it is checked: a token that cannot refresh is dead,
and the newest renewed token of the channel takes its place. The
channel publishes again without a person in the loop.

And when the renewed token takes the place of the dead one, it is
written back into the secret, so the secret heals instead of staying
broken until somebody re-authorises the channel by hand.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import resolve_channel_token as resolver


class HealTheSecretTests(unittest.TestCase):
    """The secret has to be repaired when the token in it is dead."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_the_renewed_token_is_written_into_the_secret(self) -> None:
        with mock.patch.dict(os.environ, {"GH_PAT": "a-token"}, clear=False):
            with mock.patch.object(resolver, "store") as store:
                healed = resolver._heal_the_secret(
                    "owner/name", "YOUTUBE_TOKEN_CANVAS", '{"refresh_token":"x"}'
                )
        self.assertTrue(healed)
        store.assert_called_once_with(
            "owner/name", "YOUTUBE_TOKEN_CANVAS", '{"refresh_token":"x"}'
        )

    def test_a_secret_that_cannot_be_written_is_not_fatal(self) -> None:
        """The channel has to keep publishing even when it cannot heal.

        The artifact fallback is enough to publish. Failing to repair
        the secret must not stop the run.
        """
        with mock.patch.dict(os.environ, {"GH_PAT": "a-token"}, clear=False):
            with mock.patch.object(
                resolver, "store", side_effect=SystemExit("403")
            ):
                healed = resolver._heal_the_secret("owner/name", "YOUTUBE_TOKEN", "x")
        self.assertFalse(healed)

    def test_without_a_token_with_the_rights_it_is_left_alone(self) -> None:
        environment = {k: v for k, v in os.environ.items() if k not in ("GH_PAT", "GH_TOKEN")}
        with mock.patch.dict(os.environ, environment, clear=True):
            with mock.patch.object(resolver, "store") as store:
                healed = resolver._heal_the_secret("owner/name", "YOUTUBE_TOKEN", "x")
        self.assertFalse(healed)
        store.assert_not_called()


class ResolveChannelTokenTests(unittest.TestCase):
    """The whole path: dead secret, renewed token, secret repaired."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.token_path = Path(self.tmp.name) / "token.json"

    def test_a_dead_secret_is_replaced_and_repaired(self) -> None:
        """The whole point: the channel publishes, and the secret heals."""
        dead = json.dumps({"refresh_token": "dead", "scopes": ["upload"]})
        renewed = json.dumps({"refresh_token": "alive", "scopes": ["upload"]})

        environment = {"GH_PAT": "a-token", "YOUTUBE_TOKEN_CANVAS": dead}
        with mock.patch.dict(os.environ, environment, clear=False):
            with mock.patch.object(
                resolver, "_alive", side_effect=[False, True]
            ):  # the secret's token is dead, the renewed one works
                with mock.patch.object(
                    resolver, "newest_artifact", return_value={"workflow_run": {"id": 7}}
                ):
                    with mock.patch.object(resolver, "artifact_token", return_value=renewed):
                        with mock.patch.object(resolver, "extend_retention"):
                            with mock.patch.object(resolver, "_note_source"):
                                with mock.patch.object(resolver, "store") as store:
                                    code = resolver.main(
                                        [
                                            "--channel",
                                            "canvas",
                                            "--token-path",
                                            str(self.token_path),
                                            "--repo",
                                            "owner/name",
                                        ]
                                    )
        self.assertEqual(code, 0)
        self.assertEqual(self.token_path.read_text(encoding="utf-8"), renewed)
        store.assert_called_once_with("owner/name", "YOUTUBE_TOKEN_CANVAS", renewed)

    def test_a_living_secret_is_left_alone(self) -> None:
        """A channel whose secret works must not be written to."""
        alive = json.dumps({"refresh_token": "alive", "scopes": ["upload"]})
        environment = {"GH_PAT": "a-token", "YOUTUBE_TOKEN_CANVAS": alive}
        with mock.patch.dict(os.environ, environment, clear=False):
            with mock.patch.object(resolver, "_alive", return_value=True):
                with mock.patch.object(resolver, "_note_source"):
                    with mock.patch.object(resolver, "store") as store:
                        code = resolver.main(
                            [
                                "--channel",
                                "canvas",
                                "--token-path",
                                str(self.token_path),
                                "--repo",
                                "owner/name",
                            ]
                        )
        self.assertEqual(code, 0)
        store.assert_not_called()


if __name__ == "__main__":
    unittest.main()
