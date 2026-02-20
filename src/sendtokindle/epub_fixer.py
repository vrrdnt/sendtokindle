"""EPUB fix engine for Kindle compatibility.

Replicates the fixes from epub.se (kindle-epub-fix):
1. UTF-8 encoding declaration
2. Body ID link fix (NCX/navigation)
3. Language metadata validation
4. Title/Author metadata override
5. Stray image tag removal
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from lxml import etree

# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class FixResult:
    """A single fix applied to a file within the EPUB."""

    fix_type: str
    filename: str
    description: str


@dataclass
class EPUBFixReport:
    """Complete report of all fixes applied to an EPUB."""

    input_path: Path
    output_path: Path
    fixes: list[FixResult] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def fix_count(self) -> int:
        return len(self.fixes)

    @property
    def was_modified(self) -> bool:
        return len(self.fixes) > 0


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

TEXT_EXTENSIONS = frozenset(
    {"html", "xhtml", "htm", "xml", "opf", "ncx", "css", "svg", "smil", "js"}
)

HTML_EXTENSIONS = frozenset({"html", "xhtml", "htm"})

XML_DECLARATION = '<?xml version="1.0" encoding="utf-8"?>'

ENCODING_REGEX = re.compile(
    r'^<\?xml\s+version=["\'][\d.]+["\']\s+encoding=["\'][a-zA-Z\d\-.]+["\'].*?\?>',
    re.IGNORECASE,
)

STRAY_IMG_REGEX = re.compile(
    r"<img\b(?![^>]*\bsrc\b)[^>]*/?\s*>", re.IGNORECASE
)

# Body ID extraction: find <body ... id="something" ...>
BODY_ID_REGEX = re.compile(
    r"<body\b[^>]*\bid=[\"']([^\"']+)[\"'][^>]*>", re.IGNORECASE
)

ALLOWED_LANGUAGES = frozenset(
    {
        # ISO 639-1
        "af", "gsw", "ar", "eu", "nb", "br", "ca", "zh", "kw", "co",
        "da", "nl", "stq", "en", "fi", "fr", "fy", "gl", "de", "gu",
        "hi", "is", "ga", "it", "ja", "lb", "mr", "ml", "gv", "frr",
        "nn", "pl", "pt", "oc", "rm", "sco", "gd", "es", "sv", "ta", "cy",
        # ISO 639-2
        "afr", "ara", "eus", "baq", "nob", "bre", "cat", "zho", "chi",
        "cor", "cos", "dan", "nld", "dut", "eng", "fin", "fra", "fre",
        "fry", "glg", "deu", "ger", "guj", "hin", "isl", "ice", "gle",
        "ita", "jpn", "ltz", "mar", "mal", "glv", "nor", "nno", "por",
        "oci", "roh", "gla", "spa", "swe", "tam", "cym", "wel",
    }
)

DC_NS = "http://purl.org/dc/elements/1.1/"
OPF_NS = "http://www.idpf.org/2007/opf"
CONTAINER_NS = "urn:oasis:names:tc:opendocument:xmlns:container"


# ---------------------------------------------------------------------------
# Fixer
# ---------------------------------------------------------------------------

class EPUBFixer:
    """Reads, fixes, and writes EPUB files for Kindle compatibility."""

    def __init__(
        self,
        epub_path: Path,
        *,
        language_override: Optional[str] = None,
        title_override: Optional[str] = None,
        author_override: Optional[str] = None,
    ) -> None:
        self.epub_path = epub_path
        self.language_override = language_override
        self.title_override = title_override
        self.author_override = author_override

        self.text_files: dict[str, str] = {}
        self.binary_files: dict[str, bytes] = {}
        self.fixes: list[FixResult] = []
        self.warnings: list[str] = []

        # Cached OPF path (set by _find_opf_path)
        self._opf_path: Optional[str] = None

    # -- Public API --------------------------------------------------------

    def fix_epub(self) -> EPUBFixReport:
        """Run all fixes and return a report."""
        self._read_epub()
        self._fix_encoding()
        self._fix_body_id_links()
        self._fix_book_language()
        self._fix_metadata()
        self._fix_stray_images()

        return EPUBFixReport(
            input_path=self.epub_path,
            output_path=Path(""),  # Set by caller
            fixes=self.fixes,
            warnings=self.warnings,
        )

    def write_epub(self, output_path: Path) -> None:
        """Write the (fixed) EPUB to disk."""
        with zipfile.ZipFile(output_path, "w") as zf:
            # mimetype MUST be first entry and uncompressed (EPUB spec)
            if "mimetype" in self.text_files:
                zf.writestr(
                    "mimetype",
                    self.text_files["mimetype"],
                    compress_type=zipfile.ZIP_STORED,
                )

            for filename, content in sorted(self.text_files.items()):
                if filename == "mimetype":
                    continue
                zf.writestr(
                    filename,
                    content.encode("utf-8"),
                    compress_type=zipfile.ZIP_DEFLATED,
                )

            for filename, data in sorted(self.binary_files.items()):
                zf.writestr(
                    filename, data, compress_type=zipfile.ZIP_DEFLATED
                )

    # -- EPUB reading ------------------------------------------------------

    def _read_epub(self) -> None:
        with zipfile.ZipFile(self.epub_path, "r") as zf:
            for entry in zf.infolist():
                if entry.is_dir():
                    continue

                filename = entry.filename
                ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""

                if filename == "mimetype" or ext in TEXT_EXTENSIONS:
                    try:
                        raw = zf.read(filename)
                        self.text_files[filename] = raw.decode("utf-8")
                    except UnicodeDecodeError:
                        # Not valid UTF-8 text — treat as binary
                        self.binary_files[filename] = zf.read(filename)
                else:
                    self.binary_files[filename] = zf.read(filename)

    # -- Fix 1: UTF-8 encoding --------------------------------------------

    def _fix_encoding(self) -> None:
        for filename in list(self.text_files):
            ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
            if ext not in HTML_EXTENSIONS:
                continue

            content = self.text_files[filename]
            stripped = content.lstrip("\ufeff").lstrip()

            if ENCODING_REGEX.match(stripped):
                continue  # Already has a proper encoding declaration

            if stripped.startswith("<?xml"):
                # Has XML declaration but no encoding — replace it
                end_idx = stripped.index("?>") + 2
                self.text_files[filename] = XML_DECLARATION + stripped[end_idx:]
            else:
                # No XML declaration at all — prepend
                self.text_files[filename] = XML_DECLARATION + "\n" + content

            self.fixes.append(
                FixResult(
                    fix_type="encoding",
                    filename=filename,
                    description="Added UTF-8 encoding declaration",
                )
            )

    # -- Fix 2: Body ID link fix -------------------------------------------

    def _fix_body_id_links(self) -> None:
        # Phase 1: Collect body IDs from HTML files
        body_id_map: list[tuple[str, str]] = []  # (link_target, replacement)

        for filename, content in self.text_files.items():
            ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
            if ext not in HTML_EXTENSIONS:
                continue

            match = BODY_ID_REGEX.search(content)
            if match:
                body_id = match.group(1)
                basename = filename.rsplit("/", 1)[-1] if "/" in filename else filename
                link_target = f"{basename}#{body_id}"
                body_id_map.append((link_target, basename))

        # Phase 2: Replace across ALL text files (including NCX, OPF)
        for link_target, replacement in body_id_map:
            for filename in list(self.text_files):
                content = self.text_files[filename]
                if link_target in content:
                    self.text_files[filename] = content.replace(
                        link_target, replacement
                    )
                    self.fixes.append(
                        FixResult(
                            fix_type="body_id_link",
                            filename=filename,
                            description=f"Replaced '{link_target}' \u2192 '{replacement}'",
                        )
                    )

    # -- OPF helpers -------------------------------------------------------

    def _find_opf_path(self) -> Optional[str]:
        """Locate the OPF file via META-INF/container.xml."""
        if self._opf_path is not None:
            return self._opf_path

        container_xml = self.text_files.get("META-INF/container.xml")
        if not container_xml:
            self.warnings.append("META-INF/container.xml not found")
            return None

        try:
            container = etree.fromstring(container_xml.encode("utf-8"))
        except etree.XMLSyntaxError as e:
            self.warnings.append(f"Failed to parse container.xml: {e}")
            return None

        ns = {"c": CONTAINER_NS}
        for rootfile in container.findall(".//c:rootfile", ns):
            if rootfile.get("media-type") == "application/oebps-package+xml":
                self._opf_path = rootfile.get("full-path")
                return self._opf_path

        self.warnings.append("No OPF rootfile found in container.xml")
        return None

    def _parse_opf(self) -> Optional[tuple[str, etree._Element]]:
        """Parse and return the OPF tree. Returns (opf_path, tree) or None."""
        opf_path = self._find_opf_path()
        if not opf_path or opf_path not in self.text_files:
            if opf_path:
                self.warnings.append(f"OPF file '{opf_path}' not found in EPUB")
            return None

        try:
            tree = etree.fromstring(self.text_files[opf_path].encode("utf-8"))
            return opf_path, tree
        except etree.XMLSyntaxError as e:
            self.warnings.append(f"Failed to parse OPF: {e}")
            return None

    def _save_opf(self, opf_path: str, tree: etree._Element) -> None:
        """Serialize the OPF tree back to the text_files dict."""
        body = etree.tostring(tree, encoding="unicode")
        self.text_files[opf_path] = XML_DECLARATION + "\n" + body

    # -- Fix 3: Language metadata ------------------------------------------

    def _fix_book_language(self) -> None:
        result = self._parse_opf()
        if result is None:
            return
        opf_path, tree = result

        lang_elements = tree.findall(f".//{{{DC_NS}}}language")

        if not lang_elements:
            # No language tag — add one
            metadata = tree.find(f"{{{OPF_NS}}}metadata")
            if metadata is None:
                self.warnings.append("No <metadata> element found in OPF")
                return

            lang = self.language_override or "en"
            lang_elem = etree.SubElement(metadata, f"{{{DC_NS}}}language")
            lang_elem.text = lang
            self._save_opf(opf_path, tree)
            self.fixes.append(
                FixResult(
                    fix_type="language",
                    filename=opf_path,
                    description=f"Added missing <dc:language>{lang}</dc:language>",
                )
            )
            return

        # Validate existing language
        if self.language_override:
            # User explicitly wants to override
            lang_elements[0].text = self.language_override
            self._save_opf(opf_path, tree)
            self.fixes.append(
                FixResult(
                    fix_type="language",
                    filename=opf_path,
                    description=f"Set language to '{self.language_override}'",
                )
            )
            return

        lang_code = (lang_elements[0].text or "").strip()
        simplified = lang_code.split("-")[0].lower()

        if simplified not in ALLOWED_LANGUAGES:
            lang_elements[0].text = "en"
            self._save_opf(opf_path, tree)
            self.fixes.append(
                FixResult(
                    fix_type="language",
                    filename=opf_path,
                    description=f"Replaced invalid language '{lang_code}' with 'en'",
                )
            )
            self.warnings.append(
                f"Language '{lang_code}' is not supported by Kindle; defaulted to 'en'"
            )

    # -- Fix 4: Metadata override (title/author) --------------------------

    def _fix_metadata(self) -> None:
        if not self.title_override and not self.author_override:
            return

        result = self._parse_opf()
        if result is None:
            return
        opf_path, tree = result

        metadata = tree.find(f"{{{OPF_NS}}}metadata")
        if metadata is None:
            self.warnings.append("No <metadata> element found in OPF")
            return

        modified = False

        if self.title_override:
            title_elements = tree.findall(f".//{{{DC_NS}}}title")
            if title_elements:
                title_elements[0].text = self.title_override
            else:
                title_elem = etree.SubElement(metadata, f"{{{DC_NS}}}title")
                title_elem.text = self.title_override
            self.fixes.append(
                FixResult(
                    fix_type="metadata",
                    filename=opf_path,
                    description=f"Set title to '{self.title_override}'",
                )
            )
            modified = True

        if self.author_override:
            creator_elements = tree.findall(f".//{{{DC_NS}}}creator")
            if creator_elements:
                creator_elements[0].text = self.author_override
            else:
                creator_elem = etree.SubElement(metadata, f"{{{DC_NS}}}creator")
                creator_elem.text = self.author_override
            self.fixes.append(
                FixResult(
                    fix_type="metadata",
                    filename=opf_path,
                    description=f"Set author to '{self.author_override}'",
                )
            )
            modified = True

        if modified:
            self._save_opf(opf_path, tree)

    # -- Fix 5: Stray image removal ----------------------------------------

    def _fix_stray_images(self) -> None:
        for filename in list(self.text_files):
            ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
            if ext not in HTML_EXTENSIONS:
                continue

            content = self.text_files[filename]
            new_content, count = STRAY_IMG_REGEX.subn("", content)

            if count > 0:
                self.text_files[filename] = new_content
                self.fixes.append(
                    FixResult(
                        fix_type="stray_img",
                        filename=filename,
                        description=f"Removed {count} <img> tag{'s' if count != 1 else ''} without src",
                    )
                )
