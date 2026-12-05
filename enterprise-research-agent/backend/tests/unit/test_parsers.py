from pathlib import Path
from types import SimpleNamespace

import pytest
from langchain_text_splitters import RecursiveCharacterTextSplitter

from workers.ingestion import tasks
from workers.ingestion.tasks import parse_markdown


def test_parse_markdown_preserves_heading_hierarchy(tmp_path: Path) -> None:
    markdown = """# Introduction

Overview text.

## Architecture

Architecture description.

### Components

Component description.

## Database

Database description.
"""

    path = tmp_path / "document.md"
    path.write_text(markdown, encoding="utf-8")

    documents = parse_markdown(str(path))

    assert [doc.metadata["section"] for doc in documents] == [
        "Introduction",
        "Introduction > Architecture",
        "Introduction > Architecture > Components",
        "Introduction > Database",
    ]

    assert documents[0].page_content == ("# Introduction\n\nOverview text.")


def test_parse_markdown_without_headings(tmp_path: Path) -> None:
    path = tmp_path / "document.md"
    path.write_text("This is plain Markdown content.", encoding="utf-8")

    documents = parse_markdown(str(path))

    assert len(documents) == 1
    assert documents[0].page_content == "This is plain Markdown content."
    assert documents[0].metadata["section"] is None


def test_parse_markdown_empty_file(tmp_path: Path) -> None:
    path = tmp_path / "empty.md"
    path.write_text("", encoding="utf-8")

    assert parse_markdown(str(path)) == []


def test_parse_markdown_ignores_headings_inside_code_fence(
    tmp_path: Path,
) -> None:
    markdown = """# Real Heading

Some content.

```markdown
# This is code, not a heading.
```
"""

    path = tmp_path / "document.md"
    path.write_text(markdown, encoding="utf-8")

    documents = parse_markdown(str(path))

    assert len(documents) == 1
    assert documents[0].metadata["section"] == "Real Heading"
    assert "# This is code, not a heading." in documents[0].page_content


@pytest.mark.parametrize("strategy", ["baseline", "advanced"])
def test_markdown_section_metadata_survives_chunking(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    strategy: str,
) -> None:
    markdown = "# Alpha\n\n" + "alpha content " * 30 + "\n\n# Beta\n\n" + "beta content " * 30

    path = tmp_path / "document.md"
    path.write_text(markdown, encoding="utf-8")

    docs = tasks.parse_markdown(str(path))

    monkeypatch.setattr(
        tasks,
        "get_settings",
        lambda: SimpleNamespace(chunk_size=40, chunk_overlap=10),
    )
    monkeypatch.setattr(
        tasks,
        "_get_splitter",
        lambda: RecursiveCharacterTextSplitter(
            chunk_size=40,
            chunk_overlap=10,
        ),
    )

    chunks = tasks.CHUNKERS[strategy](docs)

    assert len(chunks) > 2
    assert {chunk.metadata["section"] for chunk in chunks} == {
        "Alpha",
        "Beta",
    }

    for chunk in chunks:
        section = chunk.metadata["section"]

        if section == "Alpha":
            assert "beta content" not in chunk.page_content
        else:
            assert "alpha content" not in chunk.page_content


def test_process_file_preserves_markdown_metadata(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    markdown = "# Alpha\n\n" + "alpha content " * 30 + "\n\n# Beta\n\n" + "beta content " * 30

    path = tmp_path / "document.md"
    path.write_text(markdown, encoding="utf-8")

    monkeypatch.setattr(
        tasks,
        "get_settings",
        lambda: SimpleNamespace(
            chunk_strategy="baseline",
            chunk_size=40,
            chunk_overlap=10,
        ),
    )

    from app.models.document import EMBEDDING_DIM

    monkeypatch.setattr(
        tasks,
        "embed_chunks",
        lambda texts: [[0.0] * EMBEDDING_DIM for _ in texts],
    )

    embedded_chunks = tasks.process_file(str(path), "text/markdown")

    assert len(embedded_chunks) > 2
    assert [chunk.ordinal for chunk in embedded_chunks] == list(range(len(embedded_chunks)))

    assert {chunk.section for chunk in embedded_chunks} == {"Alpha", "Beta"}

    for chunk in embedded_chunks:
        assert chunk.page is None
        assert len(chunk.embedding) == EMBEDDING_DIM

        if chunk.section == "Alpha":
            assert "beta content" not in chunk.text
        else:
            assert "alpha content" not in chunk.text


def test_parse_markdown_truncates_long_heading_path(
    tmp_path: Path,
) -> None:
    root = "Root " + "R" * 280
    middle = "Middle " + "M" * 250
    leaf = "Leaf " + "L" * 150

    markdown = f"""# {root}

## {middle}

### {leaf}

Content.
"""

    path = tmp_path / "long_heading.md"
    path.write_text(markdown, encoding="utf-8")

    documents = parse_markdown(str(path))

    assert len(documents) == 3

    assert [doc.metadata["section"] for doc in documents] == [
        root,
        middle,
        f"{middle} > {leaf}",
    ]

    for doc in documents:
        assert len(doc.metadata["section"]) <= 500

    assert "Content." in documents[2].page_content


def test_parse_markdown_truncates_overlong_heading_title(
    tmp_path: Path,
) -> None:
    title = "A" * 501

    path = tmp_path / "long_title.md"
    path.write_text(f"# {title}\n\nContent.", encoding="utf-8")

    documents = parse_markdown(str(path))

    assert len(documents) == 1
    assert documents[0].metadata["section"] == f"{title[:499]}…"
    assert len(documents[0].metadata["section"]) == 500
    assert "Content." in documents[0].page_content
