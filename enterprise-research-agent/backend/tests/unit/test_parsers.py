from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from docx import Document as WordDocument
from docx.text.paragraph import Paragraph
from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.models.document import EMBEDDING_DIM
from workers.ingestion import tasks
from workers.ingestion.tasks import parse_docx, parse_markdown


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


def test_parse_docx_preserves_heading_hierarchy(tmp_path: Path) -> None:
    document = WordDocument()

    document.add_heading("Introduction", level=1)
    document.add_paragraph("Overview text.")

    document.add_heading("Architecture", level=2)
    document.add_paragraph("Architecture description.")

    document.add_heading("Components", level=3)
    document.add_paragraph("Component description.")

    document.add_heading("Database", level=2)
    document.add_paragraph("Database description.")

    path = tmp_path / "document.docx"
    document.save(path)

    documents = parse_docx(str(path))

    assert [doc.metadata["section"] for doc in documents] == [
        "Introduction",
        "Introduction > Architecture",
        "Introduction > Architecture > Components",
        "Introduction > Database",
    ]


def test_parse_docx_without_headings(tmp_path: Path) -> None:
    document = WordDocument()
    document.add_paragraph("First paragraph.")
    document.add_paragraph("Second paragraph.")

    path = tmp_path / "document.docx"
    document.save(path)

    documents = parse_docx(str(path))

    assert len(documents) == 1
    assert documents[0].metadata["section"] is None
    assert documents[0].page_content == ("First paragraph.\nSecond paragraph.")


def test_parse_docx_empty_file(tmp_path: Path) -> None:
    document = WordDocument()

    path = tmp_path / "empty.docx"
    document.save(path)

    assert parse_docx(str(path)) == []


def test_parse_docx_malformed_file(tmp_path: Path) -> None:
    path = tmp_path / "malformed.docx"
    path.write_bytes(b"This is not a valid DOCX file.")

    with pytest.raises(ValueError, match="Unable to parse DOCX"):
        parse_docx(str(path))


def test_parse_document_dispatches_docx(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected = [
        tasks.LCDocument(
            page_content="DOCX content",
            metadata={"section": "Introduction"},
        )
    ]

    called_paths: list[str] = []

    def fake_parse_docx(path: str) -> list[tasks.LCDocument]:
        called_paths.append(path)
        return expected

    monkeypatch.setattr(tasks, "parse_docx", fake_parse_docx)

    documents = tasks.parse_document(
        "document.docx",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )

    assert documents == expected
    assert called_paths == ["document.docx"]


@pytest.mark.parametrize("strategy", ["baseline", "advanced"])
def test_docx_section_metadata_survives_chunking(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    strategy: str,
) -> None:
    document = WordDocument()
    document.add_heading("Alpha", level=1)
    document.add_paragraph("alpha content " * 30)
    document.add_heading("Beta", level=1)
    document.add_paragraph("beta content " * 30)

    path = tmp_path / "document.docx"
    document.save(path)

    docs = tasks.parse_docx(str(path))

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
        if chunk.metadata["section"] == "Alpha":
            assert "beta content" not in chunk.page_content
        else:
            assert "alpha content" not in chunk.page_content


@pytest.mark.parametrize("strategy", ["baseline", "advanced"])
def test_process_file_preserves_docx_metadata(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    strategy: str,
) -> None:
    document = WordDocument()

    document.add_heading("Alpha", level=1)
    document.add_paragraph("alpha content " * 30)

    document.add_heading("Beta", level=1)
    document.add_paragraph("beta content " * 30)

    path = tmp_path / "document.docx"
    document.save(path)

    monkeypatch.setattr(
        tasks,
        "get_settings",
        lambda: SimpleNamespace(
            chunk_strategy=strategy,
            chunk_size=40,
            chunk_overlap=10,
        ),
    )

    monkeypatch.setattr(
        tasks,
        "_get_splitter",
        lambda: RecursiveCharacterTextSplitter(
            chunk_size=40,
            chunk_overlap=10,
        ),
    )

    monkeypatch.setattr(
        tasks,
        "embed_chunks",
        lambda texts: [[0.0] * EMBEDDING_DIM for _ in texts],
    )

    embedded_chunks = tasks.process_file(
        str(path),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )

    assert len(embedded_chunks) > 2

    assert [chunk.ordinal for chunk in embedded_chunks] == list(range(len(embedded_chunks)))

    assert {chunk.section for chunk in embedded_chunks} == {
        "Alpha",
        "Beta",
    }

    for chunk in embedded_chunks:
        assert chunk.page is None
        assert chunk.embedding is not None
        assert len(chunk.embedding) == EMBEDDING_DIM

        if chunk.section == "Alpha":
            assert "beta content" not in chunk.text
        else:
            assert "alpha content" not in chunk.text


def test_parse_docx_preserves_preamble(tmp_path: Path) -> None:
    document = WordDocument()
    document.add_paragraph("Content before the first heading.")
    document.add_heading("Introduction", level=1)
    document.add_paragraph("Introduction content.")

    path = tmp_path / "preamble.docx"
    document.save(path)

    documents = parse_docx(str(path))

    assert len(documents) == 2
    assert documents[0].page_content == "Content before the first heading."
    assert documents[0].metadata["section"] is None
    assert documents[1].metadata["section"] == "Introduction"


def test_parse_docx_truncates_long_heading_path(tmp_path: Path) -> None:
    root = "R" * 250
    middle = "M" * 200
    leaf = "L" * 100

    document = WordDocument()
    document.add_heading(root, level=1)
    document.add_heading(middle, level=2)
    document.add_heading(leaf, level=3)
    document.add_paragraph("Content.")

    path = tmp_path / "long_heading.docx"
    document.save(path)

    documents = parse_docx(str(path))

    section = documents[-1].metadata["section"]

    assert section == f"{middle} > {leaf}"
    assert len(section) <= 500
    assert "Content." in documents[-1].page_content


def test_parse_docx_handles_missing_paragraph_style(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = WordDocument()
    document.add_paragraph("Paragraph without a usable style.")

    path = tmp_path / "missing_style.docx"
    document.save(path)

    monkeypatch.setattr(
        Paragraph,
        "style",
        property(lambda self: None),
    )

    documents = parse_docx(str(path))

    assert len(documents) == 1
    assert documents[0].page_content == "Paragraph without a usable style."
    assert documents[0].metadata["section"] is None


def test_parse_docx_supports_heading_levels_1_to_9(
    tmp_path: Path,
) -> None:
    document = WordDocument()

    for level in range(1, 10):
        document.add_heading(f"Heading {level}", level=level)
        document.add_paragraph(f"Content at level {level}.")

    document.add_paragraph("", style="Heading 2")
    document.add_heading("After empty heading", level=3)
    document.add_paragraph("Final content.")

    path = tmp_path / "all_heading_levels.docx"
    document.save(path)

    documents = parse_docx(str(path))

    expected = " > ".join(f"Heading {level}" for level in range(1, 10))
    assert documents[8].metadata["section"] == expected

    assert documents[-1].metadata["section"] == ("Heading 1 > Heading 2 > After empty heading")


def test_parse_docx_handles_corrupted_styles_xml(tmp_path: Path) -> None:
    document = WordDocument()
    document.add_paragraph("Some content.")

    original = BytesIO()
    document.save(original)

    corrupted = BytesIO()

    with (
        ZipFile(BytesIO(original.getvalue()), "r") as source,
        ZipFile(corrupted, "w", ZIP_DEFLATED) as target,
    ):
        for item in source.infolist():
            content = source.read(item.filename)

            if item.filename == "word/styles.xml":
                content = b"<w:styles"

            target.writestr(item, content)

    path = tmp_path / "corrupted_styles.docx"
    path.write_bytes(corrupted.getvalue())

    with pytest.raises(ValueError, match=r"Unable to parse DOCX file\.") as exc_info:
        parse_docx(str(path))

    assert str(path) not in str(exc_info.value)


def test_parse_docx_rejects_oversized_uncompressed_archive(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = WordDocument()
    document.add_paragraph("Small DOCX payload.")

    buffer = BytesIO()
    document.save(buffer)

    payload = bytearray(buffer.getvalue())

    # Modify the central directory entry for word/document.xml.
    # The actual compressed content remains small.
    signature = b"PK\x01\x02"
    offset = payload.find(signature)
    found_document_xml = False

    while offset >= 0:
        filename_length = int.from_bytes(
            payload[offset + 28 : offset + 30],
            "little",
        )
        filename_start = offset + 46
        filename = bytes(payload[filename_start : filename_start + filename_length])

        if filename == b"word/document.xml":
            declared_size = tasks.MAX_DOCX_UNCOMPRESSED_BYTES + 1

            # Central directory: uncompressed_size starts at offset 24.
            payload[offset + 24 : offset + 28] = declared_size.to_bytes(
                4,
                "little",
            )

            found_document_xml = True
            break

        offset = payload.find(signature, offset + 4)

    assert found_document_xml

    path = tmp_path / "oversized.docx"
    path.write_bytes(payload)

    def should_not_open_docx(*args: object, **kwargs: object) -> None:
        pytest.fail("python-docx must not open an oversized archive.")

    monkeypatch.setattr(tasks, "DocxDocument", should_not_open_docx)

    with pytest.raises(ValueError):
        parse_docx(str(path))
