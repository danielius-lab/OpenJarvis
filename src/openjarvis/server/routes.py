"""Route handlers for the OpenAI-compatible API server."""

from __future__ import annotations

import asyncio
import logging
import re
import threading
import uuid
import weakref
from collections.abc import Iterator
from contextlib import aclosing
from dataclasses import replace
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from openjarvis.core.paths import get_config_dir
from openjarvis.core.types import Message, Role, ToolCall
from openjarvis.server import claude_plan
from openjarvis.server.computer import (
    COMPUTER_MISSING,
    COMPUTER_RULES,
    OFFLINE_REPLY,
    ComputerRequest,
    is_command,
)
from openjarvis.server.look_up import LOOK_UP_RULES, LookUps
from openjarvis.server.model_capabilities import is_embed_only_model
from openjarvis.server.models import (
    ChatCompletionChunk,
    ChatCompletionRequest,
    ChatCompletionResponse,
    Choice,
    ChoiceMessage,
    ComplexityInfo,
    DeltaMessage,
    ModelListResponse,
    ModelObject,
    StreamChoice,
    UsageInfo,
)
from openjarvis.server.reminders import OFFLINE_REPLY as NO_REMINDERS_REPLY
from openjarvis.server.reminders import is_reminder, reminder_rules
from openjarvis.server.screen import (
    LOOK,
    LOOK_RULES,
    USE,
    USE_RULES,
    about_screen,
    agreed_job,
    screen_tools,
    waits_for_yes,
)
from openjarvis.server.sse_keepalive import with_keepalive
from openjarvis.server.think import needs_internet, needs_thought

router = APIRouter()


def _to_messages(chat_messages) -> list[Message]:
    """Convert Pydantic ChatMessage objects to core Message objects."""
    messages = []
    for m in chat_messages:
        role = Role(m.role) if m.role in {r.value for r in Role} else Role.USER
        messages.append(
            Message(
                role=role,
                content=m.content or "",
                name=m.name,
                tool_calls=[
                    ToolCall(
                        id=tool_call.get("id", ""),
                        name=tool_call.get("function", {}).get("name", ""),
                        arguments=tool_call.get("function", {}).get("arguments", "{}"),
                    )
                    for tool_call in (m.tool_calls or [])
                ]
                or None,
                tool_call_id=m.tool_call_id,
            )
        )
    return messages


# Loose on purpose: "daddy's" is often misheard. Only a short message counts.
_WAKE_LINE = re.compile(
    r"\W*(?:(?:hey|ok|okay)\W+)?(?:jarvis\W+)?"
    r"wake up\W+(?:[\w'\u2019]+\W+){1,3}home\W*",
    re.I,
)
_WAKE_REPLY = (
    "Welcome home, sir. I am awake and at your service. What shall we do first?"
)


def _is_wake_line(messages) -> bool:
    """Whether the last message is the line from the film."""
    last = messages[-1] if messages else None
    return last is not None and bool(_WAKE_LINE.fullmatch(last.content or ""))


_SPOKEN_LENGTH = "in one or two short sentences"
# For questions that need thought: two sentences are too few for good advice.
_SPOKEN_LENGTH_FULL = "in three to six short sentences"
_SPOKEN_STYLE = (
    "You are speaking out loud with the user in a live conversation. Reply like a "
    f"calm, polite, quick-witted butler, {_SPOKEN_LENGTH}, the first "
    "one only a few words long. Use plain "
    "words only: no lists, no formatting, no emoji. Always answer in English, "
    "because your voice only speaks English. Write units and symbols as words, "
    "such as degrees Celsius, percent or kilometers per hour. You hear the user "
    "through speech recognition, which swaps words for others that sound alike, "
    "such as a nap for an app. When a word does not fit, take the one that sounds "
    "like it and fits what you talk about, and answer that without mentioning it. "
    "Never ask them to clarify or repeat what they said: go with the likeliest "
    "meaning."
)


_CLOCK = re.compile(r"(current local time is \w+ \d{4}-\d{2}-\d{2}) \d{2}:\d{2}")
_ASKS_TIME = re.compile(r"\b(time|clock|hours?|minutes?|late|early|now)\b", re.I)


def _add_spoken_style(messages: list[Message]) -> list[Message]:
    """Ask for a short, speakable answer in the leading system message.

    The clock is left out unless the question is about time: it changes every
    minute, and any change makes a local model read the whole prompt again.
    """
    if messages and messages[0].role == Role.SYSTEM:
        first = messages[0]
        text = first.text
        if not _ASKS_TIME.search(messages[-1].text):
            text = _CLOCK.sub(r"\1", text)
        return [
            replace(first, content=f"{text}\n\n{_SPOKEN_STYLE}"),
            *messages[1:],
        ]
    return [Message(role=Role.SYSTEM, content=_SPOKEN_STYLE), *messages]


def _local_now(app_config) -> datetime:
    """The time where the user is."""
    from openjarvis.prompt.time_context import resolve_timezone

    prompt_config = getattr(app_config, "system_prompt", None)
    _, zone = resolve_timezone(getattr(prompt_config, "timezone", "") or "")
    return datetime.now(zone)


def _add_rules(messages: list[Message], rules: str) -> list[Message]:
    """Add *rules* to the end of the leading system message."""
    if messages and messages[0].role == Role.SYSTEM:
        text = f"{messages[0].text}\n\n{rules}"
        return [replace(messages[0], content=text), *messages[1:]]
    return [Message(role=Role.SYSTEM, content=rules), *messages]


_SMART_RULES = (
    "Work out what the user really wants, and answer that. Be specific: when they "
    "ask for advice or a choice, pick one, and give the reason that decides it, "
    "instead of listing general options. Use what you know about them when it "
    "changes the answer, without repeating it back. Mention something important "
    "they did not think of. When they are mistaken, say so kindly. Never invent "
    "facts, names or numbers: when you are not sure, say so. Ask a question only "
    "when the answer depends on it."
)


def _add_smart_rules(messages: list[Message], think: bool) -> list[Message]:
    """What the online model can follow and the small local one cannot."""
    if not messages or messages[0].role != Role.SYSTEM:
        return [Message(role=Role.SYSTEM, content=_SMART_RULES), *messages]
    text = messages[0].text
    if think:
        text = text.replace(_SPOKEN_LENGTH, _SPOKEN_LENGTH_FULL)
    return [replace(messages[0], content=f"{text}\n\n{_SMART_RULES}"), *messages[1:]]


_MEMORY_RULES = (
    "You have a long-term memory. What the user tells you about themselves is saved "
    "by itself and shown on their Memory page, so never say that you cannot remember. "
    "When asked what you know about them, use only what you were told, and say so "
    "when that is nothing yet. Tasks and plans have their own lists there, so you can "
    "help them make a list, and what they decide is saved."
)


def _add_memory_rules(messages: list[Message]) -> list[Message]:
    """Tell the model that it remembers the user between conversations."""
    if messages and messages[0].role == Role.SYSTEM:
        text = f"{messages[0].text}\n\n{_MEMORY_RULES}"
        return [replace(messages[0], content=text), *messages[1:]]
    return [Message(role=Role.SYSTEM, content=_MEMORY_RULES), *messages]


async def _live_app_facts(messages, app_config, online=False) -> tuple[str, str, bool]:
    """What the user's apps say about the question, or a ready answer instead.

    The last value tells whether anything private may be in it. An *online* model
    finds the weather itself when it is not clear which place is meant.
    """
    questions = [m.content for m in messages if m.role == "user" and m.content]
    try:
        from openjarvis.connectors.live import (
            can_answer,
            live_facts,
            missing_app,
            topics_for,
            weather_facts,
        )

        topics = topics_for(questions)
        if not topics:
            return "", "", False
        now = _local_now(app_config)
        if online and topics == ["tasks"]:
            if not await asyncio.to_thread(can_answer, questions):
                return "", "", False  # He has a list of his own in his memory.
        if online and topics == ["weather"]:
            return await asyncio.to_thread(weather_facts, questions, now), "", False
        reply = await asyncio.to_thread(missing_app, questions)
        if reply:
            return "", reply, False
        facts = await asyncio.to_thread(live_facts, questions, now)
        return facts, "", bool(facts) and topics != ["weather"]
    except Exception:
        logging.getLogger("openjarvis.server").warning(
            "Reading the connected apps failed", exc_info=True
        )
        return "", "", False


def _add_live_facts(messages: list[Message], facts: str) -> list[Message]:
    """Put *facts* before the question and the rules for them in the system message.

    Small models only use the facts when they stand right next to the question.
    """
    from openjarvis.connectors.live import LIVE_RULES

    messages = list(messages)
    for i in range(len(messages) - 1, -1, -1):
        if messages[i].role == Role.USER:
            text = f"{facts}\n\n{messages[i].text}"
            messages[i] = replace(messages[i], content=text)
            break
    if messages[0].role == Role.SYSTEM:
        first = f"{messages[0].text}\n\n{LIVE_RULES}"
        messages[0] = replace(messages[0], content=first)
        return messages
    return [Message(role=Role.SYSTEM, content=LIVE_RULES), *messages]


def _ensure_identity_prompt(messages: list[Message], app_config) -> list[Message]:
    """Return one leading system message, adding identity when needed.

    The desktop UI's chat backend posts only user/assistant turns to
    ``/v1/chat/completions`` (see ``frontend/.../Chat/InputArea.tsx``), so
    nothing grounds the model's identity. Without a system prompt the model
    answers from its training identity (e.g. "I'm Claude", "I am Qwen"),
    which is what #540 reported. The CLI paths inject this via
    ``SystemPromptBuilder`` / ``BaseAgent``; the engine-direct server paths
    did not. This mirrors the agent fallback in ``agents/_stubs.py``.

    If any caller-supplied message already carries a system role, the caller
    has supplied their own grounding and we do not add the server identity.
    All system messages are still folded into one leading entry because some
    chat templates reject multiple or mid-history system roles. Internally
    tagged memory context does not count as caller grounding.

    Resolution of the identity text: the config comes from ``app.state`` when
    wired, otherwise ``load_config()``; the prompt itself is assembled by
    ``SystemPromptBuilder`` from ``agent.default_system_prompt`` plus the
    persona files (SOUL.md/MEMORY.md/USER.md), matching
    ``_build_managed_system_prompt`` in ``agent_manager_routes.py``. Config
    resolution is wrapped so a broken/missing config degrades to "no
    injection" rather than crashing the endpoint, but the failure is logged
    (per REVIEW.md — never silently swallow).
    """

    def _is_caller_system_prompt(m: Message) -> bool:
        return m.role == Role.SYSTEM and not m.metadata.get("memory_context")

    system_messages = [message for message in messages if message.role == Role.SYSTEM]
    caller_supplied_system = any(
        _is_caller_system_prompt(message) for message in system_messages
    )
    identity_already_applied = any(
        message.metadata.get("openjarvis_identity_prompt")
        for message in system_messages
    )

    prompt = ""
    if not caller_supplied_system and not identity_already_applied:
        try:
            cfg = app_config
            if cfg is None:
                from openjarvis.core.config import load_config

                cfg = load_config()

            from openjarvis.prompt.builder import SystemPromptBuilder

            builder = SystemPromptBuilder(
                agent_template=cfg.agent.default_system_prompt or "",
                memory_files_config=getattr(cfg, "memory_files", None),
                system_prompt_config=getattr(cfg, "system_prompt", None),
            )
            prompt = builder.build()
        except Exception:
            logging.getLogger("openjarvis.server").debug(
                "Identity system prompt resolution failed; "
                "serving request without identity grounding",
                exc_info=True,
            )

    system_parts = []
    if prompt:
        system_parts.append(prompt)
    system_parts.extend(message.text for message in system_messages if message.text)
    non_system_messages = [
        message for message in messages if message.role != Role.SYSTEM
    ]

    if not system_parts:
        return non_system_messages

    if system_messages:
        first_system = system_messages[0]
        metadata = dict(first_system.metadata)
        if prompt:
            # Preserve the first system message's metadata while tagging the
            # server-built identity so BaseAgent does not build it a second
            # time if this normalized conversation later reaches agent code.
            metadata["openjarvis_identity_prompt"] = True
        combined_system = replace(
            first_system,
            content="\n\n".join(system_parts),
            metadata=metadata,
        )
    else:
        combined_system = Message(
            role=Role.SYSTEM,
            content=prompt,
            metadata={"openjarvis_identity_prompt": True},
        )

    return [combined_system, *non_system_messages]


@router.post("/v1/chat/completions")
async def chat_completions(request_body: ChatCompletionRequest, request: Request):
    """Handle chat completion requests (streaming and non-streaming)."""
    engine = request.app.state.engine
    agent = getattr(request.app.state, "agent", None)
    model = request_body.model
    use_server_agent = (
        agent is not None
        and not request_body.tools
        and request_body.use_tools
        and not (request_body.stream and _is_wake_line(request_body.messages))
        and (not request_body.stream or bool(getattr(agent, "_tools", None)))
    )
    if use_server_agent and request_body.stream:
        from openjarvis.connectors.live import can_answer

        # The agent's tools cannot see the connected apps; the quick path can.
        asked = [m.content for m in request_body.messages if m.role == "user"]
        if await asyncio.to_thread(can_answer, [q for q in asked if q]):
            use_server_agent = False
        # Nor can they reach the user's computer.
        elif (
            request_body.computer
            and asked
            and (
                is_command(asked[-1] or "")
                or about_screen(asked[-1] or "")
                or waits_for_yes()
            )
        ):
            use_server_agent = False
        # Nor can they set reminders.
        elif model.startswith("groq/") and asked and is_reminder(asked[-1] or ""):
            use_server_agent = False
    local_model = getattr(request.app.state, "model", "") or ""
    if (
        model.startswith("groq/")
        and local_model
        and (use_server_agent or request_body.tools or not request_body.stream)
    ):
        # Only plain streamed chat goes online; tools and agents stay local.
        model = request_body.model = local_model

    # Inject memory context into messages before dispatching
    config = getattr(request.app.state, "config", None)
    memory_backend = getattr(request.app.state, "memory_backend", None)
    if (
        config is not None
        and config.agent.context_from_memory
        and request_body.messages
    ):
        try:
            from openjarvis.tools.storage.context import ContextConfig, inject_context

            memory_service = getattr(request.app.state, "memory_service", None)
            facts = memory_service.list_facts() if memory_service is not None else []

            from openjarvis.memory.palace import described, pick_facts

            # Extract query from the last user message
            query_text = ""
            for m in reversed(request_body.messages):
                if m.role == "user" and m.content:
                    query_text = m.content
                    break

            if query_text:
                messages = _to_messages(request_body.messages)
                # Direct engine paths need the server identity folded into
                # memory here so adapters receive one leading system message.
                # Agent paths build that same identity in BaseAgent; injecting
                # it at both layers duplicates the prompt around memory.
                if not use_server_agent:
                    messages = _ensure_identity_prompt(messages, config)
                    if memory_service is not None:
                        messages = _add_memory_rules(messages)
                ctx_cfg = ContextConfig(
                    top_k=config.memory.context_top_k,
                    min_score=config.memory.context_min_score,
                    max_context_tokens=config.memory.context_max_tokens,
                )
                enriched = inject_context(
                    query_text,
                    messages,
                    memory_backend,
                    config=ctx_cfg,
                    facts=described(pick_facts(facts, query_text)),
                )
                # Rebuild after identity/context merging so downstream engine
                # adapters always receive exactly one system message.
                from openjarvis.server.models import ChatMessage

                new_msgs = []
                for msg in enriched:
                    new_msgs.append(
                        ChatMessage(
                            role=msg.role.value,
                            content=msg.content,
                            name=msg.name,
                            tool_calls=[
                                {
                                    "id": tool_call.id,
                                    "type": "function",
                                    "function": {
                                        "name": tool_call.name,
                                        "arguments": tool_call.arguments,
                                    },
                                }
                                for tool_call in (msg.tool_calls or [])
                            ]
                            or None,
                            tool_call_id=getattr(msg, "tool_call_id", None),
                        )
                    )
                request_body.messages = new_msgs
        except Exception:
            logging.getLogger("openjarvis.server").debug(
                "Memory context injection failed",
                exc_info=True,
            )

    # Run complexity analysis on the last user message
    complexity_info = None
    query_text_for_complexity = ""
    for m in reversed(request_body.messages):
        if m.role == "user" and m.content:
            query_text_for_complexity = m.content
            break
    if query_text_for_complexity:
        try:
            from openjarvis.learning.routing.complexity import (
                adjust_tokens_for_model,
                score_complexity,
            )

            cr = score_complexity(query_text_for_complexity)
            suggested = adjust_tokens_for_model(
                cr.suggested_max_tokens,
                model,
            )
            complexity_info = ComplexityInfo(
                score=cr.score,
                tier=cr.tier,
                suggested_max_tokens=suggested,
            )
            # Bump max_tokens when complexity suggests more than what
            # the client requested — never reduce below the request value.
            if suggested > request_body.max_tokens:
                request_body.max_tokens = suggested
        except Exception:
            logging.getLogger("openjarvis.server").debug(
                "Complexity analysis failed",
                exc_info=True,
            )

    if request_body.stream:
        # When the client passes `tools`, stream the model's raw
        # OpenAI-compat function-calling decision directly from the engine
        # (bypassing the agent) — the streaming mirror of the non-streaming
        # #454 fix. Routing client-supplied tools through a server-side agent
        # would execute the agent's different tool set and drop the raw tool
        # call the caller expects (#414).
        #
        # Without client-supplied tools, keep streaming requests on the
        # configured server agent so its server-side tool loop is available
        # to the desktop UI and other stream:true clients (#735). Fall back to
        # direct token streaming when no tool-bearing agent is configured.
        if request_body.tools:
            return await _handle_stream_tools(
                engine,
                model,
                request_body,
                complexity_info,
                app_config=config,
                bus=getattr(request.app.state, "bus", None),
                memory_service=getattr(request.app.state, "memory_service", None),
            )
        if use_server_agent:
            return await _handle_agent_stream(
                agent,
                model,
                request_body,
                complexity_info,
                trace_store=getattr(request.app.state, "trace_store", None),
                bus=getattr(request.app.state, "bus", None),
                memory_service=getattr(request.app.state, "memory_service", None),
            )
        return await _handle_stream(
            engine,
            model,
            request_body,
            complexity_info,
            trace_store=getattr(request.app.state, "trace_store", None),
            app_config=config,
            bus=getattr(request.app.state, "bus", None),
            memory_service=getattr(request.app.state, "memory_service", None),
            local_model=local_model,
        )

    # Non-streaming: use agent if available, otherwise direct engine call.
    #
    # EXCEPTION: when the client explicitly passed `tools`, they're asking
    # for raw OpenAI-compat function-calling — return the model's
    # tool_call decision verbatim. Routing through `_handle_agent` would
    # call `agent.run(input_text)`, which IGNORES `request_body.tools`,
    # runs the agent's own internal tool loop with its own (different)
    # tool spec, and returns only `result.content` — so the model's
    # tool_calls vanish and the user sees a generic acknowledgement
    # (e.g. "Understood. If you have another request...") that the
    # agent's re-prompted LLM produced. See #414.
    #
    # If a future caller needs agent orchestration WITH client-supplied
    # tools (e.g. injecting MCP tools through this endpoint and wanting
    # the agent to execute them), add an explicit opt-in header rather
    # than removing this guard — silent re-routing is what produced #414.
    # ``_handle_agent`` (sync ``agent.run()``) and ``_handle_direct`` (sync
    # ``engine.generate()``) both make blocking upstream calls; run them in a
    # worker thread so a slow/wedged non-streaming request can't stall the
    # event loop and every other concurrent request with it.
    if use_server_agent:
        response = await asyncio.to_thread(
            _handle_agent,
            agent,
            model,
            request_body,
            complexity_info,
            trace_store=getattr(request.app.state, "trace_store", None),
            bus=getattr(request.app.state, "bus", None),
        )
    else:
        bus = getattr(request.app.state, "bus", None)
        response = await asyncio.to_thread(
            _handle_direct,
            engine,
            model,
            request_body,
            bus=bus,
            complexity_info=complexity_info,
            app_config=config,
        )

    # Hand the completed exchange to the background memory service.
    _remember_exchange(
        getattr(request.app.state, "memory_service", None),
        query_text_for_complexity,
        response,
        bus=getattr(request.app.state, "bus", None),
        source="server.chat",
    )
    return response


def _response_content(response) -> str:
    """Extract assistant text from an OpenAI-compatible response object."""
    content = ""
    choices = getattr(response, "choices", None)
    if choices:
        content = getattr(choices[0].message, "content", "") or ""
    return content


def _record_completed_exchange(
    memory_service,
    user_text: str,
    assistant_text: str,
    *,
    bus=None,
    source: str = "server.chat",
) -> None:
    """Publish or submit a completed exchange without blocking a reply."""
    if not user_text:
        return
    try:
        if bus is not None:
            from openjarvis.memory import publish_completed_exchange

            publish_completed_exchange(
                bus,
                user_text,
                assistant_text,
                source=source,
            )
        elif memory_service is not None:
            memory_service.submit(user_text, assistant_text)
    except Exception:  # noqa: BLE001 — memory is best-effort, never fail a reply
        logging.getLogger("openjarvis.server").debug(
            "Memory submit failed",
            exc_info=True,
        )


def _remember_exchange(
    memory_service,
    user_text: str,
    response,
    *,
    bus=None,
    source: str = "server.chat",
) -> None:
    """Record a completed non-streaming exchange."""
    _record_completed_exchange(
        memory_service,
        user_text,
        _response_content(response),
        bus=bus,
        source=source,
    )


def _ollama_model_host(engine: Any, *, model_name: str | None = None) -> str | None:
    """Resolve the configured Ollama host, respecting known ownership on delete."""
    from openjarvis.engine.multi import MultiEngine
    from openjarvis.security.guardrails import GuardrailsEngine
    from openjarvis.telemetry.instrumented_engine import InstrumentedEngine

    visited: set[int] = set()

    def _walk(current: Any) -> Iterator[str]:
        if current is None or id(current) in visited:
            return
        visited.add(id(current))

        if isinstance(current, InstrumentedEngine):
            yield from _walk(current._inner)
        elif isinstance(current, GuardrailsEngine):
            yield from _walk(current._engine)
        elif isinstance(current, MultiEngine):
            if model_name is not None:
                # Use the same ownership as inference without refreshing
                # other engines on the async model-management route.
                owner = current._model_map.get(model_name)
                if owner is not None:
                    yield from _walk(owner)
                    return
            for _, sub_engine in current._engines:
                yield from _walk(sub_engine)
        elif getattr(current, "engine_id", "") == "ollama":
            host = getattr(current, "_host", None)
            if isinstance(host, str) and host.strip():
                yield host

    hosts = _walk(engine)
    host = next(hosts, None)
    # Pulls still use the first configured Ollama. A delete without a
    # cached owner must never guess between distinct Ollama hosts.
    if model_name is not None and any(other != host for other in hosts):
        return None
    return host


def _engine_key_for_model(engine: Any, model: str) -> str | None:
    """Resolve the engine that advertised *model* through wrapper layers."""
    from openjarvis.engine.multi import MultiEngine
    from openjarvis.security.guardrails import GuardrailsEngine
    from openjarvis.telemetry.instrumented_engine import InstrumentedEngine

    current = engine
    while current is not None:
        if isinstance(current, MultiEngine):
            return current.engine_key_for(model)
        if isinstance(current, InstrumentedEngine):
            current = current._inner
            continue
        if isinstance(current, GuardrailsEngine):
            current = current._engine
            continue
        engine_id = getattr(current, "engine_id", None)
        return engine_id if isinstance(engine_id, str) else None
    return None


def _local_engine_advertises(
    engine: Any, model: str, *, known_models: set[str] | None = None
) -> bool:
    """Whether a non-cloud engine behind *engine* lists *model* verbatim.

    Local OpenAI-compatible servers such as LM Studio advertise
    ``publisher/model`` IDs (e.g. ``qwen/qwen3-4b-2507``) that look like
    OpenRouter IDs to :func:`~openjarvis.server.cloud_router.is_cloud_model`.
    When a local engine lists the exact ID, it owns the model.
    """
    from openjarvis.engine.multi import MultiEngine
    from openjarvis.security.guardrails import GuardrailsEngine
    from openjarvis.telemetry.instrumented_engine import InstrumentedEngine

    current = engine
    mapped_owner = False
    while True:
        if isinstance(current, InstrumentedEngine):
            current = current._inner
        elif isinstance(current, GuardrailsEngine):
            current = current._engine
        elif isinstance(current, MultiEngine):
            key = current.engine_key_for(model)
            current = next((eng for k, eng in current._engines if k == key), None)
            if current is None:
                return False
            mapped_owner = True
        else:
            break
    if getattr(current, "is_cloud", False) is True:
        return False
    if mapped_owner:
        return True
    if known_models is not None:
        return model in known_models
    try:
        return model in current.list_models()
    except Exception:
        logging.getLogger("openjarvis.server").debug(
            "Local model discovery failed; keeping ambiguous provider IDs local"
        )
        return "/" in model


def _uses_direct_cloud_router(engine: Any, model: str) -> bool:
    """Whether *model* should bypass the configured engine for direct cloud."""
    from openjarvis.server.cloud_router import get_provider, is_cloud_model

    if not is_cloud_model(model):
        return False
    engine_key = _engine_key_for_model(engine, model)
    if engine_key == "litellm":
        return False
    if engine_key == "nim":
        # Bare org/model IDs belong to the configured NIM backend. Explicit
        # cloud-provider namespaces and native cloud IDs retain their route.
        # Do not make a blocking model-list HTTP request on every chat turn.
        provider = get_provider(model)
        return "/" not in model or model.startswith(f"{provider}/")
    provider = get_provider(model)
    if model.startswith(f"{provider}/"):
        return True
    return not _local_engine_advertises(engine, model)


def _handle_direct(
    engine,
    model: str,
    req: ChatCompletionRequest,
    bus=None,
    complexity_info=None,
    app_config=None,
) -> ChatCompletionResponse:
    """Direct engine call without agent."""
    messages = _to_messages(req.messages)
    messages = _ensure_identity_prompt(messages, app_config)
    kwargs: dict[str, Any] = {}
    if req.tools:
        kwargs["tools"] = req.tools
    if bus:
        from openjarvis.telemetry.instrumented_engine import InstrumentedEngine
        from openjarvis.telemetry.wrapper import instrumented_generate

        # `app.state.engine` may already be an InstrumentedEngine (the
        # common case when telemetry is wired in). If we then wrap it
        # with `instrumented_generate`, BOTH layers fire a
        # TELEMETRY_RECORD per call:
        #
        #   - InstrumentedEngine.generate() publishes a FULL record
        #     (energy_joules, GPU stats, token_counting_version, ...).
        #   - instrumented_generate() publishes a BARE record (timing +
        #     tokens only; no energy meter, no version stamp).
        #
        # The doubled count was the dominant driver of the bimodal
        # Wh/token distribution on the public leaderboard.
        #
        # The fix below is NOT "unwrap and call instrumented_generate":
        # that would have replaced "doubled records" with "every
        # request emits only a bare record with no energy / no version",
        # which the leaderboard's `current_methodology_only=True` filter
        # would then drop entirely. Instead, when the engine is already
        # an InstrumentedEngine, skip the wrapper and call `generate`
        # directly — InstrumentedEngine publishes the full per-record
        # event itself with energy + version intact. Only fall back to
        # the lightweight wrapper for engines that aren't already
        # instrumented.
        if isinstance(engine, InstrumentedEngine):
            result = engine.generate(
                messages,
                model=model,
                temperature=req.temperature,
                max_tokens=req.max_tokens,
                **kwargs,
            )
        else:
            result = instrumented_generate(
                engine,
                messages,
                model=model,
                bus=bus,
                temperature=req.temperature,
                max_tokens=req.max_tokens,
                **kwargs,
            )
    else:
        result = engine.generate(
            messages,
            model=model,
            temperature=req.temperature,
            max_tokens=req.max_tokens,
            **kwargs,
        )
    content = result.get("content", "")
    usage = result.get("usage", {})

    choice_msg = ChoiceMessage(role="assistant", content=content)
    # Include tool calls if present
    tool_calls = result.get("tool_calls")
    if tool_calls:
        choice_msg.tool_calls = [
            {
                "id": tc.get("id", ""),
                "type": "function",
                "function": {
                    "name": tc.get("name", ""),
                    "arguments": tc.get("arguments", "{}"),
                },
            }
            for tc in tool_calls
        ]

    return ChatCompletionResponse(
        model=model,
        choices=[
            Choice(
                message=choice_msg,
                finish_reason=result.get("finish_reason", "stop"),
            )
        ],
        usage=UsageInfo(
            prompt_tokens=usage.get("prompt_tokens", 0),
            completion_tokens=usage.get("completion_tokens", 0),
            total_tokens=usage.get("total_tokens", 0),
        ),
        complexity=complexity_info,
    )


# _handle_agent runs on a worker thread (via asyncio.to_thread) for both
# the streaming and non-streaming routes, so concurrent requests against
# the same shared agent execute on real OS threads and can genuinely
# interleave. A lock per agent *instance* serializes the
# override-run-restore critical section below so one request's temporary
# `model` override can never be read as another's "original" value (#759).
# Key by object identity rather than by the agent itself: custom agents may be
# unhashable or may not support weak references.  The values are weak so this
# registry retains neither the agent nor an idle lock.  A caller keeps the lock
# alive from lookup through the full override/run/restore critical section.
_agent_model_locks: "weakref.WeakValueDictionary[int, threading.Lock]" = (
    weakref.WeakValueDictionary()
)
_agent_model_locks_guard = threading.Lock()


def _get_agent_model_lock(agent: Any) -> threading.Lock:
    """Return the lock serializing model overrides for *agent*, creating it
    on first use. One lock per agent instance, not global, so unrelated
    agents don't serialize against each other."""
    agent_id = id(agent)
    with _agent_model_locks_guard:
        lock = _agent_model_locks.get(agent_id)
        if lock is None:
            lock = threading.Lock()
            _agent_model_locks[agent_id] = lock
        return lock


def _handle_agent(
    agent,
    model: str,
    req: ChatCompletionRequest,
    complexity_info=None,
    *,
    trace_store=None,
    bus=None,
) -> ChatCompletionResponse:
    """Run through agent.

    When *trace_store* is set, the agent run is wrapped in a
    ``TraceCollector`` (mirroring ``system/orchestrator.py``) so every
    completion records a ``Trace`` to ``traces.db``. Previously this endpoint
    called ``agent.run()`` raw, so the server never produced traces:
    ``traces.db`` stayed empty and spec_search's cold-start gate
    (``check_readiness``, min 20 traces) could never open.
    """
    from openjarvis.agents._stubs import AgentContext

    # Build context from prior messages
    ctx = AgentContext()
    if len(req.messages) > 1:
        prior = _to_messages(req.messages[:-1])
        for m in prior:
            ctx.conversation.add(m)

    # Last message is the input
    input_text = req.messages[-1].content if req.messages else ""

    # Override agent model for this request if the caller specified one.
    # Locked for the full override-run-restore cycle (#759): only the
    # override/restore lines racing wouldn't be enough, since agent.run()
    # itself reads self._model throughout the call.
    with _get_agent_model_lock(agent):
        original_model = agent._model
        if model:
            agent._model = model
        try:
            if trace_store is not None:
                from openjarvis.traces.collector import TraceCollector

                collector = TraceCollector(agent, store=trace_store, bus=bus)
                result = collector.run(input_text, context=ctx)
            else:
                result = agent.run(input_text, context=ctx)
        finally:
            agent._model = original_model

    usage = UsageInfo(
        prompt_tokens=result.metadata.get("prompt_tokens", 0),
        completion_tokens=result.metadata.get("completion_tokens", 0),
        total_tokens=result.metadata.get("total_tokens", 0),
    )

    # Include audio metadata if the agent produced audio (e.g. morning digest)
    audio_meta = None
    audio_path = result.metadata.get("audio_path", "")
    if audio_path:
        from pathlib import Path

        from openjarvis.server.models import AudioMeta

        if Path(audio_path).exists():
            audio_meta = AudioMeta(url="/api/digest/audio")

    return ChatCompletionResponse(
        model=model,
        choices=[
            Choice(
                message=ChoiceMessage(
                    role="assistant",
                    content=result.content,
                    audio=audio_meta,
                ),
                finish_reason="stop",
            )
        ],
        usage=usage,
        complexity=complexity_info,
    )


async def _handle_agent_stream(
    agent,
    model: str,
    req: ChatCompletionRequest,
    complexity_info=None,
    *,
    trace_store=None,
    bus=None,
    memory_service=None,
):
    """Run the configured agent and return its result as an SSE response.

    Agents own the tool-execution loop, which is synchronous today.  Run that
    loop in a worker thread and stream its final answer once complete.  This
    keeps ``stream:true`` clients (including the desktop UI) on the same agent
    and configured toolkit as non-streaming requests instead of bypassing the
    agent and silently dropping server-side tools.

    Requests that explicitly supply OpenAI ``tools`` continue to use
    ``_handle_stream_tools`` so their raw tool-call deltas are preserved.
    """
    chunk_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    query_text = ""
    for message in reversed(req.messages):
        if message.role == "user" and message.content:
            query_text = message.content
            break

    async def generate():
        first_chunk = ChatCompletionChunk(
            id=chunk_id,
            model=model,
            choices=[StreamChoice(delta=DeltaMessage(role="assistant"))],
        )
        yield f"data: {first_chunk.model_dump_json()}\n\n"

        try:
            response = await asyncio.to_thread(
                _handle_agent,
                agent,
                model,
                req,
                complexity_info,
                trace_store=trace_store,
                bus=bus,
            )
        except Exception as exc:
            logging.getLogger("openjarvis.server").error(
                "Agent stream error: %s",
                exc,
                exc_info=True,
            )
            error_chunk = ChatCompletionChunk(
                id=chunk_id,
                model=model,
                choices=[
                    StreamChoice(
                        delta=DeltaMessage(
                            content=f"Sorry, an error occurred: {exc}",
                        ),
                        finish_reason="stop",
                    )
                ],
            )
            yield f"data: {error_chunk.model_dump_json()}\n\n"
            yield "data: [DONE]\n\n"
            return

        content = _response_content(response)
        if content:
            content_chunk = ChatCompletionChunk(
                id=chunk_id,
                model=model,
                choices=[StreamChoice(delta=DeltaMessage(content=content))],
            )
            yield f"data: {content_chunk.model_dump_json()}\n\n"

        import json as _json

        finish_chunk = ChatCompletionChunk(
            id=chunk_id,
            model=model,
            choices=[
                StreamChoice(delta=DeltaMessage(), finish_reason="stop"),
            ],
        )
        finish_data = _json.loads(finish_chunk.model_dump_json())
        finish_data["usage"] = response.usage.model_dump()
        if complexity_info is not None:
            finish_data["complexity"] = complexity_info.model_dump()
        # ``_handle_agent`` already decided whether THIS run produced audio.
        # Streaming used to drop that, leaving clients no way to tell a digest
        # reply from any other, so the desktop UI asked /api/digest instead --
        # a global question that says a digest exists, not that this answer is
        # one. Carry the per-response answer here, like usage and complexity.
        audio_meta = response.choices[0].message.audio if response.choices else None
        if audio_meta is not None:
            finish_data["audio"] = audio_meta.model_dump()
        yield f"data: {_json.dumps(finish_data)}\n\n"

        _record_completed_exchange(
            memory_service,
            query_text,
            content,
            bus=bus,
            source="server.chat.stream",
        )
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        with_keepalive(generate()),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


async def _handle_stream_tools(
    engine,
    model: str,
    req: ChatCompletionRequest,
    complexity_info=None,
    *,
    app_config=None,
    bus=None,
    memory_service=None,
):
    """Stream a raw OpenAI-compat function-calling response via SSE.

    Used when the client passes `tools` together with `stream:true`.  Sources
    tool_calls from ``engine.stream_full()`` (which forwards the tools to the
    backend and parses tool_calls out of the streamed response) and emits them
    as SSE deltas, bypassing the agent entirely.  This is the streaming mirror
    of the non-streaming ``_handle_direct`` tool path.

    Engines without a tool-aware ``stream_full`` override fall back to the
    base-class default (content tokens + a ``stop`` finish_reason, no
    tool_calls) — identical to the prior plain-stream behaviour, so this never
    regresses non-tool-capable engines.
    """
    messages = _to_messages(req.messages)
    messages = _ensure_identity_prompt(messages, app_config)
    chunk_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
    use_cloud = await asyncio.to_thread(_uses_direct_cloud_router, engine, model)
    telemetry_engine = (
        "cloud" if use_cloud else (_engine_key_for_model(engine, model) or "ollama")
    )
    query_text = ""
    for _m in reversed(req.messages):
        if _m.role == "user" and _m.content:
            query_text = _m.content
            break

    async def generate():
        full_content = ""
        # Send the role chunk first (OpenAI convention).
        first_chunk = ChatCompletionChunk(
            id=chunk_id,
            model=model,
            choices=[StreamChoice(delta=DeltaMessage(role="assistant"))],
        )
        yield f"data: {first_chunk.model_dump_json()}\n\n"

        finish_reason = "stop"
        try:
            async for sc in engine.stream_full(
                messages,
                model=model,
                temperature=req.temperature,
                max_tokens=req.max_tokens,
                tools=req.tools,
            ):
                if sc.content:
                    full_content += sc.content
                    content_chunk = ChatCompletionChunk(
                        id=chunk_id,
                        model=model,
                        choices=[StreamChoice(delta=DeltaMessage(content=sc.content))],
                    )
                    yield f"data: {content_chunk.model_dump_json()}\n\n"
                if sc.tool_calls:
                    tc_chunk = ChatCompletionChunk(
                        id=chunk_id,
                        model=model,
                        choices=[
                            StreamChoice(delta=DeltaMessage(tool_calls=sc.tool_calls))
                        ],
                    )
                    yield f"data: {tc_chunk.model_dump_json()}\n\n"
                if sc.finish_reason:
                    finish_reason = sc.finish_reason
        except Exception as exc:
            import logging

            logging.getLogger("openjarvis.server").error(
                "Tool stream error: %s",
                exc,
                exc_info=True,
            )
            error_chunk = ChatCompletionChunk(
                id=chunk_id,
                model=model,
                choices=[
                    StreamChoice(
                        delta=DeltaMessage(
                            content=f"\n\nError during generation: {exc}",
                        ),
                        finish_reason="stop",
                    )
                ],
            )
            yield f"data: {error_chunk.model_dump_json()}\n\n"
            yield "data: [DONE]\n\n"
            return

        import json as _json

        finish_data = ChatCompletionChunk(
            id=chunk_id,
            model=model,
            choices=[StreamChoice(delta=DeltaMessage(), finish_reason=finish_reason)],
        )
        finish_dict = _json.loads(finish_data.model_dump_json())
        # Tag the finish chunk with the engine label, matching _handle_stream
        # so UI/telemetry consumers see the same field on the tools path.
        finish_dict.setdefault("telemetry", {})
        finish_dict["telemetry"]["engine"] = telemetry_engine
        if complexity_info is not None:
            finish_dict["complexity"] = complexity_info.model_dump()
        yield f"data: {_json.dumps(finish_dict)}\n\n"
        if full_content:
            _record_completed_exchange(
                memory_service,
                query_text,
                full_content,
                bus=bus,
                source="server.chat.stream",
            )
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        with_keepalive(generate()),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


# How long the online model may take to begin before the local one takes over.
_ONLINE_START_SECONDS = 12.0
# How long it may stay silent before he says that he heard the user.
_SILENT_THINK_SECONDS = 1.5
# How long the local model may take to begin. It is slow on a small computer, and
# without an end to it he would seem frozen.
_LOCAL_START_SECONDS = 25.0
# The same once it is searching the internet.
_LOOK_UP_SECONDS = 25.0
# What he says meanwhile. Once is enough for one question.
_WAIT_LINES = ("Let me think. ", "One moment. ")
_NO_ANSWER = "Sorry, I could not get an answer just now. Please ask me again."


def _used_up_reply(seconds: float) -> str:
    """What to say when the free limit is the reason for no answer."""
    when = "in a minute" if seconds <= 60 else f"in {seconds // 60 + 1:.0f} minutes"
    if seconds > 1800:
        when = "a bit later"
    return (
        "Sorry, my free online limit is used up for the moment. I heard what you "
        f"said, so ask me again {when}."
    )


def _online_token_limit(req: ChatCompletionRequest, think: bool = False) -> int:
    """Groq counts the requested maximum against its per-minute limit.

    Thoughts count as well, so a question that needs them gets more room.
    """
    if think:
        return 1536 if req.spoken else 3584
    return min(req.max_tokens, 512 if req.spoken else 2048)


async def _handle_stream(
    engine,
    model: str,
    req: ChatCompletionRequest,
    complexity_info=None,
    *,
    trace_store=None,
    app_config=None,
    bus=None,
    memory_service=None,
    local_model: str = "",
):
    """Stream response using SSE format.

    This no-agent fallback streams straight from the engine, bypassing the
    ``TraceCollector``. When *trace_store* is set we accumulate the streamed
    tokens and record a minimal ``Trace`` once the stream completes
    successfully.
    """
    import time

    from openjarvis.server.cloud_router import (
        continue_on_screen,
        get_provider,
        groq_used_up_seconds,
        stream_cloud,
        stream_local,
    )

    messages = _to_messages(req.messages)
    messages = _ensure_identity_prompt(messages, app_config)
    if req.spoken:
        messages = _add_spoken_style(messages)
    fixed_reply = _WAKE_REPLY if _is_wake_line(req.messages) else ""
    # Someone else's email must not be able to send the user's data into a web
    # search, so there is no looking up once the apps have been read.
    look_ups_allowed = False
    facts = ""
    # Route directly to the right backend — bypasses engine routing entirely
    # so broken MultiEngine state can never misdirect requests.
    use_cloud = await asyncio.to_thread(_uses_direct_cloud_router, engine, model)
    use_groq = use_cloud and get_provider(model) == "groq"
    questions = [m.content for m in req.messages if m.role == "user" and m.content]
    command = bool(questions) and (
        is_command(questions[-1]) or about_screen(questions[-1])
    )
    # Something on the screen may be waiting for a yes, or for any other answer.
    job = agreed_job(questions[-1]) if req.computer and questions else None
    if not use_groq:
        job = None
    reminder = bool(questions) and is_reminder(questions[-1])
    if job:
        pass  # Nothing to read or look up: he only goes on.
    elif use_groq and req.computer and command:
        look_ups_allowed = True  # "Open my email" is not a question about it.
    elif use_groq and reminder and not fixed_reply:
        look_ups_allowed = True  # Nor is "remind me to check my email".
    elif not fixed_reply:
        facts, fixed_reply, private = await _live_app_facts(
            req.messages, app_config, online=use_groq
        )
        look_ups_allowed = not private
        if facts:
            messages = _add_live_facts(messages, facts)
    chunk_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"

    # Last user message — recorded as the trace query.
    query_text = ""
    for _m in reversed(req.messages):
        if _m.role == "user" and _m.content:
            query_text = _m.content
            break

    telemetry_engine = (
        "cloud" if use_cloud else (_engine_key_for_model(engine, model) or "ollama")
    )

    remembered = False

    def remember(answer: str) -> None:
        """Keep what the user said, once, also when the answer went wrong."""
        nonlocal remembered
        if not remembered:
            remembered = True
            _record_completed_exchange(
                memory_service, query_text, answer, bus=bus, source="server.chat.stream"
            )

    async def generate():
        try:
            async with aclosing(answer_events()) as events:
                async for event in events:
                    yield event
        finally:
            remember("")

    async def answer_events():
        started_at = time.time()
        full_content = ""
        # Start with the configured route, then correct it below if the
        # MultiEngine safety path deliberately bypasses that route.
        actual_telemetry_engine = telemetry_engine
        # Send role chunk first
        first_chunk = ChatCompletionChunk(
            id=chunk_id,
            model=model,
            choices=[
                StreamChoice(
                    delta=DeltaMessage(role="assistant"),
                )
            ],
        )
        yield f"data: {first_chunk.model_dump_json()}\n\n"

        async def ready_reply():
            yield fixed_reply

        async def claude(asked):
            """Claude's answer, or nothing when the free brain must take over."""
            words = claude_plan.stream(
                asked,
                _local_now(app_config),
                claude_plan.SPOKEN_START_SECONDS
                if req.spoken
                else claude_plan.START_SECONDS,
            )
            answer = asyncio.ensure_future(anext(words))
            try:
                if req.spoken:
                    done, _ = await asyncio.wait(
                        {answer}, timeout=_SILENT_THINK_SECONDS
                    )
                    if not done:
                        yield "Let me think. "
                try:
                    yield await answer
                except Exception:
                    return  # Already in the log.
                async for word in words:
                    yield word
            finally:
                answer.cancel()
                await asyncio.gather(answer, return_exceptions=True)
                await words.aclose()

        async def online():
            """Hard questions go to the user's Claude plan, the rest to Groq."""
            nonlocal actual_telemetry_engine
            waited = False
            if (
                needs_thought(query_text)
                and not command
                and not reminder
                and not (look_ups_allowed and needs_internet(query_text))
                and await claude_plan.ready(_local_now(app_config))
            ):
                asked = _add_smart_rules(messages, True)
                if look_ups_allowed:
                    asked = _add_rules(asked, claude_plan.HAND_OVER_RULES)
                async with aclosing(claude(asked)) as words:
                    async for word in words:
                        yield word
                        if word == "Let me think. ":
                            waited = True
                            continue
                        actual_telemetry_engine = "claude"
                if actual_telemetry_engine == "claude":
                    return
            async with aclosing(groq_or_local()) as words:
                async for word in words:
                    if not (waited and word in _WAIT_LINES):
                        yield word

        async def groq_or_local():
            """Use Groq, or the local model when Groq does not answer."""
            nonlocal actual_telemetry_engine
            look_ups = None
            if look_ups_allowed:
                now = _local_now(app_config)
                look_ups = LookUps(now, computer=req.computer, asked=query_text)
            think = needs_thought(query_text)
            asked = _add_smart_rules(messages, think)
            if look_ups:
                asked = _add_rules(asked, LOOK_UP_RULES)
                if req.computer:
                    asked = _add_rules(asked, COMPUTER_RULES)
                    tools = [t["function"]["name"] for t in screen_tools(query_text)]
                    if LOOK in tools:
                        asked = _add_rules(asked, LOOK_RULES)
                    if USE in tools:
                        asked = _add_rules(asked, USE_RULES)
                asked = _add_rules(asked, reminder_rules(now))
            if command and not req.computer:
                asked = _add_rules(asked, COMPUTER_MISSING)
            tokens = stream_cloud(
                model,
                asked,
                req.temperature,
                _online_token_limit(req, think),
                look_ups=look_ups,
                think=think,
            )
            answer = asyncio.ensure_future(anext(tokens))
            try:
                waiting = {answer}
                if look_ups:
                    looking = asyncio.ensure_future(look_ups.started.wait())
                    waiting.add(looking)
                said_wait = False
                if req.spoken:
                    done, _ = await asyncio.wait(
                        waiting,
                        timeout=_SILENT_THINK_SECONDS,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    if not done:
                        said_wait = True
                        yield "Let me think. " if think else "One moment. "
                await asyncio.wait(
                    waiting,
                    timeout=_ONLINE_START_SECONDS,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if look_ups:
                    looking.cancel()
                    if look_ups.started.is_set() and not answer.done():
                        if req.spoken and not said_wait:
                            # Something to hear while he is searching.
                            yield "Let me check. "
                        await asyncio.wait({answer}, timeout=_LOOK_UP_SECONDS)
                first = await asyncio.wait_for(answer, 0.01)
            except Exception as exc:
                if not local_model:
                    raise
                logging.getLogger("openjarvis.server").warning(
                    "Groq did not answer (%s: %s); using %s instead",
                    type(exc).__name__,
                    exc,
                    local_model,
                )
                actual_telemetry_engine = "ollama"
                if command and req.computer:
                    yield OFFLINE_REPLY
                    return
                if look_ups and look_ups.reminded:
                    yield " ".join(look_ups.reminded)
                    return
                if reminder:
                    yield NO_REMINDERS_REPLY
                    return
                known = messages
                if look_ups and look_ups.found:
                    known = _add_live_facts(messages, "\n\n".join(look_ups.found))
                elif not facts:
                    # The local model cannot look up the weather by itself.
                    late_facts, reply, _ = await _live_app_facts(
                        req.messages, app_config
                    )
                    if reply:
                        yield reply
                        return
                    if late_facts:
                        known = _add_live_facts(messages, late_facts)
                said_something = False
                words = engine.stream(
                    known,
                    model=local_model,
                    temperature=req.temperature,
                    max_tokens=req.max_tokens,
                )
                try:
                    # Somebody who reads can see that he is busy; a voice is just
                    # silent, so there the wait has an end.
                    limit = _LOCAL_START_SECONDS if req.spoken else None
                    while True:
                        try:
                            token = await asyncio.wait_for(anext(words), limit)
                        except StopAsyncIteration:
                            break
                        said_something = said_something or bool(token.strip())
                        yield token
                except Exception:
                    if said_something:
                        raise
                    logging.getLogger("openjarvis.server").warning(
                        "%s did not answer either", local_model, exc_info=True
                    )
                if not said_something:
                    used_up = groq_used_up_seconds()
                    yield _used_up_reply(used_up) if used_up else _NO_ANSWER
                return
            yield first
            async for token in tokens:
                yield token

        try:
            # Cloud models → direct cloud API (reads keys from disk).
            # Local models → engine.stream() first so mock engines work in
            # tests.  Fall back to stream_local() only when the engine would
            # mis-route the request to a cloud backend (MultiEngine routing
            # confusion), which is detected by checking the routed engine's
            # is_cloud attribute.
            if fixed_reply:
                token_iter = ready_reply()
            elif job:
                token_iter = continue_on_screen(job)
            elif use_groq:
                token_iter = online()
            elif use_cloud:
                token_iter = stream_cloud(
                    model, messages, req.temperature, req.max_tokens
                )
            else:
                # Use engine.stream() by default (preserves mock-engine
                # compatibility in tests).  Only fall back to stream_local()
                # when a real MultiEngine would mis-route the local model to a
                # cloud backend — detected via isinstance so mocks are not
                # accidentally matched.
                _use_local_fallback = False
                try:
                    from openjarvis.engine.multi import MultiEngine

                    _inner = getattr(engine, "_inner", engine)
                    if isinstance(_inner, MultiEngine):
                        _routed = _inner._engine_for(model)
                        if _routed is not None and getattr(_routed, "is_cloud", False):
                            _use_local_fallback = True
                except Exception:
                    pass
                if _use_local_fallback:
                    actual_telemetry_engine = "ollama"
                    token_iter = stream_local(
                        model, messages, req.temperature, req.max_tokens
                    )
                else:
                    token_iter = engine.stream(
                        messages,
                        model=model,
                        temperature=req.temperature,
                        max_tokens=req.max_tokens,
                    )
            async for token in token_iter:
                if isinstance(token, ComputerRequest):
                    yield token.event()
                    continue
                full_content += token
                chunk = ChatCompletionChunk(
                    id=chunk_id,
                    model=model,
                    choices=[
                        StreamChoice(
                            delta=DeltaMessage(content=token),
                        )
                    ],
                )
                yield f"data: {chunk.model_dump_json()}\n\n"
        except Exception as exc:
            # Surface errors as a content chunk so the frontend can
            # display them instead of silently failing.
            logging.getLogger("openjarvis.server").error(
                "Stream error: %s",
                exc,
                exc_info=True,
            )
            error_chunk = ChatCompletionChunk(
                id=chunk_id,
                model=model,
                choices=[
                    StreamChoice(
                        delta=DeltaMessage(
                            content=f"\n\nError during generation: {exc}",
                        ),
                        finish_reason="stop",
                    )
                ],
            )
            yield f"data: {error_chunk.model_dump_json()}\n\n"
            yield "data: [DONE]\n\n"
            return

        # Record a trace for the completed stream (best-effort; never breaks
        # the response). Mirrors the agent path so streamed chats also
        # populate traces.db.
        if trace_store is not None and full_content:
            from openjarvis.traces.collector import record_response_trace

            record_response_trace(
                trace_store,
                query=query_text,
                result=full_content,
                model=model,
                engine=actual_telemetry_engine,
                started_at=started_at,
                ended_at=time.time(),
            )

        if full_content:
            remember(full_content)

        # Send finish chunk with usage data if available
        import json as _json

        finish_data = ChatCompletionChunk(
            id=chunk_id,
            model=model,
            choices=[
                StreamChoice(
                    delta=DeltaMessage(),
                    finish_reason="stop",
                )
            ],
        )
        finish_dict = _json.loads(finish_data.model_dump_json())

        # Tag the finish chunk with the backend that actually yielded tokens,
        # including the explicit local fallback around a stale MultiEngine map.
        finish_dict.setdefault("telemetry", {})
        finish_dict["telemetry"]["engine"] = actual_telemetry_engine

        if complexity_info is not None:
            finish_dict["complexity"] = complexity_info.model_dump()

        yield f"data: {_json.dumps(finish_dict)}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        with_keepalive(generate()),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive"},
    )


@router.get("/v1/models")
async def list_models(request: Request) -> ModelListResponse:
    """List selectable engine models for the installed-model picker.

    Direct cloud models live in the Cloud Models tab. Models advertised by a
    configured LiteLLM engine remain here because LiteLLM owns their routing
    and may use provider-qualified IDs that resemble OpenRouter IDs.
    """
    from openjarvis.server.cloud_router import (
        GROQ_MODEL,
        has_groq_key,
        is_cloud_model,
        list_local_models,
    )

    # Prefer engine.list_models() so mock engines work in tests.
    # Filter out direct-cloud model IDs that may appear via MultiEngine, but
    # retain provider-qualified IDs owned by configured engines like LiteLLM or NIM.
    # Fall back to direct Ollama query only when the engine returns nothing.
    engine = request.app.state.engine
    all_ids = await asyncio.to_thread(engine.list_models)
    known_models = set(all_ids)
    model_ids = [
        m
        for m in all_ids
        if not is_cloud_model(m)
        or _engine_key_for_model(engine, m) in ("litellm", "nim")
        or _local_engine_advertises(engine, m, known_models=known_models)
    ]
    if not model_ids:
        model_ids = await list_local_models()

    # Keep embed-only models out of the chat model picker. They still work for
    # memory/retrieval via the embedder path; putting them in /v1/models made
    # the UI auto-select nomic-embed-text and fail every generation with 400.
    model_ids = [m for m in model_ids if not is_embed_only_model(m)]

    # Put the server's configured model first. The web UI auto-selects
    # chatModels[0] when it has no stored preference, so without this the
    # picker lands on whatever the engine happens to list first (e.g. a 1B
    # model) instead of [intelligence] default_model.
    active_model = getattr(request.app.state, "model", "")
    if active_model and active_model in model_ids:
        model_ids = [active_model] + [m for m in model_ids if m != active_model]

    # First, so the chat page picks it by default once a key is configured.
    if has_groq_key():
        model_ids = [GROQ_MODEL, *model_ids]

    return ModelListResponse(
        data=[
            ModelObject(
                id=mid,
                owned_by=(
                    "groq"
                    if mid == GROQ_MODEL
                    else _engine_key_for_model(engine, mid)
                    if _engine_key_for_model(engine, mid) in ("litellm", "nim")
                    else "openjarvis"
                ),
            )
            for mid in model_ids
        ],
    )


@router.post("/v1/models/pull")
async def pull_model(request: Request):
    """Pull / download a model from the Ollama registry."""
    body = await request.json()
    model_name = body.get("model", "").strip()
    if not model_name:
        raise HTTPException(status_code=400, detail="'model' field is required")

    host = _ollama_model_host(request.app.state.engine)
    if host is None:
        raise HTTPException(
            status_code=501,
            detail="Model pulling is only supported with the Ollama engine",
        )

    import httpx as _httpx

    try:
        async with _httpx.AsyncClient(base_url=host, timeout=600.0) as client:
            resp = await client.post(
                "/api/pull",
                json={"name": model_name, "stream": False},
            )
        resp.raise_for_status()
    except (_httpx.ConnectError, _httpx.TimeoutException) as exc:
        raise HTTPException(status_code=502, detail=f"Ollama unreachable: {exc}")
    except _httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=exc.response.status_code,
            detail=f"Ollama error: {exc.response.text[:300]}",
        )

    return {"status": "ok", "model": model_name}


@router.delete("/v1/models/{model_name:path}")
async def delete_model(model_name: str, request: Request):
    """Delete a model from Ollama."""
    host = _ollama_model_host(request.app.state.engine, model_name=model_name)
    if host is None:
        raise HTTPException(
            status_code=501,
            detail="Model deletion requires an unambiguous Ollama host",
        )

    import httpx as _httpx

    try:
        async with _httpx.AsyncClient(base_url=host, timeout=30.0) as client:
            resp = await client.request(
                "DELETE",
                "/api/delete",
                json={"name": model_name},
            )
        resp.raise_for_status()
    except (_httpx.ConnectError, _httpx.TimeoutException) as exc:
        raise HTTPException(status_code=502, detail=f"Ollama unreachable: {exc}")
    except _httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=exc.response.status_code,
            detail=f"Ollama error: {exc.response.text[:300]}",
        )

    return {"status": "deleted", "model": model_name}


@router.post("/v1/cloud/reload")
async def reload_cloud_engine(request: Request):
    """Hot-reload cloud API keys and (re-)initialize the cloud engine.

    Called by the desktop app immediately after the user saves a cloud API
    key so that cloud models become available without a full app restart.
    """
    import os

    submitted_keys: dict[str, str] | None = None
    try:
        body = await request.json()
        raw_keys = body.get("keys") if isinstance(body, dict) else None
        if isinstance(raw_keys, dict):
            submitted_keys = {
                str(k): str(v)
                for k, v in raw_keys.items()
                if str(k).endswith("_API_KEY")
            }
    except Exception:
        submitted_keys = None

    if submitted_keys is not None:
        for key, value in submitted_keys.items():
            if value:
                os.environ[key] = value
            else:
                os.environ.pop(key, None)
    else:
        # Compatibility fallback for non-desktop/manual configurations.
        keys_path = get_config_dir() / "cloud-keys.env"
        if keys_path.exists():
            for raw_line in keys_path.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    val = v.strip()
                    if (val.startswith('"') and val.endswith('"')) or (
                        val.startswith("'") and val.endswith("'")
                    ):
                        if len(val) >= 2:
                            val = val[1:-1]
                    os.environ[k.strip()] = val

    # Try to build a fresh CloudEngine.
    try:
        from openjarvis.engine.cloud import CloudEngine
        from openjarvis.engine.multi import MultiEngine

        cloud = CloudEngine()
        if not cloud.health():
            return {
                "status": "no_cloud",
                "message": "No cloud models available (check API keys)",
            }
    except Exception as exc:
        return {"status": "error", "message": str(exc)}

    # Locate the innermost engine, working through InstrumentedEngine layers.
    outer = request.app.state.engine
    inner = getattr(outer, "_inner", outer)

    if isinstance(inner, MultiEngine):
        # Replace or insert the cloud entry in the existing MultiEngine.
        new_engines = [(k, e) for k, e in inner._engines if k != "cloud"]
        new_engines.append(("cloud", cloud))
        inner._engines = new_engines
        inner._refresh_map()
    else:
        # Wrap the existing engine (which may be security-wrapped) with a new
        # MultiEngine that includes the cloud engine.
        engine_name = getattr(request.app.state, "engine_name", "local")
        new_multi = MultiEngine([(engine_name, inner), ("cloud", cloud)])
        if hasattr(outer, "_inner"):
            outer._inner = new_multi
        else:
            request.app.state.engine = new_multi
        request.app.state.engine_name = "multi"

    return {"status": "ok", "message": "Cloud engine reloaded"}


@router.get("/v1/savings")
async def savings(request: Request):
    """Return savings summary compared to cloud providers.

    Only includes telemetry from the current server session so that
    counters start at zero each time a new model + agent is launched.
    """
    from openjarvis.core.config import DEFAULT_CONFIG_DIR
    from openjarvis.server.savings import compute_savings, savings_to_dict
    from openjarvis.telemetry.aggregator import TelemetryAggregator

    db_path = DEFAULT_CONFIG_DIR / "telemetry.db"
    if not db_path.exists():
        empty = compute_savings(0, 0, 0)
        return savings_to_dict(empty)

    session_start = getattr(request.app.state, "session_start", None)

    agg = TelemetryAggregator(db_path)
    try:
        # current_methodology_only excludes pre-fix legacy rows from
        # the leaderboard's per-token efficiency numerator/denominator
        # — see the comment on _time_filter for the bimodal-Wh/token
        # background.
        summary = agg.summary(since=session_start, current_methodology_only=True)
        # Exclude cloud model tokens from savings — only local
        # inference counts toward cost savings.
        _cloud_prefixes = (
            "gpt-",
            "o1-",
            "o3-",
            "o4-",
            "claude-",
            "gemini-",
            "openrouter/",
        )
        local_models = [
            m
            for m in summary.per_model
            if not any(m.model_id.startswith(p) for p in _cloud_prefixes)
        ]
        result = compute_savings(
            prompt_tokens=sum(m.prompt_tokens for m in local_models),
            completion_tokens=sum(m.completion_tokens for m in local_models),
            total_calls=sum(m.call_count for m in local_models),
            session_start=session_start if session_start else 0.0,
            prompt_tokens_evaluated=sum(
                m.prompt_tokens_evaluated for m in local_models
            ),
        )
        return savings_to_dict(result)
    finally:
        agg.close()


@router.post("/v1/telemetry/reset")
async def reset_telemetry():
    """Clear all stored telemetry records.

    Useful after updating token-counting methodology — clears
    historical records that were computed under the old rules so
    that the savings dashboard and leaderboard submissions start
    fresh with corrected values.
    """
    from openjarvis.core.config import DEFAULT_CONFIG_DIR
    from openjarvis.telemetry.aggregator import TelemetryAggregator

    db_path = DEFAULT_CONFIG_DIR / "telemetry.db"
    if not db_path.exists():
        return {"status": "ok", "records_cleared": 0}

    agg = TelemetryAggregator(db_path)
    try:
        count = agg.clear()
    finally:
        agg.close()
    return {"status": "ok", "records_cleared": count}


@router.get("/v1/info")
async def server_info(request: Request):
    """Return server configuration: model, agent, engine."""
    agent = getattr(request.app.state, "agent", None)
    agent_id = getattr(agent, "agent_id", None) if agent else None
    # Fall back to configured agent name if agent didn't instantiate
    if agent_id is None:
        agent_id = getattr(request.app.state, "agent_name", None)
    return {
        "model": getattr(request.app.state, "model", ""),
        "agent": agent_id,
        "engine": getattr(request.app.state, "engine_name", ""),
    }


@router.get("/v1/system/stats")
def system_stats():
    """How busy the machine Jarvis runs on is, in percent."""
    import psutil

    from openjarvis.core.config import DEFAULT_CONFIG_DIR

    folder = DEFAULT_CONFIG_DIR if DEFAULT_CONFIG_DIR.exists() else "/"
    return {
        "cpu": psutil.cpu_percent(interval=0.1),
        "memory": psutil.virtual_memory().percent,
        "disk": psutil.disk_usage(str(folder)).percent,
    }


@router.get("/health")
def health(request: Request):
    """Health check endpoint.

    ``engine.health()`` performs blocking network I/O. Defining this endpoint
    synchronously lets FastAPI run it in its threadpool so a slow engine check
    cannot stop the event loop from serving other requests.
    """
    engine = request.app.state.engine
    healthy = engine.health()
    if not healthy:
        raise HTTPException(status_code=503, detail="Engine unhealthy")
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Channel endpoints
# ---------------------------------------------------------------------------


@router.get("/v1/channels")
async def list_channels(request: Request):
    """List available messaging channels."""
    bridge = getattr(request.app.state, "channel_bridge", None)
    if bridge is None:
        return {"channels": [], "message": "Channel bridge not configured"}
    channels = bridge.list_channels()
    return {"channels": channels, "status": bridge.status().value}


@router.post("/v1/channels/send")
async def channel_send(request: Request):
    """Send a message to a channel."""
    bridge = getattr(request.app.state, "channel_bridge", None)
    if bridge is None:
        raise HTTPException(status_code=503, detail="Channel bridge not configured")

    body = await request.json()
    channel_name = body.get("channel", "")
    content = body.get("content", "")
    conversation_id = body.get("conversation_id", "")

    if not channel_name or not content:
        raise HTTPException(
            status_code=400,
            detail="'channel' and 'content' are required",
        )

    ok = bridge.send(channel_name, content, conversation_id=conversation_id)
    if not ok:
        raise HTTPException(status_code=502, detail="Failed to send message")
    return {"status": "sent", "channel": channel_name}


@router.get("/v1/channels/status")
async def channel_status(request: Request):
    """Return channel bridge connection status."""
    bridge = getattr(request.app.state, "channel_bridge", None)
    if bridge is None:
        return {"status": "not_configured"}
    return {"status": bridge.status().value}


# ---------------------------------------------------------------------------
# Security scan endpoint
# ---------------------------------------------------------------------------


@router.get("/v1/security/scan")
async def security_scan():
    """Run a read-only security environment audit and return findings."""
    from openjarvis.cli.scan_cmd import PrivacyScanner

    scanner = PrivacyScanner()
    results = await asyncio.to_thread(scanner.run_all)
    return {
        "has_warnings": any(r.status == "warn" for r in results),
        "has_failures": any(r.status == "fail" for r in results),
        "findings": [
            {
                "name": r.name,
                "status": r.status,
                "message": r.message,
                "platform": r.platform,
            }
            for r in results
        ],
    }


__all__ = ["router"]
