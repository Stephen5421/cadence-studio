import re
from bs4 import BeautifulSoup


def clean_html(html_content: str) -> str:
    """
    Strips HTML tags, scripts, and styling from raw HTML email bodies,
    compressing redundant whitespace to reduce token count.
    """
    if not html_content:
        return ""

    soup = BeautifulSoup(html_content, "html.parser")

    for element in soup(["script", "style", "head", "meta", "link", "noscript"]):
        element.extract()

    text = soup.get_text(separator="\n")

    lines = (line.strip() for line in text.splitlines())
    chunks = (phrase.strip() for line in lines for phrase in line.split("  "))
    cleaned_text = "\n".join(chunk for chunk in chunks if chunk)

    return cleaned_text


def wrap_untrusted_content(content: str, tag: str = "untrusted_content") -> str:
    """
    Encloses untrusted external text (email bodies, video comments, cell contents)
    within explicit XML tags to prevent indirect prompt injection.
    """
    pattern = re.compile(rf"</\s*{re.escape(tag)}\s*>", re.IGNORECASE)
    sanitized = pattern.sub(f"<\\[/{tag}\\]>", content or "")
    return f"<{tag}>\n{sanitized}\n</{tag}>"
