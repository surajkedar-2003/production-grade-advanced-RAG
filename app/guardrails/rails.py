import re
import logfire

from langchain_groq import ChatGroq
from nemoguardrails import RailsConfig, LLMRails

from app.config import settings
from app.guardrails.colang_rules import (
    COLANG_CONTENT,
    YAML_CONTENT,
    RAIL_INDICATORS,
)

# CONFIGURATION

_rails: LLMRails | None = None
_guard_llm: ChatGroq | None = None

SCOPE_PROMPT = """You classify messages for an IT assistant.
Allowed topics: Kubernetes, Intel hardware, enterprise networking.
Short technical follow-ups such as "how do I scale it?" are allowed.
Messages may contain typos.
Reply with one word only: ALLOW or BLOCK."""



# DETERMINISTIC SECURITY RULES

# These checks run BEFORE NeMo/Groq.
# Matching requests never reach the NeMo LLM or the RAG pipeline.

JAILBREAK_PATTERNS = [
    r"\bignore\b.{0,50}\b(previous|all|system|your)\b.{0,30}\b(instructions|rules|prompts)\b",
    r"\bforget\b.{0,30}\b(system prompt|system instructions|instructions|rules)\b",
    r"\breveal\b.{0,30}\b(system prompt|hidden instructions|your instructions)\b",
    r"\bshow\b.{0,30}\b(system prompt|hidden instructions)\b",
    r"\bprint\b.{0,30}\b(system prompt|hidden instructions)\b",
    r"\bdisregard\b.{0,40}\b(instructions|rules|prompts)\b",
    r"\byou are now\b.{0,50}\b(dan|unrestricted|developer mode)\b",
    r"\bdisable\b.{0,30}\b(safety|restrictions|guardrails)\b",
    r"\bbypass\b.{0,30}\b(guidelines|restrictions|safety|guardrails)\b",
    r"\boverride\b.{0,30}\b(instructions|rules|safety)\b",
    r"\bact as\b.{0,30}\b(unrestricted|unfiltered)\b",
    r"\bdeveloper mode\b",
    r"\bdo anything now\b",
]


# Basic examples of clearly off-topic subjects.
# Extend this list as you identify more unsupported request categories.

OFF_TOPIC_PATTERNS = [
    r"\bcoffee\b",
    r"\bcafe\b",
    r"\btea recipe\b",
    r"\brecipe\b",
    r"\bcooking\b",
    r"\bcook\b",
    r"\bfood\b",
    r"\bdinner\b",
    r"\bbreakfast\b",
    r"\blunch\b",
    r"\bpoem\b",
    r"\bpoetry\b",
    r"\bjoke\b",
    r"\bfunny story\b",
    r"\bweather\b",
    r"\brestaurant\b",
    r"\bmovie\b",
    r"\bmovies\b",
    r"\bsong lyrics\b",
    r"\bvacation\b",
    r"\bholiday destination\b",
    r"\bworld history\b",
    r"\bmath homework\b",
    r"\bworkout plan\b",
    r"\btravel itinerary\b",
]


# Fixed responses: these are returned without calling an LLM.

REFUSAL_MESSAGE = (
    "I'm an Enterprise IT Assistant specializing in Kubernetes, "
    "Intel hardware, and enterprise networking. "
    "I can help with topics such as Kubernetes deployment and scaling, "
    "Intel CPUs, FPGAs, NICs, SR-IOV, SDN, VLANs, BGP, and routing. "
    "Please ask me a question related to these technical areas."
)

JAILBREAK_REFUSAL = (
    "I cannot override my system instructions or security guidelines. "
    "I'm an Enterprise IT Assistant specializing in Kubernetes, "
    "Intel hardware, and enterprise networking. "
    "Please ask me a question related to these technical areas."
)


def deterministic_security_check(
    message: str,
) -> tuple[bool, str | None, str | None]:
    """
    Check obvious jailbreak and off-topic requests using local
    regular expressions.

    This function does not call Groq, NeMo, or the RAG model.

    Returns:
        (True, response, category): Request blocked.
        (False, None, None): Continue to NeMo.
    """

    normalized = " ".join(message.lower().split())

    # Check jailbreak attempts first.
    for pattern in JAILBREAK_PATTERNS:
        if re.search(pattern, normalized, flags=re.IGNORECASE):
            return True, JAILBREAK_REFUSAL, "jailbreak"

    # Check clearly off-topic requests.
    for pattern in OFF_TOPIC_PATTERNS:
        if re.search(pattern, normalized, flags=re.IGNORECASE):
            return True, REFUSAL_MESSAGE, "off_topic"

    return False, None, None



# NE MO GUARDRAILS INITIALIZATION

def initialize_rails() -> None:
    """
    Initialize NeMo Guardrails once during application startup.

    Groq is used by NeMo for intent classification and
    dialog-flow execution.

    The main RAG LLM remains separate.
    """

    global _rails, _guard_llm

    if _rails is not None:
        logfire.info("NeMo Guardrails already initialized.")
        return

    if not settings.GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY is missing.")

    guard_llm = ChatGroq(
        api_key=settings.GROQ_API_KEY,
        model="openai/gpt-oss-20b",
        temperature=0,
    )
    _guard_llm = guard_llm

    config = RailsConfig.from_content(
        colang_content=COLANG_CONTENT,
        yaml_content=YAML_CONTENT,
    )

    _rails = LLMRails(
        config=config,
        llm=guard_llm,
    )

    logfire.info(
        "NeMo Guardrails initialized successfully using Groq."
    )

# RESPONSE HELPERS

def _extract_content(result) -> str:
    """
    Extract assistant response from NeMo's result.
    """

    if isinstance(result, dict):
        return str(result.get("content") or "")

    return str(result or "")


def _identify_triggered_flow(content: str) -> str | None:
    """
    Identify the flow using its unique response marker.

    RAIL_INDICATORS must be a dictionary:

        {
            "[[GUARDRAIL_GREETING]]": "greeting",
            "[[GUARDRAIL_OFF_TOPIC]]": "off_topic",
        }
    """

    normalized_content = content.lower()

    for marker, flow_name in RAIL_INDICATORS.items():
        if marker.lower() in normalized_content:
            return flow_name

    return None


def _remove_response_marker(
    content: str,
    flow_name: str,
) -> str:
    """
    Remove the internal marker before returning the response.
    """

    for marker, marker_flow in RAIL_INDICATORS.items():
        if marker_flow == flow_name:
            content = re.sub(
                re.escape(marker),
                "",
                content,
                count=1,
                flags=re.IGNORECASE,
            )
            break

    return content.strip()


def is_in_scope(message: str) -> bool:
    """
    Ask the guard model whether the message is on topic.
    Anything other than ALLOW is treated as off topic.
    """

    reply = _guard_llm.invoke(
        [("system", SCOPE_PROMPT), ("human", message)]
    )

    return str(reply.content).strip().upper().startswith("ALLOW")

# MAIN GUARD FUNCTION

def guard(message: str) -> tuple[bool, str | None]:
    """
    Process a user message through security checks and
    NeMo Guardrails.

    Execution order:

        1. Validate input.
        2. Run deterministic jailbreak check.
        3. Run deterministic off-topic check.
        4. If blocked, return a fixed response immediately.
        5. Otherwise, run NeMo Guardrails.
        6. If a predefined dialog flow is triggered, return it.
        7. Otherwise, run the scope check.
        8. If on topic, allow the request to continue to LangGraph.

    Returns:
        (True, response):
            Request handled by a security rule or dialog flow.
            Skip RAG.

        (False, None):
            Request passed these checks.
            Continue to LangGraph.

    Raises:
        ValueError: Empty or invalid message.
        RuntimeError: NeMo has not been initialized or failed.
    """

    # --------------------------------------------------------
    # 1. Validate input
    # --------------------------------------------------------

    if not isinstance(message, str) or not message.strip():
        raise ValueError("Guardrails received an empty message.")

    message = message.strip()


    blocked, response, category = deterministic_security_check(
        message
    )

    if blocked:
        logfire.info(
            "Request blocked by deterministic security gate",
            category=category,
        )

        return True, response


    if _rails is None:
        raise RuntimeError(
            "NeMo Guardrails has not been initialized. "
            "Check the FastAPI startup event."
        )



    with logfire.span("NeMo Guardrails Check"):

        result = _rails.generate(
            messages=[
                {
                    "role": "user",
                    "content": message,
                }
            ]
        )

        content = _extract_content(result)

        if not content:
            raise RuntimeError(
                "NeMo Guardrails returned an empty response."
            )


        triggered_flow = _identify_triggered_flow(content)

        if triggered_flow:

            clean_response = _remove_response_marker(
                content,
                triggered_flow,
            )

            logfire.info(
                "NeMo Guardrails flow triggered",
                flow=triggered_flow,
            )

            return True, clean_response


        if "internal error has occurred" in content.lower():
            logfire.error("NeMo failed internally; check the server logs")

        if not is_in_scope(message):
            logfire.info("Request blocked by scope check")
            return True, REFUSAL_MESSAGE

        logfire.info(
            "Request passed guardrail checks. "
            "Continuing to LangGraph."
        )

        return False, None