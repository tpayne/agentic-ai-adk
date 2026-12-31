import asyncio
import importlib
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, call, patch

from process_toolkit import paths as toolkit_paths


class WebServiceSessionDeleteTest(unittest.TestCase):
    """Covers the DELETE /chat/<session_id> endpoint.

    Regression test for a review finding: the endpoint used to only pop the
    web_session_id -> (user_id, session_id) mapping from _web_sessions,
    leaving the actual ADK session (and its event history) alive in
    _web_session_service until process restart.
    """

    @classmethod
    def setUpClass(cls):
        # process_agents.common.agent validates model-provider credentials at
        # import time (configure_model_provider). This test never issues a
        # real LLM call -- session create/delete is pure in-memory bookkeeping
        # -- so a placeholder key is enough to satisfy that check.
        os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")

        # Other test modules in this suite (e.g. test_grounding_agent.py,
        # test_utils_agent_and_design_helpers.py) install lightweight stub
        # modules for google.adk/google.genai/pydantic/etc via
        # sys.modules.setdefault so they can unit-test agent code offline.
        # Those stubs only define the handful of names each stub-based test
        # needs (no LoopAgent/SequentialAgent/etc.) and, once installed,
        # never get removed for the rest of the process. This test needs
        # the real packages, so drop any stub/real copy of them plus every
        # process_agents module first and force genuine re-imports.
        _STUBBED_PREFIXES = (
            "google", "pydantic", "certifi", "requests", "urllib3",
            "yaml",
        )
        for name in list(sys.modules):
            if name in _STUBBED_PREFIXES or name.split(".", 1)[0] in _STUBBED_PREFIXES:
                del sys.modules[name]
        for name in list(sys.modules):
            if name == "process_agents" or name.startswith("process_agents."):
                del sys.modules[name]

        cls.agent = importlib.import_module("process_agents.common.agent")

    def setUp(self):
        agent = self.agent
        # Each test gets an isolated session_service/runner/session map so
        # state from other tests (or import-time construction) can't bleed in.
        agent._web_session_service = agent.InMemorySessionService()
        agent._web_runner = None
        with agent._web_sessions_lock:
            agent._web_sessions.clear()
        self.web_app = agent.build_web_app()
        self.client = self.web_app.test_client()

    def test_delete_removes_underlying_adk_session(self):
        agent = self.agent

        # Create the session directly via _get_or_create_web_session rather
        # than POSTing /chat, since /chat drives a real LLM turn through
        # Runner -- out of scope for this test, which only cares about
        # session bookkeeping around delete.
        web_session_id, user_id, session_id = agent.asyncio.run(
            agent._get_or_create_web_session(None)
        )

        # Sanity check: the ADK session actually exists before deletion.
        pre_delete = agent.asyncio.run(
            agent._web_session_service.get_session(
                app_name=agent._WEB_APP_NAME,
                user_id=user_id,
                session_id=session_id,
            )
        )
        self.assertIsNotNone(pre_delete)

        delete_resp = self.client.delete(f"/chat/{web_session_id}")
        self.assertEqual(delete_resp.status_code, 200)
        body = delete_resp.get_json()
        self.assertTrue(body["cleared"])

        # The web_session_id -> (user_id, session_id) mapping is gone...
        with agent._web_sessions_lock:
            self.assertNotIn(web_session_id, agent._web_sessions)

        # ...and, critically, so is the underlying ADK session itself.
        post_delete = agent.asyncio.run(
            agent._web_session_service.get_session(
                app_name=agent._WEB_APP_NAME,
                user_id=user_id,
                session_id=session_id,
            )
        )
        self.assertIsNone(post_delete)

    def test_delete_unknown_session_id_is_a_noop(self):
        delete_resp = self.client.delete("/chat/does-not-exist")
        self.assertEqual(delete_resp.status_code, 200)
        self.assertFalse(delete_resp.get_json()["cleared"])

    def test_unknown_valid_session_id_is_reused_for_a_fresh_session(self):
        agent = self.agent
        requested_id = "6ec5a122-ceb5-4965-b10a-23655de151a3"

        result = agent.asyncio.run(agent._get_or_create_web_session(requested_id))

        self.assertEqual(result, (requested_id, requested_id, requested_id))
        persisted = agent.asyncio.run(
            agent._web_session_service.get_session(
                app_name=agent._WEB_APP_NAME,
                user_id=requested_id,
                session_id=requested_id,
            )
        )
        self.assertIsNotNone(persisted)

    def test_existing_web_session_is_restored_after_database_service_restart(self):
        agent = self.agent
        with tempfile.TemporaryDirectory() as temp_dir:
            database_url = f"sqlite+aiosqlite:///{os.path.join(temp_dir, 'sessions.db')}"
            with patch.object(
                agent, "_create_web_session_service",
                side_effect=lambda: agent.DatabaseSessionService(db_url=database_url),
            ):
                agent._web_session_service = None
                agent._web_runner = None
                web_session_id, user_id, adk_session_id = agent.asyncio.run(
                    agent._get_or_create_web_session(None)
                )
                agent.asyncio.run(agent._web_session_service.close())

                with agent._web_sessions_lock:
                    agent._web_sessions.clear()
                agent._web_session_service = None
                agent._web_runner = None

                restored = agent.asyncio.run(agent._get_or_create_web_session(web_session_id))
                self.assertEqual(
                    restored,
                    (web_session_id, web_session_id, web_session_id),
                )
                self.assertEqual(user_id, adk_session_id)
                with agent._web_sessions_lock:
                    agent._web_sessions.clear()
                delete_response = self.client.delete(f"/chat/{web_session_id}")
                self.assertTrue(delete_response.get_json()["cleared"])
                self.assertIsNone(agent.asyncio.run(
                    agent._web_session_service.get_session(
                        app_name=agent._WEB_APP_NAME,
                        user_id=web_session_id,
                        session_id=web_session_id,
                    )
                ))
                agent.asyncio.run(agent._web_session_service.close())


class WebServiceSessionEvictionTest(unittest.TestCase):
    """_get_or_create_web_session's opportunistic idle-eviction sweep --
    regression coverage for a review finding: last_accessed is stamped
    once, at turn START (see _run_chat_turn/_mark_web_session_active), so a
    turn genuinely running longer than the idle timeout must not be
    evicted out from under itself just because its timestamp looks stale.
    _active_web_sessions is the signal the sweep actually checks to avoid
    exactly that race.
    """

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")
        _STUBBED_PREFIXES = (
            "google", "pydantic", "certifi", "requests", "urllib3",
            "yaml",
        )
        for name in list(sys.modules):
            if name in _STUBBED_PREFIXES or name.split(".", 1)[0] in _STUBBED_PREFIXES:
                del sys.modules[name]
        for name in list(sys.modules):
            if name == "process_agents" or name.startswith("process_agents."):
                del sys.modules[name]
        cls.agent = importlib.import_module("process_agents.common.agent")

    def setUp(self):
        agent = self.agent
        agent._web_session_service = agent.InMemorySessionService()
        agent._web_runner = None
        with agent._web_sessions_lock:
            agent._web_sessions.clear()
            agent._active_web_sessions.clear()
        agent._web_sessions_last_swept = -1e9

    def _make_entry(self, user_id, session_id, last_accessed):
        agent = self.agent
        agent.asyncio.run(
            agent._web_session_service.create_session(
                app_name=agent._WEB_APP_NAME, user_id=user_id, session_id=session_id, state={},
            )
        )
        return {"user_id": user_id, "session_id": session_id, "last_accessed": last_accessed}

    def test_idle_eviction_keeps_session_in_persistent_store_for_restore(self):
        agent = self.agent
        stale = time.monotonic() - agent._WEB_SESSION_IDLE_TIMEOUT_SECONDS - 10
        with agent._web_sessions_lock:
            agent._web_sessions["idle"] = self._make_entry("u1", "s1", stale)
            agent._web_sessions["current"] = self._make_entry("u2", "s2", time.monotonic())

        result = agent.asyncio.run(agent._get_or_create_web_session("current"))

        self.assertEqual(result[0], "current")
        with agent._web_sessions_lock:
            self.assertNotIn("idle", agent._web_sessions)
        still_persisted = agent.asyncio.run(
            agent._web_session_service.get_session(app_name=agent._WEB_APP_NAME, user_id="u1", session_id="s1")
        )
        self.assertIsNotNone(still_persisted)

    def test_idle_but_active_turn_is_not_evicted(self):
        agent = self.agent
        stale = time.monotonic() - agent._WEB_SESSION_IDLE_TIMEOUT_SECONDS - 10
        with agent._web_sessions_lock:
            agent._web_sessions["mid-turn"] = self._make_entry("u1", "s1", stale)
            agent._web_sessions["current"] = self._make_entry("u2", "s2", time.monotonic())
            agent._active_web_sessions["mid-turn"] = 1

        agent.asyncio.run(agent._get_or_create_web_session("current"))

        with agent._web_sessions_lock:
            self.assertIn("mid-turn", agent._web_sessions)
        still_there = agent.asyncio.run(
            agent._web_session_service.get_session(app_name=agent._WEB_APP_NAME, user_id="u1", session_id="s1")
        )
        self.assertIsNotNone(still_there)

    def test_recently_accessed_session_is_never_swept(self):
        agent = self.agent
        with agent._web_sessions_lock:
            agent._web_sessions["current"] = self._make_entry("u1", "s1", time.monotonic())

        agent.asyncio.run(agent._get_or_create_web_session("current"))

        with agent._web_sessions_lock:
            self.assertIn("current", agent._web_sessions)

    def test_overlapping_turns_on_the_same_session_both_must_finish_before_eviction_is_possible(self):
        # Regression test for a review finding: _active_web_sessions used
        # to be a plain set -- two overlapping turns on the SAME session
        # both called _mark_web_session_active (idempotent add), but the
        # first to finish called _mark_web_session_inactive, which blindly
        # discarded the session from the set even though the SECOND turn
        # was still running. A sweep landing in that window could then
        # evict a session with a turn still genuinely in flight. The count
        # must only reach zero once BOTH turns have finished.
        agent = self.agent
        stale = time.monotonic() - agent._WEB_SESSION_IDLE_TIMEOUT_SECONDS - 10
        with agent._web_sessions_lock:
            agent._web_sessions["shared"] = self._make_entry("u1", "s1", stale)
            # A second, already-known, non-stale session to look up below --
            # avoids this test's sweep-triggering lookup also taking the
            # (heavier) "create a brand new session" path.
            agent._web_sessions["anchor"] = self._make_entry("u2", "s2", time.monotonic())

        agent._mark_web_session_active("shared")
        agent._mark_web_session_active("shared")  # a second, overlapping turn
        with agent._web_sessions_lock:
            self.assertEqual(agent._active_web_sessions["shared"], 2)

        agent._mark_web_session_inactive("shared")  # first turn finishes
        with agent._web_sessions_lock:
            self.assertIn("shared", agent._active_web_sessions)  # still pinned -- second turn active

        agent.asyncio.run(agent._get_or_create_web_session("anchor"))
        with agent._web_sessions_lock:
            self.assertIn("shared", agent._web_sessions)  # must survive the sweep above

        agent._mark_web_session_inactive("shared")  # second turn finishes
        with agent._web_sessions_lock:
            self.assertNotIn("shared", agent._active_web_sessions)

    def test_mark_inactive_refreshes_last_accessed_so_a_turn_ending_near_the_timeout_is_not_evicted(self):
        # Regression test: last_accessed was only ever stamped at turn
        # START. A turn that runs right up to (or past)
        # _WEB_SESSION_IDLE_TIMEOUT_SECONDS finished successfully, but
        # still carried its original, now-stale start timestamp the
        # instant it ended -- making the very next sweep see it as idle
        # and evict a session that had just finished normally.
        agent = self.agent
        turn_start = time.monotonic() - agent._WEB_SESSION_IDLE_TIMEOUT_SECONDS - 10
        with agent._web_sessions_lock:
            agent._web_sessions["just-finished"] = self._make_entry("u1", "s1", turn_start)
            agent._active_web_sessions["just-finished"] = 1

        agent._mark_web_session_inactive("just-finished")

        with agent._web_sessions_lock:
            self.assertGreater(agent._web_sessions["just-finished"]["last_accessed"], turn_start)


class LeftoverPipelineLockCleanupTest(unittest.TestCase):
    """_release_any_leftover_pipeline_lock -- regression coverage for a
    review finding: POST /chat/<session_id>/stop cancels a turn's asyncio
    Task mid-flight, which raises asyncio.CancelledError wherever the
    agent chain happened to be suspended -- there is no guarantee ADK's
    own LoopAgent still runs its after_agent_callback (the thing that
    would normally release the pipeline lock) on that path. Without this
    safety net, a cancelled turn would leave both the lock AND its
    background heartbeat (process_toolkit.run_lock) running forever --
    worse than before the heartbeat existed, since the heartbeat would
    keep refreshing a lock nothing is still using, permanently defeating
    the staleness-based self-healing every pipeline still depends on for
    a genuine crash/abandonment.
    """

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")
        _STUBBED_PREFIXES = (
            "google", "pydantic", "certifi", "requests", "urllib3",
            "yaml",
        )
        for name in list(sys.modules):
            if name in _STUBBED_PREFIXES or name.split(".", 1)[0] in _STUBBED_PREFIXES:
                del sys.modules[name]
        for name in list(sys.modules):
            if name == "process_agents" or name.startswith("process_agents."):
                del sys.modules[name]
        cls.agent = importlib.import_module("process_agents.common.agent")

    def test_leftover_token_is_released_and_its_heartbeat_stopped(self):
        from process_toolkit.run_lock import (
            acquire_pipeline_lock, release_pipeline_lock, start_pipeline_lock_heartbeat, _heartbeats,
        )
        from process_agents.common.utils_agent import PIPELINE_LOCK_TOKEN_STATE_KEY

        agent = self.agent
        token = acquire_pipeline_lock("the cloud architecture pipeline")
        start_pipeline_lock_heartbeat("the cloud architecture pipeline", token)
        self.assertIn(token, _heartbeats)

        fake_session = SimpleNamespace(state={PIPELINE_LOCK_TOKEN_STATE_KEY: {"token": token}})

        class _StubSessionService:
            async def get_session(self, app_name, user_id, session_id):
                return fake_session

        agent._web_session_service = _StubSessionService()
        try:
            agent.asyncio.run(agent._release_any_leftover_pipeline_lock("u1", "s1"))

            self.assertNotIn(token, _heartbeats)
            acquire_pipeline_lock("a different pipeline")  # must not raise -- released above
        finally:
            release_pipeline_lock(token)  # safe no-op if already released

    def test_no_leftover_token_is_a_safe_noop(self):
        agent = self.agent
        fake_session = SimpleNamespace(state={})

        class _StubSessionService:
            async def get_session(self, app_name, user_id, session_id):
                return fake_session

        agent._web_session_service = _StubSessionService()
        agent.asyncio.run(agent._release_any_leftover_pipeline_lock("u1", "s1"))  # must not raise

    def test_no_session_service_configured_is_a_safe_noop(self):
        agent = self.agent
        agent._web_session_service = None
        agent.asyncio.run(agent._release_any_leftover_pipeline_lock("u1", "s1"))  # must not raise

    def test_session_lookup_failure_is_a_safe_noop(self):
        agent = self.agent

        class _ExplodingSessionService:
            async def get_session(self, app_name, user_id, session_id):
                raise RuntimeError("boom")

        agent._web_session_service = _ExplodingSessionService()
        agent.asyncio.run(agent._release_any_leftover_pipeline_lock("u1", "s1"))  # must not raise


class WebServiceInitRaceTest(unittest.TestCase):
    """Regression test for a review finding: two concurrent first requests
    could each see _web_runner/_web_session_service as None and build their
    own, leaving the shared runner bound to whichever one lost the race --
    sessions created by the other thread then live in a session_service the
    runner never queries. _web_runtime_init_lock in agent.py fixes this by
    making the check-then-init block a single critical section."""

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")
        _STUBBED_PREFIXES = (
            "google", "pydantic", "certifi", "requests", "urllib3",
            "yaml",
        )
        for name in list(sys.modules):
            if name in _STUBBED_PREFIXES or name.split(".", 1)[0] in _STUBBED_PREFIXES:
                del sys.modules[name]
        for name in list(sys.modules):
            if name == "process_agents" or name.startswith("process_agents."):
                del sys.modules[name]
        cls.agent = importlib.import_module("process_agents.common.agent")

    def setUp(self):
        agent = self.agent
        agent._web_session_service = None
        agent._web_runner = None
        with agent._web_sessions_lock:
            agent._web_sessions.clear()

    def test_concurrent_first_requests_initialize_the_runtime_exactly_once(self):
        agent = self.agent
        init_count = {"n": 0}
        init_count_lock = threading.Lock()
        real_service_class = agent.InMemorySessionService

        def slow_service_factory():
            # Widen the race window so two threads both reliably observe
            # _web_session_service/_web_runner as None before either
            # finishes initializing it, the way two real concurrent
            # first HTTP requests could.
            time.sleep(0.05)
            with init_count_lock:
                init_count["n"] += 1
            return real_service_class()

        results = []
        errors = []

        def worker():
            try:
                results.append(agent.asyncio.run(agent._get_or_create_web_session(None)))
            except Exception as exc:  # pragma: no cover - surfaced via errors list
                errors.append(exc)

        with patch.object(agent, "_create_web_session_service", slow_service_factory):
            threads = [threading.Thread(target=worker) for _ in range(5)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

        self.assertEqual(errors, [])
        self.assertEqual(init_count["n"], 1, "session service was initialized more than once")

        # Every thread's session must be reachable through the one shared
        # runner/session_service that ended up installed -- not stranded in
        # a separate service instance a different thread built and lost.
        for _web_session_id, user_id, session_id in results:
            session = agent.asyncio.run(
                agent._web_session_service.get_session(
                    app_name=agent._WEB_APP_NAME,
                    user_id=user_id,
                    session_id=session_id,
                )
            )
            self.assertIsNotNone(session)


class WebServiceInsecureDefaultTest(unittest.TestCase):
    """Regression test for a review finding: run_web_service would happily
    bind 0.0.0.0 with no webApiKey configured, exposing an unauthenticated,
    model-backed chat API to any reachable client. It must now refuse to
    start unless host is loopback, webApiKey is set, or the operator
    explicitly opts in via allowInsecureWebService."""

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")
        cls.agent = importlib.import_module("process_agents.common.agent")

    def _run_with_properties(self, properties: dict):
        agent = self.agent

        def fake_get_property(name, section="SETTINGS", default=None):
            return properties.get(name, default)

        with patch.object(agent, "getProperty", side_effect=fake_get_property), \
             patch.object(agent, "build_web_app") as mock_build_web_app, \
             patch.object(agent, "display_text"):
            agent.run_web_service(port=8080, use_https=False)
            return mock_build_web_app

    def test_refuses_to_start_on_non_loopback_host_with_no_api_key(self):
        with self.assertRaises(SystemExit):
            self._run_with_properties({"host": "0.0.0.0"})

    def test_starts_on_loopback_host_with_no_api_key(self):
        mock_build_web_app = self._run_with_properties({"host": "127.0.0.1"})
        mock_build_web_app.assert_called_once()

    def test_starts_on_non_loopback_host_with_api_key_configured(self):
        mock_build_web_app = self._run_with_properties(
            {"host": "0.0.0.0", "webApiKey": "a-long-random-value"}
        )
        mock_build_web_app.assert_called_once()

    def test_starts_on_non_loopback_host_with_explicit_opt_in(self):
        mock_build_web_app = self._run_with_properties(
            {"host": "0.0.0.0", "allowInsecureWebService": True}
        )
        mock_build_web_app.assert_called_once()


class WebServiceRequestControlsTest(unittest.TestCase):
    """Exercise the Flask request boundary without running an ADK/model turn."""

    API_KEY = "test-web-api-key"

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")
        cls.agent = importlib.import_module("process_agents.common.agent")

    def setUp(self):
        self.properties = {
            "webApiKey": self.API_KEY,
            "webRateLimitPerMinute": 100,
        }
        self.property_patch = patch.object(
            self.agent,
            "getProperty",
            side_effect=lambda name, section="SETTINGS", default=None: self.properties.get(
                name, default
            ),
        )
        self.property_patch.start()
        self.addCleanup(self.property_patch.stop)
        self.display_patch = patch.object(self.agent, "display_text")
        self.display_patch.start()
        self.addCleanup(self.display_patch.stop)

        with self.agent._web_rate_limit_lock:
            self.agent._web_rate_limit_state.clear()
        self.client = self.agent.build_web_app(https=False).test_client()

    def _authorized_headers(self):
        return {"X-API-Key": self.API_KEY}

    def test_chat_requires_a_configured_api_key(self):
        missing = self.client.post("/chat", json={"query": "hello"})
        invalid = self.client.post(
            "/chat", json={"query": "hello"}, headers={"X-API-Key": "wrong"}
        )

        self.assertEqual(missing.status_code, 401)
        self.assertEqual(missing.get_json()["error"], "Unauthorized")
        self.assertEqual(invalid.status_code, 401)
        self.assertEqual(invalid.get_json()["error"], "Unauthorized")

    def test_valid_api_key_in_supported_headers_reaches_chat_handler(self):
        stub_usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15, "model": "stub-model"}
        run_chat_turn = AsyncMock(return_value=("session-123", "stub response", stub_usage))
        bearer_scheme = "Bearer"
        with patch.object(self.agent, "_run_chat_turn", run_chat_turn):
            for headers in (
                self._authorized_headers(),
                {"Authorization": bearer_scheme + " " + self.API_KEY},
            ):
                with self.subTest(headers=headers):
                    response = self.client.post(
                        "/chat",
                        json={"query": "hello"},
                        headers=headers,
                    )

                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(
                        response.get_json(),
                        {
                            "status": "ok",
                            "session_id": "session-123",
                            "query": "hello",
                            "response": "stub response",
                            "usage": stub_usage,
                        },
                    )

        self.assertEqual(
            run_chat_turn.await_args_list,
            [call(None, "hello", files=[]), call("session-123", "hello", files=[])],
        )

    def test_status_is_open_and_does_not_consume_the_rate_limit(self):
        self.properties["webRateLimitPerMinute"] = 1
        self.client = self.agent.build_web_app(https=False).test_client()

        for _ in range(3):
            response = self.client.get("/status")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.get_json(), {"status": "live", "backend": "adk", "model": self.agent.MODEL})

        first_protected_request = self.client.delete(
            "/chat/unknown-session", headers=self._authorized_headers()
        )
        second_protected_request = self.client.delete(
            "/chat/another-unknown-session", headers=self._authorized_headers()
        )
        self.assertEqual(first_protected_request.status_code, 200)
        self.assertEqual(second_protected_request.status_code, 429)
        self.assertEqual(
            second_protected_request.get_json()["error"], "Rate limit exceeded"
        )

    def test_invalid_json_and_query_values_are_rejected_before_chat_runs(self):
        invalid_requests = [
            {"data": "{not-json", "content_type": "application/json"},
            {"json": {}},
            {"json": {"query": ""}},
            {"json": {"query": "  "}},
            {"json": {"query": 12}},
            {"json": {"query": ["not", "a", "string"]}},
        ]
        run_chat_turn = AsyncMock()

        with patch.object(self.agent, "_run_chat_turn", run_chat_turn):
            for request_data in invalid_requests:
                with self.subTest(request_data=request_data):
                    response = self.client.post(
                        "/chat",
                        headers=self._authorized_headers(),
                        **request_data,
                    )
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(response.get_json()["status"], "error")
                    self.assertIn("query", response.get_json()["error"])

        run_chat_turn.assert_not_awaited()


class WebServiceChatStreamTest(unittest.TestCase):
    """Covers the POST /chat/stream endpoint (streaming counterpart to
    POST /chat) without running a live ADK/model turn or a real
    _web_runner.run_async -- _stream_chat_turn itself is stubbed out, same
    as _run_chat_turn is for WebServiceRequestControlsTest's /chat tests,
    since the thread+queue bridge in chat_stream's own generate() is what
    these tests actually exercise."""

    API_KEY = "test-web-api-key"

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")
        cls.agent = importlib.import_module("process_agents.common.agent")

    def setUp(self):
        self.properties = {
            "webApiKey": self.API_KEY,
            "webRateLimitPerMinute": 100,
        }
        self.property_patch = patch.object(
            self.agent,
            "getProperty",
            side_effect=lambda name, section="SETTINGS", default=None: self.properties.get(
                name, default
            ),
        )
        self.property_patch.start()
        self.addCleanup(self.property_patch.stop)
        self.display_patch = patch.object(self.agent, "display_text")
        self.display_patch.start()
        self.addCleanup(self.display_patch.stop)

        with self.agent._web_rate_limit_lock:
            self.agent._web_rate_limit_state.clear()
        self.client = self.agent.build_web_app(https=False).test_client()

    def _authorized_headers(self):
        return {"X-API-Key": self.API_KEY}

    @staticmethod
    def _parse_sse(body):
        return [
            json.loads(line[len("data: "):])
            for line in body.strip().split("\n\n")
            if line.startswith("data: ")
        ]

    def test_stream_requires_a_configured_api_key(self):
        response = self.client.post("/chat/stream", json={"query": "hello"})
        self.assertEqual(response.status_code, 401)

    def test_stream_requires_a_nonempty_query(self):
        response = self.client.post(
            "/chat/stream", json={}, headers=self._authorized_headers()
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["status"], "error")

    def test_stream_emits_sse_events_ending_in_done_and_sets_the_cookie(self):
        get_session = AsyncMock(
            return_value=("web-session-123", "user-1", "adk-session-1")
        )

        async def fake_stream_chat_turn(user_id, session_id, query, event_queue, files=None):
            self.assertEqual(user_id, "user-1")
            self.assertEqual(session_id, "adk-session-1")
            self.assertEqual(query, "hello")
            event_queue.put({"status": "progress", "origin": "root_agent", "text": "Calling foo"})
            event_queue.put({"status": "delta", "text": "partial"})
            event_queue.put({"status": "delta", "text": "final text"})
            event_queue.put({"status": "done", "response": "final text"})
            event_queue.put(None)

        with patch.object(self.agent, "_get_or_create_web_session", get_session), patch.object(
            self.agent, "_stream_chat_turn", fake_stream_chat_turn
        ):
            response = self.client.post(
                "/chat/stream", json={"query": "hello"}, headers=self._authorized_headers()
            )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content_type.startswith("text/event-stream"))
        self.assertIn(self.agent.WEB_SESSION_COOKIE, response.headers.get("Set-Cookie", ""))

        events = self._parse_sse(response.get_data(as_text=True))
        self.assertEqual([e["status"] for e in events], ["progress", "delta", "delta", "done"])
        self.assertEqual(events[-1]["response"], "final text")
        self.assertTrue(all(e["session_id"] == "web-session-123" for e in events))

    def test_new_session_ignores_the_cookie_of_the_previous_chat(self):
        async def fake_stream_chat_turn(user_id, session_id, query, event_queue, files=None):
            event_queue.put({"status": "done", "response": "hi"})
            event_queue.put(None)

        cases = [
            ({}, "old-chat"),
            ({"new_session": True}, None),
            ({"new_session": True, "session_id": "named"}, "named"),
        ]
        for extra, expected in cases:
            with self.subTest(extra=extra):
                self.client.set_cookie(self.agent.WEB_SESSION_COOKIE, "old-chat")
                get_session = AsyncMock(return_value=("web-1", "user-1", "adk-1"))
                run_turn = AsyncMock(return_value=("web-1", "hi", None))
                with patch.object(self.agent, "_get_or_create_web_session", get_session), patch.object(
                    self.agent, "_stream_chat_turn", fake_stream_chat_turn
                ), patch.object(self.agent, "_run_chat_turn", run_turn):
                    body = {"query": "hello", **extra}
                    self.client.post("/chat/stream", json=body, headers=self._authorized_headers()).get_data()
                    self.client.set_cookie(self.agent.WEB_SESSION_COOKIE, "old-chat")
                    self.client.post("/chat", json=body, headers=self._authorized_headers())
                self.assertEqual(get_session.call_args.args[0], expected)
                self.assertEqual(run_turn.call_args.args[0], expected)

    def test_stream_surfaces_an_in_band_error_event_without_a_500(self):
        get_session = AsyncMock(
            return_value=("web-session-err", "user-1", "adk-session-1")
        )

        async def failing_stream_chat_turn(user_id, session_id, query, event_queue, files=None):
            event_queue.put({"status": "progress", "origin": "root_agent", "text": "starting"})
            event_queue.put({"status": "error", "error": "An internal error has occurred."})
            event_queue.put(None)

        with patch.object(self.agent, "_get_or_create_web_session", get_session), patch.object(
            self.agent, "_stream_chat_turn", failing_stream_chat_turn
        ):
            response = self.client.post(
                "/chat/stream", json={"query": "hello"}, headers=self._authorized_headers()
            )

        # Headers (and the 200) are already sent by the time an error can
        # happen mid-turn -- it must arrive as an in-band SSE event, not
        # an HTTP 500.
        self.assertEqual(response.status_code, 200)
        events = self._parse_sse(response.get_data(as_text=True))
        self.assertEqual(events[0]["status"], "progress")
        self.assertEqual(events[-1]["status"], "error")

    CREDIT_ERROR = "402 RESOURCE_EXHAUSTED. {'error': {'code': 402, 'message': 'Your prepayment credits are depleted.'}}"

    def test_an_empty_model_account_is_named_instead_of_an_internal_error(self):
        with patch.object(self.agent, "_run_chat_turn", AsyncMock(side_effect=RuntimeError(self.CREDIT_ERROR))):
            response = self.client.post("/chat", json={"query": "hello"}, headers=self._authorized_headers())
        self.assertEqual(response.status_code, 503)
        self.assertIn("OUT OF CREDIT", response.get_json()["error"])

        with patch.object(self.agent, "_run_chat_turn", AsyncMock(side_effect=RuntimeError("secret detail"))):
            response = self.client.post("/chat", json={"query": "hello"}, headers=self._authorized_headers())
        self.assertEqual((response.status_code, response.get_json()["error"]), (500, "An internal error has occurred."))

    def test_a_script_stops_before_its_later_lines_when_the_account_is_empty(self):
        class _Runner:
            def run_async(self, **kwargs):
                async def fail():
                    raise RuntimeError(WebServiceChatStreamTest.CREDIT_ERROR)
                    yield  # noqa: unreachable -- makes this an async generator

                return fail()

        with tempfile.TemporaryDirectory() as folder:
            script = os.path.join(folder, "script.txt")
            with open(script, "w", encoding="utf-8") as f:
                f.write("Import it.\n$ rm -f output/c2m2_data.json\n")
            with patch.object(self.agent, "init_session_and_runner", AsyncMock(return_value=(_Runner(), "u", "s"))), patch.object(
                self.agent, "run_shell_command", AsyncMock()
            ) as shell, patch.object(self.agent, "display_text") as shown, self.assertRaises(SystemExit) as stopped:
                asyncio.run(self.agent.process_file(script))
        self.assertEqual(stopped.exception.code, 1)
        shell.assert_not_called()
        self.assertTrue(any("OUT OF CREDIT" in str(c) for c in shown.call_args_list))

    def test_stream_recovers_with_an_error_event_if_the_turn_never_starts_at_all(self):
        # Regression test: unlike the test above (a failure INSIDE
        # _stream_chat_turn's own body, after its coroutine has already
        # started -- its own try/finally reliably pushes event_queue's
        # terminating None in that case), this simulates a failure DURING
        # CONSTRUCTION of that coroutine itself -- e.g. a bad argument
        # binding. _stream_chat_turn's own error handling never gets a
        # chance to run at all here, since the coroutine object was never
        # successfully created for loop.create_task to even schedule.
        # Confirmed directly: this previously left event_queue with no
        # sentinel whatsoever, hanging the whole SSE connection forever
        # (generate()'s consumer loop blocks on event_queue.get() with
        # nothing left to ever wake it). A plain (non-async) stand-in
        # reproduces this exactly -- calling it raises immediately,
        # before any coroutine/task exists.
        get_session = AsyncMock(
            return_value=("web-session-construct-fail", "user-1", "adk-session-1")
        )

        def broken_stream_chat_turn(user_id, session_id, query, event_queue, files=None):
            raise TypeError("simulated failure constructing the coroutine")

        with patch.object(self.agent, "_get_or_create_web_session", get_session), patch.object(
            self.agent, "_stream_chat_turn", broken_stream_chat_turn
        ):
            response = self.client.post(
                "/chat/stream", json={"query": "hello"}, headers=self._authorized_headers()
            )

        # Must complete at all (not hang) and surface the failure in-band,
        # same contract as the mid-turn-failure case above.
        self.assertEqual(response.status_code, 200)
        events = self._parse_sse(response.get_data(as_text=True))
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["status"], "error")


class WebServiceChatStopTest(unittest.TestCase):
    """POST /chat/<session_id>/stop -- cancels an in-flight /chat/stream
    turn's REAL asyncio Task (see _active_stream_tasks in agent.py), not
    merely something the client can walk away from. Exercises actual
    concurrency (a real background thread running the streamed turn,
    stopped by a genuinely concurrent request) rather than mocking the
    cancellation mechanics away, since that race is the entire point of
    this feature."""

    API_KEY = "test-web-api-key"

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")
        cls.agent = importlib.import_module("process_agents.common.agent")

    def setUp(self):
        self.properties = {"webApiKey": self.API_KEY, "webRateLimitPerMinute": 100}
        self.property_patch = patch.object(
            self.agent,
            "getProperty",
            side_effect=lambda name, section="SETTINGS", default=None: self.properties.get(
                name, default
            ),
        )
        self.property_patch.start()
        self.addCleanup(self.property_patch.stop)
        self.display_patch = patch.object(self.agent, "display_text")
        self.display_patch.start()
        self.addCleanup(self.display_patch.stop)

        with self.agent._web_rate_limit_lock:
            self.agent._web_rate_limit_state.clear()
        with self.agent._active_stream_tasks_lock:
            self.agent._active_stream_tasks.clear()
        self.client = self.agent.build_web_app(https=False).test_client()

    def _authorized_headers(self):
        return {"X-API-Key": self.API_KEY}

    @staticmethod
    def _parse_sse(body):
        return [
            json.loads(line[len("data: "):])
            for line in body.strip().split("\n\n")
            if line.startswith("data: ")
        ]

    def test_stop_when_nothing_is_in_flight_is_a_no_op(self):
        response = self.client.post(
            "/chat/some-unknown-session/stop", headers=self._authorized_headers()
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json(),
            {"status": "ok", "session_id": "some-unknown-session", "stopped": False},
        )

    def test_stop_cancels_a_real_in_flight_turn(self):
        get_session = AsyncMock(
            return_value=("web-session-stop", "user-1", "adk-session-1")
        )
        started = threading.Event()
        cancelled = threading.Event()

        async def fake_stream_chat_turn(user_id, session_id, query, event_queue, files=None):
            event_queue.put({"status": "progress", "origin": "root_agent", "text": "starting"})
            started.set()
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                cancelled.set()
                event_queue.put({"status": "stopped", "response": "partial"})
                raise
            finally:
                event_queue.put(None)

        with patch.object(self.agent, "_get_or_create_web_session", get_session), patch.object(
            self.agent, "_stream_chat_turn", fake_stream_chat_turn
        ):
            result = {}

            def run_stream():
                response = self.client.post(
                    "/chat/stream", json={"query": "hello"}, headers=self._authorized_headers()
                )
                result["events"] = self._parse_sse(response.get_data(as_text=True))

            stream_thread = threading.Thread(target=run_stream)
            stream_thread.start()

            self.assertTrue(started.wait(timeout=5), "the turn never started")
            # The background thread registers itself in _active_stream_tasks
            # right before it starts running -- give it a moment to land.
            for _ in range(50):
                with self.agent._active_stream_tasks_lock:
                    if "web-session-stop" in self.agent._active_stream_tasks:
                        break
                time.sleep(0.05)

            stop_response = self.client.post(
                "/chat/web-session-stop/stop", headers=self._authorized_headers()
            )
            self.assertEqual(stop_response.status_code, 200)
            self.assertEqual(
                stop_response.get_json(),
                {"status": "ok", "session_id": "web-session-stop", "stopped": True},
            )

            stream_thread.join(timeout=5)

        self.assertTrue(cancelled.is_set(), "the Task was never actually cancelled")
        self.assertEqual(
            [e["status"] for e in result["events"]], ["progress", "stopped"]
        )
        self.assertEqual(result["events"][-1]["response"], "partial")
        # Cleaned up on its own -- no leftover entry for a turn that's over.
        for _ in range(20):
            with self.agent._active_stream_tasks_lock:
                if "web-session-stop" not in self.agent._active_stream_tasks:
                    break
            time.sleep(0.05)
        with self.agent._active_stream_tasks_lock:
            self.assertNotIn("web-session-stop", self.agent._active_stream_tasks)

    def test_stop_requires_a_configured_api_key(self):
        response = self.client.post("/chat/some-session/stop")
        self.assertEqual(response.status_code, 401)


class WebServiceArtifactRouteTest(unittest.TestCase):
    """GET /artifacts/<name> -- read-only access to output/process_data.json
    /output/design_data.json for the web client's "Process / Design" tab.
    process_toolkit.paths.OUTPUT_DIR is patched to an isolated tmp dir for
    every test here so these don't depend on (or disturb) this checkout's
    own real output/ directory, whose contents vary run to run."""

    API_KEY = "test-web-api-key"

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")
        cls.agent = importlib.import_module("process_agents.common.agent")

    def setUp(self):
        self.properties = {"webApiKey": self.API_KEY, "webRateLimitPerMinute": 100}
        self.property_patch = patch.object(
            self.agent,
            "getProperty",
            side_effect=lambda name, section="SETTINGS", default=None: self.properties.get(
                name, default
            ),
        )
        self.property_patch.start()
        self.addCleanup(self.property_patch.stop)
        self.display_patch = patch.object(self.agent, "display_text")
        self.display_patch.start()
        self.addCleanup(self.display_patch.stop)

        with self.agent._web_rate_limit_lock:
            self.agent._web_rate_limit_state.clear()

        self.tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp_dir.cleanup)
        self.output_dir = os.path.join(self.tmp_dir.name, "output")
        os.makedirs(self.output_dir)
        self.project_root_patch = patch.object(toolkit_paths, "OUTPUT_DIR", self.output_dir)
        self.project_root_patch.start()
        self.addCleanup(self.project_root_patch.stop)

        self.client = self.agent.build_web_app(https=False).test_client()

    def _authorized_headers(self):
        return {"X-API-Key": self.API_KEY}

    def _write(self, filename, content):
        with open(os.path.join(self.output_dir, filename), "w", encoding="utf-8") as f:
            f.write(content)

    def test_returns_parsed_json_when_the_file_exists(self):
        self._write("process_data.json", '{"foo": "bar"}')
        response = self.client.get("/artifacts/process", headers=self._authorized_headers())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json(), {"status": "ok", "name": "process", "data": {"foo": "bar"}}
        )

    def test_design_artifact_name_maps_to_design_data_json(self):
        self._write("design_data.json", '{"doc": true}')
        response = self.client.get("/artifacts/design", headers=self._authorized_headers())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["data"], {"doc": True})

    def test_requirements_artifact_name_maps_to_requirements_summary_json(self):
        self._write("requirements_summary.json", '{"requirements_register": []}')
        response = self.client.get("/artifacts/requirements", headers=self._authorized_headers())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["data"], {"requirements_register": []})

    def test_proposal_response_artifact_name_maps_to_proposal_response_json(self):
        self._write("proposal_response.json", '{"compliance_matrix": []}')
        response = self.client.get("/artifacts/proposal_response", headers=self._authorized_headers())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["data"], {"compliance_matrix": []})

    def test_portfolio_backlog_artifact_name_maps_to_backlog_json(self):
        self._write("portfolio_backlog.json", '{"epics": []}')
        response = self.client.get("/artifacts/portfolio_backlog", headers=self._authorized_headers())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["data"], {"epics": []})

    def test_test_specification_artifact_name_maps_to_test_specification_json(self):
        self._write("test_specification.json", '{"test_cases": []}')
        response = self.client.get(
            "/artifacts/test_specification", headers=self._authorized_headers()
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["data"], {"test_cases": []})

    def test_cloudarch_artifact_name_maps_to_cloudarch_drawio_xml_and_returns_raw_text(self):
        self._write("cloudarch_drawio.xml", "<mxfile><diagram>stuff</diagram></mxfile>")
        response = self.client.get("/artifacts/cloudarch", headers=self._authorized_headers())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json(),
            {"status": "ok", "name": "cloudarch", "data": "<mxfile><diagram>stuff</diagram></mxfile>"},
        )

    def test_process_flow_vsdx_artifact_name_returns_a_parsed_graph(self):
        from process_toolkit.docgen.vsdx_export import _build_vsdx, PROCESS_FLOW_VSDX_FILENAME

        out_path = os.path.join(self.output_dir, PROCESS_FLOW_VSDX_FILENAME)
        _build_vsdx([("A", "B")], {}, {"A": "A", "B": "B"}, "Process", "Fixture", out_path)

        response = self.client.get("/artifacts/process_flow_vsdx", headers=self._authorized_headers())
        self.assertEqual(response.status_code, 200)
        data = response.get_json()["data"]
        self.assertEqual({v["label"] for v in data["vertices"]}, {"A", "B"})
        self.assertEqual(len(data["edges"]), 1)

    def test_portfolio_backlog_project_plan_artifact_name_returns_parsed_tasks(self):
        from process_interface.docgen.project_plan_export import build_portfolio_backlog_project_plan
        from process_interface.portfolio_backlog.portfolio_backlog import save_portfolio_backlog

        priority = {"user_business_value": 5, "time_criticality": 3, "risk_reduction": 2}
        save_portfolio_backlog({
            "name": "Fixture Backlog", "summary": "s", "source_name": "x", "source_artifact": "design",
            "epics": [{
                "id": "EPIC-1", "title": "Epic", "description": "d",
                "traces_to": ["REQ-1"], "priority_components": priority, "job_size": 3,
                "features": [{
                    "id": "FEAT-1", "title": "Feature", "description": "d",
                    "traces_to": ["REQ-1"], "priority_components": priority, "job_size": 3,
                    "stories": [{
                        "id": "STORY-1", "title": "Story", "description": "d",
                        "traces_to": ["REQ-1"], "priority_components": priority, "job_size": 3,
                        "acceptance_criteria": ["works"],
                    }],
                }],
            }],
        })
        build_portfolio_backlog_project_plan()

        response = self.client.get(
            "/artifacts/portfolio_backlog_project_plan", headers=self._authorized_headers()
        )
        self.assertEqual(response.status_code, 200)
        data = response.get_json()["data"]
        tasks = data["tasks"]
        self.assertEqual({t["name"] for t in tasks}, {"Fixture Backlog", "Epic", "Feature", "Story"})
        self.assertIn("resources", data)
        self.assertIn("assignments", data)
        self.assertGreater(len(data["resources"]), 0)
        self.assertGreater(len(data["assignments"]), 0)
        story_task = next(t for t in tasks if t["name"] == "Story")
        self.assertGreater(len(story_task["resources"]), 0)

    def test_pert_cpm_names_are_not_viewable_via_the_json_route(self):
        # The PERT/CPM diagrams are real PNG images, not text/JSON -- they
        # have no entry in this route's dispatch at all (unlike every other
        # artifact kind), only their own /download route. Confirms that's
        # a clean 400 ("unknown name"), not a confusing attempt to read
        # binary bytes as JSON/text.
        for name in ("portfolio_backlog_pert_cpm", "proposal_response_pert_cpm"):
            response = self.client.get(f"/artifacts/{name}", headers=self._authorized_headers())
            self.assertEqual(response.status_code, 400, name)

    def test_graph_and_task_list_artifact_names_404_when_not_yet_exported(self):
        for name in (
            "process_flow_vsdx", "design_flow_vsdx", "cloudarch_vsdx",
            "portfolio_backlog_project_plan", "proposal_response_project_plan",
        ):
            response = self.client.get(f"/artifacts/{name}", headers=self._authorized_headers())
            self.assertEqual(response.status_code, 404, name)

    def test_404_when_the_file_has_not_been_generated_yet(self):
        response = self.client.get("/artifacts/process", headers=self._authorized_headers())
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.get_json()["status"], "error")

    def test_400_for_an_unrecognized_artifact_name(self):
        response = self.client.get("/artifacts/bogus", headers=self._authorized_headers())
        self.assertEqual(response.status_code, 400)

    def test_500_for_unparseable_json_on_disk(self):
        self._write("process_data.json", "{not valid json")
        response = self.client.get("/artifacts/process", headers=self._authorized_headers())
        self.assertEqual(response.status_code, 500)

    def test_requires_a_configured_api_key(self):
        self._write("process_data.json", "{}")
        response = self.client.get("/artifacts/process")
        self.assertEqual(response.status_code, 401)

    def test_a_session_scoped_file_is_found_via_the_session_id_query_param(self):
        # Regression test: the web client tracks its own session id in JS
        # state and passes it explicitly as a query parameter on every GET
        # /artifacts/* request (it does not rely on the session cookie at
        # all -- this server's own CORS handling never sets
        # Access-Control-Allow-Credentials, so a cross-origin fetch(), the
        # web client's typical deployment, never sends or receives it
        # regardless). A file written under a session's own
        # output/<session_id>/ directory must be reachable via
        # ?session_id=<id>, not just the (unreliable, for this client)
        # cookie. Same contract as the neuro-san port's own identical test.
        with toolkit_paths.use_session("a-session-id"):
            session_output_dir = os.path.join(self.output_dir, "a-session-id")
            os.makedirs(session_output_dir, exist_ok=True)
            with open(os.path.join(session_output_dir, "process_data.json"), "w", encoding="utf-8") as f:
                f.write('{"process_name": "Vendor Onboarding"}')

        response_without = self.client.get("/artifacts/process", headers=self._authorized_headers())
        self.assertEqual(response_without.status_code, 404)

        response_with = self.client.get(
            "/artifacts/process?session_id=a-session-id", headers=self._authorized_headers()
        )
        self.assertEqual(response_with.status_code, 200)
        self.assertEqual(response_with.get_json()["data"], {"process_name": "Vendor Onboarding"})


class WebServiceProcessDesignJsonDownloadRouteTest(unittest.TestCase):
    """GET /artifacts/process/download and GET /artifacts/design/download --
    real raw-file downloads of process_data.json/design_data.json (as
    opposed to WebServiceArtifactRouteTest's JSON-wrapped reads above), so a
    user can save their current process/design and later re-attach the
    exact same file to resume work -- see Process_Import_Agent/
    Design_Import_Agent's own instructions for the upload side. Mirrors
    download_cloudarch's own existing test coverage. Same contract as the
    neuro-san port's own identical test class."""

    API_KEY = "test-web-api-key"

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")
        cls.agent = importlib.import_module("process_agents.common.agent")

    def setUp(self):
        self.properties = {"webApiKey": self.API_KEY, "webRateLimitPerMinute": 100}
        self.property_patch = patch.object(
            self.agent,
            "getProperty",
            side_effect=lambda name, section="SETTINGS", default=None: self.properties.get(
                name, default
            ),
        )
        self.property_patch.start()
        self.addCleanup(self.property_patch.stop)
        self.display_patch = patch.object(self.agent, "display_text")
        self.display_patch.start()
        self.addCleanup(self.display_patch.stop)

        with self.agent._web_rate_limit_lock:
            self.agent._web_rate_limit_state.clear()

        self.tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp_dir.cleanup)
        self.output_dir = os.path.join(self.tmp_dir.name, "output")
        os.makedirs(self.output_dir)
        self.project_root_patch = patch.object(toolkit_paths, "OUTPUT_DIR", self.output_dir)
        self.project_root_patch.start()
        self.addCleanup(self.project_root_patch.stop)

        self.client = self.agent.build_web_app(https=False).test_client()

    def _authorized_headers(self):
        return {"X-API-Key": self.API_KEY}

    def _write(self, filename, content):
        with open(os.path.join(self.output_dir, filename), "w", encoding="utf-8") as f:
            f.write(content)

    def test_downloads_process_data_json_as_a_real_attachment(self):
        self._write("process_data.json", '{"process_name": "Vendor Onboarding"}')
        response = self.client.get("/artifacts/process/download", headers=self._authorized_headers())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b'{"process_name": "Vendor Onboarding"}')
        self.assertIn("process_data.json", response.headers.get("Content-Disposition", ""))

    def test_downloads_design_data_json_as_a_real_attachment(self):
        self._write("design_data.json", '{"document_metadata": {}}')
        response = self.client.get("/artifacts/design/download", headers=self._authorized_headers())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b'{"document_metadata": {}}')
        self.assertIn("design_data.json", response.headers.get("Content-Disposition", ""))

    def test_downloads_requirements_summary_json_as_a_real_attachment(self):
        self._write("requirements_summary.json", '{"requirements_register": []}')
        response = self.client.get(
            "/artifacts/requirements/download", headers=self._authorized_headers()
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b'{"requirements_register": []}')
        self.assertIn("requirements_summary.json", response.headers.get("Content-Disposition", ""))

    def test_downloads_proposal_response_json_as_a_real_attachment(self):
        self._write("proposal_response.json", '{"compliance_matrix": []}')
        response = self.client.get(
            "/artifacts/proposal_response/download", headers=self._authorized_headers()
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b'{"compliance_matrix": []}')
        self.assertIn("proposal_response.json", response.headers.get("Content-Disposition", ""))

    def test_downloads_portfolio_backlog_json_as_a_real_attachment(self):
        self._write("portfolio_backlog.json", '{"epics": []}')
        response = self.client.get(
            "/artifacts/portfolio_backlog/download", headers=self._authorized_headers()
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b'{"epics": []}')
        self.assertIn("portfolio_backlog.json", response.headers.get("Content-Disposition", ""))

    def test_downloads_test_specification_json_as_a_real_attachment(self):
        self._write("test_specification.json", '{"test_cases": []}')
        response = self.client.get(
            "/artifacts/test_specification/download", headers=self._authorized_headers()
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b'{"test_cases": []}')
        self.assertIn("test_specification.json", response.headers.get("Content-Disposition", ""))

    def test_downloads_portfolio_backlog_workbook_as_an_xlsx_attachment(self):
        self._write("portfolio_backlog.xlsx", "workbook bytes")
        response = self.client.get(
            "/artifacts/portfolio_backlog_workbook/download",
            headers=self._authorized_headers(),
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b"workbook bytes")
        self.assertEqual(
            response.mimetype,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.assertIn("portfolio_backlog.xlsx", response.headers.get("Content-Disposition", ""))

    def test_downloads_process_flow_vsdx_as_a_real_attachment(self):
        self._write("process_flow.vsdx", "vsdx bytes")
        response = self.client.get(
            "/artifacts/process_flow_vsdx/download", headers=self._authorized_headers()
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b"vsdx bytes")
        self.assertEqual(response.mimetype, "application/vnd.ms-visio.drawing.main+xml")
        self.assertIn("process_flow.vsdx", response.headers.get("Content-Disposition", ""))

    def test_downloads_design_flow_vsdx_as_a_real_attachment(self):
        self._write("design_flow.vsdx", "vsdx bytes")
        response = self.client.get(
            "/artifacts/design_flow_vsdx/download", headers=self._authorized_headers()
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b"vsdx bytes")
        self.assertIn("design_flow.vsdx", response.headers.get("Content-Disposition", ""))

    def test_downloads_cloudarch_vsdx_as_a_real_attachment(self):
        self._write("cloudarch_architecture.vsdx", "vsdx bytes")
        response = self.client.get(
            "/artifacts/cloudarch_vsdx/download", headers=self._authorized_headers()
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b"vsdx bytes")
        self.assertIn("cloudarch_architecture.vsdx", response.headers.get("Content-Disposition", ""))

    def test_vsdx_routes_404_when_not_yet_exported(self):
        self.assertEqual(
            self.client.get("/artifacts/process_flow_vsdx/download", headers=self._authorized_headers()).status_code,
            404,
        )
        self.assertEqual(
            self.client.get("/artifacts/design_flow_vsdx/download", headers=self._authorized_headers()).status_code,
            404,
        )
        self.assertEqual(
            self.client.get("/artifacts/cloudarch_vsdx/download", headers=self._authorized_headers()).status_code,
            404,
        )

    def test_downloads_portfolio_backlog_project_plan_as_a_real_attachment(self):
        self._write("portfolio_backlog_project_plan.xml", "<Project/>")
        response = self.client.get(
            "/artifacts/portfolio_backlog_project_plan/download", headers=self._authorized_headers()
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b"<Project/>")
        self.assertEqual(response.mimetype, "application/xml")
        self.assertIn("portfolio_backlog_project_plan.xml", response.headers.get("Content-Disposition", ""))

    def test_downloads_proposal_response_project_plan_as_a_real_attachment(self):
        self._write("proposal_response_project_plan.xml", "<Project/>")
        response = self.client.get(
            "/artifacts/proposal_response_project_plan/download", headers=self._authorized_headers()
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b"<Project/>")
        self.assertIn("proposal_response_project_plan.xml", response.headers.get("Content-Disposition", ""))

    def test_project_plan_routes_404_when_not_yet_exported(self):
        self.assertEqual(
            self.client.get(
                "/artifacts/portfolio_backlog_project_plan/download", headers=self._authorized_headers()
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                "/artifacts/proposal_response_project_plan/download", headers=self._authorized_headers()
            ).status_code,
            404,
        )

    def test_downloads_portfolio_backlog_pert_cpm_as_a_real_attachment(self):
        self._write("portfolio_backlog_pert_cpm.png", "png bytes")
        response = self.client.get(
            "/artifacts/portfolio_backlog_pert_cpm/download", headers=self._authorized_headers()
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b"png bytes")
        self.assertEqual(response.mimetype, "image/png")
        self.assertIn("portfolio_backlog_pert_cpm.png", response.headers.get("Content-Disposition", ""))

    def test_downloads_proposal_response_pert_cpm_as_a_real_attachment(self):
        self._write("proposal_response_pert_cpm.png", "png bytes")
        response = self.client.get(
            "/artifacts/proposal_response_pert_cpm/download", headers=self._authorized_headers()
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b"png bytes")
        self.assertIn("proposal_response_pert_cpm.png", response.headers.get("Content-Disposition", ""))

    def test_pert_cpm_routes_404_when_not_yet_exported(self):
        self.assertEqual(
            self.client.get(
                "/artifacts/portfolio_backlog_pert_cpm/download", headers=self._authorized_headers()
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                "/artifacts/proposal_response_pert_cpm/download", headers=self._authorized_headers()
            ).status_code,
            404,
        )

    def test_404s_when_not_yet_generated(self):
        response = self.client.get("/artifacts/process/download", headers=self._authorized_headers())
        self.assertEqual(response.status_code, 404)

    def test_400_for_an_unrecognized_artifact_name(self):
        response = self.client.get("/artifacts/bogus/download", headers=self._authorized_headers())
        self.assertEqual(response.status_code, 400)

    def test_cloudarch_download_still_resolves_correctly_alongside_the_new_route(self):
        self._write("cloudarch_drawio.xml", "<mxfile></mxfile>")
        response = self.client.get("/artifacts/cloudarch/download", headers=self._authorized_headers())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b"<mxfile></mxfile>")

    def test_requires_a_configured_api_key(self):
        self._write("process_data.json", "{}")
        response = self.client.get("/artifacts/process/download")
        self.assertEqual(response.status_code, 401)


class WebServiceDocumentDownloadRouteTest(unittest.TestCase):
    """GET /artifacts/documents (list), GET /artifacts/documents/<filename>/
    download, and GET /artifacts/cloudarch/download -- real file downloads
    for the web client's download buttons, as opposed to
    WebServiceArtifactRouteTest's JSON-wrapped reads above. Developed in
    tandem with the neuro-san port's own TestDocumentDownloadRoutes.

    download_cloudarch, list_documents/download_document, and
    download_artifact's own tool all now resolve output/ the same way --
    via process_toolkit.paths.output_dir() -- so one patch of
    toolkit_paths.OUTPUT_DIR to an isolated tmp dir is enough for every
    route in this class to agree on where output/ actually is."""

    API_KEY = "test-web-api-key"

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")
        cls.agent = importlib.import_module("process_agents.common.agent")

    def setUp(self):
        self.properties = {"webApiKey": self.API_KEY, "webRateLimitPerMinute": 100}
        self.property_patch = patch.object(
            self.agent,
            "getProperty",
            side_effect=lambda name, section="SETTINGS", default=None: self.properties.get(
                name, default
            ),
        )
        self.property_patch.start()
        self.addCleanup(self.property_patch.stop)
        self.display_patch = patch.object(self.agent, "display_text")
        self.display_patch.start()
        self.addCleanup(self.display_patch.stop)

        with self.agent._web_rate_limit_lock:
            self.agent._web_rate_limit_state.clear()

        self.tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp_dir.cleanup)
        self.output_dir = os.path.join(self.tmp_dir.name, "output")
        os.makedirs(self.output_dir)

        self.project_root_patch = patch.object(toolkit_paths, "OUTPUT_DIR", self.output_dir)
        self.project_root_patch.start()
        self.addCleanup(self.project_root_patch.stop)

        self.client = self.agent.build_web_app(https=False).test_client()

    def _authorized_headers(self):
        return {"X-API-Key": self.API_KEY}

    def _write(self, filename, content):
        path = os.path.join(self.output_dir, filename)
        if isinstance(content, bytes):
            with open(path, "wb") as f:
                f.write(content)
        else:
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)

    def test_list_documents_returns_only_docx_files(self):
        self._write("Vendor_Onboarding.docx", b"fake docx")
        self._write("process_data.json", "{}")
        self._write("cloudarch_drawio.xml", "<mxfile></mxfile>")

        response = self.client.get("/artifacts/documents", headers=self._authorized_headers())

        self.assertEqual(response.status_code, 200)
        docs = response.get_json()["documents"]
        self.assertEqual([d["filename"] for d in docs], ["Vendor_Onboarding.docx"])
        self.assertEqual(docs[0]["size_bytes"], len(b"fake docx"))

    def test_list_documents_also_returns_pptx_and_xlsx_sorted_by_recency(self):
        # .pptx (executive decks) and .xlsx (e.g. FinOps/ITSM Maturity
        # questionnaire workbooks) are real pipeline deliverables, not
        # just .docx -- they must show up in the same combined list,
        # most-recently-modified first, with non-document files (.json/
        # .xml) still excluded.
        self._write("process_data.json", "{}")
        self._write("cloudarch_drawio.xml", "<mxfile></mxfile>")
        self._write("Oldest.docx", b"old")
        oldest_path = os.path.join(self.output_dir, "Oldest.docx")
        os.utime(oldest_path, (1_700_000_000, 1_700_000_000))
        self._write("Middle_Deck.pptx", b"deck bytes")
        middle_path = os.path.join(self.output_dir, "Middle_Deck.pptx")
        os.utime(middle_path, (1_700_000_100, 1_700_000_100))
        self._write("Newest_Questionnaire.xlsx", b"workbook bytes")
        newest_path = os.path.join(self.output_dir, "Newest_Questionnaire.xlsx")
        os.utime(newest_path, (1_700_000_200, 1_700_000_200))

        response = self.client.get("/artifacts/documents", headers=self._authorized_headers())

        self.assertEqual(response.status_code, 200)
        docs = response.get_json()["documents"]
        self.assertEqual(
            [d["filename"] for d in docs],
            ["Newest_Questionnaire.xlsx", "Middle_Deck.pptx", "Oldest.docx"],
        )

    def test_list_documents_is_empty_list_not_error_when_none_exist(self):
        response = self.client.get("/artifacts/documents", headers=self._authorized_headers())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["documents"], [])

    def test_download_document_returns_the_real_bytes_as_an_attachment(self):
        self._write("Vendor_Onboarding.docx", b"fake docx bytes")

        response = self.client.get(
            "/artifacts/documents/Vendor_Onboarding.docx/download", headers=self._authorized_headers()
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b"fake docx bytes")
        self.assertIn("Vendor_Onboarding.docx", response.headers.get("Content-Disposition", ""))

    def test_download_document_404s_for_an_unknown_filename(self):
        response = self.client.get(
            "/artifacts/documents/Nonexistent.docx/download", headers=self._authorized_headers()
        )
        self.assertEqual(response.status_code, 404)

    def test_download_document_rejects_a_path_traversal_attempt(self):
        secret = os.path.join(self.tmp_dir.name, "secret.txt")
        with open(secret, "w", encoding="utf-8") as f:
            f.write("do not leak me")
        self._write("real.docx", b"ok")

        response = self.client.get(
            "/artifacts/documents/..%2Fsecret.txt/download", headers=self._authorized_headers()
        )
        self.assertEqual(response.status_code, 404)

    def test_download_document_rejects_a_non_docx_file_even_if_present_in_output(self):
        self._write("process_data.json", "{}")
        response = self.client.get(
            "/artifacts/documents/process_data.json/download", headers=self._authorized_headers()
        )
        self.assertEqual(response.status_code, 404)

    def test_download_document_returns_pptx_and_xlsx_with_correct_mimetype(self):
        self._write("FinOps_Deck.pptx", b"fake pptx bytes")
        self._write("FinOps_Questionnaire.xlsx", b"fake xlsx bytes")

        pptx_response = self.client.get(
            "/artifacts/documents/FinOps_Deck.pptx/download", headers=self._authorized_headers()
        )
        self.assertEqual(pptx_response.status_code, 200)
        self.assertEqual(pptx_response.data, b"fake pptx bytes")
        self.assertEqual(
            pptx_response.content_type,
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        )

        xlsx_response = self.client.get(
            "/artifacts/documents/FinOps_Questionnaire.xlsx/download", headers=self._authorized_headers()
        )
        self.assertEqual(xlsx_response.status_code, 200)
        self.assertEqual(xlsx_response.data, b"fake xlsx bytes")
        self.assertEqual(
            xlsx_response.content_type,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    def test_list_and_download_documents_includes_project_plan_xml_and_pert_png(self):
        self._write("portfolio_backlog.xlsx", b"fake xlsx")
        self._write("portfolio_backlog_project_plan.xml", b"<Project/>")
        self._write("portfolio_backlog_pert_cpm.png", b"\x89PNG\r\n")
        self._write("cloudarch_drawio.xml", b"<mxfile/>")
        self._write("process_data.json", b"{}")

        listed = self.client.get("/artifacts/documents", headers=self._authorized_headers())
        self.assertEqual(listed.status_code, 200)
        names = {d["filename"] for d in listed.get_json()["documents"]}
        self.assertEqual(
            names,
            {"portfolio_backlog.xlsx", "portfolio_backlog_project_plan.xml", "portfolio_backlog_pert_cpm.png"},
        )

        xml_resp = self.client.get(
            "/artifacts/documents/portfolio_backlog_project_plan.xml/download",
            headers=self._authorized_headers(),
        )
        self.assertEqual(xml_resp.status_code, 200)
        self.assertEqual(xml_resp.data, b"<Project/>")
        self.assertIn("xml", xml_resp.content_type)

        png_resp = self.client.get(
            "/artifacts/documents/portfolio_backlog_pert_cpm.png/download",
            headers=self._authorized_headers(),
        )
        self.assertEqual(png_resp.status_code, 200)
        self.assertEqual(png_resp.data, b"\x89PNG\r\n")
        self.assertEqual(png_resp.content_type, "image/png")

        # cloudarch_drawio.xml remains excluded from /artifacts/documents
        self.assertEqual(
            self.client.get(
                "/artifacts/documents/cloudarch_drawio.xml/download",
                headers=self._authorized_headers(),
            ).status_code,
            404,
        )

    def test_download_cloudarch_returns_the_real_xml_bytes(self):
        self._write("cloudarch_drawio.xml", "<mxfile>hi</mxfile>")

        response = self.client.get("/artifacts/cloudarch/download", headers=self._authorized_headers())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b"<mxfile>hi</mxfile>")
        self.assertIn("cloudarch_drawio.xml", response.headers.get("Content-Disposition", ""))

    def test_download_cloudarch_404s_when_not_yet_generated(self):
        response = self.client.get("/artifacts/cloudarch/download", headers=self._authorized_headers())
        self.assertEqual(response.status_code, 404)

    def test_downloads_require_a_configured_api_key(self):
        self._write("Vendor_Onboarding.docx", b"ok")
        self._write("cloudarch_drawio.xml", "<mxfile></mxfile>")
        self.assertEqual(self.client.get("/artifacts/documents").status_code, 401)
        self.assertEqual(
            self.client.get("/artifacts/documents/Vendor_Onboarding.docx/download").status_code, 401
        )
        self.assertEqual(self.client.get("/artifacts/cloudarch/download").status_code, 401)

    def test_list_and_download_resolve_a_session_scoped_document_via_query_param(self):
        # Regression test -- see WebServiceArtifactRouteTest's identically-
        # named test for the full rationale (the web client passes
        # session_id as a query param, not via the cookie, on every GET
        # /artifacts/* call). Same contract as the neuro-san port's own
        # identical test.
        with toolkit_paths.use_session("doc-session"):
            session_output_dir = os.path.join(self.output_dir, "doc-session")
            os.makedirs(session_output_dir, exist_ok=True)
            with open(os.path.join(session_output_dir, "Vendor_Onboarding.docx"), "wb") as f:
                f.write(b"session-scoped docx bytes")

        listed_without = self.client.get("/artifacts/documents", headers=self._authorized_headers())
        self.assertEqual(listed_without.get_json()["documents"], [])

        listed_with = self.client.get(
            "/artifacts/documents?session_id=doc-session", headers=self._authorized_headers()
        )
        self.assertEqual([d["filename"] for d in listed_with.get_json()["documents"]], ["Vendor_Onboarding.docx"])

        download_without = self.client.get(
            "/artifacts/documents/Vendor_Onboarding.docx/download", headers=self._authorized_headers()
        )
        self.assertEqual(download_without.status_code, 404)

        download_with = self.client.get(
            "/artifacts/documents/Vendor_Onboarding.docx/download?session_id=doc-session",
            headers=self._authorized_headers(),
        )
        self.assertEqual(download_with.status_code, 200)
        self.assertEqual(download_with.data, b"session-scoped docx bytes")


class WebServiceSessionOutputIsolationTest(unittest.TestCase):
    """Multi-session output isolation: _run_chat_turn (POST /chat) and
    chat_stream's own run() (POST /chat/stream) must each scope every file
    a turn writes to that session's own output/<session_id>/ directory via
    paths.use_session(), and DELETE /chat/<session_id> must remove that
    directory immediately rather than waiting for the next purge sweep.

    Exercises _run_chat_turn/chat_stream's ACTUAL bodies (not a mock that
    bypasses them, as WebServiceRequestControlsTest/WebServiceChatStreamTest
    do for routing-focused tests) by faking only _web_runner.run_async
    itself -- the lowest-level seam -- with a fake turn that performs a
    real file write via process_toolkit.paths, exactly as a real pipeline
    tool would."""

    API_KEY = "test-web-api-key"

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")
        cls.agent = importlib.import_module("process_agents.common.agent")

    def setUp(self):
        self.properties = {"webApiKey": self.API_KEY, "webRateLimitPerMinute": 100}
        self.property_patch = patch.object(
            self.agent,
            "getProperty",
            side_effect=lambda name, section="SETTINGS", default=None: self.properties.get(
                name, default
            ),
        )
        self.property_patch.start()
        self.addCleanup(self.property_patch.stop)
        self.display_patch = patch.object(self.agent, "display_text")
        self.display_patch.start()
        self.addCleanup(self.display_patch.stop)

        with self.agent._web_rate_limit_lock:
            self.agent._web_rate_limit_state.clear()
        with self.agent._web_sessions_lock:
            self.agent._web_sessions.clear()
            self.agent._active_web_sessions.clear()

    def _authorized_headers(self):
        return {"X-API-Key": self.API_KEY}

    @staticmethod
    def _final_event(text):
        return SimpleNamespace(
            partial=False,
            usage_metadata=None,
            content=SimpleNamespace(parts=[SimpleNamespace(text=text)]),
            is_final_response=lambda: True,
        )

    @staticmethod
    def _bundled_function_call_event(text, function_name, author=None):
        # A real event shape ADK can produce: a model turn that both
        # comments in natural language AND invokes a required tool in
        # the SAME event -- is_final_response() is False here (ADK's own
        # formula excludes any function-call-bearing event), matching
        # google.adk.events.event.Event.is_final_response exactly, even
        # though `text` is genuine, substantive, user-facing content.
        return SimpleNamespace(
            partial=False,
            usage_metadata=None,
            author=author,
            content=SimpleNamespace(parts=[
                SimpleNamespace(text=text, function_call=None),
                SimpleNamespace(text=None, function_call=SimpleNamespace(name=function_name)),
            ]),
            is_final_response=lambda: False,
            get_function_calls=lambda: [SimpleNamespace(name=function_name)],
        )

    @staticmethod
    def _silent_final_event(author=None):
        # A trailing agent (e.g. Unmute_Agent) whose own instructions are
        # to produce no visible output -- is_final_response() is True,
        # but there is no real text here at all.
        return SimpleNamespace(
            partial=False,
            usage_metadata=None,
            author=author,
            content=SimpleNamespace(parts=[SimpleNamespace(text="", function_call=None)]),
            is_final_response=lambda: True,
            get_function_calls=lambda: [],
        )

    def _fake_get_or_create_web_session(self, ids_by_call):
        calls = {"n": 0}

        async def _fake(existing_session_id):
            web_session_id, user_id, adk_session_id = ids_by_call[calls["n"]]
            calls["n"] += 1
            return web_session_id, user_id, adk_session_id

        return _fake

    def test_two_chat_sessions_write_to_different_output_directories(self):
        async def fake_run_async(user_id, session_id, new_message, run_config):
            # Writes a real file through process_toolkit.paths, exactly
            # like a real pipeline tool does -- this only lands under the
            # right session_id if _run_chat_turn's own use_session()
            # wrapping is actually active while this runs.
            path = toolkit_paths.output_path("process_data.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write(f"data for {session_id}")
            yield self._final_event(path)

        get_session = self._fake_get_or_create_web_session([
            ("web-session-a", "user-a", "adk-session-a"),
            ("web-session-b", "user-b", "adk-session-b"),
        ])

        with patch.object(self.agent, "_get_or_create_web_session", get_session), patch.object(
            self.agent, "_web_runner", SimpleNamespace(run_async=fake_run_async)
        ):
            client_a = self.agent.build_web_app(https=False).test_client()
            client_b = self.agent.build_web_app(https=False).test_client()
            resp_a = client_a.post("/chat", json={"query": "q"}, headers=self._authorized_headers())
            resp_b = client_b.post("/chat", json={"query": "q"}, headers=self._authorized_headers())

        self.assertEqual(resp_a.status_code, 200)
        self.assertEqual(resp_b.status_code, 200)
        path_a = resp_a.get_json()["response"]
        path_b = resp_b.get_json()["response"]
        self.assertNotEqual(path_a, path_b)
        self.assertIn("web-session-a", path_a)
        self.assertIn("web-session-b", path_b)
        with open(path_a, encoding="utf-8") as f:
            self.assertEqual(f.read(), "data for adk-session-a")
        with open(path_b, encoding="utf-8") as f:
            self.assertEqual(f.read(), "data for adk-session-b")

    def test_chat_stream_turn_writes_under_the_correct_session_despite_the_bare_thread(self):
        # Regression test for the confirmed bare-threading.Thread context-
        # propagation gap in chat_stream's own generate()/run(): a bare
        # thread does NOT copy the caller's contextvars.Context the way
        # asyncio.to_thread/loop.create_task do, so use_session() must be
        # entered explicitly inside run() itself (see agent.py's own
        # comment at that call site). This would fail with the file
        # landing in flat output/ instead if that fix were ever reverted.
        async def fake_run_async(user_id, session_id, new_message, run_config):
            path = toolkit_paths.output_path("process_data.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write("streamed data")
            yield SimpleNamespace(
                partial=False,
                usage_metadata=None,
                content=SimpleNamespace(parts=[SimpleNamespace(text=None, function_call=None)]),
                is_final_response=lambda: True,
                author="root_agent",
                get_function_calls=lambda: [],
            )

        get_session = AsyncMock(return_value=("web-session-stream", "user-1", "adk-session-1"))

        with patch.object(self.agent, "_get_or_create_web_session", get_session), patch.object(
            self.agent, "_web_runner", SimpleNamespace(run_async=fake_run_async)
        ):
            client = self.agent.build_web_app(https=False).test_client()
            response = client.post(
                "/chat/stream", json={"query": "q"}, headers=self._authorized_headers()
            )

        self.assertEqual(response.status_code, 200)
        response.get_data()  # drains generate(), waiting for the background thread to finish

        expected_path = os.path.join(toolkit_paths.OUTPUT_DIR, "web-session-stream", "process_data.json")
        self.assertTrue(os.path.isfile(expected_path), f"expected {expected_path} to exist")
        with open(expected_path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "streamed data")

    @staticmethod
    def _parse_sse(body):
        return [
            json.loads(line[len("data: "):])
            for line in body.strip().split("\n\n")
            if line.startswith("data: ")
        ]

    def test_chat_preserves_text_bundled_with_a_mandatory_tool_call(self):
        # Regression test: a sub-agent (e.g. Proposal_Response_Agent) can
        # emit a single event carrying BOTH real narrative text AND a
        # function_call (e.g. its own mandatory save_proposal_response
        # call) -- ADK's own is_final_response() is False for that event
        # regardless of the text, since get_function_calls() is non-
        # empty. _run_chat_turn used to gate purely on is_final_response(),
        # so that text was silently dropped, and if a LATER agent in the
        # pipeline (e.g. a silent-by-design Unmute_Agent) ever produced
        # its own is_final_response()==True event with empty text, the
        # user saw nothing at all even though a real answer was drafted.
        async def fake_run_async(user_id, session_id, new_message, run_config):
            yield self._bundled_function_call_event(
                "I have drafted a comprehensive response to the proposal.",
                "save_proposal_response",
            )
            yield self._silent_final_event(author="Unmute_Agent")

        get_session = self._fake_get_or_create_web_session([("web-session-c", "user-1", "adk-session-1")])

        with patch.object(self.agent, "_get_or_create_web_session", get_session), patch.object(
            self.agent, "_web_runner", SimpleNamespace(run_async=fake_run_async)
        ):
            client = self.agent.build_web_app(https=False).test_client()
            resp = client.post("/chat", json={"query": "q"}, headers=self._authorized_headers())

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            resp.get_json()["response"],
            "I have drafted a comprehensive response to the proposal.",
        )

    def test_chat_stream_preserves_text_bundled_with_a_mandatory_tool_call(self):
        # Same regression as above, for the streaming /chat/stream path
        # (_stream_chat_turn) -- its function_calls branch used to
        # `continue` immediately after posting a "Calling X" progress
        # note, without ever checking for accompanying real text in the
        # same event.
        async def fake_run_async(user_id, session_id, new_message, run_config):
            yield self._bundled_function_call_event(
                "I have drafted a comprehensive response to the proposal.",
                "save_proposal_response",
                author="Proposal_Response_Agent",
            )
            yield self._silent_final_event(author="Unmute_Agent")

        get_session = AsyncMock(return_value=("web-session-cs", "user-1", "adk-session-1"))

        with patch.object(self.agent, "_get_or_create_web_session", get_session), patch.object(
            self.agent, "_web_runner", SimpleNamespace(run_async=fake_run_async)
        ):
            client = self.agent.build_web_app(https=False).test_client()
            response = client.post(
                "/chat/stream", json={"query": "q"}, headers=self._authorized_headers()
            )

        self.assertEqual(response.status_code, 200)
        events = self._parse_sse(response.get_data(as_text=True))
        done_events = [e for e in events if e.get("status") == "done"]
        self.assertEqual(len(done_events), 1)
        self.assertEqual(
            done_events[0]["response"],
            "I have drafted a comprehensive response to the proposal.",
        )

    def test_delete_removes_the_sessions_output_directory_immediately(self):
        async def fake_run_async(user_id, session_id, new_message, run_config):
            with open(toolkit_paths.output_path("process_data.json"), "w", encoding="utf-8") as f:
                f.write("will be deleted")
            yield self._final_event("ok")

        get_session = self._fake_get_or_create_web_session([("web-session-del", "user-1", "adk-session-1")])

        with patch.object(self.agent, "_get_or_create_web_session", get_session), patch.object(
            self.agent, "_web_runner", SimpleNamespace(run_async=fake_run_async)
        ):
            client = self.agent.build_web_app(https=False).test_client()
            resp = client.post("/chat", json={"query": "q"}, headers=self._authorized_headers())

        self.assertEqual(resp.status_code, 200)
        session_dir = os.path.join(toolkit_paths.OUTPUT_DIR, "web-session-del")
        self.assertTrue(os.path.isdir(session_dir))

        client.delete("/chat/web-session-del", headers=self._authorized_headers())

        self.assertFalse(os.path.isdir(session_dir))


class WebServiceAgentInstructionsRouteTest(unittest.TestCase):
    """GET /agents/<name>/instructions -- read-only lookup of an agent's
    real ADK "instruction" text from root_agent's own live object tree,
    for the web client's Agent Network tab hover feature. Developed in
    tandem with the neuro-san port's own TestAgentInstructionsRoute."""

    API_KEY = "test-web-api-key"

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")
        cls.agent = importlib.import_module("process_agents.common.agent")

    def setUp(self):
        self.properties = {"webApiKey": self.API_KEY, "webRateLimitPerMinute": 100}
        self.property_patch = patch.object(
            self.agent,
            "getProperty",
            side_effect=lambda name, section="SETTINGS", default=None: self.properties.get(
                name, default
            ),
        )
        self.property_patch.start()
        self.addCleanup(self.property_patch.stop)
        self.display_patch = patch.object(self.agent, "display_text")
        self.display_patch.start()
        self.addCleanup(self.display_patch.stop)

        with self.agent._web_rate_limit_lock:
            self.agent._web_rate_limit_state.clear()

        self.client = self.agent.build_web_app(https=False).test_client()

    def _authorized_headers(self):
        return {"X-API-Key": self.API_KEY}

    def test_returns_the_root_orchestrators_own_instructions(self):
        response = self.client.get(
            "/agents/Process_Architect_Orchestrator/instructions", headers=self._authorized_headers()
        )
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["name"], "Process_Architect_Orchestrator")
        self.assertIsInstance(body["instructions"], str)
        self.assertGreater(len(body["instructions"]), 0)

    def test_returns_a_nested_pipeline_agents_own_instructions(self):
        response = self.client.get(
            "/agents/Analysis_Agent/instructions", headers=self._authorized_headers()
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["name"], "Analysis_Agent")

    def test_404_for_an_unknown_agent_name(self):
        response = self.client.get(
            "/agents/Nonexistent_Agent/instructions", headers=self._authorized_headers()
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.get_json()["status"], "error")

    def test_requires_a_configured_api_key(self):
        response = self.client.get("/agents/Process_Architect_Orchestrator/instructions")
        self.assertEqual(response.status_code, 401)


class UsageAccumulationTest(unittest.TestCase):
    """_accumulate_event_usage -- the Token Usage tab's per-turn token
    accounting. Callers (_run_chat_turn/_stream_chat_turn) only invoke this
    for NON-PARTIAL events -- ADK's own Runner only ever persists
    non-partial events into session history (see Runner._should_append_event
    in the installed google-adk package), so there is exactly one
    non-partial event per real model call and no risk of counting one
    streamed call's usage more than once; this function itself does no
    dedup of its own, it just adds whatever usage_metadata is present."""

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")
        cls.agent = importlib.import_module("process_agents.common.agent")

    @staticmethod
    def _event(prompt, candidates, total):
        usage = None
        if prompt is not None:
            usage = SimpleNamespace(
                prompt_token_count=prompt,
                candidates_token_count=candidates,
                total_token_count=total,
            )
        return SimpleNamespace(usage_metadata=usage)

    def test_events_with_no_usage_metadata_are_skipped(self):
        totals = self.agent._new_usage_totals()
        self.agent._accumulate_event_usage(self._event(None, None, None), totals)
        self.assertEqual(totals, {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0})

    def test_adds_one_events_usage_into_totals(self):
        totals = self.agent._new_usage_totals()
        self.agent._accumulate_event_usage(self._event(10, 5, 15), totals)
        self.assertEqual(
            totals, {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
        )

    def test_a_second_distinct_call_adds_to_the_running_total(self):
        totals = self.agent._new_usage_totals()
        # Two separate non-partial events -- e.g. one per sub-agent/tool-
        # using step in a multi-agent turn -- each contribute their own
        # usage; the running total is their sum.
        self.agent._accumulate_event_usage(self._event(10, 5, 15), totals)
        self.agent._accumulate_event_usage(self._event(20, 8, 28), totals)
        self.assertEqual(
            totals, {"prompt_tokens": 30, "completion_tokens": 13, "total_tokens": 43}
        )

    def test_events_without_usage_interleaved_are_simply_skipped(self):
        totals = self.agent._new_usage_totals()
        self.agent._accumulate_event_usage(self._event(10, 5, 15), totals)
        self.agent._accumulate_event_usage(self._event(None, None, None), totals)
        self.agent._accumulate_event_usage(self._event(10, 5, 15), totals)
        # Two REAL (non-partial, by the caller's own contract) events with
        # usage, plus one with none -- both real ones count.
        self.assertEqual(
            totals, {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30}
        )


class ParseAttachmentsTest(unittest.TestCase):
    """_parse_attachments -- validates/decodes POST /chat or /chat/stream's
    optional "files" field server-side, re-checking size/count even though
    the web client enforces the same limits before ever sending (a client
    is never a trusted boundary). Deliberately kept identical (same
    checks, same error wording) to the Neurosan port's own
    cli.py._parse_attachments -- see that file's own TestParseAttachments
    for the mirrored coverage."""

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")
        cls.agent = importlib.import_module("process_agents.common.agent")

    @staticmethod
    def _b64(raw: bytes) -> str:
        import base64
        return base64.b64encode(raw).decode("ascii")

    def test_absent_files_is_not_an_error(self):
        files, error = self.agent._parse_attachments({})
        self.assertEqual(files, [])
        self.assertIsNone(error)

    def test_decodes_a_valid_file(self):
        payload = {"files": [{"name": "notes.txt", "mime_type": "text/plain", "data_base64": self._b64(b"hello")}]}
        files, error = self.agent._parse_attachments(payload)
        self.assertIsNone(error)
        self.assertEqual(files, [{"name": "notes.txt", "mime_type": "text/plain", "data": b"hello"}])

    def test_files_not_a_list_is_rejected(self):
        files, error = self.agent._parse_attachments({"files": "not-a-list"})
        self.assertIsNone(files)
        self.assertIn("must be a list", error)

    def test_too_many_files_is_rejected(self):
        entry = {"name": "x.txt", "mime_type": "text/plain", "data_base64": self._b64(b"x")}
        payload = {"files": [entry] * (self.agent.ATTACHMENT_MAX_FILES + 1)}
        files, error = self.agent._parse_attachments(payload)
        self.assertIsNone(files)
        self.assertIn("Too many", error)

    def test_entry_missing_mime_type_is_rejected(self):
        payload = {"files": [{"name": "x.txt", "data_base64": self._b64(b"x")}]}
        files, error = self.agent._parse_attachments(payload)
        self.assertIsNone(files)
        self.assertIn("mime_type", error)

    def test_invalid_base64_is_rejected(self):
        payload = {"files": [{"name": "x.txt", "mime_type": "text/plain", "data_base64": "not valid base64!!"}]}
        files, error = self.agent._parse_attachments(payload)
        self.assertIsNone(files)
        self.assertIn("invalid base64", error)

    def test_oversized_file_is_rejected(self):
        oversized = self._b64(b"x" * (self.agent.ATTACHMENT_MAX_BYTES + 1))
        payload = {"files": [{"name": "big.bin", "mime_type": "application/octet-stream", "data_base64": oversized}]}
        files, error = self.agent._parse_attachments(payload)
        self.assertIsNone(files)
        self.assertIn("exceeds", error)

    def test_file_at_exactly_the_limit_is_accepted(self):
        at_limit = self._b64(b"x" * self.agent.ATTACHMENT_MAX_BYTES)
        payload = {"files": [{"name": "ok.bin", "mime_type": "application/octet-stream", "data_base64": at_limit}]}
        files, error = self.agent._parse_attachments(payload)
        self.assertIsNone(error)
        self.assertEqual(len(files[0]["data"]), self.agent.ATTACHMENT_MAX_BYTES)

    def test_same_limits_as_the_neurosan_port(self):
        # Not a hard architectural requirement, but confirmed deliberate
        # (see both files' own ATTACHMENT_MAX_FILES/ATTACHMENT_MAX_BYTES
        # comments) -- the shared WebClient's behavior shouldn't change
        # depending on which backend it's talking to.
        self.assertEqual(self.agent.ATTACHMENT_MAX_FILES, 4)
        self.assertEqual(self.agent.ATTACHMENT_MAX_BYTES, 8 * 1024 * 1024)


class ContentPartsForTurnTest(unittest.TestCase):
    """_content_parts_for_turn -- builds the Content.parts list Gemini
    actually receives. Unlike the Neurosan port (text-extraction
    workaround, see that project's own cli.py), attached files reach
    Gemini as genuine multimodal content here -- a real types.Part.
    from_bytes per file, not just a text summary."""

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")
        cls.agent = importlib.import_module("process_agents.common.agent")

    def test_no_files_produces_just_the_text_part(self):
        parts = self.agent._content_parts_for_turn("hello", None)
        self.assertEqual(len(parts), 1)
        self.assertEqual(parts[0].text, "hello")

    def test_empty_files_list_produces_just_the_text_part(self):
        parts = self.agent._content_parts_for_turn("hello", [])
        self.assertEqual(len(parts), 1)

    def test_one_file_adds_one_real_multimodal_part(self):
        files = [{"name": "diagram.png", "mime_type": "image/png", "data": b"\x89PNGnotreal"}]
        parts = self.agent._content_parts_for_turn("describe this", files)
        self.assertEqual(len(parts), 2)
        self.assertEqual(parts[0].text, "describe this")
        # A genuine multimodal Part carries inline_data (bytes + mime
        # type), not a text summary of the file.
        self.assertIsNotNone(parts[1].inline_data)
        self.assertEqual(parts[1].inline_data.mime_type, "image/png")
        self.assertEqual(parts[1].inline_data.data, b"\x89PNGnotreal")

    def test_multiple_files_each_get_their_own_part_in_order(self):
        files = [
            {"name": "a.png", "mime_type": "image/png", "data": b"AAA"},
            {"name": "b.pdf", "mime_type": "application/pdf", "data": b"BBB"},
        ]
        parts = self.agent._content_parts_for_turn("compare these", files)
        self.assertEqual(len(parts), 3)
        self.assertEqual(parts[1].inline_data.data, b"AAA")
        self.assertEqual(parts[2].inline_data.data, b"BBB")

    def test_used_directly_as_a_contents_parts_list(self):
        files = [{"name": "a.txt", "mime_type": "text/plain", "data": b"hi"}]
        content = self.agent.types.Content(role="user", parts=self.agent._content_parts_for_turn("q", files))
        self.assertEqual(content.role, "user")
        self.assertEqual(len(content.parts), 2)

    def test_office_and_email_files_extract_to_text_parts_instead_of_unsupported_inline_data(self):
        import io
        import openpyxl
        from pptx import Presentation

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Scores"
        ws.append(["Practice", "Maturity"])
        ws.append(["Incident Management", "3.2"])
        xlsx_buf = io.BytesIO()
        wb.save(xlsx_buf)

        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = "Q4 Roadmap"
        slide.placeholders[1].text = "Automate change approvals"
        pptx_buf = io.BytesIO()
        prs.save(pptx_buf)

        eml_bytes = (
            b"From: ops@example.com\r\n"
            b"Subject: Outage Postmortem\r\n\r\n"
            b"Root cause was DNS expiry.\r\n"
        )

        files = [
            {
                "name": "scores.xlsx",
                "mime_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "data": xlsx_buf.getvalue(),
            },
            {
                "name": "roadmap.pptx",
                "mime_type": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
                "data": pptx_buf.getvalue(),
            },
            {
                "name": "postmortem.eml",
                "mime_type": "message/rfc822",
                "data": eml_bytes,
            },
        ]
        parts = self.agent._content_parts_for_turn(
            "Review these files", files, staged_dir="/tmp/session/_attachments"
        )
        self.assertEqual(len(parts), 4)
        self.assertIn("[ATTACHMENT DIRECTORY: /tmp/session/_attachments]", parts[0].text)
        self.assertIn("scores.xlsx", parts[0].text)
        # None of the Office/Email parts should be sent as unsupported raw inline_data
        for part in parts[1:]:
            self.assertIsNone(part.inline_data)
            self.assertIsNotNone(part.text)
        self.assertIn("Incident Management", parts[1].text)
        self.assertIn("Q4 Roadmap", parts[2].text)
        self.assertIn("Outage Postmortem", parts[3].text)
        self.assertIn("Root cause was DNS expiry.", parts[3].text)


class WebServiceAgenticWebDiscoveryRoutesTest(unittest.TestCase):
    """ProcessEngineering's own Agent Discovery API capability registry & discovery
    routes on GCP build_web_app (not the external Open Agentic Web standard)."""

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("GOOGLE_API_KEY", "test-key-unused")
        cls.agent = importlib.import_module("process_agents.common.agent")

    def setUp(self):
        self.properties = {"webApiKey": "test-key", "webRateLimitPerMinute": 100}
        self.property_patch = patch.object(
            self.agent,
            "getProperty",
            side_effect=lambda k, default=None: self.properties.get(k, default),
        )
        self.property_patch.start()
        app = self.agent.build_web_app(https=False)
        self.client = app.test_client()

    def tearDown(self):
        self.property_patch.stop()

    def test_agent_manifest_well_known(self):
        # GCP/ADK has no Neuro-San HOCON to publish, so /agent-manifest.json (the real
        # Open Agentic Web spec's conventional path) is intentionally not served here --
        # only the Neuro-San port implements that. This path is this project's own Agent
        # Discovery API manifest, not a conformance claim against that external standard.
        resp = self.client.get("/.well-known/agent.json")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["schema_version"], "1.0.0")
        self.assertNotIn("standard", data)
        self.assertEqual(data["provider"]["name"], "Agentic-AI-ADK")
        self.assertGreaterEqual(data["capabilities_count"], 32)
        self.assertGreaterEqual(data["workflows_count"], 6)
        self.assertGreaterEqual(data["artifact_contracts_count"], 13)

    def test_agent_manifest_json_not_served_on_gcp(self):
        # No route handles this path anymore (removed -- see test_agent_manifest_well_known's
        # own comment above), and it's no longer in _enforce_web_controls's public allow-list,
        # so the auth check -- which runs before route dispatch -- rejects it as unauthorized
        # rather than ever reaching Flask's own 404 handling.
        resp = self.client.get("/agent-manifest.json")
        self.assertEqual(resp.status_code, 401)

    def test_agents_listing_and_filtering(self):
        resp = self.client.get("/agents")
        self.assertEqual(resp.status_code, 200)
        agents = resp.get_json()
        self.assertIsInstance(agents, list)
        self.assertGreaterEqual(len(agents), 32)

        resp_cat = self.client.get("/agents?category=design")
        self.assertEqual(resp_cat.status_code, 200)
        cat_agents = resp_cat.get_json()
        self.assertTrue(all(a["category"] == "design" for a in cat_agents))

        resp_wrapped = self.client.get("/agents?wrapped=true")
        self.assertEqual(resp_wrapped.status_code, 200)
        self.assertEqual(resp_wrapped.get_json()["status"], "ok")

    def test_get_agent_card(self):
        resp = self.client.get("/agents/design")
        self.assertEqual(resp.status_code, 200)
        card = resp.get_json()
        self.assertEqual(card["name"], "design")

        resp_alias = self.client.get("/agents/Design_Agent")
        self.assertEqual(resp_alias.status_code, 200)
        self.assertEqual(resp_alias.get_json()["name"], "design")

        resp_404 = self.client.get("/agents/nonexistent_agent_xyz")
        self.assertEqual(resp_404.status_code, 404)

    def test_capabilities_endpoint(self):
        resp = self.client.get("/capabilities?artifact=drawio_xml")
        self.assertEqual(resp.status_code, 200)
        results = resp.get_json()
        self.assertTrue(any(c["name"] == "cloudarch" for c in results))

    def test_workflows_endpoints(self):
        resp = self.client.get("/workflows")
        self.assertEqual(resp.status_code, 200)
        wfs = resp.get_json()
        self.assertTrue(any(w["workflow"] == "architecture_lifecycle" for w in wfs))

        resp_detail = self.client.get("/workflows/architecture_lifecycle")
        self.assertEqual(resp_detail.status_code, 200)
        self.assertEqual(resp_detail.get_json()["workflow"], "architecture_lifecycle")

    def test_artifact_contracts_endpoints(self):
        resp = self.client.get("/artifacts/contracts")
        self.assertEqual(resp.status_code, 200)
        contracts = resp.get_json()
        self.assertTrue(any(c["artifact_type"] == "high_level_design" for c in contracts))

        resp_detail = self.client.get("/artifacts/contracts/high_level_design")
        self.assertEqual(resp_detail.status_code, 200)
        self.assertEqual(resp_detail.get_json()["artifact_type"], "high_level_design")

    def test_discovery_endpoints_bypass_auth(self):
        # Even with webApiKey configured, discovery endpoints should return 200 without Authorization
        resp = self.client.get("/.well-known/agent.json")
        self.assertEqual(resp.status_code, 200)
        resp2 = self.client.get("/agents")
        self.assertEqual(resp2.status_code, 200)


class WebServiceSsoAuthLoginTest(WebServiceSessionDeleteTest):
    """Regression coverage for /auth/login/<provider_id>: CONFIRMED AS A
    REAL BUG -- client_return was only ever assigned inside the "not
    provider.is_configured" branch, but referenced unconditionally
    further down (`if client_return:` before resp.set_cookie), so every
    successful login attempt against a properly configured provider (the
    normal case) crashed with UnboundLocalError. Reuses
    WebServiceSessionDeleteTest's own setUpClass/setUp for the same
    heavy-import-with-stub-cleanup dance process_agents.common.agent
    needs."""

    def test_auth_login_does_not_crash_for_a_configured_provider(self):
        with patch.dict(os.environ, {"GOOGLE_CLIENT_ID": "test-id", "GOOGLE_CLIENT_SECRET": "test-secret"}):
            resp = self.client.get("/auth/login/google?json=true")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["status"], "ok")
        self.assertIn("accounts.google.com", data["auth_url"])

    def test_auth_login_rejects_an_unrecognized_cross_origin_redirect_uri(self):
        # CONFIRMED AS A REAL BUG: ?redirect_uri was accepted verbatim with
        # no validation, later used as the post-login redirect destination
        # (including appending the real session token to it) -- a complete
        # account-takeover open redirect. See _safe_client_return's own
        # docstring in agent.py for the full attack description.
        with patch.dict(os.environ, {"GOOGLE_CLIENT_ID": "test-id", "GOOGLE_CLIENT_SECRET": "test-secret"}):
            resp = self.client.get("/auth/login/google?json=true&redirect_uri=https://evil.example/steal")
        self.assertEqual(resp.status_code, 200)
        set_cookies = resp.headers.getlist("Set-Cookie")
        cookie_str = " ".join(set_cookies)
        self.assertIn("sso_client_return=", cookie_str)
        self.assertNotIn("evil.example", cookie_str)


if __name__ == "__main__":
    unittest.main()
