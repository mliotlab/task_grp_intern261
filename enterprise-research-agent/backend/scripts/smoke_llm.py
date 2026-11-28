"""Run in the backend image: python scripts/smoke_llm.py. No API key/DB needed."""

from app.core.config import Settings
from workers.llm import LLMEvidence, get_llm_adapter


def main() -> None:
    # Force mock even when the container's .env selects Gemini.
    adapter = get_llm_adapter(Settings(_env_file=None, llm_provider="mock"))
    evidence = [LLMEvidence("c1", "d1", "sample.pdf", "PEP enforces access decisions.", page=1)]
    result = adapter.generate_answer("What does PEP do?", evidence)
    if result.provider != "mock" or "[1]" not in result.report_markdown:
        raise RuntimeError("LLM mock smoke test failed.")
    print("OK: mock LLM generated Markdown with citation [1]; no API/DB calls.")


if __name__ == "__main__":
    main()
