"""Email processing agent (Google ADK).

Workflow for one incoming support email:

1. Parse the input (JSON ``{"fromEmailAddress", "subject", "body", "dateTime"}``
   or plain text) into session state.
2. ``GenerateEmail``: classify sentiment/intention/urgency, extract customer
   fields, and rewrite the email into a knowledge-base question.
3. Route to a tool agent for the intention, which queries an Agentspace
   (Vertex AI Search / Discovery Engine) app if one is configured.
4. Draft an HTML reply.
5. ``ReviewEmail``: review -> (stop if "No further comments.") -> revise,
   up to ``EMAIL_MAX_REVIEWS`` times.
6. Emit the result as a JSON document.

Run locally with ``python -m adk.agent ["email text or JSON"]``.
"""

import asyncio
import json
import logging
import os
import re
import sys
import uuid
from collections.abc import AsyncGenerator
from typing import Any, ClassVar

import google.auth
import google.auth.transport.requests
import httpx
from google.adk.agents import BaseAgent, LlmAgent, LoopAgent, SequentialAgent
from google.adk.agents.invocation_context import InvocationContext
from google.adk.events import Event, EventActions
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types
from pydantic import BaseModel, Field, ValidationError
from typing_extensions import override

from . import utils

# --- Constants ---
# The application name for ADK. This should be unique to your application.
APP_NAME = "email_processing_app"
# Any Gemini model name, or a LiteLLM model string if you add LiteLLM yourself.
MODEL = utils.getValue("EMAIL_MODEL", "gemini-3.5-flash-lite")
MAX_REVIEWS = int(utils.getValue("EMAIL_MAX_REVIEWS", "3"))
HTTP_TIMEOUT_SECONDS = 60.0
NO_FURTHER_COMMENTS = "No further comments."
AGENTSPACE_URL_PLACEHOLDER = "<ENTERAGENTSPACEAPIURL_DEFAULTSEARCH>"

# --- Configure Logging ---
LOGLEVEL = os.getenv("LOGLEVEL", "WARNING").upper()
if LOGLEVEL not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
    LOGLEVEL = "WARNING"
logging.basicConfig(level=LOGLEVEL)
logger = logging.getLogger(__name__)
logger.setLevel(LOGLEVEL)


# --- Pydantic Schemas for structured input/output ---
class EmailContext(BaseModel):
    """Structured JSON email input. Only ``body`` is required."""

    fromEmailAddress: str | None = Field(None, description="The sender's email address.")
    subject: str | None = Field(None, description="The subject line of the email.")
    body: str = Field(..., description="The body of the email.")
    dateTime: str | None = Field(None, description="The date and time the email was sent.")


class EmailSentiment(BaseModel):
    """Structured sentiment output from the LLM."""

    sentiment: str = Field(description="The single word sentiment label of the email.")
    intention: str = Field(description="The category of action this email needs.")
    urgency: str = Field(description="The urgency level of the email.")
    keystatement: str = Field(description="A key statement about what the email is about and what it is asking.")


class EmailParser(BaseModel):
    """Structured parser output from the LLM."""

    customer_name: str = Field(description="The customer name, or 'unknown'.")
    customer_id: str = Field(description="The customer id, or 'unknown'.")
    date_range: str = Field(description="The date range, or 'unknown'.")
    meter_reading: str = Field(description="The meter reading, or 'unknown'.")


# --- Utility Functions ---
def _text_event(ctx: InvocationContext, author: str, text: str, state_delta: dict[str, Any] | None = None) -> Event:
    """Builds a model event; state changes go through ``state_delta`` so the
    session service records them (direct ``ctx.session.state`` writes are not
    persisted by ADK session services)."""
    return Event(
        invocation_id=ctx.invocation_id,
        author=author,
        branch=ctx.branch,
        content=types.Content(role="model", parts=[types.Part(text=text)]) if text else None,
        actions=EventActions(state_delta=state_delta or {}),
    )


def strip_code_fences(text: str | None) -> str | None:
    """Removes a surrounding ```html ... ``` (or plain ```) fence the model may add."""
    if not text:
        return text
    match = re.fullmatch(r"\s*```[a-zA-Z]*\s*\n(.*?)\n?\s*```\s*", text, flags=re.DOTALL)
    return match.group(1).strip() if match else text.strip()


def get_agentspace_url() -> str | None:
    """Returns the configured Agentspace search URL, or None if it is not set."""
    url = utils.getValue("AGENTSPACE_AI_URL")
    if not url or url == AGENTSPACE_URL_PLACEHOLDER or "/" not in url:
        return None
    return url


async def get_authenticated_client() -> httpx.AsyncClient:
    """Returns an httpx.AsyncClient, with a GCP bearer token when gcp_login=true.

    The caller owns the client and must close it (use ``async with``).
    """
    headers = {"Content-Type": "application/json"}
    if utils.getBool("gcp_login", default=True):
        logger.debug("Doing GCP authentication...")
        sa_json_file = utils.getValue("sa_json_file")

        def _fetch_token() -> str:
            # google-auth is synchronous; keep it off the event loop.
            scopes = ["https://www.googleapis.com/auth/cloud-platform"]
            if sa_json_file and os.path.exists(sa_json_file):
                credentials, _ = google.auth.load_credentials_from_file(sa_json_file, scopes=scopes)
            else:
                credentials, _ = google.auth.default(scopes=scopes)
            credentials.refresh(google.auth.transport.requests.Request())
            return credentials.token

        headers["Authorization"] = f"Bearer {await asyncio.to_thread(_fetch_token)}"
        project_id = utils.getValue("PROJECT_ID")
        if project_id:
            # Bill quota to the project when using user (ADC) credentials.
            headers["x-goog-user-project"] = project_id
    return httpx.AsyncClient(headers=headers, timeout=HTTP_TIMEOUT_SECONDS)


async def get_answer_content(
    client: httpx.AsyncClient,
    project_id: str,
    app_id: str,
    query_text: str,
    query_id: str,
    session_name: str,
    region: str,
) -> dict:
    """Runs an answer-generation query; returns the answer text and content chunks."""
    host = "discoveryengine.googleapis.com" if region == "global" else f"{region}-discoveryengine.googleapis.com"
    url = (
        f"https://{host}/v1alpha/projects/{project_id}/locations/{region}"
        f"/collections/default_collection/engines/{app_id}/servingConfigs/default_search:answer"
    )
    payload = {
        "query": {"text": query_text, "queryId": query_id},
        "session": session_name,
        "relatedQuestionsSpec": {"enable": True},
        "answerGenerationSpec": {
            "ignoreAdversarialQuery": True,
            "ignoreNonAnswerSeekingQuery": False,
            "ignoreLowRelevantContent": True,
            "includeCitations": True,
            "modelSpec": {"modelVersion": "stable"},
        },
    }

    try:
        response = await client.post(url, json=payload)
        response.raise_for_status()
        answer = response.json().get("answer", {})
        answer_text = answer.get("answerText", "")
        content_array = [
            ref["chunkInfo"]["content"]
            for ref in answer.get("references", [])
            if ref.get("chunkInfo", {}).get("content")
        ]
        if "A summary could not be generated for your search query" in answer_text:
            return {"answerText": "", "contentArray": []}
        return {"answerText": answer_text, "contentArray": content_array}
    except httpx.HTTPStatusError as e:
        logger.error("HTTP error during get_answer_content: %s %s", e.response.status_code, e.response.text)
        return {"answerText": f"An HTTP error occurred: {e.response.status_code}", "contentArray": []}
    except Exception as e:  # noqa: BLE001 - the sample degrades to "no tool result"
        logger.error("Unexpected error during get_answer_content: %s", e)
        return {"answerText": "An unexpected error occurred.", "contentArray": []}


async def run_agentspace_url_query(client: httpx.AsyncClient, agentspace_ai_url: str | None, body_text: str | None) -> str:
    """Searches the Agentspace app, then asks it for a generated answer.

    Returns "" when Agentspace is not configured or there is nothing to ask.
    """
    if not agentspace_ai_url or "/" not in agentspace_ai_url or not body_text:
        return ""
    try:
        # https://<host>/v1alpha/projects/<p>/locations/<r>/collections/<c>/engines/<e>/servingConfigs/...
        url_parts = agentspace_ai_url.split("/")
        project_id = url_parts[url_parts.index("projects") + 1]
        region = url_parts[url_parts.index("locations") + 1]
        app_id = url_parts[url_parts.index("engines") + 1]

        payload = {
            "query": body_text,
            "pageSize": 100,
            "queryExpansionSpec": {"condition": "AUTO"},
            "spellCorrectionSpec": {"mode": "AUTO"},
            "languageCode": "en-US",
            "contentSearchSpec": {"extractiveContentSpec": {"maxExtractiveAnswerCount": 1}},
            "userInfo": {"timeZone": "Europe/London"},
            "session": f"projects/{project_id}/locations/{region}/collections/default_collection/engines/{app_id}/sessions/-",
        }

        logger.debug("Calling Agentspace search: %s", agentspace_ai_url)
        response = await client.post(agentspace_ai_url, json=payload)
        response.raise_for_status()

        session_info = response.json().get("sessionInfo", {})
        session_name = session_info.get("name")
        query_id = session_info.get("queryId")
        if not (session_name and query_id):
            logger.warning("Session name or query ID not found in Agentspace response.")
            return ""

        answer = await get_answer_content(client, project_id, app_id, body_text, query_id, session_name, region)
        return answer.get("answerText", "")
    except (ValueError, IndexError):
        logger.error("AGENTSPACE_AI_URL is not a Discovery Engine servingConfigs URL: %s", agentspace_ai_url)
        return ""
    except httpx.HTTPStatusError as e:
        logger.error("HTTP error during run_agentspace_url_query: %s %s", e.response.status_code, e.response.text)
        return f"An HTTP error occurred: {e.response.status_code}."
    except Exception as e:  # noqa: BLE001
        logger.error("General error during run_agentspace_url_query: %s", e)
        return "An unexpected error occurred."


async def query_agentspace(query: str | None) -> str:
    """Opens a client, runs one Agentspace query and closes the client.

    Returns "" (without needing GCP credentials) when Agentspace is not configured.
    """
    url = get_agentspace_url()
    if not url or not query:
        return ""
    try:
        async with await get_authenticated_client() as client:
            return await run_agentspace_url_query(client, url, query)
    except Exception as e:  # noqa: BLE001 - e.g. no Application Default Credentials
        logger.error("Could not query Agentspace: %s", e)
        return f"Knowledge base unavailable: {e}"


# --- Tool Agents ---
class _BaseToolAgent(BaseAgent):
    """Base class for the per-intention tool agents: asks the Agentspace app the
    rewritten question and stores the answer in ``tool_result``."""

    @override
    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        query = ctx.session.state.get("rewritten_query") or ctx.session.state.get("topic")
        result = await query_agentspace(query)
        yield _text_event(ctx, self.name, result, {"tool_result": result})


class HardwareToolAgent(_BaseToolAgent):
    pass


class SoftwareToolAgent(_BaseToolAgent):
    pass


class GenericITToolAgent(_BaseToolAgent):
    pass


class WindowsToolAgent(_BaseToolAgent):
    pass


class UnixToolAgent(_BaseToolAgent):
    pass


class NetworkToolAgent(_BaseToolAgent):
    pass


class PolicyToolAgent(_BaseToolAgent):
    pass


class CustomerAccountToolAgent(_BaseToolAgent):
    pass


class FAQToolAgent(_BaseToolAgent):
    pass


class CustomerDataToolAgent(_BaseToolAgent):
    pass


class CustomerPaymentToolAgent(_BaseToolAgent):
    pass


class OtherToolAgent(_BaseToolAgent):
    pass


class CustomerMeterToolAgent(BaseAgent):
    """Handles customer meter updates: checks the customer exists, then
    acknowledges the update."""

    @staticmethod
    def _add_meter_update_acknowledgement(draft_response: str) -> str:
        return draft_response + "\n\nNote: A meter update has been applied to the customer's record."

    @override
    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        parsed = ctx.session.state.get("email_parser_obj") or {}
        fields = [parsed.get(k) or "unknown" for k in ("customer_name", "customer_id", "date_range", "meter_reading")]

        if any(str(v).strip().lower() == "unknown" for v in fields):
            result = "You have not specified all the required customer name, id, meter reading or date range details."
        elif not get_agentspace_url():
            result = "The customer record could not be checked because no knowledge base is configured."
        else:
            answer = await query_agentspace(f"Is there a customer with the customer_id {fields[1]}?")
            if answer.startswith(("An HTTP error occurred", "An unexpected error occurred", "Knowledge base unavailable")):
                result = f"An error occurred while checking the customer ID: {answer}"
            elif re.search(r"\byes\b", answer, flags=re.IGNORECASE):
                result = self._add_meter_update_acknowledgement("The customer exists in the system.")
            else:
                result = "The customer specified does not exist in the system."

        yield _text_event(ctx, self.name, result, {"tool_result": result})


class ReviewGateAgent(BaseAgent):
    """Ends the review loop (escalate) once the reviewer has nothing more to add,
    so the reviser does not rewrite an already-approved draft."""

    @override
    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        comments = str(ctx.session.state.get("email_review_comments") or "")
        if NO_FURTHER_COMMENTS.lower() in comments.lower():
            yield Event(
                invocation_id=ctx.invocation_id,
                author=self.name,
                branch=ctx.branch,
                actions=EventActions(escalate=True),
            )


# Intention label (from the sentiment agent) -> tool agent class.
TOOL_AGENT_CLASSES: dict[str, type[BaseAgent]] = {
    "Generic IT Issue": GenericITToolAgent,
    "Hardware Issue": HardwareToolAgent,
    "Software Issue": SoftwareToolAgent,
    "Windows IT Issue": WindowsToolAgent,
    "Unix IT Issue": UnixToolAgent,
    "Network Issue": NetworkToolAgent,
    "Policy Question": PolicyToolAgent,
    "Customer Account Issue": CustomerAccountToolAgent,
    "FAQ Request": FAQToolAgent,
    "Customer Data Request": CustomerDataToolAgent,
    "Customer Payment Request": CustomerPaymentToolAgent,
    "Customer Meter Request": CustomerMeterToolAgent,
    "Other": OtherToolAgent,
}


# --- Custom Orchestrator Agent ---
class CustomEmailProcessorAgent(BaseAgent):
    """Orchestrates the multi-step workflow for processing IT support emails."""

    DEFAULT_FROM: ClassVar[str] = "a customer"
    DEFAULT_SUBJECT: ClassVar[str] = "a new support request"

    emailGenerator: LlmAgent
    sequential_agent: SequentialAgent
    loop_agent: LoopAgent
    tool_agents: dict[str, BaseAgent]

    model_config = {"arbitrary_types_allowed": True}

    def __init__(
        self,
        name: str,
        queryRewriter: LlmAgent,
        sentimentReviewer: LlmAgent,
        emailParser: LlmAgent,
        emailGenerator: LlmAgent,
        emailReviewer: LlmAgent,
        emailReviser: LlmAgent,
        max_reviews: int = MAX_REVIEWS,
    ):
        sequential_agent = SequentialAgent(
            name="GenerateEmail", sub_agents=[sentimentReviewer, emailParser, queryRewriter]
        )
        loop_agent = LoopAgent(
            name="ReviewEmail",
            sub_agents=[emailReviewer, ReviewGateAgent(name="ReviewGate"), emailReviser],
            max_iterations=max_reviews,
        )
        # One instance per intention, registered as sub-agents so they appear
        # in the agent tree (adk web graph) and get a proper parent.
        tool_agents = {label: cls(name=cls.__name__) for label, cls in TOOL_AGENT_CLASSES.items()}

        super().__init__(
            name=name,
            emailGenerator=emailGenerator,
            sequential_agent=sequential_agent,
            loop_agent=loop_agent,
            tool_agents=tool_agents,
            sub_agents=[sequential_agent, *tool_agents.values(), emailGenerator, loop_agent],
        )

    @classmethod
    def parse_input(cls, text: str | None) -> dict[str, str]:
        """Turns the user message (JSON EmailContext or plain text) into state values."""
        text = (text or "").strip()
        state = {"from_email_address": cls.DEFAULT_FROM, "subject": cls.DEFAULT_SUBJECT, "topic": text}
        if text.startswith("{"):
            try:
                email = EmailContext.model_validate_json(text)
            except ValidationError as e:
                logger.warning("Input looked like JSON but is not a valid email payload; using it as text: %s", e)
            else:
                state["from_email_address"] = email.fromEmailAddress or cls.DEFAULT_FROM
                state["subject"] = email.subject or cls.DEFAULT_SUBJECT
                state["topic"] = email.body
        return state

    @staticmethod
    def _user_text(ctx: InvocationContext) -> str | None:
        content = ctx.user_content
        if content and content.parts:
            texts = [p.text for p in content.parts if p.text]
            if texts:
                return "\n".join(texts)
        return ctx.session.state.get("topic")

    @override
    async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
        email_state = self.parse_input(self._user_text(ctx))
        if not email_state["topic"]:
            yield _text_event(ctx, self.name, "Please provide the email text to process.")
            return

        # Reset per-email values so a reused session does not leak old results.
        yield _text_event(
            ctx,
            self.name,
            "",
            {**email_state, "tool_result": "", "email_draft": "", "email_review_comments": ""},
        )

        async for event in self.sequential_agent.run_async(ctx):
            yield event

        sentiment = ctx.session.state.get("email_sentiment_obj") or {}
        tool_agent = self.tool_agents.get(sentiment.get("intention"), self.tool_agents["Generic IT Issue"])
        async for event in tool_agent.run_async(ctx):
            yield event

        async for event in self.emailGenerator.run_async(ctx):
            yield event

        if not str(ctx.session.state.get("email_draft") or "").strip():
            yield _text_event(ctx, self.name, "No email draft could be generated.")
            return

        async for event in self.loop_agent.run_async(ctx):
            yield event

        state = ctx.session.state
        review_comments = str(state.get("email_review_comments") or "").strip()
        result = {
            "email_data": {
                "fromEmailAddress": state.get("from_email_address"),
                "subject": state.get("subject"),
                "body": state.get("topic"),
            },
            "answer": {
                "email_draft": strip_code_fences(state.get("email_draft")),
                "tool_results": state.get("tool_result") or "",
            },
            "metadata": {
                "email_sentiment": sentiment.get("sentiment"),
                "email_intention": sentiment.get("intention"),
                "email_urgency": sentiment.get("urgency"),
                "email_keystatements": sentiment.get("keystatement"),
                "email_review_comments": review_comments.split("\n\n")[-1].strip() if review_comments else "",
            },
        }
        yield _text_event(ctx, self.name, json.dumps(result, indent=2))


# --- LLM Agent Instructions ---
# ADK fills {key} from session state; {key?} is optional (empty if unset).
helpbot_instruction = (
    "You are HelpBot, an automated IT helpdesk email chatbot for a corporate IT support desk. "
    "You know common IT problems with Windows and Linux. "
    "Respond professionally and empathetically in email format for semi-IT literate users. "
    "Limit responses to IT, HR, FAQ, Customer issues, Customer meter updates and policy topics only. "
    "Be truthful, never lie or make up facts; if unsure, explain why. "
    "Cite references when possible. "
    "Request further info with clear steps if needed. "
    "If unable to resolve, state any additional info needed to escalate or other sources to consult. "
    "When providing instructions or lists, use numbered lists. Use <b> for emphasis on key words or phrases. "
    "Return the full email text as HTML only, do not return any other text and do not wrap it in a code block. "
    "Wrap the response in <html><body>...</body></html> tags. "
    "You may use multiple paragraphs, headings, and ordered/unordered lists to structure your response, "
    "and simple HTML tags like <b> and <p>."
)

reviewer_instruction = (
    "You are an expert email reviewer. Review the email provided: {email_draft}. Provide 1-2 sentences of constructive "
    "criticism on how to improve it. Focus on clarity, tone, and professionalism. "
    f"When you are finished reviewing and have nothing more to add, respond with exactly '{NO_FURTHER_COMMENTS}'"
)

reviser_instruction = (
    "You are an expert email reviser. You have been given an email draft: {email_draft} and review comments: "
    "{email_review_comments}. Apply the review comments to the email draft to create a new, improved draft. "
    "Keep it as HTML wrapped in <html><body>...</body></html>, not in a code block. "
    "Return only the revised email draft, with no additional commentary."
)

sentiment_instruction = (
    "You are an expert in analyzing email sentiment. Review the email provided: {topic}. "
    "Output ONLY the following: "
    "1. A single word sentiment label (e.g. 'Positive', 'Neutral', 'Negative'). "
    "2. The intention: categorize the action this email needs into exactly one of these categories: "
    + ", ".join(f"'{label}'" for label in TOOL_AGENT_CLASSES)
    + ". "
    "3. A single urgency label: 'Low', 'Medium', 'High' or 'Critical' if the email is clearly urgent or high "
    "priority; if not clearly specified, return 'Normal'. "
    "4. A key statement about what the email is about and what it is asking. Make the summary concise and capture "
    "the key actions and facts. "
    "Format your response as a JSON object matching the EmailSentiment schema. "
    "Do not output anything else."
)

query_rewriter_instruction = (
    "You are an expert on Agentspace AI apps. "
    "Your role is to ensure Agentspace AI apps RESTful API will return a relevant answer. "
    "Rewrite the following text - {topic} - into a direct, succinct question that an AI knowledge base can easily "
    "answer. The question should begin with 'what' or a similar interrogative. Return only the rephrased question."
)

parser_instruction = (
    "You are an expert in analyzing email contents. Review the email provided: {topic}. "
    "Output ONLY the following: "
    "1. A single customer name. "
    "2. A single customer id. "
    "3. A date range for an account, with a start date and an end date. If only one date is given, use it for both. "
    "4. A single meter reading. "
    "For any value that is not specified in the email, return 'unknown'. "
    "Format your response as a JSON object matching the EmailParser schema. "
    "Do not output anything else."
)

_creative = types.GenerateContentConfig(temperature=0.8, top_p=1)
_precise = types.GenerateContentConfig(temperature=0.1)

# --- Define the individual LLM agents ---
queryRewriter = LlmAgent(
    name="QueryRewriter",
    model=MODEL,
    instruction=query_rewriter_instruction,
    generate_content_config=_precise,
    output_key="rewritten_query",
)

emailGenerator = LlmAgent(
    name="EmailGenerator",
    model=MODEL,
    generate_content_config=_creative,
    instruction=helpbot_instruction
    + (
        " Generate the complete email draft for the following customer inquiry: {topic}. "
        "The original email was from {from_email_address} with the subject '{subject}'. "
        "Use the tool result if available to help inform your response: {tool_result?}. "
        "Provide ONLY the email content, with no introductory or concluding remarks."
    ),
    output_key="email_draft",
)

emailReviewer = LlmAgent(
    name="EmailReviewer",
    model=MODEL,
    generate_content_config=_creative,
    instruction=reviewer_instruction,
    output_key="email_review_comments",
)

emailReviser = LlmAgent(
    name="EmailReviser",
    model=MODEL,
    generate_content_config=_creative,
    instruction=reviser_instruction,
    output_key="email_draft",
)

sentimentReviewer = LlmAgent(
    name="EmailSentimentReviewer",
    model=MODEL,
    generate_content_config=_precise,
    instruction=sentiment_instruction,
    output_schema=EmailSentiment,
    output_key="email_sentiment_obj",
)

emailParser = LlmAgent(
    name="EmailParser",
    model=MODEL,
    generate_content_config=_precise,
    instruction=parser_instruction,
    output_schema=EmailParser,
    output_key="email_parser_obj",
)

# --- Create the custom agent instance (discovered by `adk web` / `adk deploy`) ---
root_agent = CustomEmailProcessorAgent(
    name="CustomEmailProcessorAgent",
    queryRewriter=queryRewriter,
    sentimentReviewer=sentimentReviewer,
    emailParser=emailParser,
    emailGenerator=emailGenerator,
    emailReviewer=emailReviewer,
    emailReviser=emailReviser,
)


# --- Local runner ---
async def call_agent_async(user_input: str, log: logging.Logger | None = None, agent: BaseAgent | None = None) -> str:
    """Runs the workflow for one email (JSON EmailContext string or plain text)
    in a fresh in-memory session and returns the final JSON result string."""
    log = log or logger
    user_id = str(uuid.uuid4())
    session_id = str(uuid.uuid4())

    session_service = InMemorySessionService()
    await session_service.create_session(app_name=APP_NAME, user_id=user_id, session_id=session_id)
    runner = Runner(agent=agent or root_agent, app_name=APP_NAME, session_service=session_service)

    content = types.Content(role="user", parts=[types.Part(text=user_input)])
    final_response = ""
    async for event in runner.run_async(user_id=user_id, session_id=session_id, new_message=content):
        if event.is_final_response() and event.content and event.content.parts and event.content.parts[0].text:
            final_response = event.content.parts[0].text
    log.debug("Final response: %s", final_response)
    await runner.close()
    return final_response


if __name__ == "__main__":
    json_message = json.dumps(
        {
            "fromEmailAddress": "johndoe@example.com",
            "subject": "Urgent: My laptop is not turning on",
            "body": "Hi, my laptop is not turning on. I've tried charging it and pressing the power button multiple times.",
        },
        indent=2,
    )
    # Default to the JSON example if no argument is provided.
    user_message = sys.argv[1] if len(sys.argv) > 1 else json_message
    print(asyncio.run(call_agent_async(user_message)))
